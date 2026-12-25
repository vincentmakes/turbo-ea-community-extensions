"""Safe output of author-controlled text: workflow commands and the step summary.

Paths, manifest text, teax output and reasons can all come from a pull request. Before any
of it is printed or written to ``GITHUB_STEP_SUMMARY``, control and format characters
(Unicode categories C and Z: newlines, line separators, bidi overrides, zero-width characters) are
replaced, so a string can neither start a new workflow command line nor reorder what a
reader sees. In the summary, HTML and Markdown syntax is escaped as well, so a manifest
cannot inject a link, an image or markup into the run page. GitHub also links bare addresses;
a web address is broken by escaping its ":", an e-mail address by an element around its "@".
What GitHub makes of a mention or a reference (@name, #1, a commit id) is not prevented: it
points into GitHub.
"""

from __future__ import annotations

import re
import unicodedata

MAX_LINE = 2000
_MARKDOWN = "\\`*_{}[]()#+-.!|~:"
# The "@" of something that can be an e-mail address. The Markdown library looks for addresses
# after it has undone escapes and entities, so only markup in between stops it.
_MAIL_AT = re.compile(r"(?<=[A-Za-z0-9._+-])@")
# Written as entities in one step, so the Markdown pass never splits one ("&#39;" -> "&\\#39;").
_HTML = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}


def clean(text: object) -> str:
    """One line of plain text: control, format and separator characters become spaces; capped."""
    out = "".join(" " if unicodedata.category(ch)[0] in "CZ" else ch for ch in str(text))
    return out[:MAX_LINE]


def field(text: object, cap: int) -> str:
    """One field of a log line whose fields are separated by " | ", or "-" when empty.

    Cleaned, runs of spaces collapsed, cut to ``cap`` characters ("..." marks the cut), "|"
    written as "%7C" so a value never adds a field, and "##[" broken up, which the runner reads
    as a workflow command anywhere in a line. A line must still start with fixed text: "::" is
    left alone.
    """
    out = " ".join(clean("" if text is None else text).split())
    if len(out) > cap:
        out = out[:cap] + "..."
    return out.replace("|", "%7C").replace("##[", "## [") or "-"


def command(level: str, text: object) -> str:
    """A ``::level::message`` workflow command line (also escaping GitHub's own codes)."""
    message = clean(text).replace("%", "%25")
    return f"::{level}::{message}"


def md(text: object) -> str:
    """Text for the Markdown step summary: cleaned, HTML-escaped, Markdown-escaped."""
    return "<span>@</span>".join(
        "".join(_HTML.get(ch) or ("\\" + ch if ch in _MARKDOWN else ch) for ch in part)
        for part in _MAIL_AT.split(clean(text))
    )
