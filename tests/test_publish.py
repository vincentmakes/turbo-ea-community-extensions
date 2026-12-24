import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import zipfile
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import (
    NOW,
    FakePyPI,
    bundle_members,
    keypair,
    make_code_extension,
    make_data_extension,
    own_wheel,
    set_manifest,
    sign_code_extension,
    write_publisher,
    write_zip,
)

from community.publish import _bundle_reason, _declared_reason, _Revoked, publish
from community.records import Publisher
from community.teaxlib import TEAX_PATH

WAIT = timedelta(hours=48)
UPDATE_WAIT = timedelta(hours=24)
HOUR = timedelta(hours=1)
MERGED = NOW + timedelta(days=1)  # when the updates below are merged


def git(repo, *args, when=None, author_when=None):
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", HOME=str(repo.parent))
    env.update(
        GIT_AUTHOR_NAME="a",
        GIT_AUTHOR_EMAIL="a@example.invalid",
        GIT_COMMITTER_NAME="GitHub",
        GIT_COMMITTER_EMAIL="noreply@github.com",
    )
    if when is not None:
        stamp = when.strftime("%Y-%m-%dT%H:%M:%S+0000")
        env["GIT_COMMITTER_DATE"] = stamp
        env["GIT_AUTHOR_DATE"] = (author_when or when).strftime("%Y-%m-%dT%H:%M:%S+0000")
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env
    ).stdout


def commit(repo, when, author_when=None, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message, when=when, author_when=author_when)


@pytest.fixture
def world(tmp_path):
    repo = tmp_path / "main"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "revoked.json").write_text('{"extensions": [], "publishers": []}\n')
    commit(repo, NOW - timedelta(days=30), message="init")
    dist = tmp_path / "dist"
    dist.mkdir()
    community = keypair()
    return repo, dist, community


def run(world, *, signing=True, public=None, now=NOW, budget=None, clock=None):
    repo, dist, (priv, pub) = world
    extra = {}
    if budget is not None:
        extra["budget_seconds"] = budget
    if clock is not None:
        extra["clock"] = clock
    return publish(
        repo,
        dist,
        now,
        signing_key=priv if signing else None,
        public_key=public,
        package_index=FakePyPI(),
        **extra,
    )


def index(world):
    return json.loads((world[1] / "index.json").read_text())


def add_data(world, when, login="alice", uid=101, name="cloud-principles", author_when=None):
    repo = world[0]
    write_publisher(repo, login, uid)
    ext = make_data_extension(repo, login, name)
    commit(repo, when, author_when=author_when)
    return ext


def teax_verify(bundle: Path, pub: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-I", str(TEAX_PATH), "verify", str(bundle), "--pubkey", pub],
        capture_output=True,
        text=True,
    )


def test_data_extension_published_after_the_wait_and_verifies(world):
    add_data(world, NOW - WAIT)
    result = run(world)
    assert result.errors == [] and result.changed
    idx = index(world)
    assert idx["format"] == "turbo-ea-community-extensions-index" and idx["format_version"] == 1
    (entry,) = idx["extensions"]
    assert entry["key"] == "community-alice--cloud-principles"
    assert entry["tier"] == "data" and entry["publisher"] == "alice"
    assert entry["publisher_key"] is None and entry["core_min"] == "2.244.0"
    assert entry["capabilities"] == ["content"] and len(entry["summary"]) <= 160
    bundle = world[1] / "bundles" / entry["key"] / f"{entry['key']}-1.0.0.teax"
    data = bundle.read_bytes()
    assert entry["sha256"] == hashlib.sha256(data).hexdigest() and entry["size"] == len(data)
    check = teax_verify(bundle, world[2][1])
    assert check.returncode == 0, check.stderr
    assert idx["revoked"] == [] and idx["revoked_publishers"] == []


def test_one_minute_short_of_the_wait_is_not_enough(world):
    add_data(world, NOW - WAIT + timedelta(minutes=1))
    result = run(world)
    assert index(world)["extensions"] == []
    assert any("waiting" in n for n in result.notices)
    assert (
        "community-alice--cloud-principles 1.0.0: waiting (47 h of the 48 h since the last "
        "change on main)"
    ) in result.notices


def test_author_date_is_ignored_committer_date_counts(world):
    add_data(world, NOW - timedelta(hours=1), author_when=NOW - timedelta(days=30))
    run(world)
    assert index(world)["extensions"] == []


def test_revoked_extension_and_publisher_are_left_out_but_listed(world):
    add_data(world, NOW - WAIT * 2)
    add_data(world, NOW - WAIT * 2, login="mallory", uid=666, name="spam-pack")
    set_manifest(world[0] / "extensions/mallory/spam-pack", name="Spam pack")
    commit(world[0], NOW - WAIT * 2)
    (world[0] / "revoked.json").write_text(
        json.dumps(
            {
                "extensions": [
                    {
                        "key": "community-alice--cloud-principles",
                        "versions": ["1.0.0"],
                        "reason": "Broken rows.",
                        "revoked_at": "2026-12-14T10:00:00Z",
                    }
                ],
                "publishers": [
                    {
                        "publisher": "mallory",
                        "reason": "Spam.",
                        "revoked_at": "2026-12-14T10:00:00Z",
                    }
                ],
            }
        )
    )
    commit(world[0], NOW - timedelta(minutes=5))
    run(world)
    idx = index(world)
    assert idx["extensions"] == []
    assert idx["revoked"][0]["key"] == "community-alice--cloud-principles"
    assert idx["revoked_publishers"][0]["publisher"] == "mallory"


def test_revocation_removes_an_already_published_entry(world):
    add_data(world, NOW - WAIT)
    run(world)
    assert len(index(world)["extensions"]) == 1
    (world[0] / "revoked.json").write_text(
        json.dumps(
            {
                "extensions": [],
                "publishers": [
                    {
                        "publisher": "alice",
                        "reason": "Account compromised.",
                        "revoked_at": "2026-12-14T11:00:00Z",
                    }
                ],
            }
        )
    )
    commit(world[0], NOW)
    result = run(world)
    assert result.changed and index(world)["extensions"] == []


def add_code(world, when, author_keys, login="bob", uid=202):
    repo = world[0]
    write_publisher(repo, login, uid, author_keys[1])
    ext = make_code_extension(repo, login, author_keys[0])
    commit(repo, when)
    return ext


def test_missing_secret_publishes_code_and_revocations_but_skips_data(world):
    add_data(world, NOW - WAIT)
    author = keypair()
    ext = add_code(world, NOW - WAIT, author)
    result = run(world, signing=False)
    idx = index(world)
    keys = [e["key"] for e in idx["extensions"]]
    assert keys == ["local-bob--hello"]
    assert any("COMMUNITY_SIGNING_KEY" in n for n in result.notices)
    (entry,) = idx["extensions"]
    assert entry["tier"] == "code" and entry["publisher_key"] == author[1]
    published = world[1] / "bundles/local-bob--hello/local-bob--hello-1.0.0.teax"
    assert published.read_bytes() == (ext / "dist/local-bob--hello-1.0.0.teax").read_bytes()
    assert teax_verify(published, author[1]).returncode == 0


def test_code_bundle_is_never_rewritten(world):
    author = keypair()
    add_code(world, NOW - WAIT, author)
    target = world[1] / "bundles/local-bob--hello/local-bob--hello-1.0.0.teax"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"previously published bytes")
    result = run(world)
    assert result.errors == [] and any("immutable" in e for e in result.skipped)
    assert target.read_bytes() == b"previously published bytes"


def test_new_version_waits_and_previous_version_stays_listed(world):
    ext = add_data(world, NOW - WAIT * 2)
    run(world, now=NOW - WAIT)
    assert index(world)["extensions"][0]["version"] == "1.0.0"
    set_manifest(ext, version="1.1.0", description="More principles for cloud workloads.")
    (ext / "CHANGELOG.md").write_text("## [1.1.0] - 2026-12-14\n- more\n")
    commit(world[0], NOW - timedelta(hours=1))
    result = run(world)
    assert index(world)["extensions"][0]["version"] == "1.0.0"
    assert any("1.1.0: waiting" in n for n in result.notices)
    run(world, now=NOW + WAIT)
    assert index(world)["extensions"][0]["version"] == "1.1.0"


def test_first_listing_keeps_a_name_the_second_cannot_take(world):
    add_data(world, NOW - WAIT * 3)
    add_data(world, NOW - WAIT * 2, login="carol", uid=303)
    result = run(world)
    assert [e["key"] for e in index(world)["extensions"]] == ["community-alice--cloud-principles"]
    assert any("name already used" in n for n in result.notices)


def test_unchanged_index_is_not_rewritten(world):
    add_data(world, NOW - WAIT)
    run(world)
    before = (world[1] / "index.json").read_text()
    result = run(world, now=NOW + timedelta(hours=1))
    assert not result.changed and (world[1] / "index.json").read_text() == before


def test_data_bundle_already_published_is_kept_without_the_secret(world):
    add_data(world, NOW - WAIT)
    run(world)
    result = run(world, signing=False, now=NOW + timedelta(hours=1))
    assert not result.changed and len(index(world)["extensions"]) == 1


def test_a_listed_version_is_immutable_and_never_revalidated(world, monkeypatch):
    from community import publish as pub

    ext = add_data(world, NOW - WAIT * 2)
    run(world)
    payload = json.loads((ext / "content/principles.json").read_text())
    payload["Principles"][0]["title"] = "Changed without a new version"
    (ext / "content/principles.json").write_text(json.dumps(payload))
    commit(world[0], NOW - WAIT)
    before = (world[1] / "index.json").read_bytes()

    def never(*a, **k):
        raise AssertionError("a listed version must not be validated again")

    monkeypatch.setattr(pub, "validate_extension", never)
    result = run(world, now=NOW + timedelta(hours=1))
    assert result.errors == [] and result.skipped == [] and not result.changed
    assert (world[1] / "index.json").read_bytes() == before


def test_unlisted_bundle_on_dist_must_match_the_whole_signed_manifest(world):
    """A bundle an earlier run wrote but never listed is kept only if what this version
    builds to has the same signed manifest, not merely the same files map."""
    from community import publish as pub
    from community.extension import validate_extension

    ext = add_data(world, NOW - WAIT)
    priv = world[2][0]
    parsed, _ = validate_extension(ext, "alice", None)
    target = world[1] / "bundles" / parsed.key / f"{parsed.key}-1.0.0.teax"
    target.parent.mkdir(parents=True)
    other = set_manifest(ext, description="Another description, same files.")
    del other
    parsed_other, _ = validate_extension(ext, "alice", None)
    assert pub.pack_data_bundle(parsed_other, priv, target) == []
    set_manifest(ext, description=parsed.manifest["description"])
    result = run(world)
    assert any("different signed manifest" in s for s in result.skipped)
    assert index(world)["extensions"] == []


def test_invalid_revoked_json_publishes_nothing(world):
    add_data(world, NOW - WAIT)
    (world[0] / "revoked.json").write_text("{}")
    commit(world[0], NOW - WAIT)
    result = run(world)
    assert result.errors and not (world[1] / "index.json").exists()


def test_signing_key_must_match_the_recorded_public_key(world):
    add_data(world, NOW - WAIT)
    result = run(world, public=keypair()[1])
    assert any("does not match" in e for e in result.errors)


def test_invalid_extension_is_not_published(world):
    ext = add_data(world, NOW - WAIT)
    (ext / "LICENSE").unlink()
    commit(world[0], NOW - WAIT)
    run(world)
    assert index(world)["extensions"] == []


# --- failure handling: skip one extension, or fail the run and write nothing -------------


def test_one_extension_that_fails_to_build_is_skipped_and_the_others_publish(world, monkeypatch):
    from community import publish as pub

    add_data(world, NOW - WAIT)
    author = keypair()
    add_code(world, NOW - WAIT, author)
    real = pub._code_bundle

    def explode(ext, target, result):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(pub, "_code_bundle", explode)
    result = run(world)
    monkeypatch.setattr(pub, "_code_bundle", real)
    assert result.errors == [] and result.changed
    assert any("local-bob--hello" in s and "disk on fire" in s for s in result.skipped)
    assert [e["key"] for e in index(world)["extensions"]] == ["community-alice--cloud-principles"]


def test_validation_crash_in_one_extension_is_a_skip(world, monkeypatch):
    from community import publish as pub

    add_data(world, NOW - WAIT)
    add_data(world, NOW - WAIT, login="carol", uid=303, name="other")
    real = pub.validate_extension

    def flaky(ext_dir, login, *a, **k):
        if login == "carol":
            raise ValueError("unreadable")
        return real(ext_dir, login, *a, **k)

    monkeypatch.setattr(pub, "validate_extension", flaky)
    result = run(world)
    assert result.errors == []
    assert any(
        "community-carol--other" in s and "could not be checked" in s for s in result.skipped
    )
    assert [e["key"] for e in index(world)["extensions"]] == ["community-alice--cloud-principles"]


def test_unreadable_history_fails_the_run_and_writes_nothing(world):
    add_data(world, NOW - WAIT)
    shutil.rmtree(world[0] / ".git")
    result = run(world)
    assert any("history" in e for e in result.errors) and not result.changed
    # Phase 1 needs no history: it may write the (empty) revocation index; nothing else.
    assert [p.name for p in world[1].iterdir()] in ([], ["index.json"])
    assert not list(world[1].rglob("*.teax"))


def test_invalid_revocations_leave_the_previous_index_untouched(world):
    add_data(world, NOW - WAIT)
    run(world)
    before = (world[1] / "index.json").read_bytes()
    (world[0] / "revoked.json").write_text("{}")
    commit(world[0], NOW)
    result = run(world, now=NOW + timedelta(hours=1))
    assert result.errors and not result.changed
    assert (world[1] / "index.json").read_bytes() == before


def test_index_never_points_at_a_bundle_that_is_not_on_disk(world, monkeypatch):
    from community import publish as pub

    add_data(world, NOW - WAIT)

    real = pub.write_atomic

    def lose_bundles(path, data):
        if path.name != "index.json":
            return  # the bundle "write" silently loses the file
        real(path, data)

    monkeypatch.setattr(pub, "write_atomic", lose_bundles)
    result = run(world)
    assert any("not on disk" in e for e in result.errors)
    assert index(world)["extensions"] == []  # only phase 1's empty index was written


def test_writes_are_atomic_and_leave_no_temporary_files(world, monkeypatch):
    from community import publish as pub

    add_data(world, NOW - WAIT)
    author = keypair()
    add_code(world, NOW - WAIT, author)
    replaced = []
    real_replace = os.replace

    def spy(src, dst):
        replaced.append((Path(src).parent, Path(dst)))
        real_replace(src, dst)

    monkeypatch.setattr(pub.os, "replace", spy)
    run(world)
    names = [dst.name for _, dst in replaced]
    assert names[-1] == "index.json"  # the index goes last, after every bundle
    assert all(parent == dst.parent for parent, dst in replaced)  # same folder
    assert not [p for p in world[1].rglob("*") if p.name.endswith(".tmp")]


def test_failed_write_removes_its_temporary_file(tmp_path, monkeypatch):
    from community import publish as pub

    def boom(src, dst):
        raise OSError("no space")

    monkeypatch.setattr(pub.os, "replace", boom)
    with pytest.raises(OSError):
        pub.write_atomic(tmp_path / "index.json", b"{}")
    assert list(tmp_path.iterdir()) == []


def cli_publish(world, flag, env_key=True):
    from community import cli

    env_before = os.environ.get("COMMUNITY_SIGNING_KEY")
    if env_key:
        os.environ["COMMUNITY_SIGNING_KEY"] = world[2][0]
    try:
        return cli.main(
            [
                "publish",
                "--repo",
                str(world[0]),
                "--dist",
                str(world[1]),
                "--changed-flag",
                str(flag),
            ]
        )
    finally:
        os.environ.pop("COMMUNITY_SIGNING_KEY", None)
        if env_before is not None:
            os.environ["COMMUNITY_SIGNING_KEY"] = env_before


def test_cli_exit_code_and_changed_flag(world, tmp_path, monkeypatch, capsys):
    from community import cli
    from community import publish as pub

    monkeypatch.setattr(pub, "read_public_key_file", lambda path: None)
    monkeypatch.setattr(cli, "HttpPyPI", FakePyPI)
    add_data(world, NOW - WAIT * 2)
    flag = tmp_path / "changed"
    assert cli_publish(world, flag) == 0 and flag.read_text() == "true"
    assert cli_publish(world, flag) == 0 and flag.read_text() == "false"
    (world[0] / "revoked.json").write_text("{}")
    commit(world[0], NOW)
    assert cli_publish(world, flag) == 1 and flag.read_text() == "false"
    assert "::error::" in capsys.readouterr().out


# --- not stallable: phase 1 always gets out; phase 2 is bounded -----------------------------


def revoke(repo, extensions=(), publishers=()):
    (repo / "revoked.json").write_text(
        json.dumps({"extensions": list(extensions), "publishers": list(publishers)})
    )
    commit(repo, NOW - timedelta(minutes=5))


def rev(key, versions=None):
    return {
        "key": key,
        "versions": versions,
        "reason": "Bad.",
        "revoked_at": "2026-12-14T10:00:00Z",
    }


def test_revocations_only_phase_validates_nothing_and_removes_the_entry(world, monkeypatch):
    from community import publish as pub

    add_data(world, NOW - WAIT * 2)
    run(world)
    add_data(world, NOW - WAIT, login="carol", uid=303, name="other")  # a new candidate
    revoke(world[0], [rev("community-alice--cloud-principles")])

    def never(*a, **k):
        raise AssertionError("phase 1 never validates")

    monkeypatch.setattr(pub, "validate_extension", never)
    monkeypatch.setattr(pub, "last_change", never)
    repo, dist, (priv, _pub) = world
    result = publish(
        repo,
        dist,
        NOW,
        signing_key=None,
        public_key=None,
        package_index=None,
        revocations_only=True,
    )
    assert result.errors == [] and result.changed
    idx = index(world)
    assert idx["extensions"] == []
    assert [r["key"] for r in idx["revoked"]] == ["community-alice--cloud-principles"]


def test_revocation_is_written_even_when_no_candidate_can_be_processed(world):
    add_data(world, NOW - WAIT * 2)
    run(world)
    add_data(world, NOW - WAIT, login="carol", uid=303, name="other")
    revoke(world[0], [rev("community-alice--cloud-principles", ["1.0.0"])])
    result = run(world, budget=0)  # no time at all for new versions
    assert any("time budget spent" in n for n in result.notices)
    assert index(world)["extensions"] == [] and index(world)["revoked"]


def test_budget_takes_oldest_first_and_defers_the_rest(world):
    add_data(world, NOW - WAIT * 3, login="alice", uid=101, name="first")
    ext = add_data(world, NOW - WAIT * 2, login="bob", uid=202, name="second")
    set_manifest(ext, name="Second principles")
    commit(world[0], NOW - WAIT * 2)
    ticks = iter([0, 0, 1000, 1000, 1000])
    result = run(world, budget=10, clock=lambda: next(ticks))
    assert [e["key"] for e in index(world)["extensions"]] == ["community-alice--first"]
    assert any(
        "1 new version(s) wait" in n and "community-bob--second" in n for n in result.notices
    )


def test_revoked_publisher_and_key_are_skipped_before_validation(world, monkeypatch):
    from community import publish as pub

    add_data(world, NOW - WAIT, login="alice", uid=101)
    add_data(world, NOW - WAIT, login="mallory", uid=404, name="spam")
    revoke(
        world[0],
        [rev("community-alice--cloud-principles")],
        [{"publisher": "mallory", "reason": "Spam.", "revoked_at": "2026-12-14T10:00:00Z"}],
    )
    seen = []
    real = pub.validate_extension

    def spy(path, login, *a, **k):
        seen.append(login)
        return real(path, login, *a, **k)

    monkeypatch.setattr(pub, "validate_extension", spy)
    run(world)
    assert seen == [] and index(world)["extensions"] == []


def test_publisher_record_of_a_revoked_account_under_a_new_login_is_skipped(world):
    add_data(world, NOW - WAIT, login="mallory2", uid=404, name="spam")
    revoke(
        world[0],
        publishers=[
            {
                "publisher": "mallory",
                "github_id": 404,
                "reason": "Spam.",
                "revoked_at": "2026-12-14T10:00:00Z",
            }
        ],
    )
    run(world)
    idx = index(world)
    assert idx["extensions"] == []
    assert idx["revoked_publishers"] == [
        {"publisher": "mallory", "reason": "Spam.", "revoked_at": "2026-12-14T10:00:00Z"}
    ]  # the index keeps the contract's shape: no github_id


def test_full_index_keeps_listed_entries_and_refuses_new_ones_loudly(world, monkeypatch):
    from community import publish as pub

    add_data(world, NOW - WAIT * 2, login="zed", uid=909, name="zzz")
    run(world)
    monkeypatch.setattr(pub, "MAX_INDEX_ENTRIES", 1)
    add_data(world, NOW - WAIT, login="alice", uid=101, name="aaa")  # sorts before zzz
    result = run(world)
    assert [e["key"] for e in index(world)["extensions"]] == ["community-zed--zzz"]
    assert any("index is full" in s for s in result.skipped)


def test_data_bundle_over_cores_catalogue_cap_is_not_listed(world, monkeypatch):
    from community import publish as pub

    add_data(world, NOW - WAIT)
    monkeypatch.setattr(pub, "MAX_DATA_BUNDLE_BYTES", 100)
    result = run(world)
    assert index(world)["extensions"] == []
    assert any("at most 100 bytes" in s for s in result.skipped)
    assert not list(world[1].rglob("*.teax"))


# --- the wait: 48 hours for a first version, 24 for an update that does not widen it --------

DATA_KEY = "community-alice--cloud-principles"
CODE_KEY = "local-bob--hello"
HELD = "h of the 48 h since the last change on main; "
METAMODEL = {
    "field_sections": [
        {
            "card_type": "Application",
            "section": "Cloud",
            "fields": [{"key": "comm_cloud_note", "label": "Cloud note", "type": "text"}],
        }
    ]
}


def merge_update(world, ext, private=None, **changes):
    """Merge version 1.1.0 of ``ext`` at MERGED, signed again when ``private`` is given."""
    set_manifest(ext, version="1.1.0", **changes)
    (ext / "CHANGELOG.md").write_text("## [1.1.0] - 2026-12-15\n- more\n")
    if private is not None:
        sign_code_extension(ext, private, wheels=dict([own_wheel(ext)]))
    commit(world[0], MERGED)


def listed_version(world):
    (entry,) = index(world)["extensions"]
    return entry["version"]


def assert_waits(world, key, hours, reason=None):
    """1.1.0 is held an hour before ``hours``, with 1.0.0 still listed, and published at it."""
    held = run(world, now=MERGED + timedelta(hours=hours - 1))
    because = f"; {reason}" if reason else ""
    assert (
        f"{key} 1.1.0: waiting ({hours - 1} h of the {hours} h since the last change on main"
        f"{because})"
    ) in held.notices
    assert listed_version(world) == "1.0.0"
    done = run(world, now=MERGED + timedelta(hours=hours))
    assert not any("waiting" in n for n in done.notices)
    assert listed_version(world) == "1.1.0", done


def test_first_version_waits_48_hours(world):
    add_data(world, MERGED)
    held = run(world, now=MERGED + 47 * HOUR)
    assert index(world)["extensions"] == [] and any("waiting (47 h" in n for n in held.notices)
    run(world, now=MERGED + WAIT)
    assert listed_version(world) == "1.0.0"


def test_data_update_waits_24_hours(world):
    ext = add_data(world, NOW - WAIT)
    run(world)
    merge_update(world, ext)
    assert_waits(world, DATA_KEY, 24)


def test_one_second_short_of_the_update_wait_is_not_enough(world):
    ext = add_data(world, NOW - WAIT)
    run(world)
    merge_update(world, ext)
    run(world, now=MERGED + UPDATE_WAIT - timedelta(seconds=1))
    assert listed_version(world) == "1.0.0"


def test_code_update_with_the_listed_key_waits_24_hours(world):
    author = keypair()
    ext = add_code(world, NOW - WAIT, author)
    run(world)
    merge_update(world, ext, author[0])
    assert_waits(world, CODE_KEY, 24)


def test_data_update_of_a_publisher_with_a_code_key_waits_24_hours(world):
    """The community key signs a data bundle, so the publisher's own key does not matter."""
    ext = add_data(world, NOW - WAIT)
    run(world)
    write_publisher(world[0], "alice", 101, keypair()[1])
    merge_update(world, ext)
    assert_waits(world, DATA_KEY, 24)


def test_update_that_adds_a_capability_waits_48_hours(world):
    ext = add_data(world, NOW - WAIT)
    run(world)
    merge_update(world, ext, capabilities=["content", "metamodel"], metamodel=METAMODEL)
    assert_waits(world, DATA_KEY, 48, "this update adds a capability")


def test_update_that_removes_a_capability_waits_24_hours(world):
    ext = add_data(world, NOW - WAIT)
    set_manifest(ext, capabilities=["content", "metamodel"], metamodel=METAMODEL)
    commit(world[0], NOW - WAIT)
    run(world)
    assert index(world)["extensions"][0]["capabilities"] == ["content", "metamodel"]
    merge_update(world, ext, capabilities=["content"], metamodel=None)
    assert_waits(world, DATA_KEY, 24)


def test_update_signed_with_another_key_waits_48_hours(world):
    ext = add_code(world, NOW - WAIT, keypair())
    run(world)
    other = keypair()
    write_publisher(world[0], "bob", 202, other[1])
    merge_update(world, ext, other[0])
    assert_waits(world, CODE_KEY, 48, "the signing key differs from the listed one")
    assert index(world)["extensions"][0]["publisher_key"] == other[1]


def test_update_whose_publisher_record_lost_its_key_waits_48_hours(world):
    author = keypair()
    ext = add_code(world, NOW - WAIT, author)
    run(world)
    write_publisher(world[0], "bob", 202, None)
    merge_update(world, ext, author[0])
    result = run(world, now=MERGED + UPDATE_WAIT)
    assert any(
        f"24 {HELD}the signing key differs from the listed one)" in n for n in result.notices
    )
    assert listed_version(world) == "1.0.0"


def test_update_with_unreadable_capabilities_waits_48_hours(world):
    ext = add_data(world, NOW - WAIT)
    run(world)
    merge_update(world, ext, capabilities="content")
    result = run(world, now=MERGED + UPDATE_WAIT)
    assert any(
        f"24 {HELD}the capabilities of this update cannot be compared)" in n for n in result.notices
    )
    assert listed_version(world) == "1.0.0"


def test_new_version_after_a_revocation_waits_like_a_first_version(world):
    ext = add_data(world, NOW - WAIT)
    run(world)
    revoke(world[0], [rev(DATA_KEY, ["1.0.0"])])
    merge_update(world, ext)
    result = run(world, now=MERGED + 47 * HOUR)
    assert index(world)["extensions"] == []
    assert (
        f"{DATA_KEY} 1.1.0: waiting (47 h of the 48 h since the last change on main)"
        in result.notices
    )
    run(world, now=MERGED + WAIT)
    assert listed_version(world) == "1.1.0"


def declared(capabilities, listed, key=CODE_KEY, signer="k1", revoked=()):
    data = {"revoked": [rev(k, ["0.9.0"]) for k in revoked], "revoked_publishers": []}
    return _declared_reason(
        listed,
        key,
        {"capabilities": capabilities},
        Publisher("bob", 202, signer),
        _Revoked(data, set(), set()),
    )


def test_declared_reason_compares_with_the_listed_entry():
    listed = {"capabilities": ["frontend", "backend"], "publisher_key": "k1"}
    differs = "the signing key differs from the listed one"
    assert declared(["frontend"], listed) == ""
    assert declared(["frontend", "content"], listed) == "this update adds a capability"
    assert declared(["frontend"], listed, signer="k2") == differs
    assert declared(["frontend"], listed, signer=None) == differs
    assert declared(["frontend"], {"capabilities": ["frontend"]}) == differs
    assert declared(["frontend"], listed, revoked=["local-bob--other"]) == ""
    # The order of the reasons: a revocation, then the capabilities, then the key.
    assert "revoked" in declared(["content"], listed, signer="k2", revoked=[CODE_KEY])
    assert "capability" in declared(["content"], listed, signer="k2")
    # A data entry records no key; a missing one reads like null, any other value does not.
    data = {"capabilities": ["content"]}
    assert declared(["content"], data, DATA_KEY, None) == ""
    assert declared(["content"], {**data, "publisher_key": None}, DATA_KEY, None) == ""
    assert declared(["content"], {**data, "publisher_key": ""}, DATA_KEY, None) == differs


@pytest.mark.parametrize("listed_key", [{}, {"publisher_key": None}])
def test_author_signed_update_without_any_key_gets_the_long_wait(listed_key):
    listed = {"capabilities": ["frontend"], **listed_key}
    assert declared(["frontend"], listed, signer=None) == "there is no signing key to compare"


@pytest.mark.parametrize("bad", [None, "frontend", {"frontend": 1}, [], ["frontend", 1], [None]])
def test_unclear_capabilities_get_the_long_wait(bad):
    listed = {"capabilities": ["frontend"], "publisher_key": "k1"}
    assert declared(bad, listed) != ""
    assert declared(["frontend"], {**listed, "capabilities": bad}) != ""


# --- the wait: what the listed bundle on dist says ----------------------------------------------

READ, WRITE = "core.cards.read", "core.cards.write"
CHANGED_PINS = "this update changes the backend dependencies"
NOT_COMPARABLE = "the listed version cannot be compared"


def list_code(world, pins=None, **changes):
    """Publish 1.0.0 of an author-signed extension; returns its folder and private key."""
    author = keypair()
    write_publisher(world[0], "bob", 202, author[1])
    ext = make_code_extension(world[0], "bob", author[0], sign=False)
    set_manifest(ext, **changes)
    write_pins(ext, pins)
    sign_code_extension(ext, author[0], wheels=dict([own_wheel(ext)]))
    commit(world[0], NOW - WAIT)
    run(world)
    assert listed_version(world) == "1.0.0"
    return ext, author[0]


def write_pins(ext, pins):
    path = ext / "backend/requirements.txt"
    path.unlink(missing_ok=True)
    if pins is not None:
        path.write_text(pins)


@pytest.mark.parametrize(
    "before, after, hours",
    [
        (None, [READ], 48),
        ([READ], [READ, WRITE], 48),
        ([READ], [WRITE], 48),
        ([READ, WRITE], [WRITE, READ], 24),
        ([READ, WRITE], [READ], 24),
        ([READ], None, 24),
        (None, [], 24),
    ],
)
def test_update_that_adds_a_grant_waits_48_hours(world, before, after, hours):
    ext, private = list_code(world, grants=before)
    merge_update(world, ext, private, grants=after)
    assert_waits(world, CODE_KEY, hours, "this update adds a grant" if hours == 48 else None)


@pytest.mark.parametrize("bad", ["core.cards.read", {READ: 1}, [READ, 1], [None], False, 0, ""])
def test_grants_that_are_not_strings_get_the_long_wait(world, bad):
    ext, _private = list_code(world, grants=[READ])
    (entry,) = index(world)["extensions"]
    assert _bundle_reason(entry, {"grants": [READ]}, ext, world[1]) == ""
    assert _bundle_reason(entry, {"grants": None}, ext, world[1]) == ""
    reason = _bundle_reason(entry, {"grants": bad}, ext, world[1])
    assert reason == "the grants of this update cannot be compared"
    relist(world, lambda members: edit_manifest(members, grants=bad))
    (entry,) = index(world)["extensions"]
    assert _bundle_reason(entry, {}, ext, world[1]) == NOT_COMPARABLE


@pytest.mark.parametrize(
    "before, after, hours",
    [
        (None, "# none\n", 48),
        ("# none\n", "# still none\n", 48),
        ("# none\n", None, 48),
        ("# none\n", "# none\n", 24),
        (None, None, 24),
    ],
)
def test_update_that_changes_the_dependency_pins_waits_48_hours(world, before, after, hours):
    ext, private = list_code(world, pins=before)
    write_pins(ext, after)
    merge_update(world, ext, private)
    assert_waits(world, CODE_KEY, hours, CHANGED_PINS if hours == 48 else None)


def test_dependency_pins_that_are_not_a_regular_file_get_the_long_wait(world):
    ext, _private = list_code(world)
    (entry,) = index(world)["extensions"]
    (ext / "backend/requirements.txt").symlink_to("missing.txt")
    assert _bundle_reason(entry, {}, ext, world[1]) == NOT_COMPARABLE


def listed_bundle(world):
    (entry,) = index(world)["extensions"]
    return world[1] / "bundles" / entry["key"] / f"{entry['key']}-{entry['version']}.teax"


def relist(world, change):
    """Rewrite the listed bundle (``change`` returns its members, or raw bytes) and record its
    new hash, so that phase 1 keeps the entry."""
    path = listed_bundle(world)
    changed = change(bundle_members(path))
    if isinstance(changed, bytes):
        path.write_bytes(changed)
    else:
        write_zip(path, list(changed.items()))
    idx = index(world)
    data = path.read_bytes()
    idx["extensions"][0].update(sha256=hashlib.sha256(data).hexdigest(), size=len(data))
    (world[1] / "index.json").write_text(json.dumps(idx))


def edit_manifest(members, **changes):
    manifest = {**json.loads(members["manifest.json"]), **changes}
    return {**members, "manifest.json": json.dumps(manifest).encode()}


def damaged_member(members):
    """A bundle whose directory is sound and whose compressed manifest is not."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", members["manifest.json"])
    data = bytearray(buf.getvalue())
    data[30 + len("manifest.json")] = 0xFF  # the first byte of the deflate stream
    return bytes(data)


@pytest.mark.parametrize(
    "change",
    [
        lambda m: b"not an archive",
        lambda m: b"#!/bin/sh\n" + listed_archive(m),
        damaged_member,
        lambda m: {n: d for n, d in m.items() if n != "manifest.json"},
        lambda m: {**m, "manifest.json": b"{"},
        lambda m: {**m, "manifest.json": b'{"files": {}, "n": ' + b"9" * 5000 + b"}"},
        lambda m: {**m, "manifest.json": b"[]"},
        lambda m: edit_manifest(m, key="local-bob--other"),
        lambda m: edit_manifest(m, version="0.9.0"),
        lambda m: edit_manifest(m, files=None),
    ],
    ids=[
        "not-a-zip",
        "polyglot",
        "damaged-member",
        "no-manifest",
        "bad-json",
        "huge-number",
        "not-an-object",
        "other-key",
        "other-version",
        "no-files-map",
    ],
)
def test_update_of_a_listed_bundle_that_cannot_be_read_waits_48_hours(world, change):
    ext, private = list_code(world)
    relist(world, change)
    merge_update(world, ext, private)
    add_data(world, NOW - WAIT)  # another candidate, which must still be published
    result = run(world, now=MERGED + UPDATE_WAIT)
    assert any(
        f"{CODE_KEY} 1.1.0: waiting (24 {HELD}{NOT_COMPARABLE})" in n for n in result.notices
    )
    assert result.errors == [] and result.skipped == []
    assert {e["key"]: e["version"] for e in index(world)["extensions"]} == {
        CODE_KEY: "1.0.0",
        DATA_KEY: "1.0.0",
    }
    run(world, now=MERGED + WAIT)
    assert {e["key"]: e["version"] for e in index(world)["extensions"]}[CODE_KEY] == "1.1.0"


def listed_archive(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


@pytest.mark.parametrize("damage", [Path.unlink, lambda p: p.write_bytes(b"other bytes")])
def test_missing_or_changed_listed_bundle_never_gives_the_short_wait(world, damage):
    """Phase 1 drops such an entry, so the update waits as a first version; the comparison
    refuses it as well, should the file go between the two."""
    ext, private = list_code(world)
    (entry,) = index(world)["extensions"]
    merge_update(world, ext, private)
    add_data(world, NOW - WAIT)
    damage(listed_bundle(world))
    assert _bundle_reason(entry, {}, ext, world[1]) == NOT_COMPARABLE
    result = run(world, now=MERGED + UPDATE_WAIT)
    assert (
        f"{CODE_KEY} 1.1.0: waiting (24 h of the 48 h since the last change on main)"
        in result.notices
    )
    assert result.errors == []
    assert result.skipped == [
        f"{CODE_KEY}: listed bundle missing or changed on dist; entry dropped"
    ]
    assert [e["key"] for e in index(world)["extensions"]] == [DATA_KEY]


def test_listed_bundle_changed_after_phase_1_is_refused_by_its_hash(world):
    """A readable bundle with other bytes than the entry records is no reference."""
    ext, _private = list_code(world)
    (entry,) = index(world)["extensions"]
    assert _bundle_reason(entry, {}, ext, world[1]) == ""
    assert _bundle_reason({**entry, "sha256": "0" * 64}, {}, ext, world[1]) == NOT_COMPARABLE


@pytest.mark.parametrize("version", ["1.1.0", "0.9.0"])
def test_update_of_an_extension_with_a_revoked_version_waits_48_hours(world, version):
    """1.0.0 is listed; a version that was still waiting, or an older one, was revoked."""
    ext = add_data(world, NOW - WAIT)
    run(world)
    revoke(world[0], [rev(DATA_KEY, [version])])
    merge_update(world, ext)
    set_manifest(ext, version="1.1.1")
    (ext / "CHANGELOG.md").write_text("## [1.1.1] - 2026-12-15\n- repaired\n")
    commit(world[0], MERGED)
    held = run(world, now=MERGED + 47 * HOUR)
    assert (
        f"{DATA_KEY} 1.1.1: waiting (47 {HELD}a version of this extension was revoked)"
        in held.notices
    )
    assert listed_version(world) == "1.0.0"
    run(world, now=MERGED + WAIT)
    assert listed_version(world) == "1.1.1"


@pytest.mark.parametrize("what", ["capability", "grant"])
def test_an_update_is_compared_with_the_listed_version_not_the_previous_one(world, what):
    if what == "grant":
        ext, private = list_code(world, grants=[READ])
        added = {"grants": [READ, WRITE]}
        key = CODE_KEY
    else:
        ext, private, key = add_data(world, NOW - WAIT), None, DATA_KEY
        run(world)
        added = {"capabilities": ["content", "metamodel"], "metamodel": METAMODEL}
    merge_update(world, ext, private, **added)
    run(world, now=MERGED + 20 * HOUR)
    assert listed_version(world) == "1.0.0"
    second = MERGED + 20 * HOUR  # 1.2.0 is merged while 1.1.0 waits, and keeps the addition
    set_manifest(ext, version="1.2.0")
    (ext / "CHANGELOG.md").write_text("## [1.2.0] - 2026-12-16\n- more\n")
    if private is not None:
        sign_code_extension(ext, private, wheels=dict([own_wheel(ext)]))
    commit(world[0], second)
    held = run(world, now=second + 47 * HOUR)
    assert f"{key} 1.2.0: waiting (47 {HELD}this update adds a {what})" in held.notices
    assert listed_version(world) == "1.0.0"
    run(world, now=second + WAIT)
    assert listed_version(world) == "1.2.0"


def test_the_listed_bundle_is_read_only_when_it_can_decide(world, monkeypatch):
    from community import publish as pub

    ext, _private = list_code(world)
    merge_update(world, ext, capabilities=["backend", "content", "frontend", "metamodel"])
    reads = []
    monkeypatch.setattr(pub, "read_zip", lambda *a, **k: reads.append(a) or ({}, ["no"]))
    run(world, now=MERGED + UPDATE_WAIT)  # the capability alone decides
    set_manifest(ext, capabilities=["backend", "frontend", "metamodel"])
    commit(world[0], MERGED)
    run(world, now=MERGED + WAIT)  # the long wait is over
    assert reads == []
    run(world, now=MERGED + UPDATE_WAIT)
    assert len(reads) == 1
