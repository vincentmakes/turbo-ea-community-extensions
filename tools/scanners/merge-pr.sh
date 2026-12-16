#!/usr/bin/env bash
# Build the merge result of `main` and a pull request, as data, for the validators to read.
#
# Usage: merge-pr.sh <main checkout> <pull request checkout> <head sha> <output dir>
#
# Both checkouts need full history (fetch-depth: 0). The output is a git worktree of the
# main checkout at its HEAD with the pull request's head merged in, so `main` is exactly the
# revision whose tools run the checks. A pull request that does not merge cleanly fails here.
#
# The checkout and the merge write pull-request files before the rules have looked at a
# `.gitattributes`, so nothing configured outside this script may act on them:
#   - GIT_CONFIG_NOSYSTEM=1 and GIT_CONFIG_GLOBAL=/dev/null: the runner's system and global
#     git configuration (any filter.*, merge.* driver, hook path or LFS setup) is not read;
#   - filter.lfs.* emptied, filter.lfs.required=false and GIT_LFS_SKIP_SMUDGE=1: git-lfs is
#     never run even if the repository's own configuration names it;
#   - core.hooksPath=/dev/null: no hook runs.
# What is left is the main checkout's own .git/config, written by actions/checkout from main.
set -euo pipefail

export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_LFS_SKIP_SMUDGE=1

fail() { echo "::error::$1"; exit 1; }
[ "$#" -eq 4 ] || fail "usage: merge-pr.sh <main checkout> <pr checkout> <head sha> <out>"
main_dir="$(cd "$1" && pwd)" || fail "main checkout not found: $1"
pr_dir="$(cd "$2" && pwd)" || fail "pull request checkout not found: $2"
head_sha="$3"
# A relative output directory is relative to the caller's working directory. It is made
# absolute here because `git -C <main checkout> worktree add` would resolve it against the
# main checkout, and every later `git -C "$out"` against the caller's directory.
[ -n "$4" ] || fail "no output directory"
case "$4" in
  /*) out="$4" ;;
  *) out="$PWD/$4" ;;
esac
[[ "$head_sha" =~ ^[0-9a-f]{40}$ ]] || fail "not a commit id: $head_sha"

g() {
  git -c core.hooksPath=/dev/null \
    -c filter.lfs.smudge= -c filter.lfs.clean= -c filter.lfs.process= \
    -c filter.lfs.required=false \
    -c user.name=validator -c user.email=validator@invalid "$@"
}

g -C "$main_dir" worktree add --quiet --detach "$out" HEAD
g -C "$out" fetch --quiet --no-tags "$pr_dir" HEAD
[ "$(git -C "$out" rev-parse FETCH_HEAD)" = "$head_sha" ] \
  || fail "the pull request checkout is not at $head_sha"
if ! g -C "$out" merge --quiet --no-ff --no-edit --no-verify FETCH_HEAD >/dev/null; then
  g -C "$out" merge --abort || true
  fail "the pull request does not merge cleanly with main; update your branch"
fi
echo "Merged $head_sha into main $(git -C "$main_dir" rev-parse HEAD) at $out"
