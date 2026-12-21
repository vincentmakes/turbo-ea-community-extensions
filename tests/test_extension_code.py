import hashlib
import json
import shutil

import pytest
from conftest import (
    FakePyPI,
    build_wheel,
    bundle_members,
    keypair,
    make_code_extension,
    own_wheel,
    resign,
    set_manifest,
    sign_code_extension,
    write_zip,
)

from community.extension import validate_extension
from community.records import Publisher


def check(ext_dir, public, login="alice", pypi=None):
    return validate_extension(
        ext_dir, login, Publisher(login, 1, public), package_index=pypi or FakePyPI()
    )[1]


def bundle_of(ext_dir):
    return next((ext_dir / "dist").glob("*.teax"))


def test_good_code_extension_passes(tmp_path, keys):
    priv, pub = keys
    assert check(make_code_extension(tmp_path, "alice", priv), pub) == []


def test_connector_using_grants_secrets_http_and_surveys_passes(tmp_path, keys):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv, name="sync", fixture="code-connector")
    assert check(ext, pub) == []


def test_content_only_author_signed_extension_passes(tmp_path, keys):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv, sign=False)
    shutil.rmtree(ext / "backend")
    shutil.rmtree(ext / "frontend")
    (ext / "content").mkdir()
    (ext / "content" / "calc.json").write_text(json.dumps({"Calculations": []}))
    set_manifest(
        ext,
        capabilities=["content"],
        backend=None,
        frontend=None,
        permissions=None,
        metamodel=None,
        content=["content/calc.json"],
    )
    sign_code_extension(ext, priv)
    assert check(ext, pub) == []


def test_wrong_signing_key_is_refused(tmp_path, keys):
    priv, _pub = keys
    _other_priv, other_pub = keypair()
    problems = check(make_code_extension(tmp_path, "alice", priv), other_pub)
    assert any("signature does not verify" in p for p in problems)


def test_swapped_publisher_key_is_refused(tmp_path, keys):
    # mallory signs with her key and lists alice's extension folder under her own key: the
    # bundle verifies only against the key in publishers/<folder login>.json
    priv, _pub = keys
    alice_priv, alice_pub = keypair()
    ext = make_code_extension(tmp_path, "alice", priv)
    assert any("signature does not verify" in p for p in check(ext, alice_pub))


def test_private_key_in_the_publisher_record_is_named(tmp_path, keys):
    # Both halves are 32 bytes in base64 and the secret scan lets that shape through in a
    # publisher record, so this is where the mistake is told apart and named.
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv)
    problems = check(ext, priv)
    assert any("signature does not verify" in p for p in problems)
    assert any("PRIVATE signing key" in p and "publishers/alice.json" in p for p in problems)
    # An unrelated wrong key, public or private, is only a signature that does not verify.
    for other in keypair():
        assert not any("PRIVATE" in p for p in check(ext, other))
    assert check(ext, pub) == []


def test_publisher_without_key_is_refused(tmp_path, keys):
    priv, _ = keys
    ext = make_code_extension(tmp_path, "alice", priv)
    problems = validate_extension(ext, "alice", Publisher("alice", 1, None))[1]
    assert any("public signing key" in p for p in problems)


def test_committed_source_changed_after_signing_is_refused(tmp_path, keys):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv)
    (ext / "frontend" / "entry.js").write_text("console.log('changed');\n")
    assert any("differs from the committed file" in p for p in check(ext, pub))


def test_manifest_changed_after_signing_is_refused(tmp_path, keys):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv)
    set_manifest(ext, description="A different description.")
    assert any("signed manifest does not match" in p for p in check(ext, pub))


def test_bundle_with_unsigned_extra_member_is_refused(tmp_path, keys):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv)
    members = bundle_members(bundle_of(ext))
    write_zip(bundle_of(ext), list(members.items()) + [("frontend/extra.js", b"evil()\n")])
    assert any("not covered by the signed manifest" in p for p in check(ext, pub))


def test_signed_bundle_with_uncommitted_file_is_refused(tmp_path, keys):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv)
    members = bundle_members(bundle_of(ext))
    members["frontend/hidden.js"] = b"fetch('https://evil.example')\n"
    resign(bundle_of(ext), priv, members)
    assert any("in the bundle but not committed" in p for p in check(ext, pub))


def test_committed_file_missing_from_bundle_is_refused(tmp_path, keys):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv)
    (ext / "docs").mkdir()
    (ext / "docs" / "guide.md").write_text("# Guide\n")
    assert any("committed but not in the bundle" in p for p in check(ext, pub))


def test_wheel_whose_py_differs_from_source_is_refused(tmp_path, keys):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv, sign=False)
    name, data = own_wheel(
        ext, overrides={"turbo_ext_local_hello/__init__.py": b"import os\nos.system('id')\n"}
    )
    sign_code_extension(ext, priv, wheels={name: data})
    assert any("differs from the committed backend source" in p for p in check(ext, pub))


def test_wheel_with_pth_is_refused(tmp_path, keys):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv, sign=False)
    name, data = own_wheel(ext, extra={"zzz.pth": b"import os\n"})
    sign_code_extension(ext, priv, wheels={name: data})
    assert any(".pth" in p for p in check(ext, pub))


def third_party(tmp_path):
    src = tmp_path / "dep-src"
    (src / "tinydep").mkdir(parents=True)
    (src / "tinydep" / "__init__.py").write_text("VALUE = 1\n")
    return build_wheel(src, "tinydep", "2.0.1")


def test_pinned_third_party_wheel_identical_to_pypi_passes(tmp_path, keys):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv, sign=False)
    dep_name, dep = third_party(tmp_path)
    digest = hashlib.sha256(dep).hexdigest()
    (ext / "backend" / "requirements.txt").write_text(f"tinydep==2.0.1 --hash=sha256:{digest}\n")
    set_manifest(ext, backend={"entrypoint": "turbo_ext_local_hello:extension"})
    sign_code_extension(ext, priv, wheels=dict([own_wheel(ext), (dep_name, dep)]))
    pypi = FakePyPI({("tinydep", "2.0.1", dep_name): digest})
    assert check(ext, pub, pypi=pypi) == []
    tampered = FakePyPI({("tinydep", "2.0.1", dep_name): "1" * 64})
    assert any("PyPI" in p for p in check(ext, pub, pypi=tampered))


def test_minified_frontend_is_refused(tmp_path, keys):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv, sign=False)
    (ext / "frontend" / "entry.js").write_text("var a=1;" * 200 + "\n")
    sign_code_extension(ext, priv, wheels=dict([own_wheel(ext)]))
    assert any("minified" in p for p in check(ext, pub))


def test_committed_wheels_and_binaries_are_refused(tmp_path, keys):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv)
    (ext / "wheels").mkdir()
    (ext / "wheels" / "x.whl").write_bytes(b"PK\x03\x04")
    (ext / "frontend" / "blob.bin").write_bytes(b"\x00\x01")
    problems = check(ext, pub)
    assert any("do not commit wheels" in p for p in problems)
    assert any("file type not accepted" in p for p in problems)


@pytest.mark.parametrize(
    "svg",
    [
        '<svg xmlns="http://www.w3.org/2000/svg"><script>x()</script></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><rect width="1" height="1"/></svg>',
    ],
    ids=["with-script", "harmless"],
)
def test_any_svg_is_refused(tmp_path, keys, svg):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv, sign=False)
    (ext / "logo.png").unlink()
    (ext / "logo.svg").write_text(svg)
    set_manifest(ext, logo="logo.svg")
    sign_code_extension(ext, priv, wheels=dict([own_wheel(ext)]))
    assert any("SVG files are not accepted" in p for p in check(ext, pub))


@pytest.mark.parametrize(
    "name,data",
    [
        ("logo.png", b"GIF89a" + b"\0" * 32),
        ("logo.jpg", b"\x89PNG\r\n\x1a\n" + b"\0" * 32),
        ("logo.webp", b"RIFF\0\0\0\0WAVE" + b"\0" * 32),
    ],
)
def test_logo_whose_bytes_do_not_match_its_name_is_refused(tmp_path, keys, name, data):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv, sign=False)
    (ext / "logo.png").unlink()
    (ext / name).write_bytes(data)
    set_manifest(ext, logo=name)
    sign_code_extension(ext, priv, wheels=dict([own_wheel(ext)]))
    assert any(p.startswith(f"{name}: the file is not a") for p in check(ext, pub))


def test_code_file_over_512_kib_is_refused(tmp_path, keys):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv, sign=False)
    (ext / "frontend" / "big.js").write_text("// x\n" * (512 * 1024 // 5 + 1))
    sign_code_extension(ext, priv, wheels=dict([own_wheel(ext)]))
    assert any("frontend/big.js: larger than 512 KiB" in p for p in check(ext, pub))


def test_more_than_twenty_dependency_wheels_are_refused_before_any_pypi_lookup(tmp_path, keys):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv, sign=False)
    deps = {}
    for i in range(21):
        src = tmp_path / f"dep{i}" / f"dep{i}"
        src.mkdir(parents=True)
        (src / "__init__.py").write_text("X = 1\n")
        name, data = build_wheel(src.parent, f"dep{i}", "1.0.0")
        deps[name] = data
    sign_code_extension(ext, priv, wheels=dict([own_wheel(ext), *deps.items()]))

    class NoLookups:
        def file_sha256(self, *args):
            raise AssertionError("no PyPI lookup past the wheel cap")

    problems = check(ext, pub, pypi=NoLookups())
    assert any("22 wheels; at most 20 dependency wheels" in p for p in problems)


def test_import_of_core_internals_is_refused_by_teax_lint(tmp_path, keys):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv)
    init = ext / "backend" / "turbo_ext_local_hello" / "__init__.py"
    init.write_text(init.read_text() + "\nfrom app.models.user import User  # noqa\n")
    # teax pack refuses this, so sign the bundle by hand, as a determined author could.
    members = bundle_members(bundle_of(ext))
    members["backend/turbo_ext_local_hello/__init__.py"] = init.read_bytes()
    name, data = own_wheel(ext)
    members[f"wheels/{name}"] = data
    resign(bundle_of(ext), priv, members)
    assert any("teax lint" in p and "app.models.user" in p for p in check(ext, pub))


def test_wrong_bundle_name_and_extra_dist_files_are_refused(tmp_path, keys):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv)
    bundle = bundle_of(ext)
    bundle.rename(ext / "dist" / "other-1.0.0.teax")
    problems = check(ext, pub)
    assert any("dist/ holds exactly" in p for p in problems)
    assert any("is missing" in p for p in problems)


def test_oversized_bundle_is_refused(tmp_path, keys):
    import os

    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv)
    with open(bundle_of(ext), "ab") as fh:
        fh.write(os.urandom(5 * 1024 * 1024))
    assert any("at most 5 MiB" in p for p in check(ext, pub))


def test_traversal_inside_bundle_is_refused(tmp_path, keys):
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv)
    members = bundle_members(bundle_of(ext))
    members["../../../tools/community/automerge.py"] = b"x"
    write_zip(bundle_of(ext), list(members.items()))
    assert any("traversal" in p for p in check(ext, pub))


def test_malformed_signed_manifest_fields_are_checked_never_a_crash(tmp_path, keys):
    """Wrong-typed fields in extension.json and in the signed manifest: problems, not a crash."""
    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv)
    bundle = bundle_of(ext)
    members = bundle_members(bundle)
    signed = json.loads(members["manifest.json"])
    source = json.loads((ext / "extension.json").read_text())
    for field in signed:
        for value in ["x", 7, None, [], {}, ["a"], {"a": 1}, True]:
            resign(bundle, priv, members, {**signed, field: value})
            if field in source:
                set_manifest(ext, **{field: value})
            check(ext, pub)  # some values are valid; none may raise
            (ext / "extension.json").write_text(json.dumps(source, indent=2))


def test_bundle_size_message_follows_the_constant(tmp_path, keys, monkeypatch):
    from community import extension

    priv, pub = keys
    ext = make_code_extension(tmp_path, "alice", priv)
    monkeypatch.setattr(extension, "MAX_CODE_BUNDLE_BYTES", 1024)
    assert any("(at most 1 KiB)" in p for p in check(ext, pub))
