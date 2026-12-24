#!/usr/bin/env bash
# Decide whether the Dependency audit job audits the tooling's pinned requirements.
#
# Usage: audit-scope.sh   (in the checkout; EVENT_NAME and GITHUB_OUTPUT in the environment)
#
# Writes `audit=true` or `audit=false` to $GITHUB_OUTPUT:
#   - any event but pull_request (push, schedule, workflow_dispatch): true;
#   - pull_request: true only when it changes tools/requirements* or tools/osv-scanner.toml.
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
: "${EVENT_NAME:?}" "${GITHUB_OUTPUT:?}"

if [ "$EVENT_NAME" != "pull_request" ]; then
  decide true "every $EVENT_NAME run audits the pinned requirements"
  exit 0
fi
git rev-parse --verify --quiet 'HEAD^2^{commit}' >/dev/null \
  || fail "HEAD is not a merge commit with its parents (the checkout needs fetch-depth: 2)"
changed="$(git diff --name-only --no-renames 'HEAD^1' HEAD -- \
  'tools/requirements*' tools/osv-scanner.toml)" \
  || fail "git cannot list what the pull request changes"
if [ -n "$changed" ]; then
  decide true "the pull request changes ${changed//$'\n'/, }"
else
  decide false "the pull request changes no pinned requirement and no accepted finding"
fi
