"""Static checks on the repository's own workflows and the vendored teax.py."""

import base64
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from community import teaxlib
from community.limits import (
    PUBLISHER_REQUIREMENTS,
    REQUIRED_CHECKS,
    SECURITY_UPDATE_BRANCH_PREFIX,
    SECURITY_UPDATE_PATHS,
)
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
    assert len(WORKFLOWS) >= 8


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
        assert re.search(r"^    timeout-minutes: [1-9]\d*$", body, re.M), (
            f"{wf.name}:{job} no timeout"
        )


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


def codeowners():
    return [
        line.split()
        for line in (ROOT / ".github" / "CODEOWNERS").read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]


def test_codeowners_owns_everything_but_submissions_and_security_update_paths():
    assert codeowners() == [
        ["*", "@vincentmakes"],
        ["/extensions/"],
        ["/publishers/"],
        ["/tools/requirements-dev.txt"],
        ["/tools/requirements-lint.txt"],
        ["/tools/requirements-scan.txt"],
    ]
    unowned = {line[0] for line in codeowners() if len(line) == 1}
    assert unowned - {"/extensions/", "/publishers/"} == {f"/{p}" for p in SECURITY_UPDATE_PATHS}


def test_every_pinned_requirements_file_is_a_security_update_path_or_the_publishers():
    on_disk = {p.relative_to(ROOT).as_posix() for p in (ROOT / "tools").glob("requirements*.txt")}
    assert PUBLISHER_REQUIREMENTS not in SECURITY_UPDATE_PATHS
    assert on_disk == SECURITY_UPDATE_PATHS | {PUBLISHER_REQUIREMENTS}


def test_security_update_paths_are_never_installed_next_to_a_secret_or_a_write_token():
    """They are merged without review, so only read-only jobs may install them."""
    installs = set()
    for wf in WORKFLOWS:
        for job, lines in jobs(re.sub(r"#.*", "", wf.read_text())).items():
            body = "\n".join(lines)
            if any(p in body for p in SECURITY_UPDATE_PATHS):
                installs.add((wf.name, job))
                assert "secrets." not in body, (wf.name, job)
                assert not re.search(r":\s*(write|write-all)\s*$", body, re.M), (wf.name, job)
    assert installs


def dependabot_entry(ecosystem):
    """The lines of one ecosystem's entry in dependabot.yml."""
    text = (ROOT / ".github" / "dependabot.yml").read_text()
    (entry,) = [
        e
        for e in re.split(r"^  - ", text, flags=re.M)[1:]
        if e.startswith(f'package-ecosystem: "{ecosystem}"\n')
    ]
    return entry


def dependabot_groups(entry):
    """Map group name -> its settings."""
    block = re.search(r"^    groups:\n((?:      .*\n)+)", entry, re.M).group(1)
    out = {}
    for line in block.splitlines():
        if m := re.fullmatch(r"      ([\w-]+):", line):
            group = out.setdefault(m.group(1), {})
        else:
            key, value = line.strip().split(": ", 1)
            group[key] = value
    return out


def test_dependabot_groups_version_and_security_updates_of_the_tooling_apart():
    assert dependabot_groups(dependabot_entry("pip")) == {
        "tooling": {"applies-to": "version-updates", "patterns": '["*"]'},
        "tooling-security": {"applies-to": "security-updates", "patterns": '["*"]'},
    }


def test_security_update_branch_prefix_is_the_one_security_group_of_the_tooling():
    entry = dependabot_entry("pip")
    directory = re.search(r'^    directory: "(/\S+)"$', entry, re.M).group(1)
    groups = dependabot_groups(entry)
    (security,) = [n for n, g in groups.items() if g["applies-to"] == "security-updates"]
    assert SECURITY_UPDATE_BRANCH_PREFIX == f"dependabot/pip{directory}/{security}-"
    for name in set(groups) - {security}:
        assert not f"dependabot/pip{directory}/{name}-0123".startswith(
            SECURITY_UPDATE_BRANCH_PREFIX
        )


SECURITY_WORKFLOW = ROOT / ".github" / "workflows" / "security.yml"
AUDIT_CONDITION = "        if: steps.scope.outputs.audit != 'false'"


def test_dependency_audit_gates_only_the_audit_steps_on_the_scope():
    text = SECURITY_WORKFLOW.read_text()
    body = "\n".join(jobs(text)["dependencies"])
    found = steps("jobs:\n" + body)
    gated = {
        name: [line for line in lines if re.match(r"^        if:", line)]
        for name, lines in found.items()
    }
    assert gated == {
        "Decide whether to audit the pinned requirements": [],
        "Install pip-audit and Bandit (hash-pinned)": [],
        "pip-audit on every pinned requirements file": [AUDIT_CONDITION],
        "Bandit on the tooling": [],
        "Install OSV-Scanner (go install, checksum-database verified)": [AUDIT_CONDITION],
        "OSV-Scanner on the tooling's lockfiles": [AUDIT_CONDITION],
    }
    assert job_condition(jobs(text)["dependencies"]) is None
    assert "continue-on-error" not in body


def test_dependency_audit_decides_its_scope_from_the_merge_commit():
    body = "\n".join(jobs(SECURITY_WORKFLOW.read_text())["dependencies"])
    checkout, rest = body.split("      - name: ", 1)
    assert "actions/checkout@" in checkout
    assert re.search(r"^          fetch-depth: 2\b", checkout, re.M)
    assert not re.search(r"^          ref:", checkout, re.M)
    scope = rest.split("      - ", 1)[0]
    assert re.search(r"^        id: scope$", scope, re.M)
    assert "          EVENT_NAME: ${{ github.event_name }}\n" in scope
    assert "        run: bash tools/scanners/audit-scope.sh\n" in scope


def test_security_runs_daily_and_on_every_push_to_main():
    text = SECURITY_WORKFLOW.read_text()
    assert re.findall(r"^    - cron: (.+)$", text, re.M) == ['"17 4 * * *"']
    assert "  push:\n    branches: [main]\n" in text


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
    "name",
    [
        "validate.yml",
        "ci.yml",
        "security.yml",
        "codeql.yml",
        "scorecard.yml",
        "security-report.yml",
    ],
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


@pytest.mark.parametrize("name", ["scorecard.yml", "security-report.yml"])
def test_code_scanning_jobs_are_skipped_while_the_repository_is_private(name):
    text = (ROOT / ".github" / "workflows" / name).read_text()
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


SCORECARD_WORKFLOW = ROOT / ".github" / "workflows" / "scorecard.yml"


def run_inline_python(step, cwd):
    """Run the Python script inside a step of the Scorecard workflow."""
    body = "\n".join(line[10:] for line in steps(SCORECARD_WORKFLOW.read_text())[step])
    script = body.split("python3 -I - <<'PY'\n")[1].split("\nPY")[0]
    return subprocess.run(
        [sys.executable, "-I", "-"], input=script, cwd=cwd, capture_output=True, text=True
    )


def finding(text, rule="SASTID"):
    return json.dumps({"runs": [{"results": [{"ruleId": rule, "message": {"text": text}}]}]})


@pytest.mark.parametrize(
    "report, printed",
    [
        ('{"runs": []}', "no findings\n"),
        ('{"runs": [{"results": null}, {}]}', "no findings\n"),
        # Nothing the runner reads as a workflow command: "::" at the start of a line, and the
        # older "##[" anywhere in one.
        (finding("a\n::error::b"), "- SASTID: a ::error::b\n"),
        (finding("b", rule="::error::a"), "- ::error::a: b\n"),
        (finding("a ##[error]b ###[group]c"), "- SASTID: a ## [error]b ### [group]c\n"),
        # A file it cannot read never fails the step, so the upload still runs.
        (None, "scorecard.sarif cannot be read: FileNotFoundError\n"),
        ("", "scorecard.sarif cannot be read: JSONDecodeError\n"),
        ('{"runs": [', "scorecard.sarif cannot be read: JSONDecodeError\n"),
        ("[]", "scorecard.sarif cannot be read: AttributeError\n"),
    ],
)
def test_scorecard_prints_every_finding_and_never_stops_the_upload(tmp_path, report, printed):
    names = list(steps(SCORECARD_WORKFLOW.read_text()))
    assert names.index("Run Scorecard") + 1 == names.index("Print the findings")
    assert names.index("Print the findings") + 1 == names.index("Upload to the Security tab")
    if report is not None:
        (tmp_path / "scorecard.sarif").write_text(report)
    r = run_inline_python("Print the findings", tmp_path)
    assert (r.returncode, r.stdout) == (0, printed), r.stderr


def triggers(text):
    """The `on:` block without comments, as its lines."""
    code = re.sub(r"\s+#.*", "", text)
    return re.search(r"^on:\n((?:  .*\n)+)", code, re.M).group(1).splitlines()


def test_scorecard_runs_daily_and_by_hand():
    text = SCORECARD_WORKFLOW.read_text()
    assert triggers(text) == ["  schedule:", '    - cron: "33 3 * * *"', "  workflow_dispatch:"]


def test_scorecard_reads_the_score_of_every_enforced_check():
    body = "\n".join(steps(SCORECARD_WORKFLOW.read_text())["Read the scores"])
    _, policies = scorecard_policy((ROOT / "tools" / "scorecard-policy.yml").read_text())
    (checks,) = re.findall(r"--checks=(\S+)", body)
    enforced = sorted(c for c, e in policies.items() if e["mode"] == "enforced")
    assert sorted(checks.split(",")) == enforced
    assert "--format=json" in body and body.rstrip().endswith("> scorecard.json")
    # Refused without ENABLE_SARIF, and not needed next to --checks.
    assert "--policy" not in body


def test_reading_the_scores_cannot_stop_the_scorecard_upload():
    found = steps(SCORECARD_WORKFLOW.read_text())
    names = list(found)
    upload = names.index("Upload to the Security tab")
    assert names[upload + 1 :] == ["Read the scores", "Print the scores"]
    read = found["Read the scores"]
    assert "        continue-on-error: true" in read
    (step,) = re.findall(r"^        timeout-minutes: (\d+)$", "\n".join(read), re.M)
    (job,) = re.findall(r"^    timeout-minutes: (\d+)$", SCORECARD_WORKFLOW.read_text(), re.M)
    assert 0 < int(step) < int(job)
    for name in names[upload + 1 :]:
        assert "        if: ${{ !cancelled() }}" in found[name], name


def test_only_reading_the_scores_may_fail_without_failing_the_scorecard_job():
    """A failed scan or upload must be red: green means that the alerts are up to date."""
    code = re.sub(r"(^|\s+)#.*", "", SCORECARD_WORKFLOW.read_text(), flags=re.M)
    assert code.count("continue-on-error") == 1
    assert "continue-on-error" in "\n".join(steps(code)["Read the scores"])
    for name in ("Run Scorecard", "Upload to the Security tab"):
        assert not re.search(r"^        if:", "\n".join(steps(code)[name]), re.M), name


def scores(*checks):
    return json.dumps({"checks": [{"name": n, "score": s} for n, s in checks]})


@pytest.mark.parametrize(
    "report, printed",
    [
        (scores(("CI-Tests", 9), ("Maintained", -1)), "score CI-Tests 9\nscore Maintained -1\n"),
        ('{"checks": null}', "no scores\n"),
        ("{}", "no scores\n"),
        (scores(("a\n::error::b", 1)), "score a ::error::b 1\n"),
        (scores(("##[error]a", "9\n###[group]")), "score ## [error]a 9 ### [group]\n"),
        ('{"checks": [{}]}', "score None None\n"),
        (None, "scorecard.json cannot be read: FileNotFoundError\n"),
        ("", "scorecard.json cannot be read: JSONDecodeError\n"),
        ("[]", "scorecard.json cannot be read: AttributeError\n"),
        ('{"checks": 3}', "scorecard.json cannot be read: TypeError\n"),
        ('{"checks": ["x"]}', "scorecard.json cannot be read: AttributeError\n"),
    ],
)
def test_scorecard_prints_every_score_and_never_fails(tmp_path, report, printed):
    if report is not None:
        (tmp_path / "scorecard.json").write_text(report)
    r = run_inline_python("Print the scores", tmp_path)
    assert (r.returncode, r.stdout) == (0, printed), r.stderr


REPORT_WORKFLOW = ROOT / ".github" / "workflows" / "security-report.yml"


def test_security_report_runs_on_a_schedule_and_by_hand_only():
    text = REPORT_WORKFLOW.read_text()
    assert triggers(text) == ["  schedule:", '    - cron: "49 4 * * *"', "  workflow_dispatch:"]
    assert re.search(r"^  cancel-in-progress: false$", text, re.M)


def test_security_report_reads_code_scanning_and_nothing_else():
    text = re.sub(r"\s+#.*", "", REPORT_WORKFLOW.read_text())
    ((_, lines),) = jobs(text).items()
    body = "\n".join(lines) + "\n"
    block = re.search(r"^    permissions:\n((?:      .*\n)+)", body, re.M).group(1)
    assert block.splitlines() == ["      contents: read", "      security-events: read"]


def test_a_security_report_that_could_not_read_the_alerts_is_red():
    text = re.sub(r"(^|\s+)#.*", "", REPORT_WORKFLOW.read_text(), flags=re.M)
    assert "continue-on-error" not in text
    # The job's own condition is the only one: no step is ever skipped.
    assert re.findall(r"^( *)(?:- )?if:", text, re.M) == ["    "]


def test_security_report_gives_the_token_to_the_report_step_only_and_installs_nothing():
    text = re.sub(r"(^|\s+)#.*", "", REPORT_WORKFLOW.read_text(), flags=re.M)
    assert len(re.findall(r"github\.token|GITHUB_TOKEN:", text)) == 2
    ((_, lines),) = steps(text).items()
    assert "          GITHUB_TOKEN: ${{ github.token }}" in lines
    assert lines[-1] == "        run: python3 -P -m community.cli security-report"
    assert re.findall(r"uses: ([\w/-]+)@", text) == ["actions/checkout"]
    assert "install" not in text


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
    "CI-Tests": (9, "enforced"),
    "License": (9, "enforced"),
    "Maintained": (0, "enforced"),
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
