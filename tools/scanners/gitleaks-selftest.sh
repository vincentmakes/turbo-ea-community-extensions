#!/usr/bin/env bash
# Prove, with the gitleaks on PATH, what the publisher-key entry of .gitleaks.toml lets
# through and what it does not. The Secret scan job runs this before it scans, so a change to
# the configuration (or a gitleaks release that reads it differently) that would let more
# through fails that job instead of passing in silence.
#
# Usage: gitleaks-selftest.sh <checkout with .gitleaks.toml>
#
# No key-shaped value is written in this file: each one is computed here from a label, so
# the file itself has nothing a scanner could report, and every run tests the same values.
set -euo pipefail

fail() { echo "::error::gitleaks self-test: $1"; exit 1; }
[ "$#" -eq 1 ] || fail "usage: gitleaks-selftest.sh <checkout with .gitleaks.toml>"
config="$(cd "$1" 2>/dev/null && pwd)/.gitleaks.toml"
[ -f "$config" ] || fail "no .gitleaks.toml in $1"
for tool in gitleaks git openssl base64; do
  command -v "$tool" >/dev/null 2>&1 || fail "$tool is not on PATH"
done
scratch="$(mktemp -d)" || fail "cannot create a scratch directory"
trap 'rm -rf "$scratch"' EXIT

record() { printf '{\n  "github_id": 1234567,\n  "login": "alice",\n  "%s": "%s"\n}\n' "$1" "$2"; }

# LEAKS is gitleaks' exit status for findings here; 1 stays its status for an error, so a
# configuration it cannot read is never taken for "found" or for "clean".
LEAKS=3

# One commit holding one file, scanned as the Secret scan job scans a pull request's commits.
scan_git() { # scan_git <path> <content>; returns gitleaks' status
  local repo
  repo="$(mktemp -d "$scratch/git.XXXXXX")"
  mkdir -p "$repo/$(dirname "$1")"
  printf '%s' "$2" > "$repo/$1"
  git -C "$repo" init -q
  git -C "$repo" add -A
  git -C "$repo" -c user.name=selftest -c user.email=selftest@localhost \
    -c commit.gpgsign=false commit -q -m selftest
  (cd "$repo" && gitleaks git . --config "$config" --log-opts=HEAD --redact --no-banner \
    --log-level error --exit-code "$LEAKS")
}

# A folder scanned as scan-submission.sh scans a submission (same options, absolute path).
scan_dir() { # scan_dir <path> <content>; returns gitleaks' status
  local root
  root="$(mktemp -d "$scratch/dir.XXXXXX")"
  mkdir -p "$root/empty" "$root/submission/$(dirname "$1")"
  printf '%s' "$2" > "$root/submission/$1"
  gitleaks dir "$root/submission" --config "$config" --redact --no-banner --log-level error \
    --exit-code "$LEAKS" --max-archive-depth 3 --ignore-gitleaks-allow \
    --gitleaks-ignore-path "$root/empty"
}

# The test values, computed from a label. The default rules do not report every random value
# (about one key in twenty holds one of their stop words and passes anyway), so the first
# label whose values they all report outside publishers/ is the one the checks below use.
values() { # values <label>
  # 32 bytes in base64, as `teax keygen` prints a key (public or private: the same shape).
  key="$(printf '%s' "$1" | openssl dgst -sha256 -binary | base64 -w0)"
  # Other shapes a "key" member must not get through with.
  key64="$(printf '%s' "$1" | openssl dgst -sha512 -binary | base64 -w0)"
  keyhex="$(printf '%s' "$1" | openssl dgst -sha256 -r | cut -c1-64)"
  # What another rule (github-pat) reports: its prefix and 36 characters.
  token="ghp_$(printf '%s' "$1" | openssl dgst -sha512 -r | cut -c1-36)"
  [ "${#key}" -eq 44 ] && [ "${#key64}" -eq 88 ] && [ "${#keyhex}" -eq 64 ] \
    && [ "${#token}" -eq 40 ] || fail "could not compute the test values"
}
reported() { # reported <value>: do the rules report it as a "key" outside publishers/?
  local status=0
  scan_git notes/record.json "$(record key "$1")" || status=$?
  [ "$status" -eq 0 ] || [ "$status" -eq "$LEAKS" ] || fail "gitleaks failed (exit $status)"
  [ "$status" -eq "$LEAKS" ]
}
label=""
for n in $(seq 1 40); do
  values "publisher-key-$n"
  if reported "$key" && reported "$key64" && reported "$keyhex" && reported "$token"; then
    label="publisher-key-$n"
    break
  fi
done
[ -n "$label" ] || fail "the rules report none of 40 test values: is the default rule set on?"
echo "test values from the label $label"

count=0
check() { # check <clean|found> <what> <status of the scan>
  count=$((count + 1))
  case "$1:$3" in
    clean:0 | found:"$LEAKS") echo "ok: $2" ;;
    clean:"$LEAKS") fail "$2: reported, but it must pass" ;;
    found:0) fail "$2: passed, but it must be reported" ;;
    *) fail "$2: gitleaks failed (exit $3)" ;;
  esac
}
in_git() { # in_git <clean|found> <what> <path> <content>
  local status=0
  scan_git "$3" "$4" || status=$?
  check "$1" "$2" "$status"
}
in_dir() { # in_dir <clean|found> <what> <path> <content>
  local status=0
  scan_dir "$3" "$4" || status=$?
  check "$1" "$2" "$status"
}

# What must pass: a public key in a publisher record, however the JSON is laid out.
in_git clean "a publisher record as CONTRIBUTING.md shows it" \
  publishers/alice.json "$(record key "$key")"
in_git clean "a publisher record on one line" \
  publishers/alice.json "{\"github_id\":1234567,\"login\":\"alice\",\"key\":\"$key\"}"
in_git clean "a publisher record whose key is not the last member" \
  publishers/a-1.json "$(printf '{\n  "key": "%s",\n  "login": "a-1",\n  "github_id": 7\n}' "$key")"
in_git clean "a publisher record without a key" \
  publishers/alice.json "$(printf '{\n  "github_id": 1234567,\n  "login": "alice",\n  "key": null\n}')"

# The entry is for that one member: any other name is still reported.
for member in private_key secret_key api_key signing_key key_backup token secret; do
  in_git found "a \"$member\" member in a publisher record" \
    publishers/alice.json "$(record "$member" "$key")"
done
# ... and for that one shape.
in_git found "a 64-byte key in a publisher record" publishers/alice.json "$(record key "$key64")"
in_git found "a hex key in a publisher record" publishers/alice.json "$(record key "$keyhex")"
# ... and for that one rule: the others still read the file.
in_git found "a GitHub token as the key of a publisher record" \
  publishers/alice.json "$(record key "$token")"
in_git found "a GitHub token next to the key of a publisher record" \
  publishers/alice.json "$(printf '{\n  "key": "%s",\n  "login": "%s"\n}' "$key" "$token")"

# The entry is for that one place: the same file anywhere else is still reported.
for path in alice.json publishers/alice.txt publishers/alice.json.bak publishers/Alice.json \
  publishers/team/alice.json tools/publishers/alice.json extensions/alice/hello/extension.json \
  extensions/alice/publishers/alice.json; do
  in_git found "the same record at $path" "$path" "$(record key "$key")"
done
# A submission folder is scanned by its absolute path, so nothing in it is "publishers/...".
in_dir found "a publisher record inside a submission folder" \
  publishers/alice.json "$(record key "$key")"
in_dir clean "a submission folder without a key" README.md "No key here."

echo "gitleaks self-test: $count checks passed"
