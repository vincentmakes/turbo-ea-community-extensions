"""Author text is printed and summarised safely: one line, no workflow command, no markup."""

import json

import pytest

from community import automerge, cli, publish, validate_pr
from community.output import MAX_LINE, clean, command, md

EVIL = "bad\n::error::forged\r\n::add-mask::x ::warning::y‮dog\x00"


def test_clean_leaves_one_line_without_control_format_or_separator_characters():
    out = clean(EVIL)
    assert "\n" not in out and "\r" not in out
    assert " " not in out and "‮" not in out and "\x00" not in out
    assert clean("plain text, 1.0.0") == "plain text, 1.0.0"
    assert len(clean("x" * (MAX_LINE + 50))) == MAX_LINE


def test_command_is_one_line_and_escapes_percent():
    line = command("error", EVIL + " 100%0A")
    # A workflow command is only read at the start of a line: one line is one command.
    assert line.startswith("::error::") and line.splitlines() == [line]
    assert "%250A" in line  # GitHub would decode %0A to a newline; %25 keeps it literal


@pytest.mark.parametrize(
    "text,absent",
    [
        ("<img src=x onerror=alert(1)>", "<img"),
        ("[click](https://evil.example)", "](https"),
        ("![pic](https://evil.example/p.png)", "!["),
        ("line\n- injected item", "\n"),
    ],
)
def test_md_neutralises_html_and_markdown(text, absent):
    assert absent not in md(text)


def test_md_backslash_escapes_markdown_syntax():
    assert md("# H | a *b* `c`") == "\\# H \\| a \\*b\\* \\`c\\`"


def test_md_writes_entities_whole():
    assert md('it\'s <b> & "q"') == "it&#39;s &lt;b&gt; &amp; &quot;q&quot;"


def test_md_breaks_bare_addresses():
    """GitHub links these without any markup. What stops it was tried out with cmark-gfm."""
    assert md("http://1249763844/p") == "http\\://1249763844/p"
    at = "<span>@</span>"
    assert md("mailto:a.b@evil.example") == f"mailto\\:a\\.b{at}evil\\.example"
    assert md("a_@b <i>@c") == f"a\\_{at}b &lt;i&gt;@c"
    # Not an address: left readable.
    assert md("comment `@dependabot rebase`") == "comment \\`@dependabot rebase\\`"


def _lines(out):
    return [line for line in out.splitlines() if line.startswith("::")]


def test_validate_pr_command_prints_each_problem_on_one_line(tmp_path, monkeypatch, capsys):
    report = validate_pr.Report(kind="submission", problems=[EVIL], notes=[EVIL])
    monkeypatch.setattr(validate_pr, "validate_pr", lambda *a, **k: report)
    monkeypatch.setattr(cli, "HttpGitHub", lambda: None)
    monkeypatch.setattr(cli, "HttpPyPI", lambda: None)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    event = tmp_path / "event.json"
    event.write_text(json.dumps({}))
    args = ["validate-pr", "--trusted", str(tmp_path), "--pr", str(tmp_path), "--event", str(event)]
    assert cli.main(args) == 1
    lines = _lines(capsys.readouterr().out)
    assert [line.split("::")[1] for line in lines] == ["error", "notice"]
    assert "‮" not in summary.read_text() and "\n::error::forged" not in summary.read_text()


def test_publish_command_prints_each_item_on_one_line(tmp_path, monkeypatch, capsys):
    result = publish.Result(notices=[EVIL], skipped=[EVIL])
    monkeypatch.setattr(publish, "publish", lambda *a, **k: result)
    monkeypatch.setattr(publish, "read_public_key_file", lambda path: None)
    monkeypatch.setattr(cli, "HttpPyPI", lambda: None)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert cli.main(["publish", "--repo", str(tmp_path), "--dist", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert [line.split("::")[1] for line in _lines(out)] == ["notice", "warning"]
    assert "\n- bad" in out and "\nforged" not in out


def test_automerge_summary_escapes_reasons(tmp_path, monkeypatch, capsys):
    verdict = automerge.Verdict(number=7, eligible=False, reasons=[EVIL + " [x](https://e)"])
    monkeypatch.setattr(automerge, "sweep", lambda *a, **k: [verdict])
    monkeypatch.setattr(cli, "HttpGitHub", lambda: None)
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert cli.main(["automerge", "--main", str(tmp_path), "--head-sha", "nothex"]) == 0
    out = capsys.readouterr().out
    assert _lines(out) == [] and "](https" not in out
