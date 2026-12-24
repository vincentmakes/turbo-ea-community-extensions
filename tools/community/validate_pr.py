"""Validate a pull request: ownership, anti-spam, and every touched extension.

Runs in the ``pull_request`` workflow with the tools of ``main`` as it is when the job runs
(``base_dir``), a read-only token and no secrets, against the **merge result** of ``main``
and the pull request (``pr_dir``), checked out as data. Reading the merge result means
listing counts, the publisher record and the signing key are judged as they will be after
the merge, not as they were when the branch was cut.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from community.antispam import account_problems, rate_problems, volume_problems
from community.extension import validate_extension, version_tuple
from community.github import GitHub
from community.limits import DEFAULT_BRANCH, MAX_PR_FILES
from community.ownership import KIND_NONE, KIND_REFUSED, classify
from community.records import (
    JSONProblemError,
    Publisher,
    loads_strict,
    parse_publisher,
    parse_revoked,
    revoked_publisher_ids,
)
from community.wheel import PackageIndex


@dataclass
class Report:
    kind: str
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    extensions: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def _publisher_file(root: Path, login: str) -> bytes | None:
    path = root / "publishers" / f"{login}.json"
    if path.is_symlink() or not path.is_file():
        return None
    return path.read_bytes()


def publisher_problems(
    base_dir: Path, pr_dir: Path, login: str, author_id: int
) -> tuple[Publisher | None, list[str]]:
    """The publisher record after this pull request, checked against the recorded one."""
    head_raw = _publisher_file(pr_dir, login)
    if head_raw is None:
        return None, [
            f"publishers/{login}.json is missing; add it with your account id: "
            f'{{"github_id": {author_id}, "login": "{login}", "key": null}}'
        ]
    head, problems = parse_publisher(head_raw, login)
    if head is None:
        return None, problems
    base_raw = _publisher_file(base_dir, login)
    if base_raw is not None:
        base, base_problems = parse_publisher(base_raw, login)
        if base is None:
            return None, [
                f"the recorded publishers/{login}.json is invalid; ask the owner"
            ] + base_problems
        if base.github_id != author_id:
            return None, [
                f"publisher {login!r} belongs to GitHub account id {base.github_id}; this pull "
                f"request comes from account id {author_id}. Only the original account can "
                "update its extensions."
            ]
        if head.github_id != base.github_id or head.login != base.login:
            problems.append(
                "github_id and login in a publisher file can only be changed by the owner"
            )
    elif head.github_id != author_id:
        problems.append(f"github_id must be your account id, {author_id}")
    return head, problems


def _read_manifest(path: Path) -> dict[str, Any] | None:
    try:
        data = loads_strict(path.read_bytes(), str(path))
    except (OSError, JSONProblemError):
        return None
    return data if isinstance(data, dict) else None


def revoked_publisher_problems(base_dir: Path, login: str, author_id: int) -> list[str]:
    """A publisher revoked on ``main`` cannot submit, under that login or under any login
    from the same account id; an unreadable list fails closed."""
    path = base_dir / "revoked.json"
    if not path.is_file():
        return []
    revocations, problems = parse_revoked(path.read_bytes())
    if problems:
        return ["revoked.json on main is invalid; submissions wait until the owner fixes it"]
    if any(p["publisher"] == login for p in revocations["revoked_publishers"]):
        return [f"publisher {login} is revoked"]
    if author_id in revoked_publisher_ids(base_dir, revocations):
        return ["this GitHub account belongs to a revoked publisher"]
    return []


def key_change_note(base_dir: Path, pr_dir: Path, login: str) -> str | None:
    """A changed signing key where ``main`` already records one: the owner reviews it."""
    base_raw, head_raw = _publisher_file(base_dir, login), _publisher_file(pr_dir, login)
    if base_raw is None or head_raw is None:
        return None
    base, _ = parse_publisher(base_raw, login)
    head, _ = parse_publisher(head_raw, login)
    if base is None or head is None or base.key is None or head.key == base.key:
        return None
    return (
        "This pull request replaces the signing key recorded for publisher "
        f"{login}. Key rotation is reviewed by the owner by hand and is never merged "
        "automatically; instances that pinned the old key see a key mismatch until their "
        "operator trusts the new one."
    )


def validate_pr(
    event: dict[str, Any],
    base_dir: Path,
    pr_dir: Path,
    api: GitHub,
    package_index: PackageIndex | None,
    now: datetime,
) -> Report:
    pr = event["pull_request"]
    repo = event["repository"]["full_name"]
    number = int(pr["number"])
    author_login = str(pr["user"]["login"])
    author_id = int(pr["user"]["id"])

    files = api.list_pull_files(repo, number)
    expected = int(pr.get("changed_files", len(files)))
    if len(files) > MAX_PR_FILES or expected > MAX_PR_FILES:
        return Report(KIND_REFUSED, [f"a pull request may change at most {MAX_PR_FILES} files"])
    if len(files) != expected:
        return Report(KIND_REFUSED, ["the changed-file list is incomplete; try again"])

    c = classify(files, author_login)
    if c.kind == KIND_NONE:
        return Report(
            KIND_NONE,
            notes=[
                "Not a submission: nothing under extensions/ or publishers/ changed. "
                "The owner reviews it, unless it is a Dependabot security update that the "
                "auto-merge job accepts."
            ],
        )
    report = Report(c.kind, list(c.problems))
    if c.kind == KIND_REFUSED:
        return report
    if pr.get("base", {}).get("ref") != DEFAULT_BRANCH:
        report.problems.append(f"submissions target {DEFAULT_BRANCH}")

    login = c.login
    report.problems += revoked_publisher_problems(base_dir, login, author_id)
    note = key_change_note(base_dir, pr_dir, login)
    if note:
        report.notes.append(note)
    publisher, problems = publisher_problems(base_dir, pr_dir, login, author_id)
    report.problems += problems
    report.problems += account_problems(api, author_login, author_id, now)
    report.problems += rate_problems(api, repo, author_login, author_id, number, now)

    manifests: dict[str, dict[str, Any]] = {}
    for name in sorted(c.extension_names):
        head_dir = pr_dir / "extensions" / login / name
        base_dir_ext = base_dir / "extensions" / login / name
        if not head_dir.exists():
            report.problems.append(
                f"extensions/{login}/{name}: removing a listing is done by the owner "
                "(open an issue); a submission cannot delete one"
            )
            continue
        ext, problems = validate_extension(head_dir, login, publisher, package_index=package_index)
        report.problems += [f"{login}/{name}: {p}" for p in problems]
        if ext is None:
            continue
        manifests[name] = ext.manifest
        report.extensions.append(f"{ext.key} {ext.version} ({ext.tier})")
        base_manifest = _read_manifest(base_dir_ext / "extension.json")
        if base_manifest is not None:
            base_version = str(base_manifest.get("version", ""))
            try:
                newer = version_tuple(ext.version) > version_tuple(base_version)
            except ValueError:
                newer = True
            if not newer:
                report.problems.append(
                    f"{login}/{name}: a merged version is immutable; any change needs a version "
                    f"higher than {base_version}"
                )
            if base_manifest.get("key") != ext.key:
                report.problems.append(f"{login}/{name}: the key of a listing cannot change")
    report.problems += volume_problems(base_dir, pr_dir, login, manifests)
    return report


def render(report: Report) -> str:
    lines = ["## Submission check", ""]
    lines.append(f"Result: **{'passed' if report.ok else 'failed'}** ({report.kind})")
    lines.append("")
    for e in report.extensions:
        lines.append(f"- checked `{e}`")
    for n in report.notes:
        lines.append(f"> {n}")
    if report.problems:
        lines += ["", "### Problems", ""]
        lines += [f"- {p}" for p in report.problems]
    return "\n".join(lines) + "\n"
