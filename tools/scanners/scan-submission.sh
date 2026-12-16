#!/usr/bin/env bash
# Run every security scanner on one submission folder (extensions/<login>/) and fail if any
# of them finds something. Thresholds are documented in SECURITY_PIPELINE.md.
#
# Usage: scan-submission.sh <trusted checkout> <submission folder>
#
# The submission is copied into a scratch directory first, so no configuration file of the
# pull request (.semgrepignore, .gitleaks.toml, .bandit, a git repository) can steer a scanner;
# the rules job has already refused hidden files and symbolic links before this runs.
set -uo pipefail

# No `set -e` on purpose (every scanner runs, and their findings are collected below), so each
# setup step that the scans depend on fails the run itself: scanning nothing must never pass.
fail() { echo "::error::$1"; exit 1; }
[ "$#" -eq 2 ] || fail "usage: scan-submission.sh <trusted checkout> <submission folder>"
trusted="$(cd "$1" 2>/dev/null && pwd)" || fail "trusted checkout not found: $1"
[ -f "$trusted/.gitleaks.toml" ] && [ -d "$trusted/.semgrep" ] \
  || fail "trusted checkout lacks the scanner configuration: $trusted"
source_dir="$2"
[ -d "$source_dir" ] && [ ! -L "$source_dir" ] || fail "submission folder not found: $source_dir"
scratch="$(mktemp -d)" || fail "cannot create a scratch directory"
target="$scratch/submission"
cp -R --no-dereference "$source_dir" "$target" || fail "copying the submission failed"
[ -d "$target" ] && [ ! -L "$target" ] || fail "the copied submission is not a directory"
# An empty ignore file at the scan root replaces semgrep's default ignore list (which skips
# tests/ and *.min.js); nothing in the submission is skipped.
: > "$scratch/.semgrepignore"
# Scanner settings the submission must not reach: gitleaks' inline `gitleaks:allow` and its
# ignore file, and OSV-Scanner's per-directory osv-scanner.toml (an ordinary file name that a
# submission could carry) are replaced by empty ones outside the submission.
mkdir "$scratch/empty"
: > "$scratch/osv-scanner.toml"

# Bandit: only the checks for genuinely dangerous code (contract §1a: network access, the
# SDK, grants and secrets are what an extension is for and are never flagged).
#   B102 exec, B307 eval, B301/B302/B506 unsafe deserialisation, B601-B607/B609 processes,
#   B103 permissive chmod, B108/B306 insecure temp files, B323/B501-B504 disabled TLS checks.
BANDIT_TESTS="B102,B103,B108,B301,B302,B306,B307,B323,B501,B502,B503,B504,B506,B601,B602,B603,B604,B605,B606,B607,B609"

failed=()
run() {
  local name="$1"; shift
  echo "::group::$name"
  "$@"
  local status=$?
  echo "::endgroup::"
  if [ "$status" -ne 0 ]; then
    failed+=("$name")
    echo "::error::$name reported findings (exit $status)"
  else
    echo "$name: clean"
  fi
}

run "gitleaks (secrets)" gitleaks dir "$target" --config "$trusted/.gitleaks.toml" \
  --redact --no-banner --exit-code 1 --max-archive-depth 3 --ignore-gitleaks-allow \
  --gitleaks-ignore-path "$scratch/empty"

# `-print -quit` and no pipe: under pipefail, `find | grep -q .` fails when grep exits before
# find has written every name (SIGPIPE), which would skip Bandit on a large submission.
if [ -n "$(find "$target" -type f -name '*.py' -print -quit)" ]; then
  # -x '' clears bandit's default excludes (.git, __pycache__, .tox, *.egg, ...): a submission
  # cannot hide a Python file from it by the name of the folder it sits in.
  run "bandit (Python)" bandit -r "$target" -x '' --ignore-nosec -t "$BANDIT_TESTS" -q
fi

# --max-target-bytes 0 scans every file whatever its size (the rules cap files at 512 KiB, this
# is the second wall); --strict fails the job on any file semgrep can only partly parse, so a
# file shaped to break the parser is a failure, not a silent skip.
# shellcheck disable=SC2016  # expanded by the inner bash, from its arguments
run "semgrep (Python and JavaScript)" bash -c \
  'cd "$1" && semgrep scan --config "$2/.semgrep" --metrics off --disable-nosem --error \
     --no-git-ignore --max-target-bytes 0 --strict --quiet submission' _ "$scratch" "$trusted"

manifests="$(find "$target" -type f \( -name package.json -o -name package-lock.json \
  -o -name yarn.lock -o -name pnpm-lock.yaml -o -name 'requirements*.txt' \
  -o -name pyproject.toml -o -name poetry.lock -o -name uv.lock -o -name Pipfile.lock \))"
if [ -n "$manifests" ]; then
  echo "::group::osv-scanner (dependencies)"
  osv-scanner scan source --recursive --no-ignore --config "$scratch/osv-scanner.toml" "$target"
  status=$?
  echo "::endgroup::"
  # 0 = no known vulnerability, 128 = no package found in the manifests (nothing to check).
  if [ "$status" -ne 0 ] && [ "$status" -ne 128 ]; then
    failed+=("osv-scanner (dependencies)")
    echo "::error::osv-scanner reported known vulnerabilities (exit $status)"
  fi
fi

run "clamav (malware)" clamscan --recursive --infected --scan-archive=yes \
  --max-filesize=20M --max-scansize=50M --alert-exceeds-max=yes "$target"

rm -rf "$scratch"
if [ "${#failed[@]}" -ne 0 ]; then
  printf '::error::scanners with findings: %s\n' "${failed[*]}"
  exit 1
fi
echo "all scanners clean"
