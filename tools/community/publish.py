"""Build ``index.json`` and ``bundles/`` for the ``dist`` branch from ``main``.

A run has two phases, and ``publish.yml`` pushes after each:

1. **Revocations** (always, fast, no validation, no network): the previous index is reduced
   to the entries that are still allowed (not revoked by key, version, publisher login or
   publisher account id; folder still on ``main``; bundle on disk with its recorded hash),
   the revocation lists are copied in, and the index is written. A revocation therefore gets
   out even when no new version can be processed.
2. **New versions** (budgeted): a version already listed is immutable and is never validated
   or looked up again. Each folder on ``main`` whose version is not listed yet is a
   candidate when its newest first-parent commit on ``main`` is at least 48 hours old by its
   **committer** date (GitHub sets it when it squash-merges; the author date is whatever the
   submitter's git said, so it is never used). Candidates are taken oldest first until the
   time budget is spent; the rest wait for the next run. Each one must pass every validator,
   its listing name must not belong to another listing, the publisher must be under the
   listing cap, and the index must have room (listed entries are never dropped for a new
   one).

Failures are of two kinds. One extension that cannot be built (a bundle that does not verify,
an immutable file with new bytes, an unexpected exception while handling it) is *skipped*:
it gets a warning, keeps its previous entry if it has one, and every other extension still
publishes. A failure outside any one extension (an invalid ``revoked.json``, a signing key
that does not match, unreadable git history, an index pointing at a bundle that is not on
disk) is an *error*: nothing more is written and the command exits non-zero, so nothing is
pushed.

Every file is written atomically (a temporary file in the same folder, then ``os.replace``),
bundles first and ``index.json`` (which carries the revocation lists) last.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess  # nosec B404
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from community import teaxlib
from community.antispam import _name_key
from community.extension import Extension, parse_key, validate_extension, verify_signed_bundle
from community.limits import (
    COMMUNITY_KEY_ID,
    EXT_NAME_RE,
    INDEX_FORMAT,
    INDEX_FORMAT_VERSION,
    MAX_DATA_BUNDLE_BYTES,
    MAX_INDEX_ENTRIES,
    MAX_LISTINGS_PER_PUBLISHER,
    PUBLISH_DELAY_SECONDS,
    PUBLISHER_RE,
    TIER_DATA,
    VERSION_RE,
    human_bytes,
)
from community.records import (
    JSONProblemError,
    Publisher,
    index_revocations,
    is_revoked,
    load_publisher,
    loads_strict,
    parse_revoked,
    revoked_publisher_ids,
)
from community.text import listing_summary
from community.wheel import PackageIndex

DATA_BUNDLE_FILES = ("extension.json", "CHANGELOG.md", "LICENSE", "README.md")
#: Seconds a run spends taking new versions; the rest wait for the next hourly run. Each new
#: version is bounded too (at most 21 wheels, 30 s per PyPI lookup), and the job timeout is
#: 30 minutes, so the run ends, and pushes, before the job can be cut off.
BUDGET_SECONDS = 15 * 60


def iso(ts: datetime) -> str:
    return ts.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _git(repo: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "TZ")}
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    try:
        out = subprocess.run(  # nosec B603 B607
            ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = getattr(exc, "stderr", "") or str(exc)
        raise PublishError(f"cannot read the history of main: {str(detail).strip()[:300]}") from exc
    return out.stdout


def last_change(repo: Path, rel: str) -> tuple[str, int] | None:
    """(commit, committer unix time) of the newest first-parent commit touching ``rel``."""
    out = _git(repo, "log", "--first-parent", "-1", "--format=%H %ct", "HEAD", "--", rel).strip()
    if not out:
        return None
    sha, ts = out.split()
    return sha, int(ts)


@dataclass
class Result:
    index: dict[str, Any] = field(default_factory=dict)
    changed: bool = False
    notices: list[str] = field(default_factory=list)
    #: One extension could not be built; it was skipped and the run went on.
    skipped: list[str] = field(default_factory=list)
    #: The run itself failed: nothing was written.
    errors: list[str] = field(default_factory=list)


class PublishError(Exception):
    """A failure outside any one extension: nothing may be written."""


def write_atomic(path: Path, data: bytes) -> None:
    """Write ``data`` to ``path`` through a temporary file in the same folder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise


@dataclass
class Candidate:
    login: str
    name: str
    path: Path
    publisher: Publisher
    key: str
    version: str
    changed_at: int


def _load_previous(dist_dir: Path) -> dict[str, Any]:
    path = dist_dir / "index.json"
    if not path.is_file():
        return {}
    try:
        data = loads_strict(path.read_bytes(), "previous index.json")
    except JSONProblemError:
        return {}
    return data if isinstance(data, dict) else {}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _entry(ext: Extension, publisher: Publisher, data: bytes, published_at: str) -> dict[str, Any]:
    m = ext.manifest
    return {
        "key": ext.key,
        "tier": ext.tier,
        "publisher": ext.login,
        "name": m["name"],
        "summary": listing_summary(m),
        "description": m["description"],
        "version": ext.version,
        "core_min": str((m.get("core") or {}).get("min", "")),
        "capabilities": list(m.get("capabilities") or []),
        "sha256": _sha256(data),
        "size": len(data),
        "published_at": published_at,
        "publisher_key": None if ext.tier == TIER_DATA else publisher.key,
    }


def pack_data_bundle(ext: Extension, signing_key: str, out: Path) -> list[str]:
    """Pack and sign a data bundle with the community key, from an allow-listed copy.

    The private key stays in memory: it is handed to teax's ``pack`` as an argument object,
    never written to disk or put in the environment.
    """
    with tempfile.TemporaryDirectory(prefix="community-stage-") as tmp:
        stage = Path(tmp) / ext.name
        stage.mkdir()
        for rel in DATA_BUNDLE_FILES:
            if (ext.path / rel).is_file():
                shutil.copyfile(ext.path / rel, stage / rel)
        for rel in ext.files:
            if rel.startswith("content/"):
                (stage / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ext.path / rel, stage / rel)
        args = argparse.Namespace(
            source_dir=str(stage),
            key=signing_key,
            key_file=None,
            key_id=COMMUNITY_KEY_ID,
            out=str(out),
        )
        captured = io.StringIO()
        try:
            with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
                teaxlib.teax().cmd_pack(args)
        except SystemExit:
            return [f"{ext.key}: teax pack failed: {captured.getvalue().strip()[-500:]}"]
    return []


def _too_big(label: str, size: int) -> str:
    return (
        f"{label}: the signed bundle is {size} bytes; Turbo EA lists a data bundle of at most "
        f"{human_bytes(MAX_DATA_BUNDLE_BYTES)}"
    )


def _data_bundle(
    ext: Extension,
    target: Path,
    signing_key: str | None,
    public_key: str | None,
    result: Result,
) -> bytes | None:
    label = f"bundles/{ext.key}/{target.name}"
    if target.exists():
        # A file for this unlisted version exists (an earlier run wrote it, then stopped):
        # it is kept only if it is exactly what this version builds to, whole signed
        # manifest included; it is never rewritten.
        data = target.read_bytes()
        if not (public_key and signing_key):
            result.notices.append(
                f"{ext.key} {ext.version}: {label} exists but cannot be checked without "
                "COMMUNITY_SIGNING_KEY; waiting"
            )
            return None
        manifest, _raw, _members, problems = verify_signed_bundle(data, public_key, label)
        if problems or manifest is None:
            result.skipped += problems or [f"{label}: does not verify"]
            return None
        with tempfile.TemporaryDirectory(prefix="community-rebuild-") as tmp:
            rebuilt = Path(tmp) / "rebuilt.teax"
            errors = pack_data_bundle(ext, signing_key, rebuilt)
            if errors:
                result.skipped += errors
                return None
            fresh, _r, _m, _p = verify_signed_bundle(rebuilt.read_bytes(), public_key, label)
        if len(data) > MAX_DATA_BUNDLE_BYTES:
            result.skipped.append(_too_big(label, len(data)))
            return None
        if fresh is None or fresh != manifest:
            result.skipped.append(
                f"{label}: already on dist with a different signed manifest for the same "
                "version; a published file is immutable (raise the version)"
            )
            return None
        return data
    if not signing_key:
        result.notices.append(
            f"{ext.key} {ext.version}: data bundle NOT built because COMMUNITY_SIGNING_KEY is "
            "not available to this run"
        )
        return None
    with tempfile.TemporaryDirectory(prefix="community-pack-") as tmp:
        built = Path(tmp) / target.name
        errors = pack_data_bundle(ext, signing_key, built)
        if errors:
            result.skipped += errors
            return None
        data = built.read_bytes()
    manifest, _raw, members, problems = verify_signed_bundle(data, str(public_key), label)
    if problems or manifest is None:
        result.skipped += problems or [f"{label}: freshly packed bundle does not verify"]
        return None
    if len(data) > MAX_DATA_BUNDLE_BYTES:
        result.skipped.append(_too_big(label, len(data)))
        return None
    allowed = {"CHANGELOG.md", "LICENSE", "README.md"}
    stray = [n for n in members if n not in allowed and not n.startswith("content/")]
    if stray:
        result.skipped.append(f"{label}: unexpected members {stray}")
        return None
    write_atomic(target, data)
    return data


def _code_bundle(ext: Extension, target: Path, result: Result) -> bytes | None:
    source = ext.path / ext.bundle_rel
    data = source.read_bytes()
    if target.exists():
        if target.read_bytes() != data:
            result.skipped.append(
                f"bundles/{ext.key}/{target.name}: already published with different bytes; a "
                "published version is immutable (the author must raise the version)"
            )
            return None
        return data
    write_atomic(target, data)
    return data


def publish(
    repo_dir: Path,
    dist_dir: Path,
    now: datetime,
    *,
    signing_key: str | None,
    public_key: str | None,
    package_index: PackageIndex | None,
    revocations_only: bool = False,
    budget_seconds: float = BUDGET_SECONDS,
    clock: Callable[[], float] = time.monotonic,
) -> Result:
    result = Result()
    try:
        _publish(
            repo_dir,
            dist_dir,
            now,
            signing_key,
            public_key,
            package_index,
            result,
            revocations_only=revocations_only,
            budget_seconds=budget_seconds,
            clock=clock,
        )
    except PublishError as exc:
        result.errors.append(str(exc))
    if result.errors:
        result.changed = False
    return result


@dataclass
class _Revoked:
    data: dict[str, list[dict[str, Any]]]
    logins: set[str]
    ids: set[int]

    def publisher(self, login: str, github_id: int | None) -> bool:
        return login in self.logins or (github_id is not None and github_id in self.ids)

    def version(self, key: str, version: str, login: str) -> bool:
        return is_revoked(self.data, key, version, login)


def _load_revocations(repo_dir: Path, result: Result) -> _Revoked | None:
    path = repo_dir / "revoked.json"
    data, problems = parse_revoked(path.read_bytes() if path.is_file() else b"")
    if problems:
        result.errors += problems
        result.errors.append("revoked.json is invalid: nothing was published")
        return None
    return _Revoked(
        data=data,
        logins={p["publisher"] for p in data["revoked_publishers"]},
        ids=revoked_publisher_ids(repo_dir, data),
    )


def _publisher_of(
    repo_dir: Path, login: str, cache: dict[str, Publisher | None]
) -> Publisher | None:
    if login not in cache:
        cache[login] = load_publisher(repo_dir, login)[0] if PUBLISHER_RE.fullmatch(login) else None
    return cache[login]


def _still_allowed(
    entry: dict[str, Any],
    repo_dir: Path,
    dist_dir: Path,
    revoked: _Revoked,
    publishers: dict[str, Publisher | None],
    result: Result,
) -> bool:
    """Phase 1: is a listed entry still allowed? No validation, no network."""
    key, version, login = entry.get("key"), entry.get("version"), entry.get("publisher")
    if not (isinstance(key, str) and isinstance(version, str) and isinstance(login, str)):
        return False
    parsed = parse_key(key)
    if parsed is None or parsed[1] != login:
        return False
    publisher = _publisher_of(repo_dir, login, publishers)
    if revoked.publisher(login, publisher.github_id if publisher else None):
        result.notices.append(f"{key}: removed (publisher revoked)")
        return False
    if revoked.version(key, version, login):
        result.notices.append(f"{key} {version}: removed (revoked)")
        return False
    if not (repo_dir / "extensions" / login / parsed[2] / "extension.json").is_file():
        result.notices.append(f"{key}: removed (no longer on main)")
        return False
    path = dist_dir / "bundles" / key / f"{key}-{version}.teax"
    if not path.is_file() or _sha256(path.read_bytes()) != entry.get("sha256"):
        result.skipped.append(f"{key}: listed bundle missing or changed on dist; entry dropped")
        return False
    return True


def _write_index(
    dist_dir: Path,
    now: datetime,
    entries: dict[str, dict[str, Any]],
    revoked: _Revoked,
    prev_index: dict[str, Any],
) -> tuple[dict[str, Any], bool]:
    index = {
        "format": INDEX_FORMAT,
        "format_version": INDEX_FORMAT_VERSION,
        "generated_at": iso(now),
        "extensions": [entries[k] for k in sorted(entries)],
        **index_revocations(revoked.data),
    }
    comparable = {k: v for k, v in index.items() if k != "generated_at"}
    previous_comparable = {k: v for k, v in prev_index.items() if k != "generated_at"}
    if comparable == previous_comparable:
        return prev_index, False
    _check_bundles_on_disk(dist_dir, index["extensions"])
    text = json.dumps(index, indent=2, ensure_ascii=False) + "\n"
    write_atomic(dist_dir / "index.json", text.encode("utf-8"))
    return index, True


def _quick_manifest(path: Path) -> tuple[str, str] | None:
    """(key, version) from extension.json without validating anything else."""
    try:
        data = loads_strict((path / "extension.json").read_bytes(), "extension.json")
    except (OSError, JSONProblemError):
        return None
    if not isinstance(data, dict):
        return None
    key, version = data.get("key"), data.get("version")
    if isinstance(key, str) and isinstance(version, str) and VERSION_RE.fullmatch(version):
        return (key, version) if parse_key(key) else None
    return None


def _candidates(
    repo_dir: Path,
    entries: dict[str, dict[str, Any]],
    revoked: _Revoked,
    publishers: dict[str, Publisher | None],
    now: datetime,
    result: Result,
) -> list[Candidate]:
    """Folders on main with a version that is not listed yet, oldest change first."""
    out: list[Candidate] = []
    root = repo_dir / "extensions"
    for login_dir in sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []:
        login = login_dir.name
        if not PUBLISHER_RE.fullmatch(login):
            result.notices.append(f"extensions/{login}: not a publisher name, skipped")
            continue
        publisher = _publisher_of(repo_dir, login, publishers)
        if publisher is None:
            result.notices.append(f"extensions/{login}: skipped (no valid publisher record)")
            continue
        if revoked.publisher(login, publisher.github_id):
            continue  # revoked before anything is validated or looked up
        for ext_dir in sorted(p for p in login_dir.iterdir() if p.is_dir()):
            rel = ext_dir.relative_to(repo_dir).as_posix()
            if not EXT_NAME_RE.fullmatch(ext_dir.name):
                result.notices.append(f"{rel}: not an extension name, skipped")
                continue
            quick = _quick_manifest(ext_dir)
            if quick is None:
                result.notices.append(f"{rel}: skipped (no readable key and version)")
                continue
            key, version = quick
            listed = entries.get(key)
            if listed is not None and listed.get("version") == version:
                continue  # already published: immutable, never re-validated
            if revoked.version(key, version, login):
                result.notices.append(f"{key} {version}: revoked, not published")
                continue
            change = last_change(repo_dir, rel)
            if change is None:
                continue
            age = int(now.timestamp()) - change[1]
            if age < PUBLISH_DELAY_SECONDS:
                result.notices.append(
                    f"{key} {version}: waiting ({age // 3600} h of the "
                    f"{PUBLISH_DELAY_SECONDS // 3600} h since the last change on main)"
                )
                continue
            out.append(Candidate(login, ext_dir.name, ext_dir, publisher, key, version, change[1]))
    out.sort(key=lambda c: (c.changed_at, c.key))
    return out


def _publish(
    repo_dir: Path,
    dist_dir: Path,
    now: datetime,
    signing_key: str | None,
    public_key: str | None,
    package_index: PackageIndex | None,
    result: Result,
    *,
    revocations_only: bool,
    budget_seconds: float,
    clock: Callable[[], float],
) -> None:
    started = clock()
    revoked = _load_revocations(repo_dir, result)
    if revoked is None:
        return
    prev_index = _load_previous(dist_dir)
    publishers: dict[str, Publisher | None] = {}

    # Phase 1: revocations and removals, written before anything slow happens.
    entries: dict[str, dict[str, Any]] = {}
    for e in prev_index.get("extensions") or []:
        if isinstance(e, dict) and _still_allowed(
            e, repo_dir, dist_dir, revoked, publishers, result
        ):
            entries[e["key"]] = e
    result.index, result.changed = _write_index(dist_dir, now, entries, revoked, prev_index)
    if revocations_only:
        return

    # Phase 2: new versions, within the time budget.
    if signing_key:
        try:
            derived = teaxlib.public_key_of(signing_key)
        except ValueError:
            result.errors.append("COMMUNITY_SIGNING_KEY is not a base64 Ed25519 private key")
            return
        if public_key and derived != public_key:
            result.errors.append(
                "COMMUNITY_SIGNING_KEY does not match tools/community-public-key.txt: no new "
                "version was published"
            )
            return
        public_key = derived

    names = {_name_key(e.get("name", "")): k for k, e in entries.items()}
    per_publisher: dict[str, int] = {}
    for e in entries.values():
        per_publisher[e["publisher"]] = per_publisher.get(e["publisher"], 0) + 1
    candidates = _candidates(repo_dir, entries, revoked, publishers, now, result)
    for i, c in enumerate(candidates):
        if clock() - started > budget_seconds:
            waiting = ", ".join(f"{x.key} {x.version}" for x in candidates[i:])
            result.notices.append(
                f"time budget spent; {len(candidates) - i} new version(s) wait for the next "
                f"run: {waiting[:1000]}"
            )
            break
        try:
            entry = _build_candidate(
                c,
                dist_dir,
                now,
                signing_key,
                public_key,
                package_index,
                names,
                per_publisher,
                entries,
                result,
            )
        except PublishError:
            raise
        except Exception as exc:  # noqa: BLE001 - one extension must not stop the run
            result.skipped.append(f"{c.key} {c.version}: build failed ({exc!r:.200})")
            continue
        if entry is None:
            continue
        if c.key not in entries:
            per_publisher[c.login] = per_publisher.get(c.login, 0) + 1
        names = {n: k for n, k in names.items() if k != c.key}
        names[_name_key(entry["name"])] = c.key
        entries[c.key] = entry

    prev = result.index if result.changed else prev_index
    index, changed = _write_index(dist_dir, now, entries, revoked, prev)
    result.index = index
    result.changed = result.changed or changed


def _build_candidate(
    c: Candidate,
    dist_dir: Path,
    now: datetime,
    signing_key: str | None,
    public_key: str | None,
    package_index: PackageIndex | None,
    names: dict[str, str],
    per_publisher: dict[str, int],
    entries: dict[str, dict[str, Any]],
    result: Result,
) -> dict[str, Any] | None:
    label = f"{c.key} {c.version}"
    if c.key not in entries and len(entries) >= MAX_INDEX_ENTRIES:
        result.skipped.append(
            f"{label}: NOT LISTED, the index is full ({MAX_INDEX_ENTRIES} entries); listed "
            "entries are never dropped for a new one"
        )
        return None
    try:
        ext, problems = validate_extension(
            c.path, c.login, c.publisher, package_index=package_index
        )
    except Exception as exc:  # noqa: BLE001
        result.skipped.append(f"{label}: could not be checked ({exc!r:.200})")
        return None
    if ext is None or problems:
        result.notices.append(f"{label}: not published ({'; '.join(problems[:3])})")
        return None
    owner = names.get(_name_key(ext.manifest.get("name", "")))
    if owner is not None and owner != ext.key:
        result.notices.append(f"{label}: not published (name already used by {owner})")
        return None
    if c.key not in entries and per_publisher.get(c.login, 0) >= MAX_LISTINGS_PER_PUBLISHER:
        result.notices.append(f"{label}: not published (publisher listing cap reached)")
        return None
    target = dist_dir / "bundles" / ext.key / f"{ext.key}-{ext.version}.teax"
    if ext.tier == TIER_DATA:
        data = _data_bundle(ext, target, signing_key, public_key, result)
    else:
        data = _code_bundle(ext, target, result)
    if data is None:
        return None
    return _entry(ext, c.publisher, data, iso(now))


def _check_bundles_on_disk(dist_dir: Path, extensions: list[dict[str, Any]]) -> None:
    """Every entry's bundle must be on disk with the recorded hash and size, or nothing is
    written: an index must never point at a file the dist branch does not hold."""
    for e in extensions:
        path = dist_dir / "bundles" / e["key"] / f"{e['key']}-{e['version']}.teax"
        if not path.is_file():
            raise PublishError(f"internal: {path.name} is in the index but not on disk")
        data = path.read_bytes()
        if _sha256(data) != e["sha256"] or len(data) != e["size"]:
            raise PublishError(f"internal: {path.name} does not match its index entry")


def read_public_key_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return line
    return None
