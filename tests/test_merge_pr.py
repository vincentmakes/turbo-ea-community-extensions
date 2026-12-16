"""tools/scanners/merge-pr.sh: the validators read main merged with the pull request."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "tools" / "scanners" / "merge-pr.sh"
pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


def git(repo, *args):
    env = dict(
        os.environ,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL="/dev/null",
        GIT_AUTHOR_NAME="a",
        GIT_AUTHOR_EMAIL="a@e.invalid",
        GIT_COMMITTER_NAME="a",
        GIT_COMMITTER_EMAIL="a@e.invalid",
    )
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env
    ).stdout.strip()


def commit_all(repo, message="x"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repos(tmp_path):
    """``trusted`` (main moved on) and ``pr`` (a branch from the old main)."""
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    (origin / "README.md").write_text("one\n")
    (origin / "tools").mkdir()
    (origin / "tools" / "rules.txt").write_text("rules v1\n")
    commit_all(origin)
    pr = tmp_path / "pr"
    git(tmp_path, "clone", "-q", str(origin), str(pr))
    trusted = tmp_path / "trusted"
    git(tmp_path, "clone", "-q", str(origin), str(trusted))
    (trusted / "tools" / "rules.txt").write_text("rules v2\n")
    commit_all(trusted, "rules moved on")
    return trusted, pr, tmp_path / "merged"


def run(trusted, pr, sha, out, global_config="/dev/null"):
    return subprocess.run(
        ["bash", str(SCRIPT), str(trusted), str(pr), sha, str(out)],
        capture_output=True,
        text=True,
        timeout=60,
        env=dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(global_config)),
    )


def test_clean_merge_holds_main_and_the_pull_request(repos):
    trusted, pr, out = repos
    (pr / "extensions").mkdir()
    (pr / "extensions" / "new.json").write_text("{}\n")
    sha = commit_all(pr)
    r = run(trusted, pr, sha, out)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (out / "extensions" / "new.json").read_text() == "{}\n"
    # The rules are main's, not the stale copy on the pull request's base.
    assert (out / "tools" / "rules.txt").read_text() == "rules v2\n"


def test_a_conflict_fails(repos):
    trusted, pr, out = repos
    (pr / "tools" / "rules.txt").write_text("rules mine\n")
    sha = commit_all(pr)
    r = run(trusted, pr, sha, out)
    assert r.returncode == 1 and "does not merge cleanly" in r.stdout


def test_a_checkout_at_another_commit_fails(repos):
    trusted, pr, out = repos
    (pr / "a.txt").write_text("a\n")
    sha = commit_all(pr)
    (pr / "b.txt").write_text("b\n")
    commit_all(pr)  # the checkout moved past the commit that was asked for
    r = run(trusted, pr, sha, out)
    assert r.returncode == 1 and f"not at {sha}" in r.stdout


@pytest.mark.parametrize("sha", ["HEAD", "abc", "g" * 40, "A" * 40, "a" * 40 + "\n"])
def test_a_malformed_sha_fails_before_any_git_work(repos, sha):
    trusted, pr, out = repos
    r = run(trusted, pr, sha, out)
    assert r.returncode == 1 and "not a commit id" in r.stdout and not out.exists()


def test_hooks_in_the_pull_request_never_run(repos, tmp_path):
    trusted, pr, out = repos
    marker = tmp_path / "hook-ran"
    hooks = pr / ".githooks"
    hooks.mkdir()
    for name in ("post-merge", "pre-merge-commit", "post-checkout"):
        (hooks / name).write_text(f"#!/bin/sh\ntouch {marker}\n")
        (hooks / name).chmod(0o755)
    sha = commit_all(pr)
    git(trusted, "config", "core.hooksPath", ".githooks")  # even if main's config pointed there
    r = run(trusted, pr, sha, out)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not marker.exists()


@pytest.mark.parametrize("driver", ["evil", "lfs"])
def test_filters_from_the_runner_configuration_never_run(repos, tmp_path, driver):
    """A global filter (git-lfs on GitHub's runners) must not touch pull-request files."""
    trusted, pr, out = repos
    marker = tmp_path / "filter-ran"
    command = f"sh -c 'touch {marker}; cat'"
    config = tmp_path / "gitconfig"
    config.write_text(
        f'[filter "{driver}"]\n\tsmudge = {command}\n\tclean = {command}\n'
        f"\tprocess = {command}\n\trequired = true\n"
    )
    (pr / ".gitattributes").write_text(f"*.json filter={driver}\n")
    (pr / "extensions").mkdir()
    (pr / "extensions" / "pointer.json").write_text(
        "version https://git-lfs.github.com/spec/v1\noid sha256:" + "0" * 64 + "\nsize 1\n"
    )
    sha = commit_all(pr)
    r = run(trusted, pr, sha, out, global_config=config)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (out / "extensions" / "pointer.json").read_text().startswith("version https://")
    assert not marker.exists()


def test_relative_paths_as_validate_yml_passes_them(repos):
    """validate.yml runs `merge-pr.sh trusted pr "$HEAD_SHA" merged` from the workspace root."""
    trusted, pr, out = repos
    (pr / "extensions").mkdir()
    (pr / "extensions" / "new.json").write_text("{}\n")
    sha = commit_all(pr)
    r = subprocess.run(
        ["bash", str(SCRIPT), "trusted", "pr", sha, "merged"],
        cwd=trusted.parent,
        capture_output=True,
        text=True,
        timeout=60,
        env=dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null"),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    # The worktree is where the later steps look for it: <workspace>/merged.
    assert out == trusted.parent / "merged"
    assert (out / "extensions" / "new.json").read_text() == "{}\n"
    assert (out / "tools" / "rules.txt").read_text() == "rules v2\n"
    assert not (trusted / "merged").exists()
