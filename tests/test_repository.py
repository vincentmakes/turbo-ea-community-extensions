"""Static checks on the repository's own workflows and the vendored teax.py."""

import base64
import hashlib
import re
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from community import teaxlib
from community.limits import REQUIRED_CHECKS
from community.publish import read_public_key_file
from community.records import parse_revoked

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
USES = re.compile(r"^\s*(?:-\s+)?uses:\s*(\S+)(.*)$")
PINNED = re.compile(r"^[\w.-]+/[\w.-]+(?:/[\w./-]+)?@[0-9a-f]{40}$")


def jobs(text):
    """Map job id -> its lines (jobs sit at two spaces under `jobs:`)."""
    out, current, inside = {}, None, False
    for line in text.splitlines():
        if line.startswith("jobs:"):
            inside = True
            continue
        if inside and re.match(r"^\S", line):
            inside = False
        if inside and (m := re.match(r"^  ([\w-]+):\s*$", line)):
            current = m.group(1)
            out[current] = []
        elif inside and current:
            out[current].append(line)
    return out


def test_there_are_workflows():
    assert len(WORKFLOWS) >= 7


@pytest.mark.parametrize("wf", WORKFLOWS, ids=lambda p: p.name)
def test_every_action_is_pinned_to_a_sha_with_a_version(wf):
    for line in wf.read_text().splitlines():
        if m := USES.match(line):
            ref, rest = m.groups()
            assert PINNED.match(ref), f"{wf.name}: {ref} is not pinned to a full SHA"
            assert re.search(r"#\s*v\d", rest), f"{wf.name}: {ref} lacks a version comment"


@pytest.mark.parametrize("wf", WORKFLOWS, ids=lambda p: p.name)
def test_defaults_and_jobs_are_least_privilege(wf):
    text = wf.read_text()
    assert re.search(r"^permissions: \{\}$", text, re.M), f"{wf.name}: no top-level {{}}"
    assert re.search(r"^concurrency:", text, re.M), f"{wf.name}: no concurrency group"
    assert "pull_request_target" not in re.sub(r"#.*", "", text)
    found = jobs(text)
    assert found, wf.name
    for job, lines in found.items():
        body = "\n".join(lines)
        assert re.search(r"^    permissions:", body, re.M), f"{wf.name}:{job} no permissions"
        assert re.search(r"^    timeout-minutes: \d+", body, re.M), f"{wf.name}:{job} no timeout"


@pytest.mark.parametrize("wf", WORKFLOWS, ids=lambda p: p.name)
def test_every_checkout_drops_credentials(wf):
    lines = wf.read_text().splitlines()
    for i, line in enumerate(lines):
        if "actions/checkout@" in line:
            window = "\n".join(lines[i : i + 8])
            assert "persist-credentials: false" in window, f"{wf.name}:{i + 1}"


def test_only_publish_uses_a_secret():
    for wf in WORKFLOWS:
        code = re.sub(r"#.*", "", wf.read_text())
        if wf.name == "publish.yml":
            assert "secrets.COMMUNITY_SIGNING_KEY" in code
            assert re.search(r"^    environment:\s*publish\s*$", code, re.M)
            assert len(re.findall(r"secrets\.", code)) == 1
        else:
            assert "secrets." not in code, wf.name


def test_required_checks_are_job_names_in_their_workflow():
    for check, path in REQUIRED_CHECKS.items():
        text = (ROOT / path).read_text()
        if m := re.fullmatch(r"CodeQL \((\w+)\)", check):
            assert "name: CodeQL (${{ matrix.language }})" in text
            assert re.search(rf"language: \[[^\]]*\b{m.group(1)}\b", text)
        else:
            assert re.search(rf"^    name: {re.escape(check)}$", text, re.M), check


def test_required_checks_are_listed_in_owner_setup():
    doc = (ROOT / "docs" / "owner-setup.md").read_text()
    for check in REQUIRED_CHECKS:
        assert f"\n  {check}\n" in doc, check


def test_vendored_teax_matches_core_ref():
    ref = dict(
        line.split("=", 1)
        for line in (ROOT / "tools" / "core-ref.txt").read_text().splitlines()
        if line and not line.startswith("#")
    )
    digest = hashlib.sha256((ROOT / "tools" / "teax.py").read_bytes()).hexdigest()
    assert digest == ref["sha256"]
    assert ref["path"] == "scripts/extension-tools/teax.py"


def test_vendored_teax_has_the_community_rules():
    assert teaxlib.has_community_rules()


def test_committed_revocation_list_is_valid():
    _, problems = parse_revoked((ROOT / "revoked.json").read_bytes())
    assert problems == []


def test_dependabot_covers_pip_and_actions():
    text = (ROOT / ".github" / "dependabot.yml").read_text()
    assert 'package-ecosystem: "pip"' in text or "package-ecosystem: pip" in text
    assert "github-actions" in text


def steps(text):
    """Map step name -> its lines, for every named step in a workflow."""
    out, current = {}, None
    for line in text.splitlines():
        if m := re.match(r"^      - name: (.+)$", line):
            current = m.group(1)
            out[current] = []
        elif re.match(r"^      - ", line):
            current = None
        elif current:
            out[current].append(line)
    return out


def test_publish_gives_the_secret_to_the_build_step_only_and_pushes_revocations_first():
    text = (ROOT / ".github" / "workflows" / "publish.yml").read_text()
    found = steps(text)
    names = list(found)
    order = ["Apply revocations", "Push revocations to dist", "Build new versions"]
    assert [n for n in names if n in order] == order
    assert names.index("Push new versions to dist") > names.index("Build new versions")
    for name, lines in found.items():
        body = "\n".join(lines)
        assert ("secrets." in body) == (name == "Build new versions"), name
        if name.startswith("Push"):
            assert not re.search(r"^        if:", body, re.M), name
    assert "--revocations-only" in "\n".join(found["Apply revocations"])


def test_validate_checks_the_merge_with_validators_from_main_now():
    text = (ROOT / ".github" / "workflows" / "validate.yml").read_text()
    assert "types: [opened, synchronize, reopened, ready_for_review]" in text
    for job, lines in jobs(text).items():
        body = "\n".join(lines)
        assert "ref: refs/heads/main" in body, job
        assert body.count("fetch-depth: 0") == 2, job
        assert 'merge-pr.sh trusted pr "$HEAD_SHA" merged' in body, job
    assert "--pr merged" in text and 'dir="merged/extensions/$login"' in text


def test_automerge_installs_nothing():
    text = (ROOT / ".github" / "workflows" / "automerge.yml").read_text()
    code = re.sub(r"#.*", "", text)
    assert "setup-python" not in code and "pip install" not in code
    assert "python3 -P -m community.cli automerge" in code


def test_codeowners_owns_everything_but_the_submission_folders():
    lines = [
        line.split()
        for line in (ROOT / ".github" / "CODEOWNERS").read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    assert lines == [["*", "@vincentmakes"], ["/extensions/"], ["/publishers/"]]


REPO_GUARD = "github.repository == 'vincentmakes/turbo-ea-community-extensions'"
MAIN_GUARD = "github.ref == 'refs/heads/main'"
ON_SWITCH = "vars.LIBRARY_ENABLED == 'true'"


def job_condition(lines):
    """The clauses of a job's own `if:` (split on `&&`), or None when it has none."""
    found = [m.group(1) for line in lines if (m := re.match(r"^    if:\s*(.+?)\s*$", line))]
    assert len(found) <= 1, found
    return sorted(c.strip() for c in found[0].split("&&")) if found else None


@pytest.mark.parametrize("name", ["automerge.yml", "publish.yml"])
def test_merging_and_publishing_need_the_on_switch_on_main_here(name):
    text = (ROOT / ".github" / "workflows" / name).read_text()
    found = jobs(text)
    assert found, name
    for job, lines in found.items():
        assert job_condition(lines) == sorted([REPO_GUARD, MAIN_GUARD, ON_SWITCH]), (name, job)


@pytest.mark.parametrize(
    "name", ["validate.yml", "ci.yml", "security.yml", "codeql.yml", "scorecard.yml"]
)
def test_checks_run_without_the_on_switch(name):
    text = (ROOT / ".github" / "workflows" / name).read_text()
    assert jobs(text), name
    assert "LIBRARY_ENABLED" not in text, name


def test_codeql_gates_always_and_uploads_only_from_a_public_repository():
    text = (ROOT / ".github" / "workflows" / "codeql.yml").read_text()
    assert jobs(text)
    for job, lines in jobs(text).items():
        assert job_condition(lines) is None, job
    uploads = re.findall(r"^          upload:\s*(.+?)\s*$", text, re.M)
    assert uploads == [
        "${{ (github.event_name == 'pull_request' || github.event.repository.private)"
        " && 'never' || 'always' }}"
    ]
    gate = "\n".join(steps(text)["Gate on findings"])
    assert not re.search(r"^        if:", gate, re.M)


def test_scorecard_is_skipped_while_the_repository_is_private():
    text = (ROOT / ".github" / "workflows" / "scorecard.yml").read_text()
    found = jobs(text)
    assert found
    for job, lines in found.items():
        assert job_condition(lines) == ["${{ !github.event.repository.private }}"], job


def test_scorecard_sarif_step_sets_enable_sarif_and_a_policy():
    """The scorecard CLI refuses --format=sarif and --policy unless ENABLE_SARIF is set, and
    writes SARIF only with a policy entry for every check it runs."""
    found = steps((ROOT / ".github" / "workflows" / "scorecard.yml").read_text())
    sarif = [lines for lines in found.values() if "--format=sarif" in "\n".join(lines)]
    assert len(sarif) == 1
    body = "\n".join(sarif[0])
    env, run = body.split("        run:")
    assert re.search(r"^        env:$", env, re.M)
    assert re.search(r"^          ENABLE_SARIF: \S+", env, re.M)
    assert not re.search(r"^        working-directory:", body, re.M)
    policies = re.findall(r"--policy=(\S+)", run)
    assert len(policies) == 1
    assert (ROOT / policies[0]).is_file(), policies[0]


# The default (non-experimental) checks of Scorecard v5.7.0. The policy must name exactly
# these: Scorecard runs every check a policy names and needs an entry for every check it runs.
SCORECARD_CHECKS = {
    "Binary-Artifacts",
    "Branch-Protection",
    "CI-Tests",
    "CII-Best-Practices",
    "Code-Review",
    "Contributors",
    "Dangerous-Workflow",
    "Dependency-Update-Tool",
    "Fuzzing",
    "License",
    "Maintained",
    "Packaging",
    "Pinned-Dependencies",
    "SAST",
    "Security-Policy",
    "Signed-Releases",
    "Token-Permissions",
    "Vulnerabilities",
}


def scorecard_policy(text):
    """(version, {check: {"score": ..., "mode": ...}}) from the policy's simple YAML."""
    version, policies, current, inside = None, {}, None, False
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if m := re.fullmatch(r"version: (\S+)", line):
            version = m.group(1)
        elif line == "policies:":
            inside = True
        elif inside and (m := re.fullmatch(r"  ([\w-]+):", line)):
            current = m.group(1)
            assert current not in policies, current
            policies[current] = {}
        elif inside and current and (m := re.fullmatch(r"    (score|mode): (\S+)", line)):
            policies[current][m.group(1)] = m.group(2)
        else:
            raise AssertionError(f"unexpected line in the Scorecard policy: {line!r}")
    return version, policies


def test_scorecard_policy_covers_every_check_with_valid_entries():
    version, policies = scorecard_policy((ROOT / "tools" / "scorecard-policy.yml").read_text())
    assert version == "1"
    assert set(policies) == SCORECARD_CHECKS
    for check, entry in policies.items():
        assert set(entry) == {"score", "mode"}, check
        assert entry["mode"] in ("enforced", "disabled"), check
        assert re.fullmatch(r"\d+", entry["score"]) and 0 <= int(entry["score"]) <= 10, check


# Every threshold, pinned: lowering one needs a deliberate change here too.
SCORECARD_THRESHOLDS = {
    "Token-Permissions": (10, "enforced"),
    "Branch-Protection": (3, "enforced"),
    "Dangerous-Workflow": (10, "enforced"),
    "Pinned-Dependencies": (10, "enforced"),
    "Security-Policy": (10, "enforced"),
    "SAST": (7, "enforced"),
    "Binary-Artifacts": (10, "enforced"),
    "Dependency-Update-Tool": (10, "enforced"),
    "Vulnerabilities": (10, "enforced"),
    "CI-Tests": (10, "enforced"),
    "License": (9, "enforced"),
    "Maintained": (1, "enforced"),
    "Code-Review": (10, "disabled"),
    "Contributors": (10, "disabled"),
    "Fuzzing": (10, "disabled"),
    "CII-Best-Practices": (10, "disabled"),
    "Packaging": (10, "disabled"),
    "Signed-Releases": (10, "disabled"),
}


def test_scorecard_policy_thresholds_are_the_pinned_ones():
    _, policies = scorecard_policy((ROOT / "tools" / "scorecard-policy.yml").read_text())
    parsed = {check: (int(e["score"]), e["mode"]) for check, e in policies.items()}
    assert parsed == SCORECARD_THRESHOLDS


COMMUNITY_PUBLIC_KEY = "Bcq+2PkXxH1BFvKm7C5TdSNZ1WwnWxuabn0slA/xZQo="


def test_committed_community_public_key_is_the_one_raw_ed25519_key():
    path = ROOT / "tools" / "community-public-key.txt"
    keys = [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert keys == [COMMUNITY_PUBLIC_KEY]
    assert read_public_key_file(path) == COMMUNITY_PUBLIC_KEY
    assert len(base64.b64decode(COMMUNITY_PUBLIC_KEY, validate=True)) == 32
    Ed25519PublicKey.from_public_bytes(base64.b64decode(COMMUNITY_PUBLIC_KEY))  # a real point
