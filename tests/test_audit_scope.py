"""tools/scanners/audit-scope.sh: every run but a submission's audits the pinned requirements."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from test_merge_pr import commit_all, git

SCRIPT = Path(__file__).resolve().parent.parent / "tools" / "scanners" / "audit-scope.sh"
pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "tools").mkdir(parents=True)
    git(root, "init", "-q", "-b", "main")
    for name in ("requirements.in", "requirements-scan.txt", "osv-scanner.toml", "teax.py"):
        (root / "tools" / name).write_text("one\n")
    commit_all(root)
    return root


def merge(repo, change):
    """HEAD as actions/checkout leaves it: main (moved on) merged with the pull request."""
    git(repo, "checkout", "-q", "-b", "pr")
    change()
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", "pull request")
    git(repo, "checkout", "-q", "main")
    # A change on main that the pull request does not have must not count as the pull request's.
    (repo / "tools" / "requirements-lint.txt").write_text("new on main\n")
    commit_all(repo, "main moved on")
    git(repo, "checkout", "-q", "--detach")
    git(repo, "merge", "-q", "--no-ff", "--no-edit", "pr")


def run(repo, event="pull_request", path=os.environ["PATH"]):
    output = repo.parent / "github-output"
    output.write_text("")
    env = dict(os.environ, EVENT_NAME=event, GITHUB_OUTPUT=str(output), PATH=path)
    r = subprocess.run(
        ["bash", str(SCRIPT)], cwd=repo, capture_output=True, text=True, timeout=60, env=env
    )
    return r, output.read_text()


def write(repo, path, text="two\n"):
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(text)


SUBMISSION = "extensions/alice/x/extension.json"


@pytest.mark.parametrize(
    "paths",
    [
        [SUBMISSION],
        ["publishers/alice.json"],
        [SUBMISSION, "publishers/alice.json"],
        ["extensions/alice/x/tools/requirements.txt"],
        ["extensions/alice/x/a b\nREADME.md", 'publishers/\u00e9 "q".json'],
    ],
)
def test_a_submission_is_not_audited(repo, paths):
    merge(repo, lambda: [write(repo, p) for p in paths])
    r, output = run(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert output == "audit=false\n" and r.stdout.startswith("audit=false: ")


@pytest.mark.parametrize(
    "path",
    [
        "README.md",
        "tools/teax.py",
        "tools/requirements-scan.txt",
        "tools/requirements.in",
        "tools/osv-scanner.toml",
        "tools/nested/osv-scanner.toml",
        "tools/nested/package-lock.json",
        "tools/scanners/audit_ignores.py",
        "tools/scanners/install-go-tools.sh",
        "tools/scanners/audit-scope.sh",
        ".github/workflows/security.yml",
        "extensions-x/a",
        "publishersx.json",
        "x/extensions/a",
        "Extensions/a",
        "a b\nextensions/c",
    ],
)
def test_a_pull_request_that_changes_anything_else_is_audited(repo, path):
    merge(repo, lambda: [write(repo, p) for p in (path, SUBMISSION, "publishers/alice.json")])
    r, output = run(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert output == "audit=true\n" and r.stdout.startswith("audit=true: ")


def test_moving_a_file_into_a_submission_folder_is_audited(repo):
    def move():
        (repo / "extensions").mkdir()
        (repo / "tools" / "osv-scanner.toml").rename(repo / "extensions" / "moved.toml")

    merge(repo, move)
    assert run(repo)[1] == "audit=true\n"


def test_a_pull_request_that_changes_nothing_is_audited(repo):
    merge(repo, lambda: None)
    assert run(repo)[1] == "audit=true\n"


def test_a_git_error_fails_instead_of_answering(repo):
    merge(repo, lambda: write(repo, SUBMISSION))
    fake = repo.parent / "bin" / "git"
    fake.parent.mkdir()
    real = shutil.which("git")
    # Only the comparison without the submission folders fails: a status over 1 is no answer.
    fake.write_text(f'#!/bin/sh\ncase "$*" in *exclude*) exit 128 ;; esac\nexec {real} "$@"\n')
    fake.chmod(0o755)
    r, output = run(repo, path=f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    assert r.returncode == 1 and "git cannot compare" in r.stdout and output == ""


@pytest.mark.parametrize("event", ["push", "schedule", "workflow_dispatch"])
def test_every_other_event_is_audited(repo, event):
    merge(repo, lambda: write(repo, "extensions/alice/x/extension.json"))
    r, output = run(repo, event)
    assert r.returncode == 0 and output == "audit=true\n"


def shallow(repo, depth):
    clone = repo.parent / f"depth-{depth}"
    git(repo, "checkout", "-q", "-B", "merged")
    git(repo.parent, "clone", "-q", "--depth", str(depth), f"file://{repo}", str(clone))
    return clone


def test_the_checkout_depth_of_the_workflow_is_enough(repo):
    merge(repo, lambda: write(repo, "tools/requirements.in"))
    assert run(shallow(repo, 2))[1] == "audit=true\n"


def test_a_checkout_without_the_parents_fails_instead_of_answering(repo):
    merge(repo, lambda: write(repo, "tools/requirements.in"))
    r, output = run(shallow(repo, 1))
    assert r.returncode != 0 and "fetch-depth: 2" in r.stdout and output == ""


def test_a_head_that_is_not_a_merge_fails_instead_of_answering(repo):
    write(repo, "a.txt")
    commit_all(repo)
    r, output = run(repo)
    assert r.returncode != 0 and output == ""
