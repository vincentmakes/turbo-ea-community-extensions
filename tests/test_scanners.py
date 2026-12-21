"""The submission scanners' rule sets: genuinely dangerous code fails, ordinary SDK use passes.

Runs Bandit and Semgrep (installed from requirements-scan.txt, as in CI) with exactly the
settings of tools/scanners/scan-submission.sh. Skipped where they are not installed.
"""

import base64
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
from conftest import keypair

from community.limits import PUBLISHER_RE
from community.records import public_key_problem

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = (ROOT / "tools" / "scanners" / "scan-submission.sh").read_text()
BANDIT_TESTS = re.search(r'^BANDIT_TESTS="([^"]+)"', SCRIPT, re.M).group(1)
CONNECTOR = ROOT / "tests" / "fixtures" / "code-connector"
HELLO = ROOT / "tests" / "fixtures" / "code-example"

DANGEROUS_PY = {
    "eval_input.py": "eval(input())\n",
    "exec_compiled.py": 'exec(compile(payload, "x", "exec"))\n',
    "process.py": 'import subprocess\nsubprocess.run(["ls"])\n',
    "system.py": 'import os\nos.system("id")\n',
    "spawn.py": 'import os\nos.execv("/bin/sh", [])\n',
    "unpickle.py": "import pickle\npickle.loads(data)\n",
    "native.py": "import ctypes\nctypes.CDLL(name)\n",
    "dynamic_import.py": "import importlib\nimportlib.import_module(name)\n",
    "dunder_import.py": "__import__(name)\n",
    "sys_path.py": 'import sys\nsys.path.insert(0, "/tmp/x")\n',
    "rmtree.py": 'import shutil\nshutil.rmtree("/data")\n',
    "write_abs.py": 'open("/etc/passwd", "w")\n',
    "environ.py": 'import os\nos.environ["X"] = "1"\n',
}
DANGEROUS_JS = {
    "eval.js": "eval(x);\n",
    "function.js": 'new Function("return 1")();\n',
    "remote_import.js": "import(url);\n",
    "script.js": 'const s = document.createElement("script");\n',
    "cookie.js": "console.log(document.cookie);\n",
    "timer.js": 'setTimeout("alert(1)", 10);\n',
}

semgrep = pytest.mark.skipif(shutil.which("semgrep") is None, reason="semgrep not installed")
bandit = pytest.mark.skipif(shutil.which("bandit") is None, reason="bandit not installed")


def scan_root(tmp_path, files: dict[str, str] | None = None, copy: Path | None = None) -> Path:
    root = tmp_path / "scan"
    target = root / "submission"
    if copy:
        shutil.copytree(copy, target)
    else:
        target.mkdir(parents=True)
    for name, text in (files or {}).items():
        (target / name).write_text(text)
    (root / ".semgrepignore").write_text("")
    return root


def run_semgrep(root: Path, strict_ok: bool = True) -> dict[str, set[str]]:
    import json

    r = subprocess.run(
        [
            "semgrep",
            "scan",
            "--config",
            str(ROOT / ".semgrep"),
            "--metrics",
            "off",
            "--disable-nosem",
            "--no-git-ignore",
            "--max-target-bytes",
            "0",
            "--strict",
            "--quiet",
            "--json",
            "submission",
        ],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=300,
    )
    if strict_ok:
        assert r.returncode in (0, 1), r.stderr[-2000:]
    found: dict[str, set[str]] = {}
    for res in json.loads(r.stdout)["results"]:
        found.setdefault(Path(res["path"]).name, set()).add(res["check_id"].rsplit(".", 1)[-1])
    if not strict_ok:
        found["__exit__"] = {str(r.returncode)}
    return found


def run_bandit(root: Path) -> int:
    return subprocess.run(
        [
            "bandit",
            "-r",
            str(root / "submission"),
            "-x",
            "",
            "--ignore-nosec",
            "-t",
            BANDIT_TESTS,
            "-q",
        ],
        capture_output=True,
        text=True,
        timeout=300,
    ).returncode


@semgrep
def test_semgrep_flags_every_dangerous_sample_and_nothing_else(tmp_path):
    files = {
        **DANGEROUS_PY,
        **DANGEROUS_JS,
        "literal.py": 'x = eval("1+1")\n',
        "relative.js": 'import("./local.js");\n',
    }
    found = run_semgrep(scan_root(tmp_path, files))
    missed = sorted((set(DANGEROUS_PY) | set(DANGEROUS_JS)) - set(found))
    assert not missed, missed
    assert "literal.py" not in found and "relative.js" not in found


@semgrep
@pytest.mark.parametrize("fixture", [CONNECTOR, HELLO], ids=["connector", "hello"])
def test_semgrep_passes_sdk_grants_secrets_and_outbound_http(tmp_path, fixture):
    assert run_semgrep(scan_root(tmp_path, copy=fixture)) == {}


@semgrep
def test_semgrep_ignores_nosemgrep_comments(tmp_path):
    found = run_semgrep(scan_root(tmp_path, {"hidden.py": "eval(input())  # nosemgrep\n"}))
    assert "hidden.py" in found


@bandit
@pytest.mark.parametrize("fixture", [CONNECTOR, HELLO], ids=["connector", "hello"])
def test_bandit_passes_sdk_grants_secrets_and_outbound_http(tmp_path, fixture):
    assert run_bandit(scan_root(tmp_path, copy=fixture)) == 0


@bandit
@pytest.mark.parametrize("name", ["eval_input.py", "process.py", "system.py", "unpickle.py"])
def test_bandit_flags_dangerous_code_even_with_nosec(tmp_path, name):
    text = DANGEROUS_PY[name].rstrip("\n") + "  # nosec\n"
    assert run_bandit(scan_root(tmp_path, {name: text})) == 1


def test_the_tests_run_the_scanners_with_the_script_settings():
    assert "--max-target-bytes 0 --strict" in SCRIPT
    assert "bandit -r \"$target\" -x ''" in SCRIPT


@semgrep
def test_semgrep_fails_on_a_file_it_can_only_partly_parse(tmp_path):
    # A file shaped to break the parser must fail the job, not be skipped in silence.
    found = run_semgrep(
        scan_root(tmp_path, {"broken.js": "function (((( {{{ ]]] eval(x\n@@@ %%\n"}),
        strict_ok=False,
    )
    assert found["__exit__"] != {"0"} and found["__exit__"] != {"1"}


@semgrep
def test_semgrep_scans_a_file_past_its_default_size_limit(tmp_path):
    big = "x = 1\n" * 200_000 + "eval(input())\n"  # about 1.2 MB, past semgrep's 1 MB default
    assert "big.py" in run_semgrep(scan_root(tmp_path, {"big.py": big}))


@bandit
@pytest.mark.parametrize("folder", ["__pycache__", ".git", ".tox", "x.egg"])
def test_bandit_scans_folders_it_would_skip_by_default(tmp_path, folder):
    root = scan_root(tmp_path)
    (root / "submission" / folder).mkdir()
    (root / "submission" / folder / "a.py").write_text(DANGEROUS_PY["system.py"])
    assert run_bandit(root) == 1


def test_connector_fixture_uses_network_grants_and_secrets():
    """The fixture must keep exercising what §1a allows, or the tests above prove nothing."""
    code = "\n".join(p.read_text() for p in CONNECTOR.rglob("*.py"))
    manifest = (CONNECTOR / "extension.json").read_text()
    assert "httpx" in code and "get_secret" in code
    assert manifest.count('"grants"') >= 1 and "risks.write" in manifest


SCAN = ROOT / "tools" / "scanners" / "scan-submission.sh"


def run_scan(*args, path=None):
    env = {"PATH": path} if path is not None else None
    return subprocess.run(
        ["bash", str(SCAN), *args], capture_output=True, text=True, timeout=60, env=env
    )


@pytest.mark.parametrize(
    "args",
    [
        [],
        [str(ROOT)],
        [str(ROOT), "/nonexistent/submission"],
        ["/nonexistent/trusted", str(HELLO)],
    ],
    ids=["no-args", "one-arg", "missing-submission", "missing-trusted"],
)
def test_scan_fails_at_once_when_there_is_nothing_to_scan(args):
    r = run_scan(*args)
    assert r.returncode == 1
    assert "::error::" in r.stdout
    assert "gitleaks" not in r.stdout  # no scanner ran


def test_scan_refuses_a_symlinked_submission(tmp_path):
    link = tmp_path / "link"
    link.symlink_to(HELLO, target_is_directory=True)
    r = run_scan(str(ROOT), str(link))
    assert r.returncode == 1 and "submission folder not found" in r.stdout


def test_scan_fails_when_the_copy_fails(tmp_path):
    # A PATH whose `cp` fails: the copy must stop the run before any scanner.
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for tool in ("mktemp", "bash"):
        (bindir / tool).symlink_to(shutil.which(tool))
    (bindir / "cp").write_text("#!/bin/sh\nexit 1\n")
    (bindir / "cp").chmod(0o755)
    r = run_scan(str(ROOT), str(HELLO), path=str(bindir))
    assert r.returncode == 1 and "copying the submission failed" in r.stdout


def test_bandit_runs_on_a_submission_with_many_python_files(tmp_path):
    """The `*.py` probe must not depend on a race: under pipefail, `find | grep -q .` fails
    when grep exits before find has written everything (SIGPIPE), which skipped Bandit."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "ran"
    for tool in ("gitleaks", "bandit", "semgrep", "osv-scanner", "clamscan"):
        (bindir / tool).write_text(f'#!/bin/sh\necho {tool} >> "{log}"\n')
        (bindir / tool).chmod(0o755)
    submission = tmp_path / "submission"
    submission.mkdir()
    for i in range(3000):  # far more than a pipe buffer of file names
        (submission / f"module_{i:05d}_{'x' * 60}.py").write_text("")
    r = run_scan(str(ROOT), str(submission), path=f"{bindir}:{os.environ['PATH']}")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "bandit" in log.read_text().split()


# --- gitleaks: the publisher-key entry of .gitleaks.toml -----------------------------------

GITLEAKS_TOML = (ROOT / ".gitleaks.toml").read_text()
GITLEAKS_CONFIG = tomllib.loads(GITLEAKS_TOML)
SELFTEST = ROOT / "tools" / "scanners" / "gitleaks-selftest.sh"
gitleaks = pytest.mark.skipif(shutil.which("gitleaks") is None, reason="gitleaks not installed")


def test_gitleaks_extends_the_default_rules_and_replaces_none():
    assert GITLEAKS_CONFIG["extend"] == {"useDefault": True}
    assert "rules" not in GITLEAKS_CONFIG and "allowlist" not in GITLEAKS_CONFIG


def test_gitleaks_has_one_allowlist_entry_and_it_is_the_narrow_one():
    (entry,) = GITLEAKS_CONFIG["allowlists"]
    assert set(entry) == {
        "description",
        "targetRules",
        "condition",
        "paths",
        "regexTarget",
        "regexes",
    }
    assert entry["targetRules"] == ["generic-api-key"]
    assert entry["condition"] == "AND"  # the path and the value, never either alone
    assert entry["regexTarget"] == "match"  # the member's name is part of what is compared
    assert len(entry["paths"]) == 1 and len(entry["regexes"]) == 1


def test_gitleaks_entry_covers_publisher_records_only():
    (entry,) = GITLEAKS_CONFIG["allowlists"]
    path = re.compile(entry["paths"][0])
    assert path.pattern.startswith("^publishers/") and path.pattern.endswith(r"\.json$")
    for login in ("a", "alice", "a-1", "corentinlabs", "x" * 39):
        assert PUBLISHER_RE.fullmatch(login) and path.search(f"publishers/{login}.json"), login
    for other in (
        "alice.json",
        "publishers/Alice.json",
        "publishers/alice.txt",
        "publishers/alice.json.bak",
        "publishers/team/alice.json",
        "publishers/" + "x" * 40 + ".json",
        "tools/publishers/alice.json",
        "extensions/alice/publishers/alice.json",
        "/tmp/scan/submission/publishers/alice.json",
    ):
        assert not path.search(other), other


def test_gitleaks_entry_covers_a_key_member_holding_a_public_key_only():
    (entry,) = GITLEAKS_CONFIG["allowlists"]
    value = re.compile(entry["regexes"][0])
    private, public = keypair()
    assert public_key_problem(public) is None
    # gitleaks compares what the rule matched: from the member's name to the closing quote.
    for match in (f'key": "{public}"', f'key":"{public}"', f'key" : "{public}"'):
        assert value.search(match), match
    longer = base64.b64encode(bytes(64)).decode()
    for match in (
        f'private_key": "{public}"',
        f'api_key": "{public}"',
        f'key_backup": "{public}"',
        f'key": "{public}", "private_key": "{private}"',
        f'key": "{public[:-1]}"',
        f'key": "{public}{public}"',
        f'key": "{longer}"',
        f'key": "{bytes(32).hex()}"',
        f"key = {public}",
    ):
        assert not value.search(match), match


def test_secret_scan_job_proves_the_entry_before_it_scans():
    text = (ROOT / ".github" / "workflows" / "security.yml").read_text()
    selftest = text.index("bash tools/scanners/gitleaks-selftest.sh .")
    assert text.index("install-go-tools.sh gitleaks") < selftest < text.index("gitleaks git .")
    assert selftest < text.index("\n  dependencies:")  # in the Secret scan job


def test_gitleaks_selftest_scans_as_the_jobs_do():
    selftest = SELFTEST.read_text()
    assert os.access(SELFTEST, os.X_OK)
    # The submission scan's own options, so the self-test's folder scan is that scan.
    for option in ("--max-archive-depth 3", "--ignore-gitleaks-allow", "--gitleaks-ignore-path"):
        assert option in SCRIPT and option in selftest, option
    assert 'gitleaks dir "$target"' in SCRIPT and 'scratch="$(mktemp -d)"' in SCRIPT
    # No key-shaped value in the file: the Secret scan reads this file too.
    assert not re.search(r"[A-Za-z0-9+/]{43}=", selftest)


def run_selftest(checkout):
    return subprocess.run(
        ["bash", str(SELFTEST), str(checkout)], capture_output=True, text=True, timeout=300
    )


@gitleaks
def test_gitleaks_selftest_passes_with_the_committed_configuration():
    r = run_selftest(ROOT)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "checks passed" in r.stdout


@gitleaks
@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("[[allowlists]]", "[[ignored]]"),
        ("^publishers/", "publishers/"),
        ("^key", "key"),
    ],
    ids=["no-entry", "any-folder", "any-member"],
)
def test_gitleaks_selftest_fails_without_the_entry_and_with_a_wider_one(tmp_path, old, new):
    assert GITLEAKS_TOML.count(old) == 1
    (tmp_path / ".gitleaks.toml").write_text(GITLEAKS_TOML.replace(old, new))
    r = run_selftest(tmp_path)
    assert r.returncode == 1 and "::error::gitleaks self-test" in r.stdout, r.stdout + r.stderr
