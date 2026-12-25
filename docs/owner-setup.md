# Owner setup

What the repository owner configures on GitHub, once, before the library takes submissions.
None of it is done by the workflows; until it is done, the automation is not safe to rely on.
Auto-merge and publish stay off until the last step (§6) switches them on; the checks on pull
requests run from the first push.

The default branch must be `main`: scheduled workflows run from the default branch, and the
auto-merge and publish jobs run only there.

## 1. Before making the repository public

1. **Generate the community signing key** on a trusted machine, with Turbo EA's `teax`:

   ```bash
   python tools/teax.py keygen
   ```

   It prints `TEAX_PRIVATE_KEY` and `TEAX_PUBLIC_KEY` (base64, raw Ed25519).
   - Put `TEAX_PUBLIC_KEY` on the first non-comment line of
     `tools/community-public-key.txt` (through a pull request).
   - Give the same public key to Turbo EA's `DEFAULT_COMMUNITY_PUBLIC_KEYS`
     (`backend/app/core/extension_signing.py` in core) under key id `community-1`. Instances
     trust data bundles only once they run a core release that carries it.
   - Keep the private key offline as well as in the secret below; nothing in this repository
     can recover it.
2. **Create the environment `publish`** (Settings → Environments):
   - Deployment branches and tags: **Selected branches**, only `main`.
   - Environment secret `COMMUNITY_SIGNING_KEY` = `TEAX_PRIVATE_KEY`.
   - No required reviewers (the job runs every hour); do not allow administrators to bypass
     the branch rule.
   - Never add this secret at repository or organisation level.
3. **Actions** (Settings → Actions → General):
   - Actions permissions: **Allow owner, and select non-owner, actions and reusable workflows**,
     with "Require actions to be pinned to a full-length commit SHA" on, and allow exactly:
     `actions/checkout@*`, `actions/setup-python@*`, `github/codeql-action/*`.
   - Fork pull request workflows from outside collaborators: **Require approval for
     first-time contributors who are new to GitHub**, so the library runs without your
     approval wherever possible. What it does: the workflow runs of a pull request from a
     recently created GitHub account that has never contributed here wait until you click
     "Approve and run"; until then no required check exists, so the auto-merge job leaves
     the pull request open. It is a speed bump against freshly made throwaway accounts using
     the runners (spam, mining). What it does **not** do: it is not a security boundary. The
     `pull_request` workflows get a read-only token and no secret whether or not a run was
     approved; an account older than GitHub's "new" threshold, or one that has had a
     contribution merged here, is never held; and approving a run is not approving the pull
     request (the rule checks and, for owned paths, your code-owner review still decide
     whether it merges). Submissions are refused anyway from accounts younger than 30 days.
     The stricter alternative is **Require approval for first-time contributors**: the runs
     of every account that has not yet had a contribution merged here wait for you, which
     gives you a first look at every new author, at the cost that every new author's first
     submission sits until you click.
   - Workflow permissions: **Read repository contents and packages permissions**;
     "Allow GitHub Actions to create and approve pull requests" **off**.
   - Fork pull request workflows in private repositories: leave off.
4. **Code security** (Settings → Advanced Security):
   - Secret scanning **on**, push protection **on**.
   - Private vulnerability reporting **on** (the issue form and `SECURITY.md` link to it).
   - Dependabot alerts and security updates **on**. The auto-merge of security updates of the
     pinned scanner, linter and test requirements (§2) depends on it: without it Dependabot
     opens none.
   - CodeQL: **default setup off**. `codeql.yml` is the advanced setup; with both on, the
     uploads conflict.
   - While the repository is private, CodeQL does not upload its results to the Security tab
     (it still analyses and gates every pull request), and Scorecard and the Security report are
     skipped: their runs show as skipped. GitHub offers code scanning on a private repository
     only with a paid plan. All of it starts on its own once the repository is public; there is
     nothing to change.
5. **Make the repository public** (Settings → General → Danger zone). Submissions need forks,
   and the index is read from the public `dist` branch.
6. **Labels**: create a label `report` (the issue form applies it).
7. **Collaborators**: nobody but the owner has write access. Required approvals are 0 for
   submission paths and for the pinned scanner, linter and test requirements
   (`tools/requirements-dev.txt`, `-lint.txt` and `-scan.txt`), so anybody with write access
   could merge a submission, or a change to the versions those tools are installed from, by
   hand.

## 2. Ruleset on `main`

Settings → Rules → Rulesets → New branch ruleset, **Active**, target: the default branch.
Bypass list: the owner (Repository admin role), mode **For pull requests only**. Nobody can
push to `main` directly, the owner included; the owner can merge a pull request that a
required check or the code-owner review still blocks (an emergency revocation, a fix to a
broken check). The auto-merge job never bypasses: it merges with the workflow token, which is
not on the list.

- Restrict deletions: **on**.
- Block force pushes: **on**.
- Require linear history: **on**.
- Require a pull request before merging: **on**, required approvals **0**,
  **Require review from Code Owners: on**, "Dismiss stale pull request approvals when new
  commits are pushed" **on**, "Require approval of the most recent reviewable push" **off**,
  allowed merge methods: **Squash** only. Leave that last-push option off: even with zero
  required approvals it demands one approval on every pull request, so the auto-merge job
  could merge nothing. Leave "Require an additional approval for unattributed Copilot pull
  requests" at its default; it has no effect when the ruleset requires zero approvals.
  With `.github/CODEOWNERS`, every path except `/extensions/`, `/publishers/` and the pinned
  scanner, linter and test requirements (`/tools/requirements-dev.txt`, `-lint.txt` and
  `-scan.txt`) is owned by you: a pull request that changes a workflow, a tool, a rule,
  `revoked.json` or a document cannot merge until you approve it, while a pure submission needs
  no review and the auto-merge job can merge it. Those three files have no owner so that the
  job can also merge Dependabot's security updates of them; it leaves every other pull request
  that changes them open, and the ruleset does not ask for your review there, so look at such a
  pull request before you merge it by hand. `/tools/requirements.txt` stays yours, because the
  job with the signing key installs it: a Dependabot security update that changes it waits for
  you.
- **Never use "Update branch" on a Dependabot security update**, and do not close it to run the
  checks again. "Update branch" adds a commit of yours, and the auto-merge job then leaves the
  pull request to you; closing it tells Dependabot to drop the update. When the auto-merge
  summary says its checks are stale or older than 24 hours, comment `@dependabot rebase` on
  the pull request, or `@dependabot recreate` when the branch is already up to date.
- Settings → General → Pull Requests: untick merge commits and rebase merging, turn off
  "Allow auto-merge" (the bot merges by itself), and set **Default commit message** for
  squash merges to **Pull request title**. The auto-merge job sends its own title and an
  empty body anyway; this keeps a hand merge from copying an author's commit messages or
  pull request description into `main`'s history. Also turn on **Automatically delete head
  branches**. It is safe here: it removes a merged pull request's branch only when that
  branch is in this repository; branches in contributors' forks are never touched, and
  `main` and `dist` are never a pull request's head.
- Require status checks to pass: **on**, "Require branches to be up to date" **off**,
  source **GitHub Actions** for each, exactly these names:

  ```
  Submission rules
  Submission scanners
  Tests and lint
  Secret scan
  Dependency audit
  Workflow lint
  CodeQL (python)
  CodeQL (actions)
  ```

  The auto-merge job requires the same list itself (`REQUIRED_CHECKS` in
  `tools/community/limits.py`); change both together.
- Do not enable "Require deployments to succeed" or code scanning merge protection: the
  CodeQL jobs already gate pull requests through their SARIF results.

## 3. Ruleset on `dist`

A second branch ruleset, target `dist` by name (**create it before the first publish run**; a
ruleset can name a branch that does not exist yet): restrict deletions **on**, block force
pushes **on**, bypass list empty. Without it, the first run creates an unprotected branch. The
publisher only ever adds commits, so it never needs either. Turbo EA instances read the index
from `https://raw.githubusercontent.com/vincentmakes/turbo-ea-community-extensions/dist/index.json`.

## 4. Revoking and blocking

- **Revoke a version or a whole extension**: add an entry to `revoked.json` in a pull
  request and merge it (the owner merges it; it is never eligible for auto-merge). A push to
  `main` that touches `revoked.json` starts the publisher at once; the index drops the
  entries and lists the key in `revoked`. On each instance that reads the index:
  the entry leaves the catalogue, installing and updating it are refused, an installed
  copy is flagged on the Installed tab with the reason, and administrators get one
  notification from the daily check. Turbo EA never disables, uninstalls or quarantines an
  extension because of a revocation (a hostile list must not be able to switch extensions
  off): the operator decides whether to disable or uninstall it.

  ```json
  {
    "extensions": [
      {"key": "community-alice--cloud-principles", "versions": ["1.2.0"],
       "reason": "Contains a link farm in row descriptions.",
       "revoked_at": "2026-12-14T10:00:00Z"},
      {"key": "local-bob--hello", "versions": null, "reason": "Malware.",
       "revoked_at": "2026-12-14T10:00:00Z"}
    ],
    "publishers": [
      {"publisher": "mallory", "github_id": 9876543, "reason": "Spam.",
       "revoked_at": "2026-12-14T10:00:00Z"}
    ]
  }
  ```

  `"versions": null` revokes every version. In a publisher entry, `github_id` is optional
  (a positive integer, the account id from `https://api.github.com/users/<login>`); every
  other field is required. An invalid file stops
  the publisher and every submission until it is fixed (fail closed). The bundle files stay
  on `dist` (they are never rewritten); only the index stops pointing to them.
- **Block a publisher**: add them to `publishers`. This removes every listing of theirs from
  the index and refuses their submissions. The ban binds the account, not only the login:
  a submission whose author id equals the `github_id` in their `publishers/<login>.json`, or
  the `github_id` you put in the revocation entry, is refused, and publish skips any
  publisher record carrying that id, so renaming the account does not get round it. Put
  `github_id` in the entry when the account never had a publisher record (or you plan to
  delete it). The extension folders keep the recorded `github_id`, so a new account under
  the old login cannot update them either. Also block the account (Settings → Moderation options → Blocked users) so they cannot open pull requests
  or issues.
- **Compromised community key**: generate a new key (§1.1) with a new key id. Core has no
  revocation list for key ids; the fix is a core release whose `DEFAULT_COMMUNITY_PUBLIC_KEYS`
  drops the old key id and adds the new one. An instance on that release refuses bundles
  signed with the old key at install and, at its next boot, marks packs already installed
  with it as failed (their files and data are kept) until a re-signed version is installed.
  **Instances on older core releases keep trusting the old key until they upgrade**; nothing
  in this repository can change that. Then replace the secret and
  `tools/community-public-key.txt`, and bump every data extension's version so the next run
  re-signs them under new file names (published files are never rewritten).
- **A bad merge you need to undo quickly**: revoke first (above), then revert in a pull
  request. Never rewrite `main` or `dist`.

## 5. Checking it

- **A test pull request touching `tools/` from a second account** (a fork, with an edit to
  any file under `tools/` except the three requirement files without an owner (§2), for example
  a comment in `tools/community/limits.py`). What you should see:
  - if the account is new to GitHub, the runs wait for "Approve and run"; approve them;
  - **Submission rules** passes with the notice "Not a submission: nothing under
    extensions/ or publishers/ changed. The owner reviews it, unless it is a Dependabot
    security update that the auto-merge job accepts.";
  - **Submission scanners** passes and logs "No submission folder: nothing to scan.";
  - the auto-merge runs show as skipped while the library is switched off (§6); once it is
    on, the next auto-merge run's summary lists it as "left open";
  - every required check passes, so what blocks the merge is the code-owner review: the merge
    box says a code-owner review is required and lists you as the code owner of the changed
    file; as the owner you also see the bypass option to merge without waiting
    for requirements (do not use it here); the second account has no merge button at all.
  If the merge box does not ask for your review, "Require review from Code Owners" is off or
  `.github/CODEOWNERS` has an error (GitHub shows CODEOWNERS errors when you open the file).
  Leave it open; you close it in §6.
- What does fail **Submission rules** is a pull request that changes a submission path and
  also something outside the author's own paths: each such file is reported as
  "<path>: outside your own paths (extensions/<login>/ and publishers/<login>.json)".
- A test submission from the same account (a `publishers/<login>.json` and a data extension
  under `extensions/<login>/`): every required check passes and no review is requested.
  Leave it open; it is merged in §6.
- Scorecard runs daily and does not gate; read its results under Security → Code scanning, or
  in the job log (step "Print the findings"; "Print the scores" shows the score of every
  enforced check). While the repository is private its runs show as skipped, and CodeQL uploads
  nothing to that tab; both start on their own once the repository is public.
- **Open code scanning alerts**: Actions → Security report → Run workflow. The summary of the
  run lists every open alert on `main` and the newest analysis of each tool, and is publicly
  readable like its log. It also runs daily.
  A failed run means that the alerts could not be read, not that there are none.
- **Dismissing an alert** is up to you, because nothing in this repository does it: Security →
  Code scanning → the alert → Dismiss alert, with a reason. Dismiss only what needs no change; an alert that is fixed closes by itself at
  the next analysis of `main`.
- **Private vulnerability reports and the daily security agent**, once: from a second account,
  send a harmless test report (Security → Report a vulnerability) and check that the agent's
  next report to you mentions it; then close it. GitHub shows an unpublished report only to an
  administrator, a security manager or a collaborator on the report, and gives anybody else an
  empty list without an error. So if the agent does not mention the test report, it cannot read
  any: rely on GitHub's own notification.
- **Secret scanning alerts** are in no report here, because GitHub gives them to no workflow
  token. GitHub sends you an e-mail for one: check that your notification settings let it
  through, and treat such an alert as a leaked secret (revoke it first).

## 6. Switch the library on

Do this last, only after the key, the `publish` environment, the rulesets and the test pull
requests above are done. Until then every auto-merge and publish run shows as skipped; that is
expected.

Settings → Secrets and variables → Actions → **Variables** tab → **New repository variable**:
name `LIBRARY_ENABLED`, value `true`. What you should see:

- the next auto-merge run (within 30 minutes, or run "Auto-merge submissions" by hand) merges
  the test submission from §5 with the title "Submission from <login>: …" and lists the
  `tools/` test pull request as "left open". If more than 24 hours passed since the test
  submission's checks ran, the summary lists it as left open with "check '<name>' is older
  than 24 hours"; close and reopen the pull request to run the checks again, and the
  following auto-merge run merges it. Once the `tools/` test pull request is listed as "left
  open", close it without merging;
- run "Publish index" by hand. The first run creates the `dist` branch with an `index.json`;
  its "Revocations" summary says "0 listing(s) in the index; index changed", and a notice
  from the "Build new versions" step says the test extension is waiting ("… h of the 48 h
  since the last change on main");
- the test extension is published by the first run at least 48 hours after its merge (the
  hourly schedule, or run it by hand): the summary then says "1 listing(s) in the index;
  index changed", and there is no notice "data bundle NOT built because
  COMMUNITY_SIGNING_KEY is not available to this run". If there is, the `publish`
  environment or its secret is wrong.

## Switching it off

Delete the variable `LIBRARY_ENABLED`, or set it to anything other than `true`, to pause
merging and publishing while something is wrong with the pipeline itself. Runs then show as
skipped; pull requests are still checked, and nothing is merged or published until you set it
back to `true`.

This also pauses the publishing of revocations: a change to `revoked.json` does not reach the
index while the switch is off. For a single bad extension or publisher, revoke it instead
(§4) and leave the switch on. The switch is for trouble with the pipeline.
