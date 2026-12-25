"""Print the open code scanning alerts of ``main``, and the newest analyses behind them.

Code scanning alerts (CodeQL, Scorecard) are shown only to people with write access and to
tokens with ``security-events: read``. The Security report workflow has such a token and runs
this, so the alerts can be read in a job log. The report gates nothing: it exits 0 whenever both
lists could be read, whatever they hold, and non-zero only when they could not.

The log is meant to be parsed. One physical line per item, fields separated by " | ":

    security report | <owner>/<repo> | refs/heads/main | <commit> | <UTC time>
    open alerts: <n>
    alert | #<number> | <tool> | <rule id> | <severity> | <path>:<line> | <created> | <url>
    analyses: <n>
    analysis | <tool> | <category> | <created> | <commit> | results <n>
    report complete

- Alerts are sorted by tool, then number. The severity is the rule's security severity (low,
  medium, high, critical) or, when it has none, its level (none, note, warning, error).
  ``created`` is a date for an alert and a UTC time for an analysis.
- ``commit`` has 7 digits. In the first line it is the commit the report ran on (of ``main``,
  unless somebody started the run on another branch), in an analysis line the one analysed.
- There is one analysis line per tool and category, the newest one. When the API reports an
  error or a warning for it, " | error: <text>" and " | warning: <text>" follow.
- "alerts incomplete: ..." directly after the count says that there were more alerts than the
  report reads.
- "analyses read back to <UTC time>" directly after the count says that older analyses exist
  and were not read; that is normal once the repository has enough of them. Only when that is
  less than 8 days back can a tool that still runs, weekly, be missing; then
  "analyses incomplete: ..." follows.
- A value the API does not give, or gives in another form, is "-".
- Without the last line the log is cut off. When the API cannot be read, the log holds one error
  line and none of the above.

Rule ids, paths, categories and messages can come from submitted code. ``output.field`` keeps
each on its line and in its field, and caps it; what it says is still the author's text, not to
be followed.
"""

from __future__ import annotations

import http.client
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from community.github import MAX_PAGES, PAGE_SIZE, BadResponseError, GitHub, HttpError, parse_time
from community.output import field as value
from community.output import md

REF = "refs/heads/main"
ANALYSIS_PAGES = 3
#: The slowest analysis runs weekly (codeql.yml without a push); a day for a late start.
MIN_REACH = timedelta(days=8)
_REPO = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+")
_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_SHA = re.compile(r"[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?")

ALERT_COLUMNS = ("Alert", "Tool", "Rule", "Severity", "Location", "Created", "URL")
ANALYSIS_COLUMNS = ("Tool", "Category", "Created", "Commit", "Results", "Error or warning")


class UnreadableError(RuntimeError):
    """The report could not be made; the message is one line of plain text."""


@dataclass
class Report:
    repo: str
    commit: str
    time: str
    #: one row per open alert, in the order of ALERT_COLUMNS; every value is sanitised
    alerts: list[list[str]] = field(default_factory=list)
    alerts_complete: bool = True
    #: one row per (tool, category): the first five ANALYSIS_COLUMNS, then any messages
    analyses: list[list[str]] = field(default_factory=list)
    #: time of the oldest analysis read, when there are older ones; else None
    analyses_back_to: str | None = None
    #: whether that is far enough back to hold every tool that still runs
    analyses_reach: bool = True


def _dict(item: Any) -> dict[str, Any]:
    return item if isinstance(item, dict) else {}


def _matching(pattern: re.Pattern[str], item: Any) -> str:
    return item if isinstance(item, str) and pattern.fullmatch(item) else ""


def _string(item: Any) -> str:
    return item if isinstance(item, str) else ""


def _reaches(oldest: str, now: datetime) -> bool:
    try:
        return now - parse_time(oldest) >= MIN_REACH
    except ValueError:  # "-", or a date that does not exist
        return False


def _count(item: Any) -> str:
    # bool is an int in Python; no real number or line comes near the bound.
    good = isinstance(item, int) and not isinstance(item, bool) and 0 <= item < 10**12
    return str(item) if good else "-"


def _commit(item: Any) -> str:
    return _matching(_SHA, item)[:7].lower() or "-"


def _alert_row(repo: str, alert: dict[str, Any]) -> list[str]:
    rule = _dict(alert.get("rule"))
    location = _dict(_dict(alert.get("most_recent_instance")).get("location"))
    path = value(_string(location.get("path")), 200)
    line = _count(location.get("start_line"))
    if path != "-" and line != "-":
        path += f":{line}"
    number = _count(alert.get("number"))
    # GitHub's API description shows the address without "security/", its answers with it.
    page = re.compile(
        re.escape(f"https://github.com/{repo}/") + "(?:security/)?code-scanning/[0-9]{1,12}"
    )
    return [
        "-" if number == "-" else f"#{number}",
        value(_string(_dict(alert.get("tool")).get("name")), 60),
        value(_string(rule.get("id")), 120),
        value(_string(rule.get("security_severity_level") or rule.get("severity")), 20),
        path,
        _matching(_TIME, alert.get("created_at"))[:10] or "-",
        _matching(page, alert.get("html_url")) or "-",
    ]


def _alert_order(alert: dict[str, Any]) -> tuple[str, int]:
    number = alert.get("number")
    tool = _string(_dict(alert.get("tool")).get("name"))
    return tool, number if isinstance(number, int) else 0


def _newest(analyses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The newest analysis of each (tool, category), sorted by both."""
    newest: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
    for item in analyses:
        key = (_string(_dict(item.get("tool")).get("name")), _string(item.get("category")))
        created = _matching(_TIME, item.get("created_at"))
        if key not in newest or created > newest[key][0]:
            newest[key] = (created, item)
    return [newest[key][1] for key in sorted(newest)]


def _analysis_row(item: dict[str, Any]) -> list[str]:
    messages = [f"{k}: {value(_string(item[k]), 300)}" for k in ("error", "warning") if item.get(k)]
    return [
        value(_string(_dict(item.get("tool")).get("name")), 60),
        value(_string(item.get("category")), 120),
        _matching(_TIME, item.get("created_at")) or "-",
        _commit(item.get("commit_sha")),
        f"results {_count(item.get('results_count'))}",
        *messages,
    ]


def build(github: GitHub, repo: str, sha: str, now: datetime) -> Report:
    """Read both lists. Raises ``UnreadableError`` when either cannot be read."""
    if not _REPO.fullmatch(repo):
        raise UnreadableError("GITHUB_REPOSITORY is not <owner>/<repo>")
    what = "alerts"
    try:
        alerts, alerts_complete = github.list_code_scanning_alerts(repo, REF)
        what = "analyses"
        analyses, analyses_complete = github.list_code_scanning_analyses(repo, REF, ANALYSIS_PAGES)
    except (HttpError, BadResponseError) as exc:
        raise UnreadableError(f"code scanning {what} cannot be read: {exc}") from exc
    except (OSError, ValueError, RecursionError, http.client.HTTPException) as exc:
        # No connection, a timeout, a cut-off answer, or one that is not JSON or is
        # nested too deeply to read.
        name = type(exc).__name__
        raise UnreadableError(f"code scanning {what} cannot be read: {name}") from exc
    back_to, reach = None, True
    if not analyses_complete:
        times = [t for a in analyses if (t := _matching(_TIME, a.get("created_at")))]
        back_to = min(times, default="-")
        reach = _reaches(back_to, now)
    return Report(
        repo=repo,
        commit=_commit(sha),
        time=now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        alerts=[_alert_row(repo, a) for a in sorted(alerts, key=_alert_order)],
        alerts_complete=alerts_complete,
        analyses=[_analysis_row(a) for a in _newest(analyses)],
        analyses_back_to=back_to,
        analyses_reach=reach,
    )


def _alerts_note(report: Report) -> list[str]:
    if report.alerts_complete:
        return []
    return [f"alerts incomplete: only the newest {MAX_PAGES * PAGE_SIZE} were read"]


def _analyses_note(report: Report) -> list[str]:
    if report.analyses_back_to is None:
        return []
    notes = [f"analyses read back to {report.analyses_back_to}"]
    if not report.analyses_reach:
        notes.append(
            f"analyses incomplete: that is less than {MIN_REACH.days} days, so a tool that runs "
            "weekly can be missing"
        )
    return notes


def log_lines(report: Report) -> list[str]:
    return [
        f"security report | {report.repo} | {REF} | {report.commit} | {report.time}",
        f"open alerts: {len(report.alerts)}",
        *_alerts_note(report),
        *(" | ".join(["alert", *row]) for row in report.alerts),
        f"analyses: {len(report.analyses)}",
        *_analyses_note(report),
        *(" | ".join(["analysis", *row]) for row in report.analyses),
        "report complete",
    ]


def _table(columns: tuple[str, ...], rows: list[list[str]]) -> list[str]:
    if not rows:
        return []
    return [
        "| " + " | ".join(columns) + " |",
        "|" + "---|" * len(columns),
        *("| " + " | ".join(row) + " |" for row in rows),
        "",
    ]


def markdown(report: Report) -> str:
    """The same content as ``log_lines`` for the step summary."""
    alerts = []
    for *cells, url in report.alerts:
        # Only a URL that matched this repository's own alert pages gets this far.
        link = "-" if url == "-" else f"[open]({url})"
        alerts.append([*(md(c) for c in cells), link])
    analyses = [
        [*(md(c) for c in row[:5]), "; ".join(md(m) for m in row[5:]) or "-"]
        for row in report.analyses
    ]
    lines = [
        "## Security report",
        "",
        md(f"{report.repo}, {REF}, {report.commit}, {report.time}"),
        "",
        f"### Open alerts: {len(report.alerts)}",
        "",
        *(line for note in _alerts_note(report) for line in (md(note), "")),
        *_table(ALERT_COLUMNS, alerts),
        f"### Analyses: {len(report.analyses)}",
        "",
        *(line for note in _analyses_note(report) for line in (md(note), "")),
        *_table(ANALYSIS_COLUMNS, analyses),
        "Report complete.",
    ]
    return "\n".join(lines) + "\n"
