#!/usr/bin/env bash
# Decide whether the Dependency audit job audits the tooling's pinned requirements.
#
# Usage: audit-scope.sh   (in the root of the checkout; EVENT_NAME and GITHUB_OUTPUT in the
# environment)
#
# Writes `audit=true` or `audit=false` to $GITHUB_OUTPUT:
#   - any event but pull_request (push, schedule, workflow_dispatch): true;
#   - pull_request: false only when every path it changes is under extensions/ or publishers/,
#     the folders submissions go to. Anything else can change what is audited or how (a
#     lockfile, the accepted findings, the audit's own scripts and workflow), so it is audited;
#     so is a pull request that changes nothing.
#
# On pull_request actions/checkout checks out the merge of the pull request into its base, so
# the first parent of HEAD is the base and the difference to it is what the pull request
# changes. The checkout needs both parents (fetch-depth: 2). Without them, or when git fails,
# this script fails and the job with it: it never answers "false" for lack of information.
set -euo pipefail

fail() { echo "::error::$1"; exit 1; }
decide() {
  echo "audit=$1: $2"
  echo "audit=$1" >> "$GITHUB_OUTPUT"
}
# compare <pathspec>...: `differs` is 1 when the pull request changes a matching path, else 0.
# No file name is read, so none can confuse the answer. Any other git status is an error.
compare() {
  differs=0
  git diff --quiet --no-renames 'HEAD^1' HEAD -- "$@" || differs=$?
  [ "$differs" -le 1 ] || fail "git cannot compare the pull request with its base"
}
: "${EVENT_NAME:?}" "${GITHUB_OUTPUT:?}"

if [ "$EVENT_NAME" != "pull_request" ]; then
  decide true "every $EVENT_NAME run audits the pinned requirements"
  exit 0
fi
git rev-parse --verify --quiet 'HEAD^2^{commit}' >/dev/null \
  || fail "HEAD is not a merge commit with its parents (the checkout needs fetch-depth: 2)"
compare .
if [ "$differs" -eq 0 ]; then
  decide true "the pull request changes nothing"
  exit 0
fi
compare . ':(exclude)extensions/' ':(exclude)publishers/'
if [ "$differs" -eq 0 ]; then
  decide false "the pull request changes nothing outside extensions/ and publishers/"
else
  decide true "the pull request changes something outside extensions/ and publishers/"
fi
