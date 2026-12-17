import json
import os
import shutil
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import (
    NOW,
    FakePyPI,
    keypair,
    make_code_extension,
    make_data_extension,
    set_manifest,
    write_publisher,
)

from community.publish import publish
from community.teaxlib import TEAX_PATH

WAIT = timedelta(hours=48)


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
    import hashlib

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
