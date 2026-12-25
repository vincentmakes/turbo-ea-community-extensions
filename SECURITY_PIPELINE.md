# Security pipeline

Every automated check in this repository: what it runs on, what it blocks and why. Numbers
live in [`tools/community/limits.py`](tools/community/limits.py).

## Overview

| Workflow | Trigger | Token | Secrets | Gates |
|---|---|---|---|---|
| Validate submission (`validate.yml`) | `pull_request` (opened, synchronize, reopened, ready_for_review) | read-only | none | yes |
| CI (`ci.yml`) | `pull_request`, push to `main`, weekly | read-only | none | yes |
| Security (`security.yml`) | `pull_request`, push to `main`, daily | read-only | none | yes |
| CodeQL (`codeql.yml`) | `pull_request`, push to `main`, weekly | read; upload on `main` | none | yes |
| Scorecard (`scorecard.yml`) | daily, manual | read; SARIF upload | none | no (informational) |
| Security report (`security-report.yml`) | daily, manual | read (contents, code scanning alerts) | none | no (informational) |
| Auto-merge submissions (`automerge.yml`) | `workflow_run`, every 30 min | contents + pull-requests write | none | — |
| Publish index (`publish.yml`) | hourly, manual, push of `revoked.json` | contents write | `COMMUNITY_SIGNING_KEY` (environment `publish`, `main` only), in the "Build new versions" step only | — |

Auto-merge and Publish run only on `main` and only while the repository variable
`LIBRARY_ENABLED` is `true`, the owner's on-switch (`docs/owner-setup.md` §6); the other
workflows run whatever its value.

Required checks (branch protection on `main`), by exact name:

`Submission rules`, `Submission scanners`, `Tests and lint`, `Secret scan`,
`Dependency audit`, `Workflow lint`, `CodeQL (python)`, `CodeQL (actions)`.

The auto-merge job requires the same list (`REQUIRED_CHECKS` in `limits.py`), and checks that
each was produced by GitHub Actions for a `pull_request` run of **this** pull request (its
head repository and branch) on the exact head commit, recently enough (see Auto-merge).

`.github/CODEOWNERS` gives the owner every path except `/extensions/`, `/publishers/` and the
pinned requirements of the scanners, linters and tests (`/tools/requirements-dev.txt`,
`/tools/requirements-lint.txt` and `/tools/requirements-scan.txt`), and the ruleset requires a
code-owner review: a pull request touching anything else cannot merge, automatically or by
hand, without the owner's approval (`docs/owner-setup.md`). The auto-merge job merges a change
to those three files only when it is a Dependabot security update (see Auto-merge).

Every action is pinned to a full commit SHA with its version in a comment. Every job has
`permissions:` (the workflow default is none), a timeout, and checkouts with
`persist-credentials: false`. Tools are installed from hash-pinned requirement files
(`--require-hashes --only-binary :all:`, so no package builds code at install time) or built
with `go install` at a pinned version, which the Go toolchain verifies against the public
checksum database (`tools/scanners/install-go-tools.sh`).

## Validate submission

Both jobs check out `refs/heads/main` **as it is when the job runs** (not the pull request's
base, which can be old) into `trusted`, and the pull request head into `pr`, both as data.
`tools/scanners/merge-pr.sh` then builds the **merge result** in a worktree of `trusted`: it
fetches the head from the local `pr` checkout, refuses it unless it is the exact head SHA of
the event, merges with hooks disabled (`core.hooksPath=/dev/null`) and fails the job on any
conflict. The validators and scanners read that merge, so what is checked is what main
would hold after a merge, judged by main's current rules. Submitted code is never imported,
installed, built or executed: wheels and bundles are unzipped in memory and compared.

Why validating the merge but pinning auto-merge to the head SHA stays sound: auto-merge
squashes with `sha` set to the head that was checked, so a later push makes the merge call
fail; a change on `main` to anything the checks depend on (`tools/`, `.github/`, `.semgrep/`,
`revoked.json`) makes every earlier result stale (see Auto-merge). An automatically merged
security update is such a change, and the auto-merge job stops its sweep after merging one.
The only other changes `main` can get without a manual review are other authors' submissions,
which cannot touch this author's folder or record. The one cross-folder rule, a listing name
used by another publisher, is enforced again by publish, which lists the first holder only.

### Submission rules (`community.cli validate-pr`)

| Check | Blocks | Why |
|---|---|---|
| Changed paths (new and old names, from the pull request files API) | anything outside `extensions/<login>/<name>/**` and `publishers/<login>.json` when the pull request touches either; a file list over 300 entries or incomplete | Ownership. A login is compared as a whole path segment, so `a` never owns `a-b`. |
| Publisher record | a publisher listed in `revoked.json`, or an author whose account id is the `github_id` of a revoked publisher (from the revocation entry or that publisher's record), so a renamed account stays banned (an invalid list refuses everyone); a missing record; `github_id` other than the author's id; a changed `github_id` or `login`; an author whose id differs from the recorded one. Replacing a recorded (non-null) `key` passes with a note but is never auto-merged; setting a first key is ordinary | An extension belongs to one account for good; a renamed or re-registered login cannot update it; a stolen account cannot swap the signing key without the owner. |
| Account | younger than 30 days; not a personal account | Throw-away accounts. |
| Rate | 3 merged pull requests by the author in the last 7 days (counted with the search API by author, so no number of other closed pull requests hides them); another open submission by the author | Spam. |
| Volume | more than 10 listings per publisher; a listing name another listing uses (NFKC, case-insensitive) | Spam, impersonation. |
| Versions | a changed extension whose version is not strictly higher than on `main`; a changed key; a deleted listing | A merged version is immutable. |
| Listing text | name over 80 characters or not plain ASCII, or changed by NFKC; description over 2000, summary over 160; any URL, web address, domain, e-mail, HTML or markdown link; control characters; leading or trailing whitespace; a line break in a data extension's description; bidirectional overrides, isolates, zero-width spaces and joiners, directional marks, line and paragraph separators and other format characters (every character of Turbo EA's `HIDDEN_CHARACTERS`; text inside content files keeps the joiners and marks Persian, Hindi, Arabic and Hebrew need) | Advertising, phishing, spoofed names (Trojan Source); and Turbo EA's catalogue drops an entry whose text breaks its own rule, so every limit here is at most core's (pinned by `tests/test_limits_vs_core.py` and the opt-in `tests/test_core_crosscheck.py`). |
| Text files | links that are not `https://` in documents and content; bidirectional/format characters in any text file | Same. XML namespace names (`http://www.w3.org/…`) are identifiers, not links. |
| Tree | symbolic links (never followed), hidden files and folders, empty folders (a submodule), executable files, more than 500 files; a control character anywhere in a path (such a path is never a submission path, so the pull request is refused); an extension folder name outside the name rules | Nothing can point outside the folder or steer a scanner. |
| Structure | key, version, login and folder name matched as a whole (`fullmatch`, patterns ending in `\Z`), so a trailing newline or control character never passes; key shape per tier; name part equals the folder; `teax lint`; non-empty `LICENSE`; `CHANGELOG.md` entry for the version; strict JSON (duplicate keys and NaN refused) | Two JSON parsers must not disagree about a manifest. |
| Data tier | Turbo EA's data-only rules (`community_problems` from the vendored `tools/teax.py`; fails closed if the function is missing); no `backend/`, `frontend/`, `dist/`; allowed sheets only; links only to cards and tag groups the pack ships; `comm_` fields that are never required and weigh 0, with no placement; no `built_in`, mandatory flags, required stakeholder roles, `role_permissions` or non-draft approval status; at most 5000 content rows; plain single-line manifest text; at most 5 MiB of files here (core: 8 MiB) and a signed bundle of at most 5 MiB (core's catalogue cap) | What Turbo EA itself enforces on `community-*` bundles, checked before merge. |
| Author-signed tier | a publisher record without a key; `dist/<key>-<version>.teax` missing, over 5 MiB, or not verifying against the publisher's key; any bundle member that is not the committed file byte for byte; a committed file missing from the bundle; a signed manifest that differs from `extension.json` beyond what `teax pack` adds (`schema`, `files`, `key_id`, and the defaults for `entitlement_key` / `sdk_version`); `teax lint` problems including imports of Turbo EA internals other than the SDK; committed wheels or binaries (except the manifest's logo, which must be PNG, JPEG or WebP by its first bytes); any `.svg` file; a source or text file over 512 KiB; more than 20 dependency wheels (checked before any PyPI lookup) | The listed bundle is exactly the reviewed source; the caps bound the work one submission can cause. |
| Wheels (in the bundle) | a name that is not `*-py3-none-any.whl` (core's own rule); a `.pth` file, a `.data` section, a native or compiled file; a `RECORD` that does not match; in the extension's own wheel (named by `backend/pyproject.toml`): anything but wheel metadata and `.py` files byte-equal to `backend/` (or `backend/src/`); any other wheel must be pinned with its sha256 in `backend/requirements.txt` and be byte-equal to the file PyPI publishes under that name | Core installs extra pure-Python dependency wheels, so the author-signed tier may ship them; this proves where each came from. **It proves only that: the code inside dependency wheels is not scanned.** |
| Obfuscation (`.py`, `.js`, `.mjs`, `.cjs`, `.css`) | a line over 400 characters; average line length over 160 in a file of 2 KiB or more; a run of 256+ base64/hex characters; entropy above 5.6 bits/character in a file of 1 KiB or more; more than 20 `\x`/`\u` escapes on a line | Readable source is what makes signing by the author meaningful. There is no override. |
| Archives (`.teax`, wheels) | unreadable zip; data before the first member; more than 1000 members; path traversal, absolute or drive paths, backslashes, control characters; duplicate names (also by case); symbolic links or special files; encrypted members; a member over 16 MiB or more than 32 MiB unpacked; a compression ratio above 100:1 for members of 64 KiB or more; a member whose size or CRC does not match its header; nested archives (except `wheels/*.whl` in a bundle) | Zip slip, zip bombs, smuggled payloads. |

Nothing here checks which SDK features an author-signed extension uses: every grant,
outbound HTTP, secrets, jobs and agent tools are allowed (community contract §1a).

### Submission scanners (`tools/scanners/scan-submission.sh`)

Runs only after Submission rules passed, on a copy of `extensions/<author login>/` from the
merge result, so no configuration of the pull request can steer a scanner. Any finding fails
the job. The scanners read the extension folder; the dependency wheels inside an
author-signed bundle are not unpacked for them (see Known gaps).

| Scanner | Threshold | Notes |
|---|---|---|
| gitleaks 8.30.1 | any finding | default rules plus `.gitleaks.toml` from the base revision; looks inside archives (`--max-archive-depth 3`); inline `gitleaks:allow` comments and ignore files are not honoured. |
| Bandit (hash-pinned) | any finding of the selected tests, `# nosec` ignored, default excludes cleared (`-x ''`: `.git`, `__pycache__`, `.tox`, `*.egg` are scanned too) | Only dangerous-code tests: B102 exec, B307 eval, B301/B302/B506 unsafe deserialisation, B601–B607/B609 processes, B103 permissive chmod, B108/B306 insecure temporary files, B323/B501–B504 disabled TLS verification. Network access (B310, B113) is not tested. |
| Semgrep (hash-pinned, local rules in `.semgrep/`) | any finding, `nosemgrep` ignored, no default ignore list, no size limit (`--max-target-bytes 0`), `--strict`: a file Semgrep can only partly parse fails the job | Python: eval/exec/compile of non-literal strings, starting processes, ctypes/cffi, unsafe deserialisation, dynamic imports and `sys.path`/`sys.modules` changes, writing to absolute paths, `rmtree`, chmod/chown, changing the process environment. JavaScript: eval/`new Function`/string timers, dynamic `import()` of non-relative modules, script elements, `document.write`, WebAssembly, workers, `document.cookie`, `child_process`. Registry rule packs are not used: they are unpinned and flag ordinary network use. |
| OSV-Scanner 2.7.1 | any known vulnerability | Only when a dependency manifest is present (`package.json`, lockfiles, `requirements*.txt`, `pyproject.toml`, …). Run with an empty `--config`, so an `osv-scanner.toml` inside the submission cannot hide a finding. |
| ClamAV | any detection, including archive limits exceeded | Ubuntu package and current signatures (not pinned; see the TODO in `validate.yml`). |

## CI — Tests and lint

`ruff check` and `ruff format --check` (line length 100), `tools/check_teax_drift.py`
(the vendored `teax.py` is byte-for-byte the file recorded in `tools/core-ref.txt`), and
`pytest`. The weekly run also checks that core has that file at that commit and reports when
core's `main` has a newer one.

## Security — Secret scan, Dependency audit, Workflow lint

- **Secret scan**: gitleaks over the pull request's commits (base..head), or the whole
  history on `main`. Any finding fails. `.gitleaks.toml` has one allowlist entry: the `key`
  member of `publishers/<login>.json`, where a publisher's public signing key belongs. The
  default `generic-api-key` rule reports about nineteen random keys in twenty there, for
  their shape alone. The entry is for that rule, that path, a member named exactly `key` and
  the base64 of 32 bytes; every other rule still reads the file, and the same value anywhere
  else is still a finding (a submission folder is scanned by its absolute path, so the entry
  never applies inside one). `tools/scanners/gitleaks-selftest.sh` proves this with the real
  gitleaks before the job scans, and fails the job if the entry lets more through.
- **Dependency audit**: `pip-audit --strict` on every `tools/requirements*.txt`; Bandit on
  `tools/` (medium severity and confidence and above); OSV-Scanner on `tools/`. Bandit runs
  every time. pip-audit and OSV-Scanner run daily and on every push to `main`, and on a pull
  request unless everything it changes is under `extensions/` or `publishers/`
  (`tools/scanners/audit-scope.sh`): a new advisory in the tooling is a property of `main`, not
  of a contributor's submission, and must not fail one. Any other pull request can change what
  is audited or how, so it is audited. When the script cannot tell what the pull request
  changes, the job fails. Any finding fails, except those accepted in `tools/osv-scanner.toml`,
  each with a reason and an expiry date after which it fails again. Today that is seven
  advisories in `mcp` and `wcmatch`, whose versions semgrep pins (1.190.0, the newest release,
  included); the file explains why neither is reachable.
- **Workflow lint**: `actionlint` (with shellcheck), `zizmor` (offline, every severity) and
  shellcheck on `tools/scanners/*.sh`.
  The one suppressed zizmor finding is `dangerous-triggers` on the auto-merge workflow, with
  the reason in the file.

## CodeQL

`security-extended` queries for Python (the tooling and every submission's Python) and for
the workflows (`actions`). On a pull request the SARIF results gate through
`community.cli sarif-gate`: any result of level `error` or with a security severity of 4.0
or more fails. Upload happens on `main` and weekly; a pull request from a fork has no token
that could upload. While the repository is private nothing is uploaded (GitHub's code scanning
needs a paid plan there) and the Scorecard and Security report jobs are skipped; the gate runs
either way.

## Scorecard

OpenSSF Scorecard runs daily on `main` and gates nothing. A check that scores below its
threshold in `tools/scorecard-policy.yml` becomes an alert in the Security tab. The job log
shows each finding (step "Print the findings") and one line `score <check> <score>` for every
check the policy enforces (step "Print the scores"): 0 to 10, or -1 when Scorecard could not
tell. The SARIF file leaves out the score of a check that meets its threshold, so the scores
come from a second run in JSON format. It comes after the upload and may fail without failing
the job.

The policy names the 18 default checks, reports twelve of them and switches off Code-Review,
Contributors, Fuzzing, CII-Best-Practices, Packaging and Signed-Releases on purpose (reasons in
the file). Two thresholds sit at the highest score the design allows: SAST at 7, because
pull-request scans are not uploaded (a fork's token cannot upload), and Branch-Protection at 3,
because the `main` ruleset requires no approvals so that submissions merge automatically. Two
are lowered for a time, because only time can raise the score:

| Check | Threshold | Why | Restore |
|---|---|---|---|
| Maintained | 0 | Scorecard scores a repository younger than 90 days 0, whatever its activity | to 1 after 2027-03-14 |
| CI-Tests | 9 | Pull request #1 was merged before the checks existed: 15 of 16 merged pull requests were checked on 2026-12-25 | to 10 once the job prints `score CI-Tests 10` |

Nothing restores a threshold by itself; it takes a pull request that the owner merges. A test
pins every threshold.

## Security report

`community.cli security-report` prints the open code scanning alerts on `main` and, for each
tool and category, the newest analysis with its time, commit, number of results and any error
GitHub reports, to the job log and the run summary. GitHub shows code scanning alerts only to
people with write access and to tokens with the `security-events` permission. The log and the
summary of a run in a public repository are publicly readable, so this publishes the open
alerts. The log format is fixed (`tools/community/security_report.py`).

- The token can read the repository and the code scanning alerts and change nothing. The job
  installs nothing and checks out only the branch it runs on, `main` on the schedule.
- Rule names, paths and messages can come from submitted code. Each is cut to a maximum length
  and kept to one field of one line, and is escaped in the summary, so that neither markup nor
  a web or e-mail address in it becomes a link. The only links the report itself writes point to
  alerts of this repository. A mention or reference in GitHub's own notation (`@name`, `#1`, a
  commit id) can still be linked by GitHub, to a page on GitHub.
- The first line names the commit the report ran on, to compare with the commit of each
  analysis. They differ after an automatic merge, for which GitHub starts no push workflow,
  until the next CodeQL and Scorecard runs.
- At most 1000 alerts and the newest 300 analyses are read. When there are more analyses, the
  report says how far back it read, and calls the list incomplete only when that is less than 8
  days, because CodeQL runs at least weekly.
- The run fails only when the alerts or the analyses could not be read, and then prints no
  count, so a failed run never looks like "no alerts". A complete log ends with
  `report complete`.

## Who sees what, and who acts

"The daily agent" is the owner's daily security agent: a scheduled assistant that runs outside
this repository and has no merge rights.

| What | Where it is seen | Who acts |
|---|---|---|
| Code scanning alerts (CodeQL, Scorecard) | Security tab; printed by the Security report workflow, where the daily agent reads them | For a finding in the Python tooling, the tests or the documents the daily agent opens a pull request and the owner merges it. A finding in a workflow or a setting it reports to the owner, with the change to make. The owner dismisses false positives |
| Dependabot alerts and pull requests | GitHub; the daily agent reads them directly | Security updates of `tools/requirements-dev.txt`, `-lint.txt` and `-scan.txt` merge automatically (see Auto-merge); the rest is the owner's |
| Private vulnerability reports | Security tab; the daily agent reads them only if its access allows (see Known gaps) and reports to the owner only | The owner; never through a public pull request, which would reveal the report |
| Listing reports (issues with the label `report`) | Issues; the daily agent assesses them | For a harmful listing the daily agent opens the pull request on `revoked.json`; the owner merges it |
| Runs on `main` | Actions; the daily agent reads failed jobs and the warnings of Publish | The owner |
| Secret scanning alerts | Security tab; GitHub notifies the owner. Neither a workflow token nor the daily agent can read them. Push protection is on | The owner |

## Auto-merge

`tools/community/automerge.py` merges two kinds of pull request: submissions, and Dependabot's
security updates of the pinned scanner, linter and test requirements. A submission is merged
when it is open, not a draft, targets `main`, changes only the author's own paths (so never a
workflow, a tool, a document, `revoked.json` or another account's folder), the author's id
equals the recorded `github_id`, it does not replace a recorded key, and every required check
succeeded for it.

A pull request by Dependabot's account (numeric id 49699333) is never treated as a submission.
It is merged when it is open, not a draft, targets `main`, and:

- the author's login is `dependabot[bot]` and its type `Bot`;
- its branch is in this repository, not in a fork, and starts with
  `dependabot/pip/tools/tooling-security-`, the security group of `.github/dependabot.yml`.
  Version updates and GitHub Actions updates have other branch names; the owner reviews them;
- it only modifies `tools/requirements-dev.txt`, `requirements-lint.txt` or
  `requirements-scan.txt` (`SECURITY_UPDATE_PATHS` in `limits.py`), and adds, removes or
  renames no file. The principle: nothing unreviewed is installed in a job that holds a secret
  or a write token. Those three are installed only by the checks. `tools/requirements.txt` is
  installed by the publish job, next to the signing key and a write token, and by the
  validators, so an update that changes it, alone or with the others, is left to the owner;
- the commit list is complete, and every commit has Dependabot's account as its author and
  GitHub's own account (`web-flow`, id 19864447) as its committer, with a signature GitHub
  reports as valid. GitHub maps the author from an e-mail address anyone can write into a
  commit, so that alone proves nothing; the committer and its signature say that GitHub itself
  made the commit. This is defence in depth against a commit added by somebody with write
  access, since nobody else can push to the branch at all;
- every required check succeeded for it. The Dependency audit runs in full, because the pull
  request changes something outside the submission folders, so an update that leaves another
  advisory open is not merged.

For both kinds:

- **Which runs count.** Workflow runs are listed for the head SHA with `branch` and
  `event=pull_request` filters, newest first, and kept only when their head repository and
  head branch are this pull request's and they ran in this repository; then the check runs
  of those runs' check suites (`filter=all`) are read, and for each required name the newest
  one (highest id) decides. Another pull request on the same commit (a copy pushed from
  another fork) can therefore neither satisfy nor block this one. `filter=latest` on the
  commit's check runs is not used: it picks the latest run across every pull request on
  that commit, which is exactly what must not decide.
- **Freshness.** The workflow run must have started within the last 24 hours and after the
  last commit on `main` that touched `tools/`, `.github/`, `.semgrep/` or `revoked.json`.
  Otherwise a submission is left open with "push a commit or close and reopen the pull request
  to run the checks again", and a security update with the advice to comment
  `@dependabot rebase` (or `@dependabot recreate`) on it: a commit by anybody else, such as
  the one "Update branch" adds, would leave it to the owner for good, and closing it tells
  Dependabot to drop the update.
- **Second look.** Right before the merge the pull request is read again: it must still be
  open, not a draft, targeting `main` and at the same head commit.
- **Merge.** Squash, with `sha` set to that head commit (a later push makes the merge fail),
  a title the job builds from the validated key and version ("Submission from <login>: …
  (#n)"), or "Security update of the pinned requirements (#n)", and an empty message, so no
  author text reaches `main`'s history. GitHub starts no push workflow for a merge made with
  the workflow token, so the next daily Security run is the first to audit `main` after it.
- **Robustness.** Each pull request is evaluated in its own `try`; one that fails to
  evaluate is reported and the sweep goes on. After merging a security update the sweep stops:
  the merge changed `tools/` on `main`, so every other pull request's results are stale. The
  summary names the ones not evaluated, and the next run takes them up. On `workflow_run` only
  the pull requests at that run's head SHA are evaluated (the SHA is a hint, never trusted for
  anything else); the 30-minute schedule sweeps every open pull request.

The job installs nothing, runs on the runner's `python3` with the standard library only, and
checks out only `main`.

## Publish

`tools/community/publish.py`, in two invocations with two pushes, so nothing a submission
does can stall a revocation:

- **Phase 1, "Apply revocations"** (`--revocations-only`, no secret, no network, no
  validation): reads `revoked.json` and the previous index, drops every entry that is
  revoked (key, version, publisher login, or a publisher record whose `github_id` is a
  revoked account's), whose folder is gone from `main`, or whose bundle is not on `dist`
  with its recorded hash, writes `index.json`, and the next step pushes it. This runs and
  pushes before any candidate is looked at.
- **Phase 2, "Build new versions"** (the only step with `COMMUNITY_SIGNING_KEY`): a version
  already listed is **immutable**: it is kept as it is (unless phase 1 dropped it), never
  re-validated and never looked up on PyPI again. Only new versions are candidates. Revoked
  publishers, revoked keys and versions and malformed folder names are skipped before any
  validation. Candidates are taken oldest first (by the time their folder last changed on
  `main`) within a **15-minute budget**; the rest wait for the next hourly run with a
  notice. When the index already holds 2000 entries, listed entries stay and every new one
  is refused with a warning ("NOT LISTED, the index is full").

For each new version:

1. The newest first-parent commit of `main` that touched the folder must be old enough by its
   **committer** date. GitHub sets the committer date when it squash-merges; an author date is
   whatever the submitter's git said (`git commit --date`), so it is never used. Following
   first parents only keeps the commits of any merged side branch, whose dates their author
   chose, out of the calculation. The wait is the same for data and author-signed extensions:

   | Version | Wait |
   |---|---|
   | A first version, or any version of a key the index does not hold (never listed, or dropped by a revocation) | 48 hours |
   | An update of a listed extension | 24 hours |
   | An update when `revoked.json` names its key, with any version | 48 hours |
   | An update that adds an entry to `capabilities` in `extension.json` | 48 hours |
   | An update of an author-signed extension whose publisher key differs from the listed `publisher_key`, or is missing | 48 hours |
   | An update that adds an entry to `grants` in `extension.json` | 48 hours |
   | An update that adds, changes or removes `backend/requirements.txt`, which pins every third-party wheel by hash | 48 hours |
   | An update that cannot be compared: its capabilities or grants are not lists of strings, or the listed bundle is not on `dist` with its recorded hash, does not open safely, or holds no manifest for the listed key and version | 48 hours |

   The wait is the only window to revoke a harmful version that was merged automatically. An
   update reaches instances that already trust the publisher, so one that asks for more, or
   that gives a reason for doubt, gets the full window. The reference is always the listed
   version, not the previous one on `main`: capabilities and key come from its index entry,
   grants and the hash of `backend/requirements.txt` from the signed manifest in its bundle.
   The notice of a waiting version names the wait and, for an update held for 48 hours, the
   first reason that applies. When phase 1 dropped the entry because its bundle is missing or
   changed on `dist`, the next version waits as a first version.
2. The folder must pass every validator again (the extension and wheel rules, including the
   20-wheel cap, before any PyPI lookup), the name must not be taken by an earlier listing,
   and the publisher must be under the listing cap.
3. Nothing revoked (extension, version, or publisher) is published.
4. Data bundles are packed from an allow-listed copy of the folder and signed with the
   community key. The key goes from the environment straight to teax's `pack` in memory: it
   is removed from the process environment first and never written to disk or passed to a
   subprocess (stronger than the temporary key file the design asked for). The fresh bundle
   is verified before it is written.
5. Author-signed bundles are copied byte for byte after the validators re-verified them.
6. A bundle file on `dist` is never rewritten. For an author-signed bundle, different bytes
   under the same name skip that extension. A data bundle is not byte-reproducible (zip timestamps),
   so a rebuild is compared by its whole signed manifest instead (`teax pack` writes no
   timestamp into it): any difference skips that extension. Otherwise the existing file is
   kept as is.
7. When the newest version cannot be published yet, the entry already in the previous index
   is kept (its bundle is on `dist`), unless phase 1 dropped it.

Without `COMMUNITY_SIGNING_KEY` the run publishes author-signed entries and the revocation
lists, keeps data entries whose bundles are already on `dist`, and prints a notice for every
data bundle it did not build.

**Failures.** One extension that cannot be built (a bundle that does not verify, an immutable
file with new bytes, any exception while checking or building it) is skipped: it is listed
as a warning and in the run summary, keeps its previous entry if it has one, and every other
extension still publishes. A failure outside one extension (an invalid `revoked.json`, a
secret that does not match `tools/community-public-key.txt`, unreadable git history, an
index entry whose bundle is not on disk with the recorded hash and size) fails the run:
`index.json` is not written, the command exits non-zero, and the push step, which has no
`if:` override, does not run. A phase 2 failure cannot undo phase 1: its push already
happened. Every file is written to a temporary file in the same folder
and moved into place with `os.replace`, bundles first and `index.json` (which carries the
revocation lists) last. The push step also does nothing when the publisher reports that the
index did not change (`--changed-flag`).

## Known gaps

- **Not pinned.** ClamAV is Ubuntu's package and its signature database is downloaded fresh
  on every run (`TODO(owner)` in `validate.yml`). The Scorecard job uses the scorecard CLI
  built with `go install` at a pinned version instead of `ossf/scorecard-action`, which has
  no pinned SHA available yet (`TODO(owner)` in `scorecard.yml`). Because the CLI is run
  directly, the job sets the `ENABLE_SARIF` switch and passes the policy
  `tools/scorecard-policy.yml` itself; without them the CLI refuses SARIF output (the action
  brings both on its own). The Go toolchain is the runner's own (the tools it builds are pinned
  and checked against Go's checksum database). Dependabot does not watch the Go-installed tools.
- **Secret scanning alerts are the owner's alone.** GitHub gives them neither to a workflow
  token nor to the daily agent, so no report here mentions them. Only GitHub's own notification
  tells the owner of one.
- **Nothing in this repository dismisses an alert; the owner does.** Until then an alert that
  needs no change stays open and stays in every report. The tokens of the CodeQL and Scorecard
  jobs could dismiss one, because uploading results needs `security-events: write`; no step
  does.
- **The daily agent may not see private vulnerability reports.** GitHub returns an unpublished
  report only to an administrator, a security manager or a collaborator on that report. With any
  other access the list is empty, without an error, so "no reports" and "no access" look the
  same. Until the owner has confirmed it once with a test report (`docs/owner-setup.md` §5),
  count on GitHub's own notification only.
- **Automatic security updates are not reviewed.** An auto-merged security update of the scan,
  dev or lint pins is installed, unreviewed and with no cooldown, by the pull-request checks
  (read-only token, no secret), including the scanners that decide whether a submission
  passes. The required checks test it for known advisories and that the test suite passes, not
  for a malicious release.
- **The shorter wait of an update catches a declared widening only.** Within what the listed
  version already declared, an update of an author-signed extension can replace all of its
  code, or ship a wheel that version pinned but left out, and the content of a data extension
  can grow; each is listed after 24 hours.
- **Dependency wheels are not scanned.** A third-party wheel in an author-signed bundle is
  proven to be the exact file PyPI serves for the version and hash pinned in
  `requirements.txt`, and OSV-Scanner checks the pins for known vulnerabilities. Its code is
  not read by gitleaks, Bandit, Semgrep, ClamAV or the obfuscation rules.
- **A private key pasted as the public one.** Both halves of a signing key are 32 bytes in
  base64, so no secret scanner tells them apart, and the Secret scan lets that shape through
  in a publisher record. When the pull request carries a bundle signed with that key, the
  Submission rules recognise the mistake and say so. A record that sets a key with no signed
  bundle yet is not checked this way. Either way the key is public from the push on: the
  author makes a new pair.
- **Fork branch names are the author's.** The check-run lookup filters on the pull
  request's head repository and branch, both reported by GitHub; a second pull request
  from another fork with the same branch name is told apart by the head repository only.
- **Rulesets cannot be tested from here.** The code-owner review, the bypass mode and the
  `dist` ruleset are settings; `docs/owner-setup.md` §5 says how the owner checks them.
- **Heuristics, not proof.** The obfuscation and minified-code thresholds, the Semgrep rules
  and the Bandit tests reduce accidents and catch the obvious; they do not prove that code is
  safe. An author-signed extension can do whatever the SDK and its operator allow once its
  key is trusted.
- **Revocations are advisory on instances.** Turbo EA removes a revoked listing from the
  catalogue, refuses installs and updates, and flags an installed copy, but never disables
  or uninstalls it by itself.
- **Community key rotation needs a core release.** Instances on an older core keep trusting
  a retired community key until they upgrade.
