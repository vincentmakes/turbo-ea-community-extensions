"""Structural validation of one extension folder, ``extensions/<login>/<name>/``.

Used on a pull request's files (``validate-pr``) and again on ``main`` before anything is
published (``publish``). Files are read as data only.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from community import teaxlib
from community.archive import read_zip
from community.limits import (
    CODE_PREFIX,
    DATA_PREFIX,
    EXT_NAME_RE,
    KEY_RE,
    KEY_SEPARATOR,
    MAX_CODE_BUNDLE_BYTES,
    MAX_CODE_FILE_BYTES,
    MAX_CODE_SOURCE_BYTES,
    MAX_CONTENT_FILES,
    MAX_DATA_SOURCE_BYTES,
    MAX_DEPENDENCY_WHEELS,
    MAX_LOGO_BYTES,
    MAX_SOURCE_FILES,
    MAX_TEXT_FILE_BYTES,
    PUBLISHER_RE,
    TIER_CODE,
    TIER_DATA,
    VERSION_RE,
    human_bytes,
)
from community.obfuscation import obfuscation_problems
from community.records import JSONProblemError, Publisher, loads_strict
from community.text import content_text_problems, document_text_problems, listing_problems
from community.wheel import PackageIndex, parse_requirements, wheel_problems

DATA_ROOT_FILES = {"extension.json", "CHANGELOG.md", "LICENSE", "README.md"}
# Mirrors teax's COMMUNITY_CONTENT_PATH (content/**/*.json).
_CONTENT_FILE = re.compile(r"^content/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-][A-Za-z0-9._-]*\.json\Z")
TEXT_SUFFIXES = {
    ".py",
    ".pyi",
    ".js",
    ".mjs",
    ".cjs",
    ".css",
    ".json",
    ".md",
    ".txt",
    ".toml",
    ".cfg",
    ".ini",
    ".yaml",
    ".yml",
    ".sql",
    ".html",
    ".csv",
    ".lock",
    ".typed",
}
TEXT_NAMES = {"LICENSE", "NOTICE", "AUTHORS", "COPYING"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
DEPENDENCY_MANIFESTS = {
    "package.json",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "requirements.txt",
    "pyproject.toml",
    "poetry.lock",
    "uv.lock",
    "Pipfile.lock",
}
BUNDLE_OWN_FILES = {"manifest.json", "manifest.sig"}
# A logo's first bytes must say what its name says (SVG is not accepted at all: it is a
# document that can carry script, and a raster logo serves the same purpose).
_IMAGE_MAGIC = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".webp": (b"RIFF",),
}


def _image_matches(suffix: str, data: bytes) -> bool:
    if suffix == ".webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return any(data.startswith(m) for m in _IMAGE_MAGIC.get(suffix, ()))


@dataclass
class Extension:
    login: str
    name: str
    key: str
    tier: str
    version: str
    manifest: dict[str, Any]
    path: Path
    files: list[str] = field(default_factory=list)

    @property
    def bundle_rel(self) -> str:
        return f"dist/{self.key}-{self.version}.teax"


def parse_key(key: Any) -> tuple[str, str, str] | None:
    """``(tier, publisher, name)`` for a community repository key, else None."""
    if not isinstance(key, str) or not KEY_RE.fullmatch(key):
        return None
    for prefix, tier in ((DATA_PREFIX, TIER_DATA), (CODE_PREFIX, TIER_CODE)):
        if key.startswith(prefix):
            rest = key[len(prefix) :]
            publisher, sep, name = rest.partition(KEY_SEPARATOR)
            if sep and PUBLISHER_RE.fullmatch(publisher) and EXT_NAME_RE.fullmatch(name):
                return tier, publisher, name
    return None


def version_tuple(version: str) -> tuple[int, int, int]:
    m = VERSION_RE.fullmatch(version)
    if not m:
        raise ValueError(f"not a version: {version!r}")
    return int(m[1]), int(m[2]), int(m[3])


def walk_tree(root: Path) -> tuple[list[str], list[str]]:
    """Every regular file under ``root`` (relative, POSIX), refusing anything else.

    Symbolic links (never followed), special files, hidden files and folders and empty
    folders (what a git submodule leaves in a checkout) are problems.
    """
    files: list[str] = []
    problems: list[str] = []
    if root.is_symlink() or not root.is_dir():
        return [], [f"{root.name} is not a folder"]
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        base = Path(dirpath)
        rel_dir = base.relative_to(root).as_posix()
        if not dirnames and not filenames:
            problems.append(f"{rel_dir}/ is empty (a submodule or an empty folder)")
        for d in list(dirnames):
            p = base / d
            rel = (p.relative_to(root)).as_posix()
            if d.startswith("."):
                problems.append(f"{rel}/: hidden folders are not accepted")
                dirnames.remove(d)
            elif p.is_symlink():
                problems.append(f"{rel}: symbolic links are not accepted")
                dirnames.remove(d)
        for f in filenames:
            p = base / f
            rel = p.relative_to(root).as_posix()
            mode = os.lstat(p).st_mode
            if stat.S_ISLNK(mode):
                problems.append(f"{rel}: symbolic links are not accepted")
            elif not stat.S_ISREG(mode):
                problems.append(f"{rel}: not a regular file")
            elif f.startswith("."):
                problems.append(f"{rel}: hidden files are not accepted")
            elif mode & 0o111:
                problems.append(f"{rel}: executable files are not accepted")
            else:
                files.append(rel)
    return sorted(files), problems


def _is_text(rel: str) -> bool:
    p = PurePosixPath(rel)
    return p.suffix.lower() in TEXT_SUFFIXES or p.name in TEXT_NAMES or p.name == "CHANGELOG.md"


def _changelog_has(text: str, version: str) -> bool:
    pattern = re.compile(r"^##\s+\[?v?" + re.escape(version) + r"\]?(\s|$)", re.MULTILINE)
    return bool(pattern.search(text))


def _common_problems(
    ext_dir: Path, files: list[str], manifest: dict[str, Any], version: str
) -> list[str]:
    problems: list[str] = []
    license_path = ext_dir / "LICENSE"
    if "LICENSE" not in files or not license_path.read_text("utf-8", "replace").strip():
        problems.append("a non-empty LICENSE file is required")
    if "CHANGELOG.md" not in files:
        problems.append("CHANGELOG.md is required, with a '## [<version>]' entry")
    elif not _changelog_has((ext_dir / "CHANGELOG.md").read_text("utf-8", "replace"), version):
        problems.append(f"CHANGELOG.md has no '## [{version}]' entry")
    problems += listing_problems(
        manifest, multiline_description=not str(manifest.get("key", "")).startswith(DATA_PREFIX)
    )
    core = manifest.get("core")
    core_min = core.get("min") if isinstance(core, dict) else None
    if not isinstance(core_min, str) or not VERSION_RE.fullmatch(core_min):
        # Turbo EA drops an index entry whose core_min is not a strict version.
        problems.append("core.min must be a version like 2.244.0")
    if not manifest.get("capabilities"):
        problems.append("capabilities must list at least one capability")
    for rel in files:
        path = ext_dir / rel
        if not _is_text(rel):
            continue
        if path.stat().st_size > MAX_TEXT_FILE_BYTES:
            problems.append(f"{rel}: larger than {human_bytes(MAX_TEXT_FILE_BYTES)}")
            continue
        try:
            text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            problems.append(f"{rel}: not valid UTF-8 text")
            continue
        is_document = rel.endswith((".md", ".txt")) or PurePosixPath(rel).name in TEXT_NAMES
        problems += document_text_problems(rel, text, links=is_document)
    return problems


def _load_manifest(ext_dir: Path) -> tuple[dict[str, Any] | None, list[str]]:
    path = ext_dir / "extension.json"
    if path.is_symlink() or not path.is_file():
        return None, ["extension.json is missing"]
    try:
        manifest = loads_strict(path.read_bytes(), "extension.json")
    except JSONProblemError as exc:
        return None, [str(exc)]
    if not isinstance(manifest, dict):
        return None, ["extension.json must be an object"]
    return manifest, []


def validate_extension(
    ext_dir: Path,
    login: str,
    publisher: Publisher | None,
    *,
    package_index: PackageIndex | None = None,
) -> tuple[Extension | None, list[str]]:
    """Validate ``extensions/<login>/<folder>``; return the extension (when usable) and problems."""
    files, problems = walk_tree(ext_dir)
    if len(files) > MAX_SOURCE_FILES:
        return None, problems + [f"{len(files)} files (at most {MAX_SOURCE_FILES})"]
    manifest, manifest_problems = _load_manifest(ext_dir)
    problems += manifest_problems
    if manifest is None:
        return None, problems

    key = manifest.get("key")
    parsed = parse_key(key)
    if parsed is None:
        return None, problems + [
            f"key {key!r} must be community-<login>--<name> (data) or local-<login>--<name> "
            "(author-signed), at most 64 characters"
        ]
    tier, key_publisher, name = parsed
    if key_publisher != login:
        problems.append(f"key {key!r} names publisher {key_publisher!r}, folder is {login!r}")
    if name != ext_dir.name:
        problems.append(f"folder name {ext_dir.name!r} must equal the key's name part {name!r}")
    version = manifest.get("version")
    if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
        return None, problems + ["version must be MAJOR.MINOR.PATCH (digits only)"]
    ext = Extension(login, name, str(key), tier, version, manifest, ext_dir, files)
    problems += _common_problems(ext_dir, files, manifest, version)
    if tier == TIER_DATA:
        problems += _data_problems(ext)
    else:
        problems += _code_problems(ext, publisher, package_index)
    return ext, problems


# --- data tier -----------------------------------------------------------------------------


def _data_problems(ext: Extension) -> list[str]:
    problems: list[str] = []
    total = 0
    content_files = []
    for rel in ext.files:
        total += (ext.path / rel).stat().st_size
        if rel in DATA_ROOT_FILES:
            continue
        if _CONTENT_FILE.fullmatch(rel):
            content_files.append(rel)
            continue
        top = rel.split("/", 1)[0]
        if top in ("backend", "frontend", "dist", "wheels"):
            problems.append(
                f"{rel}: a data extension carries no code; publish it author-signed "
                "(local-<login>--<name>) instead"
            )
        else:
            problems.append(f"{rel}: not allowed in a data extension")
    if total > MAX_DATA_SOURCE_BYTES:
        problems.append(
            f"the extension is {total} bytes (a data extension is at most "
            f"{human_bytes(MAX_DATA_SOURCE_BYTES)})"
        )
    if len(content_files) > MAX_CONTENT_FILES:
        problems.append(f"{len(content_files)} content files (at most {MAX_CONTENT_FILES})")

    # The allowed sheets and the 5000-row cap are core's data-only rules: teax reports them
    # below with the same wording core uses, so they are not repeated here.
    for rel in content_files:
        try:
            payload = loads_strict((ext.path / rel).read_bytes(), rel)
        except JSONProblemError as exc:
            problems.append(str(exc))
            continue
        if not isinstance(payload, dict):
            problems.append(f"{rel} must be an object of sheet -> rows")
            continue
        for sheet, sheet_rows in payload.items():
            if not isinstance(sheet_rows, list):
                problems.append(f"{rel}: sheet {sheet!r} must be a list of rows")
        problems += content_text_problems(rel, payload)
    problems += content_text_problems("extension.json", ext.manifest)

    lint_manifest, lint_problems = teaxlib.lint(ext.path)
    problems += lint_problems
    # `teax lint` reports core's data-only rules for a community-* key; ask for them directly
    # too (with the manifest as lint completed it), so an older teax fails closed.
    for p in teaxlib.community_problems(ext.path, lint_manifest or ext.manifest):
        if f"teax lint: {p.removeprefix('data-only rule: ')}" not in problems:
            problems.append(p)
    return problems


# --- author-signed (code) tier ----------------------------------------------------------------


def _code_file_problems(ext: Extension) -> list[str]:
    problems: list[str] = []
    total = 0
    logo = ext.manifest.get("logo")
    for rel in ext.files:
        size = (ext.path / rel).stat().st_size
        total += size
        p = PurePosixPath(rel)
        if p.parts[0] == "dist":
            if rel != ext.bundle_rel:
                problems.append(f"{rel}: dist/ holds exactly {ext.bundle_rel}")
            continue
        if p.parts[0] == "wheels":
            problems.append(f"{rel}: do not commit wheels; they are read from the signed bundle")
            continue
        suffix = p.suffix.lower()
        if suffix == ".svg":
            problems.append(f"{rel}: SVG files are not accepted; a logo is PNG, JPEG or WebP")
            continue
        if suffix in IMAGE_SUFFIXES:
            if rel != logo:
                problems.append(f"{rel}: the only image accepted is the manifest's logo")
            elif size > MAX_LOGO_BYTES:
                problems.append(f"{rel}: logo larger than {human_bytes(MAX_LOGO_BYTES)}")
            elif not _image_matches(suffix, (ext.path / rel).read_bytes()[:16]):
                problems.append(f"{rel}: the file is not a {suffix[1:].upper()} image")
            continue
        if not _is_text(rel):
            problems.append(f"{rel}: file type not accepted (source and text files only)")
            continue
        if size > MAX_CODE_FILE_BYTES:
            problems.append(f"{rel}: larger than {human_bytes(MAX_CODE_FILE_BYTES)}")
            continue
        text = (ext.path / rel).read_bytes().decode("utf-8", errors="replace")
        problems += obfuscation_problems(rel, text)
    if total > MAX_CODE_SOURCE_BYTES:
        problems.append(
            f"the extension folder is {total} bytes (at most {human_bytes(MAX_CODE_SOURCE_BYTES)})"
        )
    if ext.bundle_rel not in ext.files:
        problems.append(f"{ext.bundle_rel} is missing: pack and sign the bundle, then commit it")
    return problems


def _strip_pack_additions(manifest: dict[str, Any]) -> dict[str, Any]:
    return {
        k: v
        for k, v in manifest.items()
        if k not in ("schema", "files", "key_id", "entitlement_key", "sdk_version")
    }


def verify_signed_bundle(
    data: bytes, public_key: str, label: str
) -> tuple[dict[str, Any] | None, bytes, dict[str, bytes], list[str]]:
    """Read and verify a .teax: archive safety, signature, schema, per-file hashes.

    Returns ``(manifest, manifest_bytes, members, problems)``.
    """
    members, problems = read_zip(
        data, label, nested_ok=lambda n: n.startswith("wheels/") and n.endswith(".whl")
    )
    if problems:
        return None, b"", {}, problems
    if "manifest.json" not in members or "manifest.sig" not in members:
        return None, b"", {}, [f"{label}: manifest.json or manifest.sig is missing"]
    manifest_bytes = members["manifest.json"]
    signature = members["manifest.sig"].decode("ascii", errors="replace").strip()
    if not teaxlib.verify_signature(manifest_bytes, signature, public_key):
        return (
            None,
            manifest_bytes,
            members,
            [f"{label}: signature does not verify against the publisher key"],
        )
    try:
        manifest = loads_strict(manifest_bytes, f"{label} manifest.json")
    except JSONProblemError as exc:
        return None, manifest_bytes, members, [str(exc)]
    if not isinstance(manifest, dict) or manifest.get("schema") != teaxlib.teax().TEAX_SCHEMA:
        return None, manifest_bytes, members, [f"{label}: unsupported manifest schema"]
    hashes = manifest.get("files")
    if not isinstance(hashes, dict):
        return None, manifest_bytes, members, [f"{label}: manifest has no files map"]
    payload = {n: b for n, b in members.items() if n not in BUNDLE_OWN_FILES}
    for name, content in payload.items():
        expected = hashes.get(name)
        if expected is None:
            problems.append(f"{label}: {name} is not covered by the signed manifest")
        elif hashlib.sha256(content).hexdigest() != expected:
            problems.append(f"{label}: hash mismatch for {name}")
    missing = sorted(set(hashes) - set(payload))
    if missing:
        problems.append(f"{label}: files listed in the manifest are missing: {missing[:5]}")
    return manifest, manifest_bytes, payload, problems


def _recorded_key_is_private(
    manifest_bytes: bytes, members: dict[str, bytes], recorded: str
) -> bool:
    """Whether the bundle verifies against the public half of ``recorded`` read as a private
    key: the author put TEAX_PRIVATE_KEY in the publisher record. Both halves are 32 bytes in
    base64, so nothing else tells them apart (no secret scanner can)."""
    signature = members.get("manifest.sig")
    if not manifest_bytes or signature is None:
        return False
    try:
        derived = teaxlib.public_key_of(recorded)
    except Exception:  # noqa: BLE001 - not a usable private key: then it is not this mistake
        return False
    return teaxlib.verify_signature(
        manifest_bytes, signature.decode("ascii", errors="replace").strip(), derived
    )


def _code_problems(
    ext: Extension, publisher: Publisher | None, package_index: PackageIndex | None
) -> list[str]:
    problems = _code_file_problems(ext)
    if publisher is None or not publisher.key:
        problems.append(
            f"publishers/{ext.login}.json must carry your public signing key to list an "
            "author-signed extension"
        )
        return problems
    bundle_path = ext.path / ext.bundle_rel
    if not bundle_path.is_file() or bundle_path.is_symlink():
        return problems
    data = bundle_path.read_bytes()
    if len(data) > MAX_CODE_BUNDLE_BYTES:
        return problems + [
            f"{ext.bundle_rel} is {len(data)} bytes (at most {human_bytes(MAX_CODE_BUNDLE_BYTES)})"
        ]
    manifest, raw, payload, bundle_problems = verify_signed_bundle(
        data, publisher.key, ext.bundle_rel
    )
    problems += bundle_problems
    if manifest is None and _recorded_key_is_private(raw, payload, publisher.key):
        problems.append(
            f'publishers/{ext.login}.json: "key" holds your PRIVATE signing key (this bundle '
            "is signed with it). It became public when it was pushed: never use it again. "
            "Create a new pair (python tools/teax.py keygen), record its TEAX_PUBLIC_KEY, "
            "and sign the bundle with the new private key"
        )
    if manifest is None or bundle_problems:
        return problems
    if manifest.get("key") != ext.key or manifest.get("version") != ext.version:
        problems.append(
            f"{ext.bundle_rel}: bundle is {manifest.get('key')} {manifest.get('version')}"
        )

    # Every bundle member is a committed file, byte for byte, or a wheel checked below.
    # (`teax pack` turns extension.json into manifest.json, so it is not a member itself.)
    source = {rel for rel in ext.files if not rel.startswith("dist/") and rel != "extension.json"}
    wheels = {n: b for n, b in payload.items() if n.startswith("wheels/")}
    for name, content in payload.items():
        if name in wheels:
            if not re.fullmatch(r"wheels/[^/]+\.whl", name):
                problems.append(f"{ext.bundle_rel}: unexpected file under wheels/: {name}")
            continue
        if name not in source:
            problems.append(f"{ext.bundle_rel}: {name} is in the bundle but not committed")
        elif (ext.path / name).read_bytes() != content:
            problems.append(f"{ext.bundle_rel}: {name} differs from the committed file")
    for rel in sorted(source - set(payload)):
        problems.append(f"{rel} is committed but not in the bundle (re-pack after changing it)")

    backend_dir = ext.path / "backend"
    requirements = []
    req_path = backend_dir / "requirements.txt"
    if req_path.is_file():
        requirements, req_problems = parse_requirements(req_path.read_text("utf-8", "replace"))
        problems += req_problems
    if len(wheels) > MAX_DEPENDENCY_WHEELS + 1:
        # Checked before any PyPI lookup: each dependency wheel costs one.
        problems.append(
            f"{ext.bundle_rel}: {len(wheels)} wheels; at most {MAX_DEPENDENCY_WHEELS} dependency "
            "wheels besides the extension's own"
        )
        return problems
    dependency_names = set()
    for name, content in sorted(wheels.items()):
        kind, wp = wheel_problems(
            name.split("/", 1)[1], content, backend_dir, requirements, package_index
        )
        problems += wp
        if kind == "dependency":
            dependency_names.add(name)
    if requirements and not dependency_names:
        problems.append("backend/requirements.txt pins dependencies but the bundle ships none")

    # The signed manifest is the committed extension.json plus what `teax pack` adds.
    with tempfile.TemporaryDirectory(prefix="community-lint-") as tmp:
        composed = Path(tmp) / ext.name
        for rel in source | {"extension.json"}:
            target = composed / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ext.path / rel, target)
        for name, content in wheels.items():
            target = composed / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        lint_manifest, lint_problems = teaxlib.lint(composed)
    problems += lint_problems
    if lint_manifest:
        expected = _strip_pack_additions(lint_manifest)
        actual = _strip_pack_additions(manifest)
        if expected != actual:
            changed = sorted(
                k for k in set(expected) | set(actual) if expected.get(k) != actual.get(k)
            )
            problems.append(
                f"{ext.bundle_rel}: signed manifest does not match extension.json "
                f"(differs in {changed})"
            )
        if manifest.get("entitlement_key", ext.key) != lint_manifest.get(
            "entitlement_key", ext.key
        ):
            problems.append(f"{ext.bundle_rel}: entitlement_key differs from extension.json")
        if (
            "sdk_version" in lint_manifest
            and manifest.get("sdk_version") != lint_manifest["sdk_version"]
        ):
            problems.append(f"{ext.bundle_rel}: sdk_version differs from extension.json")
    return problems


def dependency_manifests(ext_dir: Path) -> list[str]:
    """Paths of dependency manifests in the folder (OSV-Scanner reads them)."""
    files, _ = walk_tree(ext_dir)
    return [rel for rel in files if PurePosixPath(rel).name in DEPENDENCY_MANIFESTS]
