"""tools/scanners/audit-scope.sh: which runs audit the tooling's pinned requirements."""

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
    commit_all(repo, "pull request")
    git(repo, "checkout", "-q", "main")
    # A change on main that the pull request does not have must not count as the pull request's.
    (repo / "tools" / "requirements-lint.txt").write_text("new on main\n")
    commit_all(repo, "main moved on")
    git(repo, "checkout", "-q", "--detach")
    git(repo, "merge", "-q", "--no-ff", "--no-edit", "pr")


def run(repo, event="pull_request"):
    output = repo.parent / "github-output"
    output.write_text("")
    env = dict(os.environ, EVENT_NAME=event, GITHUB_OUTPUT=str(output))
    r = subprocess.run(
        ["bash", str(SCRIPT)], cwd=repo, capture_output=True, text=True, timeout=60, env=env
    )
    return r, output.read_text()


def write(repo, path, text="two\n"):
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(text)


@pytest.mark.parametrize(
    "path, audit",
    [
        ("extensions/alice/x/extension.json", "false"),
        ("extensions/alice/x/tools/requirements.txt", "false"),
        ("tools/teax.py", "false"),
        ("tools/requirements-scan.txt", "true"),
        ("tools/requirements-new.txt", "true"),
        ("tools/requirements.in", "true"),
        ("tools/osv-scanner.toml", "true"),
    ],
)
def test_a_pull_request_is_audited_when_it_changes_the_pins(repo, path, audit):
    merge(repo, lambda: write(repo, path))
    r, output = run(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert output == f"audit={audit}\n"
    assert r.stdout.startswith(f"audit={audit}: ")


@pytest.mark.parametrize("name", ["requirements-scan.txt", "osv-scanner.toml"])
def test_removing_or_renaming_a_pinned_file_is_audited(repo, name):
    merge(repo, lambda: (repo / "tools" / name).rename(repo / "moved.txt"))
    assert run(repo)[1] == "audit=true\n"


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
