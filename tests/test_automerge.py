import json
from datetime import timedelta

import pytest
from conftest import NOW, REPO, keypair, pull_request, write_publisher

from community.automerge import checks_problems, describe, evaluate, merge_title, sweep
from community.github import HttpGitHub
from community.limits import (
    DEPENDABOT_ID,
    DEPENDABOT_LOGIN,
    GITHUB_WEB_FLOW_ID,
    REQUIRED_CHECKS,
    SECURITY_UPDATE_BRANCH_PREFIX,
    SECURITY_UPDATE_PATHS,
)

SHA = "a" * 40
ALICE = 101
FORK = "alice/turbo-ea-community-extensions"
FRESH = (NOW - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


def green(
    github,
    sha=SHA,
    *,
    skip=None,
    override=None,
    head_repo=FORK,
    branch="submit",
    started=FRESH,
    id_base=0,
    suite_base=1000,
    append=False,
):
    """Every required check succeeded, in workflow runs for ``head_repo``/``branch``."""
    suites: dict[str, int] = {}
    runs = github.workflow_runs.get(sha, []) if append else []
    for i, (name, path) in enumerate(REQUIRED_CHECKS.items(), start=1):
        if path not in suites:
            suites[path] = suite_base + len(suites)
            runs.append(
                {
                    "id": suites[path],
                    "check_suite_id": suites[path],
                    "path": path,
                    "event": "pull_request",
                    "head_sha": sha,
                    "head_branch": branch,
                    "head_repository": {"full_name": head_repo},
                    "repository": {"full_name": REPO},
                    "run_started_at": started,
                }
            )
            github.suite_check_runs[suites[path]] = []
        if name == skip:
            continue
        run = {
            "id": id_base + i,
            "name": name,
            "head_sha": sha,
            "status": "completed",
            "conclusion": "success",
            "app": {"slug": "github-actions"},
        }
        if override and name in override:
            run.update(override[name])
        github.suite_check_runs[suites[path]].append(run)
    github.workflow_runs[sha] = runs


def submission(github, files=None, number=7, login="alice", uid=ALICE, sha=SHA, **kw):
    files = files or [
        {"filename": f"extensions/{login}/x/extension.json", "status": "added"},
        {"filename": f"publishers/{login}.json", "status": "added"},
    ]
    kw.setdefault("head_repo", f"{login}/turbo-ea-community-extensions")
    github.pulls[number] = pull_request(number, login, uid, sha, files=len(files), **kw)
    github.files[number] = files
    manifest = {"key": f"community-{login}--x", "version": "1.0.0"}
    github.contents[(f"extensions/{login}/x/extension.json", sha)] = json.dumps(manifest).encode()
    github.contents[(f"publishers/{login}.json", sha)] = json.dumps(
        {"github_id": uid, "login": login, "key": None}
    ).encode()
    return number


def judge(github, main, number=7):
    return evaluate(github, REPO, number, main, now=NOW, stale_since=None)


@pytest.fixture
def main(tmp_path):
    return tmp_path


def test_green_submission_is_merged_with_the_head_pinned(github, main):
    submission(github)
    green(github)
    verdicts = sweep(github, REPO, main, now=NOW)
    assert verdicts[0].eligible
    assert github.merged == [(7, SHA, "Submission from alice: community-alice--x 1.0.0 (#7)", "")]


def test_dry_run_merges_nothing(github, main):
    submission(github)
    green(github)
    assert sweep(github, REPO, main, now=NOW, dry_run=True)[0].eligible and github.merged == []


@pytest.mark.parametrize(
    "path",
    [
        ".github/workflows/validate.yml",
        "tools/community/automerge.py",
        "extensions/bob/y/a.json",
        "revoked.json",
        "publishers/bob.json",
        "extensions/alice/x\n/a.json",
        "extensions/alice/x/a‮.json",
        "extensions/alice/X/a.json",
    ],
)
def test_pr_touching_anything_else_is_never_merged_whatever_its_checks(github, main, path):
    submission(
        github,
        files=[
            {"filename": "extensions/alice/x/a.json", "status": "added"},
            {"filename": path, "status": "modified"},
        ],
    )
    green(github)
    assert not judge(github, main).eligible
    sweep(github, REPO, main, now=NOW)
    assert github.merged == []


def test_non_submission_is_never_merged(github, main):
    submission(github, files=[{"filename": "README.md", "status": "modified"}])
    green(github)
    assert not judge(github, main).eligible


def test_missing_or_failed_check_blocks(github, main):
    submission(github)
    green(github, skip="Submission scanners")
    assert not judge(github, main).eligible
    green(github, override={"Secret scan": {"conclusion": "failure"}})
    assert not judge(github, main).eligible
    green(github, override={"Tests and lint": {"status": "in_progress", "conclusion": None}})
    assert not judge(github, main).eligible


def test_check_from_another_app_or_workflow_does_not_count(github, main):
    submission(github)
    green(github, override={"Submission rules": {"app": {"slug": "some-other-app"}}})
    assert not judge(github, main).eligible
    green(github)
    for w in github.workflow_runs[SHA]:
        if w["path"].endswith("validate.yml"):
            w["path"] = ".github/workflows/evil.yml"
    assert not judge(github, main).eligible


def test_check_from_a_non_pull_request_event_does_not_count(github, main):
    submission(github)
    green(github)
    github.workflow_runs[SHA][0]["event"] = "workflow_dispatch"
    assert not judge(github, main).eligible


def test_latest_run_of_a_check_decides(github, main):
    submission(github)
    green(github)
    suite = github.workflow_runs[SHA][0]["check_suite_id"]
    first = github.suite_check_runs[suite][0]
    github.suite_check_runs[suite].append(dict(first, id=99, conclusion="failure"))
    assert not judge(github, main).eligible


def test_head_moving_during_evaluation_blocks(github, main):
    submission(github)
    green(github)
    github.move_head_on_second_read = True
    assert not judge(github, main).eligible


def test_author_id_must_match_recorded_publisher(github, main):
    write_publisher(main, "alice", 999)
    submission(github)
    green(github)
    assert not judge(github, main).eligible
    write_publisher(main, "alice", ALICE)
    assert judge(github, main).eligible


def test_draft_wrong_base_or_fork_base_is_not_merged(github, main):
    submission(github)
    green(github)
    github.pulls[7]["draft"] = True
    assert not judge(github, main).eligible
    github.pulls[7]["draft"] = False
    github.pulls[7]["base"]["ref"] = "dist"
    assert not judge(github, main).eligible


def test_incomplete_file_list_blocks(github, main):
    submission(github)
    github.pulls[7]["changed_files"] = 3
    green(github)
    assert not judge(github, main).eligible


# --- required checks: success only, present, fresh ------------------------------------------

NOT_SUCCESS = [
    "skipped",
    "neutral",
    "failure",
    "cancelled",
    "timed_out",
    "action_required",
    "stale",
    None,
    "SUCCESS",
    "",
]


def problems_for(github, sha=SHA):
    submission(github, sha=sha)
    return checks_problems(github, REPO, github.pulls[7], NOW, None)


def test_all_green_has_no_check_problems(github):
    green(github)
    assert problems_for(github) == []


@pytest.mark.parametrize("name", list(REQUIRED_CHECKS))
@pytest.mark.parametrize("conclusion", NOT_SUCCESS)
def test_any_conclusion_but_success_is_not_eligible(github, name, conclusion):
    green(github, override={name: {"conclusion": conclusion}})
    problems = problems_for(github)
    assert len(problems) == 1 and repr(name) in problems[0]


@pytest.mark.parametrize("name", list(REQUIRED_CHECKS))
def test_an_absent_required_check_is_not_eligible(github, name):
    green(github, skip=name)
    problems = problems_for(github)
    assert problems == [f"required check {name!r} has not run for this pull request on {SHA[:12]}"]


def test_failed_rules_with_skipped_scanners_is_not_merged(github, main):
    """The real shape when "Submission rules" fails: "Submission scanners" is skipped."""
    submission(github)
    green(
        github,
        override={
            "Submission rules": {"conclusion": "failure"},
            "Submission scanners": {"conclusion": "skipped"},
        },
    )
    verdict = judge(github, main)
    assert not verdict.eligible
    assert any("Submission scanners" in r for r in verdict.reasons)
    assert github.merged == []


def test_results_older_than_24_hours_are_stale(github):
    green(github, started=(NOW - timedelta(hours=25)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    problems = problems_for(github)
    assert len(problems) == len(REQUIRED_CHECKS)
    assert all("older than 24 hours" in p and "close and reopen" in p for p in problems)


def test_results_older_than_a_rule_change_on_main_are_stale(github, main):
    submission(github)
    green(github)
    github.main_changes["tools"] = NOW - timedelta(minutes=30)  # after the runs started
    verdicts = sweep(github, REPO, main, now=NOW, dry_run=True)
    assert not verdicts[0].eligible
    assert any("rules on main last changed" in r for r in verdicts[0].reasons)
    github.main_changes["tools"] = NOW - timedelta(hours=2)  # before
    assert sweep(github, REPO, main, now=NOW, dry_run=True)[0].eligible


@pytest.mark.parametrize("path", [".github", ".semgrep", "revoked.json"])
def test_every_rule_path_makes_results_stale(github, main, path):
    submission(github)
    green(github)
    github.main_changes[path] = NOW - timedelta(minutes=5)
    assert not sweep(github, REPO, main, now=NOW, dry_run=True)[0].eligible


# --- check-run poisoning: only this pull request's own head repository and branch count ---


def test_another_pull_request_on_the_same_commit_cannot_block(github):
    green(github)  # alice's own runs: green
    green(  # mallory's pull request from her fork, same commit, newer failing runs
        github,
        head_repo="mallory/turbo-ea-community-extensions",
        override={n: {"conclusion": "failure"} for n in REQUIRED_CHECKS},
        id_base=1000,
        suite_base=5000,
        append=True,
    )
    assert problems_for(github) == []


def test_another_pull_request_on_the_same_commit_cannot_unblock(github):
    green(github, override={"Submission rules": {"conclusion": "failure"}})
    green(
        github,
        head_repo="mallory/turbo-ea-community-extensions",
        id_base=1000,
        suite_base=5000,
        append=True,
    )
    assert len(problems_for(github)) == 1


def test_same_fork_other_branch_does_not_count(github):
    green(github, branch="other")
    assert len(problems_for(github)) == len(REQUIRED_CHECKS)


# --- key continuity --------------------------------------------------------------------------


def test_replacing_a_recorded_key_is_never_merged(github, main):
    write_publisher(main, "alice", ALICE, keypair()[1])
    submission(github)
    github.contents[("publishers/alice.json", SHA)] = json.dumps(
        {"github_id": ALICE, "login": "alice", "key": keypair()[1]}
    ).encode()
    green(github)
    verdict = judge(github, main)
    assert not verdict.eligible
    assert any("key rotation is reviewed by the owner" in r for r in verdict.reasons)


def test_removing_a_recorded_key_is_never_merged(github, main):
    write_publisher(main, "alice", ALICE, keypair()[1])
    submission(github)
    green(github)  # the head record carries "key": null
    assert not judge(github, main).eligible


def test_setting_a_first_key_stays_automatic(github, main):
    write_publisher(main, "alice", ALICE, None)
    submission(github)
    github.contents[("publishers/alice.json", SHA)] = json.dumps(
        {"github_id": ALICE, "login": "alice", "key": keypair()[1]}
    ).encode()
    green(github)
    assert judge(github, main).eligible


# --- robustness ------------------------------------------------------------------------------


def test_one_failing_pull_request_does_not_stop_the_sweep(github, main):
    submission(github, number=7)
    submission(github, number=8, login="bob", uid=202, sha="b" * 40)
    green(github, sha="b" * 40, head_repo="bob/turbo-ea-community-extensions")
    github.fail_pulls.add(7)
    verdicts = {v.number: v for v in sweep(github, REPO, main, now=NOW)}
    assert not verdicts[7].eligible and "evaluation failed" in verdicts[7].reasons[0]
    assert verdicts[8].eligible and [m[0] for m in github.merged] == [8]


def test_workflow_run_hint_evaluates_only_that_head(github, main):
    submission(github, number=7)
    submission(github, number=8, login="bob", uid=202, sha="b" * 40)
    green(github)
    green(github, sha="b" * 40, head_repo="bob/turbo-ea-community-extensions")
    verdicts = sweep(github, REPO, main, now=NOW, head_sha=SHA, dry_run=True)
    assert [v.number for v in verdicts] == [7]


def test_merge_title_uses_only_validated_values(github):
    submission(github)
    title, problem = merge_title(github, REPO, SHA, "alice", {"x"}, 7)
    assert title == "Submission from alice: community-alice--x 1.0.0 (#7)" and problem is None
    github.contents[("extensions/alice/x/extension.json", SHA)] = json.dumps(
        {"key": "community-alice--x", "version": "1.0.0\n[click](https://evil)"}
    ).encode()
    title, problem = merge_title(github, REPO, SHA, "alice", {"x"}, 7)
    assert title is None and "not valid" in problem


def test_publisher_only_title(github):
    title, _ = merge_title(github, REPO, SHA, "alice", set(), 7)
    assert title == "Publisher record for alice (#7)"


# --- Dependabot security updates of the pinned requirements ----------------------------------

SECURITY_BRANCH = f"{SECURITY_UPDATE_BRANCH_PREFIX}0123456789"
LOCKFILE = "tools/requirements-scan.txt"
WEB_FLOW = {"login": "web-flow", "id": GITHUB_WEB_FLOW_ID}


def modified(path):
    return {"filename": path, "status": "modified"}


def dependabot_commit(
    sha=SHA, author_id=DEPENDABOT_ID, committer=WEB_FLOW, verified=True, reason="valid"
):
    """The parts of a commit the job reads, as the API returned them for a Dependabot one."""
    author = None if author_id is None else {"id": author_id}
    verification = {"verified": verified, "reason": reason}
    return {
        "sha": sha,
        "author": author,
        "committer": committer,
        "commit": {"verification": verification},
    }


def security_update(
    github,
    files=None,
    commits=None,
    *,
    login=DEPENDABOT_LOGIN,
    uid=DEPENDABOT_ID,
    kind="Bot",
    head_repo=REPO,
    branch=SECURITY_BRANCH,
    number=7,
    sha=SHA,
    **checks,
):
    """A security update with green checks unless the arguments say otherwise."""
    files = [modified(LOCKFILE)] if files is None else files
    commits = [dependabot_commit()] if commits is None else commits
    pr = pull_request(number, login, uid, sha, len(files), head_repo, branch)
    pr["user"]["type"] = kind
    pr["commits"] = len(commits)
    pr["title"] = "chore(deps): bump [evil](https://evil)"
    github.pulls[number], github.files[number], github.commits[number] = pr, files, commits
    green(github, sha, head_repo=head_repo, branch=branch, **checks)


def refused(github, main):
    """The reasons why a sweep left pull request 7 open."""
    (verdict,) = sweep(github, REPO, main, now=NOW)
    assert not verdict.eligible and github.merged == []
    return "; ".join(verdict.reasons)


def test_security_update_is_merged_with_a_generated_title(github, main):
    security_update(github, files=[modified(p) for p in sorted(SECURITY_UPDATE_PATHS)])
    (verdict,) = sweep(github, REPO, main, now=NOW)
    assert verdict.eligible, verdict.reasons
    title = "Security update of the pinned requirements (#7)"
    assert github.merged == [(7, SHA, title, "")]


@pytest.mark.parametrize("others", [[], sorted(SECURITY_UPDATE_PATHS)])
def test_security_update_of_the_publishers_requirements_is_left_to_the_owner(github, main, others):
    """The job with the signing key installs tools/requirements.txt."""
    security_update(github, files=[modified(p) for p in ["tools/requirements.txt", *others]])
    assert "tools/requirements.txt, which is installed in the job that holds" in refused(
        github, main
    )


@pytest.mark.parametrize("login", ["alice", DEPENDABOT_LOGIN])
def test_a_lockfile_change_by_another_account_is_left_open(github, main, login):
    """Whatever its branch is called: without Dependabot's id it is at most a submission."""
    security_update(github, login=login, uid=ALICE, kind="User")
    assert "not a submission" in refused(github, main)


@pytest.mark.parametrize("wrong", [{"login": "alice"}, {"kind": "User"}, {"kind": None}])
def test_dependabots_id_with_another_login_or_type_is_left_open(github, main, wrong):
    security_update(github, **wrong)
    assert "login and type" in refused(github, main)


def test_security_update_from_a_fork_is_left_open(github, main):
    security_update(github, head_repo=FORK)
    assert f"branches are in {REPO}" in refused(github, main)


def test_security_update_from_a_deleted_repository_is_left_open(github, main):
    security_update(github)
    github.pulls[7]["head"]["repo"] = None
    assert f"branches are in {REPO}" in refused(github, main)


@pytest.mark.parametrize(
    "branch",
    [
        "dependabot/pip/tools/tooling-1234",
        "dependabot/github_actions/actions-1234",
        "dependabot/pip/tools/semgrep-1.190.0",
        "dependabot/pip/tooling-security-1234",
        f"x/{SECURITY_BRANCH}",
        "",
    ],
)
def test_any_other_dependabot_branch_is_left_to_the_owner(github, main, branch):
    security_update(github, branch=branch)
    assert "the owner reviews it" in refused(github, main)


@pytest.mark.parametrize(
    "path",
    [
        "tools/requirements.in",
        "tools/requirements-new.txt",
        "tools/osv-scanner.toml",
        "requirements.txt",
        ".github/workflows/ci.yml",
        "extensions/x/y/z",
        "publishers/dependabot.json",
    ],
)
def test_security_update_touching_any_other_path_is_left_open(github, main, path):
    security_update(github, files=[modified(LOCKFILE), modified(path)])
    assert "more than modify the pinned scanner, linter and test" in refused(github, main)
    security_update(github, files=[modified(path)])
    assert "more than modify the pinned scanner, linter and test" in refused(github, main)


@pytest.mark.parametrize(
    "file",
    [
        {"filename": LOCKFILE, "status": "added"},
        {"filename": LOCKFILE, "status": "removed"},
        {"filename": LOCKFILE, "previous_filename": "tools/a.txt", "status": "renamed"},
        {"filename": "tools/a.txt", "previous_filename": LOCKFILE, "status": "renamed"},
        {
            "filename": LOCKFILE,
            "previous_filename": "tools/requirements-dev.txt",
            "status": "renamed",
        },
        # The old name counts whatever the status says.
        {"filename": LOCKFILE, "previous_filename": "tools/a.txt", "status": "modified"},
    ],
)
def test_security_update_that_adds_removes_or_renames_is_left_open(github, main, file):
    security_update(github, files=[file])
    assert "more than modify the pinned scanner, linter and test" in refused(github, main)


def test_security_update_without_files_is_left_open(github, main):
    security_update(github, files=[])
    assert "more than modify the pinned scanner, linter and test" in refused(github, main)


def test_security_update_without_a_complete_commit_list_is_left_open(github, main):
    security_update(github, commits=[])
    assert "commit list is empty or incomplete" in refused(github, main)
    security_update(github)
    github.pulls[7]["commits"] = 251  # the API lists at most 250
    assert "commit list is empty or incomplete" in refused(github, main)


@pytest.mark.parametrize("author_id", [ALICE, None])
def test_security_update_with_a_commit_by_anybody_else_is_left_open(github, main, author_id):
    other = dependabot_commit("b" * 40, author_id=author_id)
    for commits in ([dependabot_commit(), other], [other, dependabot_commit()]):
        security_update(github, commits=commits)
        assert "the author of commit bbbbbbbbbbbb is not Dependabot" in refused(github, main)


@pytest.mark.parametrize("committer", [{"login": "web-flow", "id": ALICE}, {}, None])
def test_security_update_with_a_commit_not_made_by_github_is_left_open(github, main, committer):
    """Dependabot's e-mail address as the author, signed by whoever committed it."""
    commits = [dependabot_commit(), dependabot_commit("b" * 40, committer=committer)]
    security_update(github, commits=commits)
    assert "the committer of commit bbbbbbbbbbbb is not GitHub" in refused(github, main)


@pytest.mark.parametrize(
    "signature",
    [
        {"verified": False},
        {"verified": None},
        {"verified": "true"},
        {"reason": "unsigned"},
        {"reason": None},
    ],
)
def test_security_update_with_an_unverified_commit_is_left_open(github, main, signature):
    commits = [dependabot_commit(), dependabot_commit("b" * 40, **signature)]
    security_update(github, commits=commits)
    assert "commit bbbbbbbbbbbb has no valid signature" in refused(github, main)


def test_security_update_with_a_commit_without_verification_is_left_open(github, main):
    security_update(github, commits=[dict(dependabot_commit(), commit={})])
    assert "has no valid signature" in refused(github, main)


@pytest.mark.parametrize("name", list(REQUIRED_CHECKS))
def test_security_update_needs_every_required_check(github, main, name):
    security_update(github, override={name: {"conclusion": "failure"}})
    assert f"check {name!r} is completed/failure" in refused(github, main)
    security_update(github, skip=name)
    assert f"required check {name!r} has not run" in refused(github, main)


def test_security_update_with_old_or_stale_checks_is_left_open(github, main):
    security_update(github, started=(NOW - timedelta(hours=25)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    old = refused(github, main)
    assert "older than 24 hours" in old
    security_update(github)
    github.main_changes["tools"] = NOW - timedelta(minutes=30)  # after the runs started
    stale = refused(github, main)
    assert "rules on main last changed" in stale
    for reasons in (old, stale):  # a push or closing it would lose the update
        assert "`@dependabot rebase`" in reasons and "`@dependabot recreate`" in reasons
        assert "push a commit" not in reasons and "close" not in reasons


def test_security_update_whose_head_moves_is_left_open(github, main):
    security_update(github)
    github.move_head_on_second_read = True
    assert "moved while checking" in refused(github, main)


CHANGED_WHILE_CHECKING = [
    {"state": "closed"},
    {"draft": True},
    {"base": {"ref": "dist", "repo": {"full_name": REPO}}},
]


@pytest.mark.parametrize("second_read", CHANGED_WHILE_CHECKING)
@pytest.mark.parametrize("prepare", [submission, security_update])
def test_a_pull_request_that_changes_while_checking_is_left_open(
    github, main, prepare, second_read
):
    prepare(github)
    if prepare is submission:
        green(github)
    github.second_read = second_read
    assert "closed, made a draft or retargeted while checking" in refused(github, main)


def two_security_updates(github):
    security_update(github)
    security_update(
        github,
        commits=[dependabot_commit("b" * 40)],
        number=8,
        sha="b" * 40,
        branch=f"{SECURITY_BRANCH}a",
        suite_base=2000,
    )


def test_a_merged_security_update_stops_the_sweep_before_an_older_submission(github, main):
    security_update(github)
    submission(github, number=8, login="bob", uid=202, sha="b" * 40)
    bobs = "bob/turbo-ea-community-extensions"
    green(github, sha="b" * 40, head_repo=bobs, suite_base=2000)
    github.merge_changes_tools = True
    verdicts = sweep(github, REPO, main, now=NOW)
    assert [m[0] for m in github.merged] == [7]
    (line,) = describe(verdicts)
    assert line.startswith("#7 merged: ") and line.endswith("not evaluated: #8")
    # The next run judges it by the new main: its checks ran before the merge.
    github.pulls[7]["state"] = "closed"
    (later,) = sweep(github, REPO, main, now=NOW)
    assert not later.eligible and "rules on main last changed" in later.reasons[0]


def test_only_one_of_two_green_security_updates_is_merged_in_a_sweep(github, main):
    two_security_updates(github)
    github.merge_changes_tools = True
    sweep(github, REPO, main, now=NOW)
    assert [m[0] for m in github.merged] == [7]


def test_a_merged_submission_or_a_refused_or_dry_merge_does_not_stop_the_sweep(github, main):
    two_security_updates(github)
    assert [v.number for v in sweep(github, REPO, main, now=NOW, dry_run=True)] == [7, 8]
    github.fail_merges.add(7)
    first, second = sweep(github, REPO, main, now=NOW)
    assert "merge refused" in first.reasons[0] and second.eligible
    github.fail_merges.clear()
    github.merged.clear()
    submission(github, number=7)
    green(github)
    assert all(v.eligible for v in sweep(github, REPO, main, now=NOW))
    assert [m[0] for m in github.merged] == [7, 8]


def test_a_sweep_with_nothing_left_has_no_note(github, main):
    security_update(github)
    line = "#7 merged: Security update of the pinned requirements (#7)"
    assert describe(sweep(github, REPO, main, now=NOW)) == [line]


def test_security_update_as_a_draft_or_to_another_branch_is_left_open(github, main):
    security_update(github)
    github.pulls[7]["draft"] = True
    assert "not an open, ready pull request" in refused(github, main)
    security_update(github)
    github.pulls[7]["base"]["ref"] = "dist"
    assert "does not target main" in refused(github, main)


def test_a_pull_request_by_dependabot_is_never_a_submission(github, main):
    """Even one that would pass as a submission of its own folder."""
    files = [{"filename": "extensions/dependabot/x/extension.json", "status": "added"}]
    security_update(github, files=files, login="dependabot")
    assert "login and type" in refused(github, main)


def test_the_commits_of_a_pull_request_are_read_page_by_page(monkeypatch):
    api = HttpGitHub(token="", api_url="https://api.invalid")
    first = f"https://api.invalid/repos/{REPO}/pulls/7/commits?per_page=100"
    pages = {
        first: ([{"sha": "1"}], {"Link": f'<{first}&page=2>; rel="next"'}),
        f"{first}&page=2": ([{"sha": "2"}], {}),
    }
    monkeypatch.setattr(api, "_request", lambda method, url: pages[url])
    assert api.list_pull_commits(REPO, 7) == [{"sha": "1"}, {"sha": "2"}]
