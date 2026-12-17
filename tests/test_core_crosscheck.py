"""Local cross-check: Turbo EA's own index parser accepts every entry the publisher writes.

Opt-in, never a CI dependency (core is a separate repository with its own dependencies):

    TURBO_EA_CORE_BACKEND=/path/to/turbo-ea/backend \\
    TURBO_EA_CORE_PYTHON=/path/to/a/python/with/core/deps \\
    python -m pytest tests/test_core_crosscheck.py

Builds an index with a data entry, a code entry (connector fixture, many grants) and both
revocation kinds, then runs core's ``parse_index`` and ``bundle_url`` on it in a subprocess.
"""

import json
import os
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import (
    NOW,
    keypair,
    make_code_extension,
    own_wheel,
    set_manifest,
    sign_code_extension,
    write_publisher,
)
from test_publish import WAIT, add_code, add_data, commit, index, run, world  # noqa: F401

from community import limits, publish
from community.limits import MAX_DESCRIPTION_LENGTH, MAX_NAME_LENGTH, MAX_SUMMARY_LENGTH
from community.text import free_text_problems, listing_problems

AT_LIMIT_ONE_LINE = ("Word " * (MAX_DESCRIPTION_LENGTH // 5))[: MAX_DESCRIPTION_LENGTH - 1] + "."
AT_LIMIT_MULTILINE = AT_LIMIT_ONE_LINE[: MAX_DESCRIPTION_LENGTH - 13] + "\nSecond line."

ROOT = Path(__file__).resolve().parent.parent
CORE = os.environ.get("TURBO_EA_CORE_BACKEND")
CORE_PYTHON = os.environ.get("TURBO_EA_CORE_PYTHON")

pytestmark = pytest.mark.skipif(
    not (CORE and CORE_PYTHON), reason="set TURBO_EA_CORE_BACKEND and TURBO_EA_CORE_PYTHON"
)

CHECK = """
import json, sys
from app.services.extensions.community_catalog import bundle_url, parse_index
data = open(sys.argv[1], "rb").read()
idx = parse_index(data)
url = "https://raw.githubusercontent.com/o/r/dist/index.json"
print(json.dumps({
    "extensions": [e["key"] for e in idx.extensions],
    "revoked": [r["key"] for r in idx.revoked],
    "revoked_publishers": [r["publisher"] for r in idx.revoked_publishers],
    "urls": [bundle_url(url, e["key"], e["version"]) for e in idx.extensions],
}))
"""


def core_parse(path):
    r = subprocess.run(
        [CORE_PYTHON, "-c", CHECK, str(path)],
        cwd=CORE,
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "PYTHONPATH": CORE, "SECRET_KEY": "x" * 48},
    )
    assert r.returncode == 0, r.stderr[-3000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_core_keeps_every_entry_and_revocation(world):  # noqa: F811
    repo = world[0]
    add_data(world, NOW - WAIT - timedelta(hours=5))
    # Every listing text at our limit, and a description without a summary, so the derived
    # summary must satisfy core too. A data description is one line (core's data-only rule
    # since 28d4f5e; until then this fixture used two lines, which the catalogue allows).
    ext = add_data(world, NOW - WAIT - timedelta(hours=4), login="carol", uid=303, name="long")
    set_manifest(ext, name="L" * MAX_NAME_LENGTH, description=AT_LIMIT_ONE_LINE)
    commit(repo, NOW - WAIT - timedelta(hours=3))
    author = keypair()
    add_code(world, NOW - WAIT - timedelta(hours=2), author)
    # An author-signed listing at every limit, with a multi-line description (the catalogue
    # allows line breaks there; only the data tier refuses them).
    erin = keypair()
    write_publisher(repo, "erin", 505, erin[1])
    ext = make_code_extension(repo, "erin", erin[0], name="limits", sign=False)
    set_manifest(
        ext,
        name="E" * MAX_NAME_LENGTH,
        summary="S" * MAX_SUMMARY_LENGTH,
        description=AT_LIMIT_MULTILINE,
    )
    sign_code_extension(ext, erin[0], wheels=dict([own_wheel(ext)]))
    commit(repo, NOW - WAIT - timedelta(hours=2))
    # A connector: many grants, outbound HTTP, secrets (contract 1a).
    dave = keypair()
    write_publisher(repo, "dave", 404, dave[1])
    make_code_extension(repo, "dave", dave[0], name="connector", fixture="code-connector")
    commit(repo, NOW - WAIT - timedelta(hours=2))
    (repo / "revoked.json").write_text(
        json.dumps(
            {
                "extensions": [
                    {
                        "key": "local-mallory--x",
                        "versions": ["1.0.0"],
                        "reason": "Test.",
                        "revoked_at": "2026-12-01T10:00:00Z",
                    }
                ],
                "publishers": [
                    {
                        "publisher": "mallory",
                        "reason": "Spam.",
                        "revoked_at": "2026-12-01T10:00:00Z",
                    }
                ],
            }
        )
    )
    commit(repo, NOW - WAIT - timedelta(hours=1))
    run(world)
    ours = index(world)
    keys = [e["key"] for e in ours["extensions"]]
    assert {
        "community-alice--cloud-principles",
        "community-carol--long",
        "local-bob--hello",
        "local-dave--connector",
        "local-erin--limits",
    } <= set(keys)

    parsed = core_parse(world[1] / "index.json")
    assert parsed["extensions"] == keys, "core dropped an entry"
    assert parsed["revoked"] == ["local-mallory--x"]
    assert parsed["revoked_publishers"] == ["mallory"]
    for e, url in zip(ours["extensions"], parsed["urls"], strict=True):
        rel = f"bundles/{e['key']}/{e['key']}-{e['version']}.teax"
        assert url.endswith("/dist/" + rel)
        assert (world[1] / rel).is_file()


LIMITS = """
import json, sys
from app.services.extensions import bundle, community_catalog as cc
samples = json.loads(sys.stdin.read())
print(json.dumps({
    "catalogue": {
        "name": cc.MAX_NAME_LENGTH, "summary": cc.MAX_SUMMARY_LENGTH,
        "description": cc.MAX_DESCRIPTION_LENGTH, "reason": cc.MAX_REASON_LENGTH,
        "entries": cc.MAX_ENTRIES, "data_bundle": cc.MAX_DATA_BUNDLE_BYTES,
        "code_bundle": cc.MAX_CODE_BUNDLE_BYTES,
    },
    "data": {
        "name": bundle.COMMUNITY_MAX_NAME, "description": bundle.COMMUNITY_MAX_DESCRIPTION,
        "rows": bundle.COMMUNITY_MAX_ROWS, "unpacked": bundle.COMMUNITY_MAX_UNPACKED_BYTES,
    },
    "hidden": sorted(bundle.HIDDEN_CHARACTERS),
    "text": [cc._is_text(t, 10_000, multiline=m) for t, m in samples["text"]],
    "plain": [bundle.is_plain_text(t, 10_000) for t in samples["plain"]],
    "version": [cc.is_version(v) for v in samples["version"]],
}))
"""

TEXT_SAMPLES = [
    "plain",
    " leading",
    "trailing ",
    "two\nlines",
    "tab\there",
    "cr\rhere",
    "nul\x00",
    "bell\x07",
    "del\x7f",
    "c1\x85",
    "line\u2028sep",
    "para\u2029sep",
    "zwsp\u200b",
    "zwnj\u200c",
    "zwj\u200d",
    "lrm\u200e",
    "rlm\u200f",
    "lre\u202a",
    "rlo\u202e",
    "lri\u2066",
    "pdi\u2069",
    "bom\ufeff",
    "Persian \u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645",
    "Arabic \u0645\u0631\u062d\u0628\u0627",
    "Accents \u00e9\u00e8",
]
VERSIONS = ["1.0.0", "0.0.0", "999999.0.1", "1.0", "01.0.0", "1.0.0-rc.1", "1.0.0\n", "v1.0.0"]


def core_limits():
    payload = {
        "text": [[t, m] for t in TEXT_SAMPLES for m in (False, True)],
        "plain": TEXT_SAMPLES,
        "version": VERSIONS,
    }
    r = subprocess.run(
        [CORE_PYTHON, "-c", LIMITS],
        cwd=CORE,
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "PYTHONPATH": CORE, "SECRET_KEY": "x" * 48},
    )
    assert r.returncode == 0, r.stderr[-3000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_every_limit_is_at_most_cores():
    core = core_limits()
    cat, data = core["catalogue"], core["data"]
    assert MAX_NAME_LENGTH <= min(cat["name"], data["name"])
    assert MAX_SUMMARY_LENGTH <= cat["summary"]
    assert MAX_DESCRIPTION_LENGTH <= min(cat["description"], data["description"])
    assert limits.MAX_REASON_LENGTH <= cat["reason"]
    assert limits.MAX_INDEX_ENTRIES <= cat["entries"]
    assert limits.MAX_DATA_BUNDLE_BYTES <= cat["data_bundle"]
    assert limits.MAX_CODE_BUNDLE_BYTES <= cat["code_bundle"]
    assert limits.MAX_CONTENT_ROWS <= data["rows"]
    assert limits.MAX_DATA_SOURCE_BYTES <= data["unpacked"]


def test_every_character_core_hides_is_refused_in_listing_text():
    for ch in core_limits()["hidden"]:
        text = f"a{ch}b"
        for where, multiline in (("summary", False), ("description", True)):
            assert free_text_problems(where, text, 100, multiline=multiline), hex(ord(ch))


def test_listing_text_core_refuses_is_refused_here():
    core = core_limits()
    verdicts = iter(core["text"])
    for text in TEXT_SAMPLES:
        for multiline in (False, True):
            core_ok = next(verdicts)
            ours_ok = not free_text_problems("t", text, 100, multiline=multiline)
            assert core_ok or not ours_ok, (text, multiline)
    # A data description: core's data-only rule is plain single-line text.
    for text, core_ok in zip(TEXT_SAMPLES, core["plain"], strict=True):
        manifest = {"name": "Plain name", "description": text}
        ours_ok = not listing_problems(manifest, multiline_description=False)
        assert core_ok or not ours_ok, text


def test_versions_core_refuses_are_refused_here():
    for version, core_ok in zip(VERSIONS, core_limits()["version"], strict=True):
        assert core_ok or not limits.VERSION_RE.fullmatch(version), version


CORE_KEYS = """
import json
from app.core.extension_signing import DEFAULT_COMMUNITY_PUBLIC_KEYS
print(json.dumps(DEFAULT_COMMUNITY_PUBLIC_KEYS))
"""


def test_committed_public_key_is_cores_community_1():
    r = subprocess.run(
        [CORE_PYTHON, "-c", CORE_KEYS],
        cwd=CORE,
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "PYTHONPATH": CORE, "SECRET_KEY": "x" * 48},
    )
    assert r.returncode == 0, r.stderr[-3000:]
    core_keys = json.loads(r.stdout.strip().splitlines()[-1])
    if "community-1" not in core_keys:
        pytest.skip("this core checkout does not carry community-1 yet")
    ours = publish.read_public_key_file(ROOT / "tools" / "community-public-key.txt")
    assert core_keys["community-1"] == ours
