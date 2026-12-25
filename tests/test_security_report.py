"""The code scanning report: what it prints, that nothing in it can steer the runner or the
summary, and that "could not read" never looks like "no alerts"."""

import http.client
import json
import urllib.error
from datetime import UTC, datetime

import pytest
from conftest import NOW, REPO

from community import cli, security_report
from community.github import MAX_PAGES, BadResponseError, HttpError, HttpGitHub
from community.output import field

URL = f"https://github.com/{REPO}/security/code-scanning/"


def alert(number, name="CodeQL", **changes):
    return {
        "number": number,
        "state": "open",
        "created_at": "2026-12-20T01:02:03Z",
        "html_url": f"{URL}{number}",
        "rule": {"id": "py/x", "severity": "warning", "security_severity_level": "high"},
        "tool": {"name": name},
        "most_recent_instance": {
            "ref": "refs/heads/main",
            "location": {"path": "tools/a.py", "start_line": 12},
        },
        **changes,
    }


def analysis(name, category, created="2026-12-24T03:43:00Z", results=0, **changes):
    return {
        "ref": "refs/heads/main",
        "commit_sha": "f96856812ab" + "0" * 29,
        "category": category,
        "created_at": created,
        "results_count": results,
        "tool": {"name": name},
        "error": "",
        "warning": "",
        **changes,
    }


def lines(github):
    return security_report.log_lines(security_report.build(github, REPO, NOW))


HEAD = f"security report | {REPO} | refs/heads/main | 2026-12-14T12:00:00Z"


def test_no_alerts(github):
    assert lines(github) == [HEAD, "open alerts: 0", "analyses: 0", "report complete"]


def test_alerts_of_three_tools_are_sorted_and_missing_values_are_a_dash(github):
    github.alerts = [
        alert(12),
        alert(
            30,
            "Scorecard",
            rule={"id": "CITestsID", "severity": "error", "security_severity_level": None},
            most_recent_instance={"location": {"path": "no file associated with this alert"}},
        ),
        alert(9),
        {"number": 4, "tool": {"name": "Other"}, "rule": None, "html_url": None},
        alert(5, "Other", most_recent_instance=None, created_at="yesterday"),
    ]
    assert lines(github)[1:-2] == [
        "open alerts: 5",
        f"alert | #9 | CodeQL | py/x | high | tools/a.py:12 | 2026-12-20 | {URL}9",
        f"alert | #12 | CodeQL | py/x | high | tools/a.py:12 | 2026-12-20 | {URL}12",
        "alert | #4 | Other | - | - | - | - | -",
        f"alert | #5 | Other | py/x | high | - | - | {URL}5",
        "alert | #30 | Scorecard | CITestsID | error | no file associated with this alert"
        f" | 2026-12-20 | {URL}30",
    ]


def test_the_newest_analysis_of_each_tool_and_category(github):
    github.analyses = [
        analysis("CodeQL", "/language:python", "2026-12-24T03:43:00Z", 1),
        analysis("Scorecard", "scorecard", "2026-12-23T03:33:00Z", 2, warning="w\nx"),
        analysis("CodeQL", "/language:python", "2026-12-25T03:43:00Z", 3, error="e | f"),
        analysis("CodeQL", "/language:actions", "2026-12-17T03:43:00Z", 4),
        analysis("CodeQL", "/language:actions", "2026-12-10T03:43:00Z", 5),
        analysis("Zed", None, None, None, commit_sha="main"),
    ]
    assert lines(github)[2:-1] == [
        "analyses: 4",
        "analysis | CodeQL | /language:actions | 2026-12-17T03:43:00Z | f968568 | results 4",
        "analysis | CodeQL | /language:python | 2026-12-25T03:43:00Z | f968568 | results 3"
        " | error: e %7C f",
        "analysis | Scorecard | scorecard | 2026-12-23T03:33:00Z | f968568 | results 2"
        " | warning: w x",
        "analysis | Zed | - | - | - | results -",
    ]


def test_a_list_cut_at_the_page_bound_says_so(github):
    github.alerts_complete = github.analyses_complete = False
    out = lines(github)
    assert out[2] == "alerts incomplete: only the newest 1000 were read"
    assert out[4].startswith("analyses incomplete: only the newest 300 were read;")
    assert out[-1] == "report complete"
    text = security_report.markdown(security_report.build(github, REPO, NOW))
    assert "alerts incomplete" in text and "analyses incomplete" in text


EVIL = "a\n::error::b\r##[group]c | `d` [e](https://evil.example) <img>\u2028\u202e" + "x" * 5000


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/1",
        "https://github.com/other/repo/security/code-scanning/1",
        f"{URL}1) [x](https://evil.example",
        f"{URL}1\n::error::x",
        URL,
        None,
        7,
    ],
)
def test_hostile_values_stay_in_their_field(github, url):
    github.alerts = [
        alert(
            1,
            EVIL,
            rule={"id": EVIL, "severity": EVIL},
            html_url=url,
            created_at=EVIL,
            most_recent_instance={"location": {"path": EVIL, "start_line": EVIL}},
        )
    ]
    github.analyses = [analysis(EVIL, EVIL, EVIL, EVIL, commit_sha=EVIL, error=EVIL, warning=EVIL)]
    report = security_report.build(github, REPO, NOW)
    log = "\n".join(security_report.log_lines(report))
    out = log.splitlines()
    # str.splitlines also splits at U+2028 and the like: no value added a line.
    assert [line.split(" | ")[0] for line in out] == [
        "security report",
        "open alerts: 1",
        "alert",
        "analyses: 1",
        "analysis",
        "report complete",
    ]
    assert "##[" not in log and "\u202e" not in log
    assert out[2].count("|") == 7 and out[4].count("|") == 7
    assert out[2].endswith(" | - | -")
    assert max(len(line) for line in out) < 1100

    text = security_report.markdown(report)
    table = [line for line in text.splitlines() if line.startswith("| ")]
    cells = [len(line.replace("\\|", "").split("|")) - 2 for line in table]
    assert cells == [7, 7, 6, 6]
    assert "](" not in text and "<img" not in text and "`d`" not in text.replace("\\`", "")


def test_field_marks_what_it_cut_and_shows_nothing_as_a_dash():
    assert field("abcdef", 3) == "abc..." and field("abc", 3) == "abc"
    assert field(None, 3) == field(" \n", 3) == "-"
    assert field(0, 3) == "0"


def api_with(monkeypatch, answer):
    api = HttpGitHub(token="", api_url="https://api.invalid")
    monkeypatch.setattr(api, "_request", lambda method, url: answer(url))
    return api


def test_alerts_are_read_page_by_page_up_to_the_bound(monkeypatch):
    asked = []

    def answer(url, last=2):
        asked.append(url)
        n = len(asked)
        return [{"number": n}], {} if n == last else {"Link": f'<{url}&page={n + 1}>; rel="next"'}

    api = api_with(monkeypatch, answer)
    alerts = api.list_code_scanning_alerts(REPO, "refs/heads/main")
    assert alerts == ([{"number": 1}, {"number": 2}], True)
    assert asked[0] == (
        f"https://api.invalid/repos/{REPO}/code-scanning/alerts?state=open"
        "&ref=refs%2Fheads%2Fmain&sort=created&direction=desc&per_page=100"
    )
    asked.clear()
    api = api_with(monkeypatch, lambda url: answer(url, last=None))
    items, complete = api.list_code_scanning_alerts(REPO, "refs/heads/main")
    assert (len(items), complete) == (MAX_PAGES, False)


def test_analyses_stop_at_the_page_bound(monkeypatch):
    asked = []

    def answer(url):
        asked.append(url)
        return [{}], {"Link": f'<{url}&page=n>; rel="next"'}

    api = api_with(monkeypatch, answer)
    items, complete = api.list_code_scanning_analyses(REPO, "refs/heads/main", 3)
    assert (len(items), complete, len(asked)) == (3, False, 3)
    assert "/code-scanning/analyses?ref=refs%2Fheads%2Fmain&sort=created&direction=desc" in asked[0]
    assert "state=" not in asked[0]


@pytest.mark.parametrize("payload", [{"message": "x"}, None, "text", ["text"], [None]])
def test_an_answer_that_is_not_a_list_of_objects_is_refused(monkeypatch, payload):
    api = api_with(monkeypatch, lambda url: (payload, {}))
    with pytest.raises(BadResponseError):
        api.list_code_scanning_alerts(REPO, "refs/heads/main")


def run(monkeypatch, github, summary):
    monkeypatch.setattr(cli, "HttpGitHub", lambda: github)
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    return cli.main(["security-report"])


@pytest.mark.parametrize("which", ["alerts", "analyses"])
@pytest.mark.parametrize(
    "error, reason",
    [
        (HttpError(403, '{"message":\n"##[x]no access"}'), "GitHub API 403: "),
        (BadResponseError("the API did not return a list"), "the API did not return a list"),
        (urllib.error.URLError("no route"), "URLError"),
        (TimeoutError(), "TimeoutError"),
        (json.JSONDecodeError("x", "", 0), "JSONDecodeError"),
        (http.client.IncompleteRead(b""), "IncompleteRead"),
    ],
)
def test_a_list_that_cannot_be_read_fails_with_one_line(
    tmp_path, monkeypatch, capsys, github, which, error, reason
):
    def fail(*args):
        raise error

    setattr(github, f"list_code_scanning_{which}", fail)
    summary = tmp_path / "summary.md"
    assert run(monkeypatch, github, summary) == 1
    out = capsys.readouterr().out
    assert len(out.splitlines()) == 1
    assert out.startswith(f"::error::code scanning {which} cannot be read: {reason}")
    for text in (out, summary.read_text()):
        assert "open alerts" not in text.lower() and "report complete" not in text.lower()


def test_a_missing_repository_name_fails(monkeypatch, capsys, github):
    monkeypatch.setattr(cli, "HttpGitHub", lambda: github)
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert cli.main(["security-report"]) == 1
    assert "open alerts" not in capsys.readouterr().out


def test_the_summary_holds_what_the_log_holds(tmp_path, monkeypatch, capsys, github):
    github.alerts = [alert(1), alert(2, "Scorecard", html_url="https://evil.example")]
    github.analyses = [analysis("CodeQL", "/language:python", results=1, error="broken")]
    summary = tmp_path / "summary.md"
    before = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M")
    assert run(monkeypatch, github, summary) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].split(" | ")[3] >= before
    assert out[1] == "open alerts: 2" and out[-1] == "report complete"
    text = summary.read_text()
    assert "### Open alerts: 2\n" in text and "### Analyses: 1\n" in text
    assert f"| [open]({URL}1) |\n" in text and "evil" not in text
    assert text.endswith("Report complete.\n")
    plain = text.replace("\\", "")
    for line in out:
        for part in line.split(" | "):
            if part not in ("security report", "alert", "analysis", "report complete"):
                assert part.lower() in plain.lower(), part
