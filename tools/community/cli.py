"""Command line: ``python -P -m community.cli <command>`` with ``PYTHONPATH=<tools dir>``."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from community import automerge, publish, sarif, security_report, validate_pr
from community.github import HttpGitHub, HttpPyPI
from community.output import command, md

TOOLS_DIR = Path(__file__).resolve().parent.parent


def _write_summary(text: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(text)


def _summary(text: str) -> None:
    _write_summary(text)
    print(text)


def cmd_validate_pr(args: argparse.Namespace) -> int:
    event = json.loads(Path(args.event).read_text(encoding="utf-8"))
    report = validate_pr.validate_pr(
        event,
        Path(args.trusted),
        Path(args.pr),
        HttpGitHub(),
        HttpPyPI(),
        datetime.now(UTC),
    )
    for problem in report.problems:
        print(command("error", problem))
    for note in report.notes:
        print(command("notice", note))
    ok = report.ok
    # Everything in the report may carry author text: escape it for the Markdown summary.
    report.problems = [md(p) for p in report.problems]
    report.notes = [md(n) for n in report.notes]
    report.extensions = [md(e) for e in report.extensions]
    _summary(validate_pr.render(report))
    return 0 if ok else 1


def cmd_automerge(args: argparse.Namespace) -> int:
    repo = os.environ["GITHUB_REPOSITORY"]
    head_sha = args.head_sha or None
    if head_sha is not None and not (
        len(head_sha) == 40 and set(head_sha) <= set("0123456789abcdef")
    ):
        head_sha = None  # only a hint: a malformed one means a full sweep
    verdicts = automerge.sweep(
        HttpGitHub(),
        repo,
        Path(args.main),
        now=datetime.now(UTC),
        head_sha=head_sha,
        dry_run=args.dry_run,
    )
    lines = automerge.describe(verdicts) or ["no matching open pull requests"]
    _summary("## Auto-merge\n\n" + "\n".join(f"- {md(line)}" for line in lines) + "\n")
    return 0


def cmd_publish(args: argparse.Namespace) -> int:
    signing_key = os.environ.pop("COMMUNITY_SIGNING_KEY", "").strip() or None
    public_key = publish.read_public_key_file(TOOLS_DIR / "community-public-key.txt")
    result = publish.publish(
        Path(args.repo),
        Path(args.dist),
        datetime.now(UTC),
        signing_key=signing_key,
        public_key=public_key,
        package_index=HttpPyPI(),
        revocations_only=args.revocations_only,
    )
    del signing_key
    for notice in result.notices:
        print(command("notice", notice))
    for skipped in result.skipped:
        print(command("warning", f"skipped: {skipped}"))
    for error in result.errors:
        print(command("error", error))
    if result.errors:
        _summary(
            "## Publish\n\nFailed; nothing was written or pushed.\n\n"
            + "".join(f"- {md(e)}\n" for e in result.errors)
        )
    else:
        count = len(result.index.get("extensions") or [])
        phase = "Revocations" if args.revocations_only else "Publish"
        lines = [
            f"## {phase}\n\n{count} listing(s) in the index; index "
            f"{'changed' if result.changed else 'unchanged'}.\n"
        ]
        if result.skipped:
            lines.append("\n### Skipped (the others were published)\n\n")
            lines += [f"- {md(s)}\n" for s in result.skipped]
        _summary("".join(lines))
    if args.changed_flag:
        # Read by the push step of publish.yml: no push unless this run changed dist.
        changed = result.changed and not result.errors
        Path(args.changed_flag).write_text("true" if changed else "false")
    return 1 if result.errors else 0


def cmd_sarif_gate(args: argparse.Namespace) -> int:
    failures = sarif.gate([Path(p) for p in args.paths])
    for f in failures:
        print(command("error", f))
    print(f"{len(failures)} result(s) at or above the gate")
    return 1 if failures else 0


def cmd_security_report(args: argparse.Namespace) -> int:
    try:
        report = security_report.build(
            HttpGitHub(),
            os.environ.get("GITHUB_REPOSITORY", ""),
            os.environ.get("GITHUB_SHA", ""),
            datetime.now(UTC),
        )
    except security_report.UnreadableError as exc:
        print(command("error", exc))
        _write_summary(f"## Security report\n\nNot made: {md(exc)}\n")
        return 1
    print("\n".join(security_report.log_lines(report)))
    _write_summary(security_report.markdown(report))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="community")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("validate-pr")
    p.add_argument("--trusted", required=True, help="checkout of main (the validators)")
    p.add_argument("--pr", required=True, help="merge of main and the pull request (data only)")
    p.add_argument("--event", required=True)
    p = sub.add_parser("automerge")
    p.add_argument("--main", required=True, help="checkout of main")
    p.add_argument("--head-sha", help="workflow_run hint: only pull requests at this head")
    p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("publish")
    p.add_argument("--repo", required=True, help="checkout of main with full history")
    p.add_argument("--dist", required=True, help="worktree of the dist branch")
    p.add_argument("--changed-flag", help="write true/false here")
    p.add_argument(
        "--revocations-only",
        action="store_true",
        help="phase 1 only: apply revocations and removals, build nothing",
    )
    p = sub.add_parser("sarif-gate")
    p.add_argument("paths", nargs="+")
    sub.add_parser("security-report")
    args = parser.parse_args(argv)
    handlers = {
        "validate-pr": cmd_validate_pr,
        "automerge": cmd_automerge,
        "publish": cmd_publish,
        "sarif-gate": cmd_sarif_gate,
        "security-report": cmd_security_report,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
