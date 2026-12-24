# Submitting an extension

A submission is a pull request that changes only two things:

- `extensions/<your login>/<name>/` — your extension's folder;
- `publishers/<your login>.json` — your publisher record.

`<your login>` is your GitHub login in lower case. If every check passes, the pull request is
merged automatically, without waiting for anyone. Anything else (a fix to these documents, a
change to the tools) is welcome too, but it is not a submission: the owner reviews and merges
it by hand.

Want anything beyond what a data extension may hold (code, grants, calculations, surveys, a
logo)? Publish it **author-signed**: instances install it once their operator trusts your key.

## Before you start

- Your GitHub account must be at least 30 days old.
- You need Python 3.11 or later and the `cryptography` package for `teax`, Turbo EA's
  extension tool. A copy is in this repository: `tools/teax.py`.
- Every extension carries its own `LICENSE` file. By submitting, you confirm that you have
  the right to share everything in the folder under that licence. Choose any licence you
  like; for data, CC BY 4.0 and CC0 are common, for code MIT and Apache-2.0.

## Your publisher record

The first submission creates `publishers/<your login>.json`:

```json
{
  "github_id": 1234567,
  "login": "alice",
  "key": null
}
```

- `github_id` is your account's numeric id (`https://api.github.com/users/<login>` shows it as
  `id`). It is recorded for good: from then on, only the account with that id can change
  anything under `extensions/<your login>/`. If you rename your account, or someone
  registers your old login, the new owner of the login cannot touch your extensions.
- `login` is your login in lower case and equals the file name.
- `key` is your public signing key for author-signed extensions, or `null` if you only
  publish data extensions. Setting it for the first time (from `null`) is an ordinary
  submission and is merged automatically. `github_id` and `login` can only be changed by the
  owner.

### Rotating your key

Replacing a key that is already recorded is **never merged automatically**: the owner
reviews a rotation by hand, because a stolen GitHub account must not be able to swap in its
own key. The checks pass and leave a note; the pull request then waits for the owner. Ship
the rotation in its own pull request, with every extension re-signed under the new key.
After the merge, instances whose operator pinned your old key see a key mismatch for your
new versions until that operator updates the key they trust; tell them in your changelog.

## A data extension, step by step

1. Fork this repository and create a branch.
2. Create `extensions/<your login>/<name>/`. `<name>` is lower-case letters, digits and single
   hyphens, for example `iso27001-controls`. The whole key
   `community-<your login>--<name>` must be at most 64 characters.
3. Put these files in it (a complete example is in
   [`tests/fixtures/data-example/`](tests/fixtures/data-example/)):

   ```
   extension.json          the manifest
   content/*.json          the data (one or more files)
   CHANGELOG.md            with a "## [<version>]" entry
   LICENSE                 non-empty
   README.md               optional
   ```

   `extension.json`:

   ```json
   {
     "key": "community-alice--cloud-principles",
     "name": "Cloud architecture principles",
     "version": "1.0.0",
     "description": "Five architecture principles for cloud workloads, each with a rationale and its implications.",
     "core": { "min": "2.244.0" },
     "capabilities": ["content"],
     "content": ["content/principles.json"]
   }
   ```

   A content file maps Turbo EA's workspace sheet names to rows, in the shape Turbo EA's
   workspace export produces. Build the content on a test instance, export the workspace and
   copy the sheets you need. Allowed sheets: `CardTypeCategories`, `CardTypes`,
   `RelationTypes`, `StakeholderRoles`, `Principles`, `ComplianceRegs`, `ResourceTypes`,
   `TagGroups`, `Tags`, `Cards`, `CardTags`, `Relations`. The rules Turbo EA applies to this
   data are in [What a data extension may do](#what-a-data-extension-may-do) below.
4. Check it: `python tools/teax.py lint extensions/<your login>/<name>`. `teax lint` reports
   every rule of the next section.
5. Add `publishers/<your login>.json` (first submission only).
6. Open the pull request against `main`. The checks report every problem at once in the
   job summary of **Submission rules**.
7. When all checks are green, the pull request is merged. 48 hours after the merge (usually
   24 for an update, see [The wait before publishing](#the-wait-before-publishing)), the
   publishing job signs the bundle and lists it.

## What a data extension may do

Turbo EA installs a data extension **append-only**: it adds rows and never changes or links
to what an instance already has. It checks these rules when the pack is installed and again
at every start, and `teax lint` reports them, so a pack that breaks one never gets past the
checks here.

**Links stay inside the pack.**

- Relations, card tags, tags and child cards may only point at cards and tag groups that the
  same version of your pack creates on that install. A relation of an existing relation type,
  or a card of an existing card type, is fine; the types are vocabulary, not data.
- A later version of your pack cannot link to what an earlier version created: each version's
  links must point at rows that version itself creates.
- If a card or tag group with the same name already exists on the instance, the pack does not
  create it, so a link to it points at the administrator's own data: the install is refused.
  Choose names that will not clash.

**Fields added to existing card types** (`metamodel.field_sections`):

- built-in field types only;
- each field key starts with `comm_` (letters, digits and `_` after it, at most 64 in all);
- a field is never `required`, and its `weight` is `0` or left out (Turbo EA sets it to 0, so
  your fields never count in anyone's data quality score);
- no `placement`: the instance decides where your section goes;
- labels, group names, section names and their translations: plain single-line text of at
  most 80 characters, no link (help texts: at most 200); at most 100 fields per section, 200
  options per field, 50 subtypes per card type.

**Ignored or refused.** A pack cannot set `built_in` on anything, make relation types or tag
groups mandatory (`source_mandatory`, `target_mandatory`, `mandatory`), make a stakeholder role
required (`required`), give `role_permissions` on a card type, or give a card an approval
status other than draft. Any other value for these is refused; leave them out. Principles
always arrive **inactive** and compliance regulations **disabled**: an administrator switches
them on.

A subtype your pack adds to an existing card type is left out when that card type has no
subtypes yet on the instance and the instance lists Subtype among the type's required
attributes: the first subtype would make Subtype required on every card of that type. The
instance decides this when the pack is installed, so neither `teax lint` nor the checks here
can see it. The pack still installs; only that subtype is not added.

**Limits.**

- At most 5000 content rows, and at most 5 MiB of files (Turbo EA itself allows 8 MiB; this
  library is stricter).
- `version` is strictly `MAJOR.MINOR.PATCH` (digits only, no `v`, no pre-release).
- `name`, `description`, `vendor`, `license` and `changelog` in `extension.json` are plain
  text on **one line**, with no hidden or bidirectional characters (zero-width spaces and
  joiners, direction marks, line separators). The description is at most 2000 characters;
  put longer text in `README.md`. `vendor` and `license`: at most 100 characters,
  `changelog`: at most 200. `homepage`, if set, is an `https://` URL.
- Only the manifest keys Turbo EA knows for a data pack, and only `content` and `metamodel`
  as capabilities.

**Updates are quiet.** When an instance updates your data pack, its users get no notification;
administrators see the new version on the Installed tab.

## An author-signed extension, step by step

1. Create a signing key once and keep the private half off GitHub:

   ```bash
   python tools/teax.py keygen
   ```

   Put the printed `TEAX_PUBLIC_KEY` value in `publishers/<your login>.json` as `key`.
   Only that one: the two values look alike, and a `TEAX_PRIVATE_KEY` pushed to GitHub is
   public for good. If it happens, create a new pair and never use the old one.
2. Create `extensions/<your login>/<name>/` with the key `local-<your login>--<name>`. A
   complete example built from Turbo EA's `local-hello` sample is in
   [`tests/fixtures/code-example/`](tests/fixtures/code-example/), and a connector that uses
   several grants, a stored secret and an outbound API in
   [`tests/fixtures/code-connector/`](tests/fixtures/code-connector/). The authoring guide is
   [Building your own extension](https://github.com/vincentmakes/turbo-ea/blob/main/docs/admin/extension-authoring.md).

   ```
   extension.json
   CHANGELOG.md, LICENSE, README.md (optional), logo (optional, the manifest's "logo")
   backend/            Python source of your package (pyproject.toml + package)
   frontend/           UI source, readable (not minified)
   content/            optional content-pack data (every sheet Turbo EA allows)
   dist/<key>-<version>.teax   the bundle you signed
   ```
3. Build the wheel and the bundle **from exactly the committed files**:

   ```bash
   SRC=extensions/alice/hello
   pip wheel --no-deps -w build-wheels $SRC/backend
   mkdir -p /tmp/stage && cp -R $SRC /tmp/stage/hello && rm -rf /tmp/stage/hello/dist
   mkdir /tmp/stage/hello/wheels && cp build-wheels/*.whl /tmp/stage/hello/wheels/
   python tools/teax.py lint /tmp/stage/hello
   python tools/teax.py pack /tmp/stage/hello --key-file my-signing.key \
     --out $SRC/dist/local-alice--hello-1.0.0.teax
   ```

   Do not commit `wheels/`: the checks read your wheel from the signed bundle and compare
   every `.py` file in it with your committed `backend/` source.
4. Third-party Python packages: ship them as `py3-none-any` wheels in the bundle, pin each
   one with its hash in `backend/requirements.txt` (`name==version --hash=sha256:…`, as
   `pip-compile --generate-hashes` writes it), and use the exact file PyPI publishes. At
   most 20 dependency wheels per bundle. The checks compare every byte with PyPI and run
   OSV-Scanner on the pins; **they do not scan the code inside dependency wheels**: what is
   proven is that each wheel is the file PyPI serves for that pinned version and hash.
5. Open the pull request. When the checks pass it is merged, and the first hourly publishing
   run after the wait lists it: 48 hours for a first version, usually 24 for an update, as for
   a data extension (see [The wait before publishing](#the-wait-before-publishing)). Instances
   still install it only after their operator trusts your key.

A logo is a PNG, JPEG or WebP file (its first bytes must say so). **SVG files are not
accepted** anywhere in a submission, logo included: an SVG is a document that can carry
script. Turbo EA's `local-hello` sample ships an SVG logo; convert it before you submit.

What the checks look at for an author-signed extension is the artefact, never which SDK
features it uses: every grant, the network, secrets, jobs and agent tools are allowed. They
refuse a bundle that does not verify against your key, a bundle that differs from the
committed source, unsafe archives, minified or obfuscated code, imports of Turbo EA internals
other than the SDK, and what the scanners report (secrets, malware, known-vulnerable
dependencies, and genuinely dangerous code such as `eval` of dynamic strings, starting
processes, loading native code, unpickling data, dynamic imports). Semgrep runs in strict
mode: **a file it cannot fully parse fails the job**, whatever it contains, so keep your
source in syntax current Semgrep understands. Bandit scans every Python file, including
under folders such as `__pycache__` or `.tox` that it would normally skip.

## The rules every submission must pass

Ownership

- Only `extensions/<your login>/**` and `publishers/<your login>.json` change; a rename that
  moves files out of someone else's folder counts as touching it.
- Your account id equals the recorded `github_id`; you never change `github_id` or `login`.
- A listing cannot be deleted by a submission (open an issue instead).

Limits

- Account at least 30 days old; personal accounts only (no bots or organisations).
- At most 3 of your pull requests merged in any 7 days.
- One open submission pull request at a time.
- At most 10 listings per publisher.
- A listing name not already used by another listing (compared case-insensitively).

Listing text

- `name`: at most 80 characters of ASCII letters, digits, spaces and `. , : ; ( ) & ' + / ! ? # _ -`.
- `description`: at most 2000 characters; one line in a data extension, line breaks allowed
  in an author-signed one. `summary` (if you set one in an author-signed manifest; otherwise
  the first line of the description is used): at most 160, one line.
- No leading or trailing spaces; no URL, web address, domain name, e-mail address, HTML or
  markdown link in any of them; no control characters; no hidden or bidirectional
  characters: overrides, isolates, zero-width spaces and joiners, direction marks, line and
  paragraph separators. Turbo EA drops a listing that carries one, even where a script such
  as Persian would normally use a joiner; write the listing text without them (text inside
  content files may keep them).
- Inside content files and documents, every link is `https://`.

Structure and size

- The key has the right shape for its kind and its name part equals the folder name.
- `teax lint` passes; a data extension also passes Turbo EA's data-only rules (see
  [What a data extension may do](#what-a-data-extension-may-do)).
- A non-empty `LICENSE`; a `CHANGELOG.md` entry `## [<version>]` for the version.
- Data extension: at most 5 MiB in total and 5000 content rows; no `backend/`, `frontend/`
  or `dist/`.
- Author-signed: the bundle is at most 5 MiB; each source or text file at most 512 KiB; at
  most 20 dependency wheels; no SVG files.
- No symbolic links, hidden files, empty folders or executable files.
- No control character in any path, folder name, key or version (a trailing newline
  included).

## Updates

Change the files, raise `version` (any change to a merged extension needs a strictly higher
version: a merged version is never changed), add the `CHANGELOG.md` entry, re-sign the
bundle for an author-signed extension, and open a pull request from the same account. The
previous version stays listed until the new one has waited: 24 hours, or 48 in the cases
listed in [The wait before publishing](#the-wait-before-publishing).

## How a pull request is checked

The checks run on the **merge** of your pull request into the current `main`, with the
validators from `main` (never from your branch). A pull request that does not merge cleanly
fails; update your branch. A passed run is valid for 24 hours, and only until `main` changes
its tools, workflows, scanner rules or `revoked.json`: after that the auto-merge job asks
for a fresh run. To re-run the checks, push a commit or close and reopen the pull request.

## The wait before publishing

A version, of a data or an author-signed extension, is listed only when the last change to its
folder on `main` is old enough:

- **48 hours** for a first version. A new version of an extension that is not listed at that
  time, for example because its listing was revoked, counts as a first version.
- **24 hours** for an update of a listed extension.
- **48 hours** again for an update that adds a capability or a grant, changes
  `backend/requirements.txt` or is signed with another key, when a version of the extension
  was revoked, or when the update cannot be compared with the listed version. An update
  reaches instances that already trust the publisher, so one that asks for more, or that gives
  a reason for doubt, gets the full window.

The time is the merge commit's committer date, which GitHub sets when it merges; the wait
gives the owner and other users a window to report and revoke a harmful version before any
instance can see it. The publishing job names the wait that applies to each version it holds
back, and the reason when an update waits 48 hours. A revocation reaches the index at once (a
change to `revoked.json` starts the publisher); instances then stop offering the listing and
flag installed copies, and their administrators decide whether to disable or uninstall them.
