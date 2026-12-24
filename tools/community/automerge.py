"""Merge submissions and Dependabot security updates that passed every required check.

Runs from the default branch's workflow definition with a write token. It never checks out,
reads or runs a pull request's files from disk: everything is re-derived from the API; the
event that woke it up is at most a hint about which pull request to look at. A submission is
merged only when

- it is open, not a draft, and targets ``main`` of this repository;
- every changed path (old and new names) is inside the author's own paths, so it touches no
  workflow, tool, document or other account's folder;
- the author's numeric id equals the ``github_id`` recorded on ``main`` (when recorded), and
  it does not replace a signing key ``main`` already records (key rotation is the owner's);
- every required check succeeded **on the exact head commit**, as a check run of the GitHub
  Actions app, in a ``pull_request`` workflow run of the expected workflow file of this
  repository **for this pull request's own head repository and branch** (so a second pull
  request opened on the same commit by someone else can neither block nor unblock it);
- that workflow run started less than 24 hours ago and after the last change on ``main`` to
  the tools, workflows, scanner rules or revocations (``STALE_PATHS``);

and it is merged by squash with that head commit pinned (``sha``), a generated title and an
empty message. Pinning the head keeps the result sound although the checks validated the
merge of the head with ``main``: a push to the branch makes the merge fail, a change on
``main`` to anything the checks depend on makes the results stale, and a change on ``main``
to another author's folder cannot change what this pull request's own folder contains.

A pull request by Dependabot is never treated as a submission. It is merged, in the same way,
only when it is a security update of the pinned scanner, linter and test requirements:

- it is open, not a draft, and targets ``main`` of this repository;
- its author is Dependabot's own account (numeric id, login and type);
- its branch is in this repository and is one of the security group's, so not a version update
  or a GitHub Actions update, which the owner reviews;
- it only modifies files of ``SECURITY_UPDATE_PATHS`` (adds, removes and renames none).
  ``tools/requirements.txt`` is not one of them: nothing unreviewed is installed in a job that
  holds a secret or a write token, and the publish job installs that file;
- every commit has Dependabot's account as its author and GitHub's own (``web-flow``) as its
  committer, with a valid signature. Only somebody with write access can push to the branch
  at all; this is defence in depth against such a commit;
- the required checks hold exactly as for a submission.

Merging one changes ``tools/`` on ``main``, which makes the results of every other open pull
request stale, so the sweep stops there.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from community.github import GitHub, parse_time
from community.limits import (
    DEFAULT_BRANCH,
    DEPENDABOT_ID,
    DEPENDABOT_LOGIN,
    GITHUB_WEB_FLOW_ID,
    KEY_RE,
    MAX_PR_FILES,
    PUBLISHER_REQUIREMENTS,
    REQUIRED_CHECKS,
    SECURITY_UPDATE_BRANCH_PREFIX,
    SECURITY_UPDATE_PATHS,
    VERSION_RE,
)
from community.ownership import KIND_SUBMISSION, changed_paths, classify
from community.records import JSONProblemError, Publisher, loads_strict, parse_publisher

#: A result older than this is not trusted (the rules or the world may have moved).
MAX_RESULT_AGE = timedelta(hours=24)
#: A change on ``main`` under any of these makes every earlier result stale.
STALE_PATHS = ("tools", ".github", ".semgrep", "revoked.json")
RERUN_ADVICE = "push a commit or close and reopen the pull request to run the checks again"
#: For Dependabot's: a commit by anybody else ("Update branch") leaves the pull request to the
#: owner for good, and closing it tells Dependabot to drop the update.
DEPENDABOT_RERUN_ADVICE = (
    "comment `@dependabot rebase` on the pull request (`@dependabot recreate` when it is "
    "already up to date) to run the checks again"
)
MAX_TITLE_EXTENSIONS = 3


@dataclass
class Verdict:
    number: int
    eligible: bool
    head_sha: str = ""
    reasons: list[str] = field(default_factory=list)
    title: str = ""
    #: A security update by Dependabot, not a submission.
    security_update: bool = False
    #: What else the summary says about it.
    note: str = ""


def stale_before(api: GitHub, repo: str) -> datetime | None:
    """When ``main`` last changed anything the checks depend on."""
    times = [api.last_commit_time(repo, DEFAULT_BRANCH, p) for p in STALE_PATHS]
    known = [t for t in times if t is not None]
    return max(known) if known else None


def _own_runs(api: GitHub, repo: str, pr: dict[str, Any]) -> list[dict[str, Any]]:
    head = pr.get("head") or {}
    head_repo = ((head.get("repo") or {}).get("full_name")) or ""
    branch, sha = str(head.get("ref") or ""), str(head.get("sha") or "")
    if not head_repo or not branch:
        return []
    return [
        w
        for w in api.list_workflow_runs(repo, sha, branch)
        if w.get("event") == "pull_request"
        and w.get("head_sha") == sha
        and (w.get("repository") or {}).get("full_name") == repo
        and (w.get("head_repository") or {}).get("full_name") == head_repo
        and w.get("head_branch") == branch
    ]


def checks_problems(
    api: GitHub,
    repo: str,
    pr: dict[str, Any],
    now: datetime,
    stale_since: datetime | None,
    advice: str = RERUN_ADVICE,
) -> list[str]:
    sha = pr["head"]["sha"]
    runs = _own_runs(api, repo, pr)
    suite_runs: dict[int, list[dict[str, Any]]] = {}
    problems = []
    for name, workflow_path in REQUIRED_CHECKS.items():
        candidates = []
        for w in runs:
            if w.get("path") != workflow_path or w.get("check_suite_id") is None:
                continue
            suite = int(w["check_suite_id"])
            if suite not in suite_runs:
                suite_runs[suite] = api.list_suite_check_runs(repo, suite)
            for r in suite_runs[suite]:
                if (
                    r.get("name") == name
                    and (r.get("app") or {}).get("slug") == "github-actions"
                    and r.get("head_sha") == sha
                ):
                    candidates.append((int(r.get("id", 0)), r, w))
        if not candidates:
            problems.append(
                f"required check {name!r} has not run for this pull request on {sha[:12]}"
            )
            continue
        _, latest, run = max(candidates, key=lambda c: c[0])
        if latest.get("status") != "completed" or latest.get("conclusion") != "success":
            problems.append(f"check {name!r} is {latest.get('status')}/{latest.get('conclusion')}")
            continue
        started_raw = run.get("run_started_at") or run.get("created_at")
        started = parse_time(started_raw) if started_raw else None
        if started is None or now - started > MAX_RESULT_AGE:
            problems.append(f"check {name!r} is older than 24 hours; {advice}")
        elif stale_since is not None and started < stale_since:
            problems.append(f"check {name!r} ran before the rules on main last changed; {advice}")
    return problems


def _head_json(api: GitHub, repo: str, path: str, sha: str) -> dict[str, Any] | None:
    raw = api.get_file(repo, path, sha)
    if raw is None:
        return None
    try:
        data = loads_strict(raw, path)
    except JSONProblemError:
        return None
    return data if isinstance(data, dict) else None


def _key_rotation(
    api: GitHub, repo: str, sha: str, login: str, recorded: Publisher | None
) -> str | None:
    """A reason when the pull request replaces a signing key ``main`` already records."""
    if recorded is None or recorded.key is None:
        return None
    path = f"publishers/{login}.json"
    raw = api.get_file(repo, path, sha)
    if raw is None:
        return f"{path} cannot be read at the head commit"
    head, _ = parse_publisher(raw, login)
    if head is None:
        return f"{path} is invalid at the head commit"
    if head.key != recorded.key:
        return (
            "it replaces the signing key recorded for this publisher; key rotation is "
            "reviewed by the owner by hand"
        )
    return None


def merge_title(
    api: GitHub, repo: str, sha: str, login: str, names: set[str], number: int
) -> tuple[str | None, str | None]:
    """``(title, None)`` from validated values only (login, key, version, number), or
    ``(None, reason)``. Nothing author-written (titles, descriptions) goes into it."""
    parts = []
    for name in sorted(names):
        manifest = _head_json(api, repo, f"extensions/{login}/{name}/extension.json", sha)
        if manifest is None:
            return None, f"extensions/{login}/{name}/extension.json cannot be read"
        key, version = manifest.get("key"), manifest.get("version")
        if not (
            isinstance(key, str)
            and KEY_RE.fullmatch(key)
            and isinstance(version, str)
            and VERSION_RE.fullmatch(version)
        ):
            return None, f"extensions/{login}/{name}: key or version is not valid"
        parts.append(f"{key} {version}")
    if not parts:
        return f"Publisher record for {login} (#{number})", None
    shown = parts[:MAX_TITLE_EXTENSIONS]
    more = len(parts) - len(shown)
    listed = ", ".join(shown) + (f" and {more} more" if more else "")
    return f"Submission from {login}: {listed} (#{number})", None


def security_update_problems(
    api: GitHub, repo: str, pr: dict[str, Any], files: list[dict[str, Any]]
) -> list[str]:
    """Why a pull request by Dependabot's account id is not a security update that may merge
    without review (the required checks are judged separately)."""
    user, head = pr["user"], pr["head"]
    if user.get("login") != DEPENDABOT_LOGIN or user.get("type") != "Bot":
        return ["the author has Dependabot's id but not its login and type"]
    if (head.get("repo") or {}).get("full_name") != repo:
        return [f"Dependabot's branches are in {repo}, this one is not"]
    if not str(head.get("ref") or "").startswith(SECURITY_UPDATE_BRANCH_PREFIX):
        return ["a Dependabot version update or GitHub Actions update; the owner reviews it"]
    paths = set(changed_paths(files))
    if PUBLISHER_REQUIREMENTS in paths:
        return [
            f"it changes {PUBLISHER_REQUIREMENTS}, which is installed in the job that holds the "
            "signing key; the owner reviews it"
        ]
    if (
        not files
        or not paths <= SECURITY_UPDATE_PATHS
        or any(f.get("status") != "modified" for f in files)
    ):
        return [
            "it does more than modify the pinned scanner, linter and test requirements; the "
            "owner reviews it"
        ]
    commits = api.list_pull_commits(repo, int(pr["number"]))
    if not commits or len(commits) != int(pr.get("commits", -1)):
        return ["commit list is empty or incomplete"]
    for c in commits:
        name = f"commit {str(c.get('sha'))[:12]}"
        verification = (c.get("commit") or {}).get("verification") or {}
        if (c.get("author") or {}).get("id") != DEPENDABOT_ID:
            return [f"the author of {name} is not Dependabot; the owner reviews it"]
        if (c.get("committer") or {}).get("id") != GITHUB_WEB_FLOW_ID:
            return [f"the committer of {name} is not GitHub; the owner reviews it"]
        if verification.get("verified") is not True or verification.get("reason") != "valid":
            return [f"{name} has no valid signature; the owner reviews it"]
    return []


def _accept(api: GitHub, repo: str, verdict: Verdict, title: str) -> Verdict:
    """Mark ``verdict`` eligible, unless the pull request changed since it was read."""
    again = api.get_pull(repo, verdict.number)
    if again["head"]["sha"] != verdict.head_sha:
        verdict.reasons.append("the head commit moved while checking")
        return verdict
    if (
        again.get("state") != "open"
        or again.get("draft")
        or again["base"].get("ref") != DEFAULT_BRANCH
    ):
        verdict.reasons.append("it was closed, made a draft or retargeted while checking")
        return verdict
    verdict.title = title
    verdict.eligible = True
    return verdict


def evaluate(
    api: GitHub,
    repo: str,
    number: int,
    main_dir: Path,
    *,
    now: datetime,
    stale_since: datetime | None,
) -> Verdict:
    pr = api.get_pull(repo, number)
    verdict = Verdict(number=number, eligible=False, head_sha=pr["head"]["sha"])
    reasons = verdict.reasons
    if pr.get("state") != "open" or pr.get("draft"):
        reasons.append("not an open, ready pull request")
        return verdict
    if pr["base"].get("ref") != DEFAULT_BRANCH or pr["base"]["repo"]["full_name"] != repo:
        reasons.append(f"does not target {DEFAULT_BRANCH} of {repo}")
        return verdict
    files = api.list_pull_files(repo, number)
    if len(files) > MAX_PR_FILES or len(files) != int(pr.get("changed_files", -1)):
        reasons.append("changed-file list is too long or incomplete")
        return verdict
    login = str(pr["user"]["login"])
    author_id = int(pr["user"]["id"])
    if author_id == DEPENDABOT_ID:
        verdict.security_update = True
        reasons += security_update_problems(api, repo, pr, files)
        if not reasons:
            advice = DEPENDABOT_RERUN_ADVICE
            reasons += checks_problems(api, repo, pr, now, stale_since, advice)
        if reasons:
            return verdict
        title = f"Security update of the pinned requirements (#{number})"
        return _accept(api, repo, verdict, title)
    c = classify(files, login)
    if c.kind != KIND_SUBMISSION:
        reasons.append(
            "not a submission (it touches paths outside the author's own folder and publisher "
            "file); the owner reviews it"
        )
        reasons += c.problems
        return verdict
    recorded_path = main_dir / "publishers" / f"{c.login}.json"
    recorded: Publisher | None = None
    if recorded_path.is_file() and not recorded_path.is_symlink():
        recorded, _ = parse_publisher(recorded_path.read_bytes(), c.login)
        if recorded is None or recorded.github_id != author_id:
            reasons.append("author id does not match the recorded publisher")
            return verdict
    if c.touches_publisher_file:
        rotation = _key_rotation(api, repo, verdict.head_sha, c.login, recorded)
        if rotation:
            reasons.append(rotation)
            return verdict
    reasons += checks_problems(api, repo, pr, now, stale_since)
    if reasons:
        return verdict
    title, problem = merge_title(api, repo, verdict.head_sha, c.login, c.extension_names, number)
    if title is None:
        reasons.append(str(problem))
        return verdict
    return _accept(api, repo, verdict, title)


def sweep(
    api: GitHub,
    repo: str,
    main_dir: Path,
    *,
    now: datetime,
    head_sha: str | None = None,
    dry_run: bool = False,
) -> list[Verdict]:
    """Evaluate open pull requests and merge the eligible ones.

    ``head_sha`` (from a ``workflow_run`` event) narrows the sweep to the pull requests whose
    head is that commit; it is only a hint, everything is still re-derived from the API. One
    pull request whose evaluation fails never stops the others. A merged security update does:
    ``stale_since`` was read before it, and every other pull request's checks ran before it.
    """
    verdicts = []
    try:
        stale_since = stale_before(api, repo)
    except Exception as exc:  # noqa: BLE001 - without it nothing can be judged fresh
        return [Verdict(number=0, eligible=False, reasons=[f"cannot read main's history: {exc}"])]
    pulls = [
        pr
        for pr in api.list_open_pulls(repo)
        if head_sha is None or (pr.get("head") or {}).get("sha") == head_sha
    ]
    for i, pr in enumerate(pulls, start=1):
        number = int(pr["number"])
        try:
            verdict = evaluate(api, repo, number, main_dir, now=now, stale_since=stale_since)
            if verdict.eligible and not dry_run:
                try:
                    api.merge_pull(repo, verdict.number, verdict.head_sha, verdict.title, "")
                except Exception as exc:  # noqa: BLE001
                    verdict.eligible = False
                    verdict.reasons.append(f"merge refused: {exc}")
        except Exception as exc:  # noqa: BLE001 - one pull request must not stop the sweep
            verdict = Verdict(number=number, eligible=False)
            verdict.reasons.append(f"evaluation failed: {type(exc).__name__}: {exc}")
        verdicts.append(verdict)
        if verdict.security_update and verdict.eligible and not dry_run:
            if left := ", ".join(f"#{int(p['number'])}" for p in pulls[i:]):
                verdict.note = (
                    f"the sweep stopped here, because this merge changed tools/ on main and so "
                    f"made every earlier check result stale; not evaluated: {left}"
                )
            break
    return verdicts


def describe(verdicts: list[Verdict]) -> list[str]:
    lines: list[str] = []
    for v in verdicts:
        state = "merged" if v.eligible else "left open"
        detail = "; ".join(v.reasons) if v.reasons else v.title
        lines.append(f"#{v.number} {state}: {detail}" + (f"; {v.note}" if v.note else ""))
    return lines
