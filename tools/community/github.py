"""The small slice of the GitHub REST API the rules need, behind an interface.

``GitHub`` is what every rule takes; ``HttpGitHub`` is the real client (stdlib only, so the
auto-merge job installs nothing); tests pass an in-memory fake. ``HttpPyPI`` looks up the
digest PyPI publishes for a wheel.
"""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from typing import Any, Protocol

# One entry of a Link header (RFC 8288): "<url>" and its parameters, quoted or not.
_PARAM = r"""\s*;\s*([\w!#$%&'*+.^`|~-]+)(?:\s*=\s*("[^"]*"|[^\s;,"]*))?"""
_LINK_ENTRY = re.compile(rf"<([^>]*)>((?:{_PARAM})*)")
PAGE_SIZE = 100
MAX_PAGES = 10


class GitHub(Protocol):
    def get_user(self, login: str) -> dict[str, Any]: ...

    def get_pull(self, repo: str, number: int) -> dict[str, Any]: ...

    def list_pull_files(self, repo: str, number: int) -> list[dict[str, Any]]: ...

    def list_pull_commits(self, repo: str, number: int) -> list[dict[str, Any]]: ...

    def list_open_pulls(self, repo: str) -> list[dict[str, Any]]: ...

    def count_merged_by(self, repo: str, login: str, since: datetime) -> int: ...

    def list_workflow_runs(self, repo: str, sha: str, branch: str) -> list[dict[str, Any]]: ...

    def list_suite_check_runs(self, repo: str, suite_id: int) -> list[dict[str, Any]]: ...

    def last_commit_time(self, repo: str, branch: str, path: str) -> datetime | None: ...

    def get_file(self, repo: str, path: str, ref: str) -> bytes | None: ...

    def merge_pull(
        self, repo: str, number: int, sha: str, title: str, message: str
    ) -> dict[str, Any]: ...

    def list_code_scanning_alerts(
        self, repo: str, ref: str
    ) -> tuple[list[dict[str, Any]], bool]: ...

    def list_code_scanning_analyses(
        self, repo: str, ref: str, max_pages: int
    ) -> tuple[list[dict[str, Any]], bool]: ...


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class HttpError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(f"GitHub API {status}: {message}")
        self.status = status


class BadResponseError(RuntimeError):
    """An answer that is JSON but not the list of objects the endpoint documents."""


def next_link(headers: Any) -> str | None:
    """The rel=next URL of a response's Link header, whatever the header's spelling."""
    header = ", ".join(v for k, v in headers.items() if k.lower() == "link")
    entries = _LINK_ENTRY.findall(header)
    if header.strip() and not entries:
        # Read as "no more pages", it would cut the list without a word.
        raise BadResponseError("the API returned a Link header that cannot be read")
    for url, params, *_ in entries:
        for name, value in re.findall(_PARAM, params):
            if name.lower() == "rel" and "next" in value.strip('"').lower().split():
                return url
    return None


class HttpGitHub:
    def __init__(self, token: str | None = None, api_url: str | None = None):
        self.token = token if token is not None else os.environ.get("GITHUB_TOKEN", "")
        self.api_url = (
            api_url or os.environ.get("GITHUB_API_URL") or "https://api.github.com"
        ).rstrip("/")
        if not self.api_url.startswith("https://"):
            raise ValueError("the GitHub API URL must be https")

    def _request(self, method: str, url: str, body: dict | None = None) -> tuple[Any, Any]:
        if not url.startswith(self.api_url + "/"):
            raise ValueError(f"refusing to call {url}")
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)  # noqa: S310 - https only
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        req.add_header("User-Agent", "turbo-ea-community-extensions")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310  # nosec B310
                raw = resp.read()
                headers = resp.headers
        except urllib.error.HTTPError as exc:
            raise HttpError(exc.code, exc.read().decode("utf-8", "replace")[:300]) from exc
        return (json.loads(raw) if raw else None), headers

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        url = f"{self.api_url}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        return self._request("GET", url)[0]

    def _paged(self, path: str, params: dict[str, Any], key: str | None = None) -> list[Any]:
        return self._paged_upto(path, params, MAX_PAGES, key)[0]

    def _paged_upto(
        self, path: str, params: dict[str, Any], max_pages: int, key: str | None = None
    ) -> tuple[list[Any], bool]:
        """The items of at most ``max_pages`` pages, and whether that was all of them."""
        url: str | None = f"{self.api_url}{path}?" + urllib.parse.urlencode(
            {**params, "per_page": PAGE_SIZE}
        )
        items: list[Any] = []
        pages = 0
        while url and pages < max_pages:
            payload, headers = self._request("GET", url)
            page = payload[key] if key else payload
            if not isinstance(page, list):
                raise BadResponseError("the API did not return a list")
            items.extend(page)
            url = next_link(headers)
            pages += 1
        return items, url is None

    def get_user(self, login: str) -> dict[str, Any]:
        return self._get(f"/users/{urllib.parse.quote(login)}")

    def get_pull(self, repo: str, number: int) -> dict[str, Any]:
        return self._get(f"/repos/{repo}/pulls/{int(number)}")

    def list_pull_files(self, repo: str, number: int) -> list[dict[str, Any]]:
        return self._paged(f"/repos/{repo}/pulls/{int(number)}/files", {})

    def list_pull_commits(self, repo: str, number: int) -> list[dict[str, Any]]:
        # The API lists at most 250 commits; the caller compares with the pull request's count.
        return self._paged(f"/repos/{repo}/pulls/{int(number)}/commits", {})

    def list_open_pulls(self, repo: str) -> list[dict[str, Any]]:
        return self._paged(f"/repos/{repo}/pulls", {"state": "open", "sort": "created"})

    def count_merged_by(self, repo: str, login: str, since: datetime) -> int:
        """Pull requests by ``login`` merged into ``repo`` since ``since``, from the search
        API's total count: one request, however many other pull requests were closed."""
        stamp = since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        query = f"repo:{repo} is:pr is:merged author:{login} merged:>={stamp}"
        payload = self._get("/search/issues", {"q": query, "per_page": 1})
        return int(payload.get("total_count", 0))

    def list_workflow_runs(self, repo: str, sha: str, branch: str) -> list[dict[str, Any]]:
        # Newest first (the API's order); filtered server-side to this commit, branch and
        # event, so the page cap is far beyond what one pull request produces.
        return self._paged(
            f"/repos/{repo}/actions/runs",
            {"head_sha": sha, "branch": branch, "event": "pull_request"},
            "workflow_runs",
        )

    def list_suite_check_runs(self, repo: str, suite_id: int) -> list[dict[str, Any]]:
        return self._paged(
            f"/repos/{repo}/check-suites/{int(suite_id)}/check-runs",
            {"filter": "all"},
            "check_runs",
        )

    def last_commit_time(self, repo: str, branch: str, path: str) -> datetime | None:
        commits = self._get(f"/repos/{repo}/commits", {"sha": branch, "path": path, "per_page": 1})
        if not commits:
            return None
        return parse_time(commits[0]["commit"]["committer"]["date"])

    def get_file(self, repo: str, path: str, ref: str) -> bytes | None:
        try:
            payload = self._get(f"/repos/{repo}/contents/{urllib.parse.quote(path)}", {"ref": ref})
        except HttpError as exc:
            if exc.status == 404:
                return None
            raise
        if not isinstance(payload, dict) or payload.get("encoding") != "base64":
            return None
        return base64.b64decode(payload.get("content", ""))

    def merge_pull(
        self, repo: str, number: int, sha: str, title: str, message: str
    ) -> dict[str, Any]:
        url = f"{self.api_url}/repos/{repo}/pulls/{int(number)}/merge"
        body = {
            "merge_method": "squash",
            "sha": sha,
            "commit_title": title,
            "commit_message": message,
        }
        return self._request("PUT", url, body)[0]

    def _code_scanning(
        self, repo: str, what: str, params: dict[str, Any], max_pages: int
    ) -> tuple[list[dict[str, Any]], bool]:
        # Newest first. An error object or a stray item must not read as "nothing found".
        params = {**params, "sort": "created", "direction": "desc"}
        items, complete = self._paged_upto(f"/repos/{repo}/code-scanning/{what}", params, max_pages)
        if not all(isinstance(item, dict) for item in items):
            raise BadResponseError("the API did not return a list of objects")
        return items, complete

    def list_code_scanning_alerts(self, repo: str, ref: str) -> tuple[list[dict[str, Any]], bool]:
        """The open alerts on ``ref``, and whether these are all of them."""
        return self._code_scanning(repo, "alerts", {"state": "open", "ref": ref}, MAX_PAGES)

    def list_code_scanning_analyses(
        self, repo: str, ref: str, max_pages: int
    ) -> tuple[list[dict[str, Any]], bool]:
        """The newest analyses of ``ref``, and whether these are all of them."""
        return self._code_scanning(repo, "analyses", {"ref": ref}, max_pages)


class HttpPyPI:
    """Published sha256 of a wheel file on PyPI (the JSON API)."""

    def __init__(self, base: str = "https://pypi.org"):
        if not base.startswith("https://"):
            raise ValueError("PyPI URL must be https")
        self.base = base.rstrip("/")

    def file_sha256(self, project: str, version: str, filename: str) -> str | None:
        url = f"{self.base}/pypi/{urllib.parse.quote(project)}/{urllib.parse.quote(version)}/json"
        req = urllib.request.Request(url, headers={"User-Agent": "turbo-ea-community-extensions"})  # noqa: S310 - https only
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310  # nosec B310
                payload = json.loads(resp.read())
        except (urllib.error.URLError, json.JSONDecodeError):
            return None
        for item in payload.get("urls") or []:
            if item.get("filename") == filename:
                return (item.get("digests") or {}).get("sha256")
        return None
