"""Shared helpers: throwaway keys, extension folders built from tests/fixtures, wheels and
bundles built in memory, an in-memory GitHub and PyPI."""

from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import io
import json
import shutil
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from community import teaxlib

FIXTURES = Path(__file__).parent / "fixtures"
REPO = "vincentmakes/turbo-ea-community-extensions"
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


def keypair() -> tuple[str, str]:
    private = Ed25519PrivateKey.generate()
    raw = private.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )
    public = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return base64.b64encode(raw).decode(), base64.b64encode(public).decode()


def write_publisher(repo: Path, login: str, github_id: int, key: str | None = None) -> None:
    path = repo / "publishers" / f"{login}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"github_id": github_id, "login": login, "key": key}, indent=2))


def make_data_extension(repo: Path, login: str, name: str = "cloud-principles") -> Path:
    target = repo / "extensions" / login / name
    shutil.copytree(FIXTURES / "data-example", target)
    manifest = json.loads((target / "extension.json").read_text())
    manifest["key"] = f"community-{login}--{name}"
    (target / "extension.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return target


def set_manifest(ext_dir: Path, **changes: Any) -> dict[str, Any]:
    path = ext_dir / "extension.json"
    manifest = json.loads(path.read_text())
    for k, v in changes.items():
        if v is None:
            manifest.pop(k, None)
        else:
            manifest[k] = v
    path.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def build_wheel(
    backend: Path,
    dist: str,
    version: str,
    *,
    extra: dict[str, bytes] | None = None,
    overrides: dict[str, bytes] | None = None,
) -> tuple[str, bytes]:
    """A py3-none-any wheel of every package under ``backend`` (zip, no pip)."""
    members: dict[str, bytes] = {}
    for path in sorted(backend.rglob("*.py")):
        rel = path.relative_to(backend).as_posix()
        members[rel] = path.read_bytes()
    members.update(overrides or {})
    members.update(extra or {})
    info = f"{dist}-{version}.dist-info"
    members[f"{info}/METADATA"] = (
        f"Metadata-Version: 2.1\nName: {dist}\nVersion: {version}\n".encode()
    )
    members[f"{info}/WHEEL"] = (
        b"Wheel-Version: 1.0\nGenerator: tests\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    )
    members[f"{info}/top_level.txt"] = b"\n".join(
        sorted({m.split("/")[0].encode() for m in members if not m.startswith(info)})
    )
    record_lines = []
    for name, data in members.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        record_lines.append(f"{name},sha256={digest},{len(data)}")
    record_lines.append(f"{info}/RECORD,,")
    members[f"{info}/RECORD"] = ("\n".join(record_lines) + "\n").encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return f"{dist}-{version}-py3-none-any.whl", buf.getvalue()


def pack(source: Path, private: str, out: Path, key_id: str | None = None) -> None:
    args = argparse.Namespace(
        source_dir=str(source), key=private, key_file=None, key_id=key_id, out=str(out)
    )
    captured = io.StringIO()
    with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
        try:
            teaxlib.teax().cmd_pack(args)
        except SystemExit as exc:  # pragma: no cover - helps debugging a broken fixture
            raise AssertionError(captured.getvalue()) from exc


def sign_code_extension(
    ext_dir: Path,
    private: str,
    *,
    wheels: dict[str, bytes] | None = None,
    extra_files: dict[str, bytes] | None = None,
) -> Path:
    """Pack ``ext_dir`` (plus wheels) the way an author would, into ``dist/``."""
    manifest = json.loads((ext_dir / "extension.json").read_text())
    stage_root = ext_dir.parent.parent.parent / ".stage"
    stage = stage_root / ext_dir.name
    if stage_root.exists():
        shutil.rmtree(stage_root)
    shutil.copytree(ext_dir, stage, ignore=shutil.ignore_patterns("dist"))
    for name, data in (wheels or {}).items():
        (stage / "wheels").mkdir(exist_ok=True)
        (stage / "wheels" / name).write_bytes(data)
    for rel, data in (extra_files or {}).items():
        (stage / rel).parent.mkdir(parents=True, exist_ok=True)
        (stage / rel).write_bytes(data)
    out = ext_dir / "dist" / f"{manifest['key']}-{manifest['version']}.teax"
    if (ext_dir / "dist").exists():
        shutil.rmtree(ext_dir / "dist")
    out.parent.mkdir()
    pack(stage, private, out)
    shutil.rmtree(stage_root)
    return out


def make_code_extension(
    repo: Path,
    login: str,
    private: str,
    name: str = "hello",
    fixture: str = "code-example",
    *,
    sign: bool = True,
) -> Path:
    target = repo / "extensions" / login / name
    shutil.copytree(FIXTURES / fixture, target)
    key = f"local-{login}--{name}"
    for path in target.rglob("*"):
        if path.is_file() and path.suffix in (".json", ".py", ".js", ".md", ".toml"):
            path.write_text(path.read_text().replace("local-hello", key))
    if sign:
        sign_code_extension(target, private, wheels=dict([own_wheel(target)]))
    return target


def own_wheel(ext_dir: Path, **kwargs: Any) -> tuple[str, bytes]:
    import tomllib

    project = tomllib.loads((ext_dir / "backend" / "pyproject.toml").read_text())["project"]
    return build_wheel(ext_dir / "backend", project["name"], project["version"], **kwargs)


def bundle_members(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as zf:
        return {n: zf.read(n) for n in zf.namelist()}


def write_zip(path: Path, members: list[tuple[zipfile.ZipInfo | str, bytes]]) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for info, data in members:
            zf.writestr(info, data)


def resign(
    bundle: Path, private: str, members: dict[str, bytes], manifest: dict | None = None
) -> None:
    """Rewrite a bundle with ``members`` and a correctly signed manifest over their hashes."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey as Key

    payload = {n: d for n, d in members.items() if n not in ("manifest.json", "manifest.sig")}
    manifest = manifest or json.loads(members["manifest.json"])
    manifest["files"] = {n: hashlib.sha256(d).hexdigest() for n, d in payload.items()}
    raw = json.dumps(manifest, indent=2).encode()
    key = Key.from_private_bytes(base64.b64decode(private))
    sig = base64.b64encode(key.sign(raw)).decode()
    write_zip(
        bundle, [("manifest.json", raw), ("manifest.sig", sig.encode())] + list(payload.items())
    )


def diff_trees(base: Path, head: Path) -> list[dict[str, Any]]:
    """What the pull request files API would list between two checkouts."""

    def files(root: Path) -> dict[str, bytes]:
        return {
            p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*")
            if (p.is_file() or p.is_symlink())
            and ".git" not in p.relative_to(root).parts
            and not p.is_symlink()
        } | {
            p.relative_to(root).as_posix(): b"<symlink>" for p in root.rglob("*") if p.is_symlink()
        }

    a, b = files(base), files(head)
    out = []
    for name in sorted(set(a) | set(b)):
        if name not in b:
            out.append({"filename": name, "status": "removed"})
        elif name not in a:
            out.append({"filename": name, "status": "added"})
        elif a[name] != b[name]:
            out.append({"filename": name, "status": "modified"})
    return out


@dataclass
class FakeGitHub:
    users: dict[str, dict[str, Any]] = field(default_factory=dict)
    pulls: dict[int, dict[str, Any]] = field(default_factory=dict)
    files: dict[int, list[dict[str, Any]]] = field(default_factory=dict)
    commits: dict[int, list[dict[str, Any]]] = field(default_factory=dict)
    #: login -> merge times (for count_merged_by)
    merges: dict[str, list[datetime]] = field(default_factory=dict)
    #: head sha -> workflow runs; suite id -> check runs
    workflow_runs: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    suite_check_runs: dict[int, list[dict[str, Any]]] = field(default_factory=dict)
    #: (path, ref) -> file bytes at that commit
    contents: dict[tuple[str, str], bytes] = field(default_factory=dict)
    #: path on main -> last commit time
    main_changes: dict[str, datetime] = field(default_factory=dict)
    merged: list[tuple[int, str, str, str]] = field(default_factory=list)
    move_head_on_second_read: bool = False
    #: what the pull request looks like from its second read on (top-level keys)
    second_read: dict[str, Any] = field(default_factory=dict)
    #: a merge changes tools/ on main (as merging a security update does)
    merge_changes_tools: bool = False
    fail_merges: set[int] = field(default_factory=set)
    fail_pulls: set[int] = field(default_factory=set)
    #: open code scanning alerts and analyses of main, and whether the page bound was not hit
    alerts: list[dict[str, Any]] = field(default_factory=list)
    alerts_complete: bool = True
    analyses: list[dict[str, Any]] = field(default_factory=list)
    analyses_complete: bool = True
    _reads: dict[int, int] = field(default_factory=dict)

    def add_user(self, login: str, uid: int, age_days: int = 400, kind: str = "User") -> None:
        created = (NOW - timedelta(days=age_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.users[login.lower()] = {"login": login, "id": uid, "type": kind, "created_at": created}

    def get_user(self, login: str) -> dict[str, Any]:
        return self.users[login.lower()]

    def get_pull(self, repo: str, number: int) -> dict[str, Any]:
        if number in self.fail_pulls:
            raise RuntimeError("API error")
        self._reads[number] = self._reads.get(number, 0) + 1
        pr = json.loads(json.dumps(self.pulls[number]))
        if self.move_head_on_second_read and self._reads[number] > 1:
            pr["head"]["sha"] = "f" * 40
        if self._reads[number] > 1:
            pr.update(self.second_read)
        return pr

    def list_pull_files(self, repo: str, number: int) -> list[dict[str, Any]]:
        return self.files.get(number, [])

    def list_pull_commits(self, repo: str, number: int) -> list[dict[str, Any]]:
        return self.commits.get(number, [])

    def list_open_pulls(self, repo: str) -> list[dict[str, Any]]:
        return [p for p in self.pulls.values() if p.get("state", "open") == "open"]

    def count_merged_by(self, repo: str, login: str, since: datetime) -> int:
        return sum(1 for t in self.merges.get(login.lower(), []) if t >= since)

    def list_workflow_runs(self, repo: str, sha: str, branch: str) -> list[dict[str, Any]]:
        return [w for w in self.workflow_runs.get(sha, []) if w.get("head_branch") == branch]

    def list_suite_check_runs(self, repo: str, suite_id: int) -> list[dict[str, Any]]:
        return self.suite_check_runs.get(suite_id, [])

    def last_commit_time(self, repo: str, branch: str, path: str) -> datetime | None:
        return self.main_changes.get(path)

    def get_file(self, repo: str, path: str, ref: str) -> bytes | None:
        return self.contents.get((path, ref))

    def merge_pull(
        self, repo: str, number: int, sha: str, title: str, message: str
    ) -> dict[str, Any]:
        if number in self.fail_merges:
            raise RuntimeError("405")
        if self.merge_changes_tools:
            self.main_changes["tools"] = NOW
        self.merged.append((number, sha, title, message))
        return {"merged": True}

    def list_code_scanning_alerts(self, repo: str, ref: str) -> tuple[list[dict[str, Any]], bool]:
        return self.alerts, self.alerts_complete

    def list_code_scanning_analyses(
        self, repo: str, ref: str, max_pages: int
    ) -> tuple[list[dict[str, Any]], bool]:
        return self.analyses, self.analyses_complete


@dataclass
class FakePyPI:
    files: dict[tuple[str, str, str], str] = field(default_factory=dict)

    def file_sha256(self, project: str, version: str, filename: str) -> str | None:
        return self.files.get((project, version, filename))


def pull_request(
    number: int,
    login: str,
    uid: int,
    sha: str = "a" * 40,
    files: int = 0,
    head_repo: str | None = None,
    branch: str = "submit",
) -> dict:
    return {
        "number": number,
        "state": "open",
        "draft": False,
        "user": {"login": login, "id": uid},
        "head": {
            "sha": sha,
            "ref": branch,
            "repo": {"full_name": head_repo or f"{login}/turbo-ea-community-extensions"},
        },
        "base": {"ref": "main", "repo": {"full_name": REPO}},
        "changed_files": files,
        "title": "anything",
    }


@pytest.fixture
def github() -> FakeGitHub:
    return FakeGitHub()


@pytest.fixture
def pypi() -> FakePyPI:
    return FakePyPI()


@pytest.fixture
def keys() -> tuple[str, str]:
    return keypair()
