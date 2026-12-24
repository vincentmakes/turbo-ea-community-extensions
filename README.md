# Turbo EA community extensions

A library of extensions for [Turbo EA](https://github.com/vincentmakes/turbo-ea), shared by the
people who use it. Anyone with a GitHub account can submit one by pull request; Turbo EA
instances read the published list and let an administrator install from it.

> **Not built or reviewed by Turbo EA.** Every extension here is written and maintained by its
> publisher. The automation in this repository checks the files that are submitted (see
> [SECURITY_PIPELINE.md](SECURITY_PIPELINE.md)); it does not review what an extension does, and
> nobody guarantees that an extension is correct, safe or maintained. Install only what you
> have read or what comes from a publisher you trust.

## The two kinds of extension

| | Data extension | Author-signed extension |
|---|---|---|
| Key | `community-<publisher>--<name>` | `local-<publisher>--<name>` |
| What it may contain | Content-pack data (card types, relation types, principles, regulations, tags, cards, relations…) and extra card fields of built-in field types. No code, no calculations, no surveys, no logo. | Anything a Turbo EA extension can contain: backend code, UI code, every SDK grant, jobs, outbound HTTP, secrets, every content sheet, a logo. |
| Who signs the bundle | This repository's pipeline, with the community key | The publisher, with their own key, on their own machine |
| When it is listed | 48 hours after the merge for a first version, 24 hours for an update ([exceptions](CONTRIBUTING.md#the-wait-before-publishing)) | The same |
| What an instance needs | Nothing beyond a Turbo EA release that ships the community public key | The operator adds the publisher's public key to `EXTENSION_LOCAL_PUBLIC_KEYS` |
| How Turbo EA applies it | Append-only: it never changes a row that already exists, and the pack's links (relations, tags, child cards) may only point at what the same pack version creates. Added card fields are `comm_…`, never required and never count in data quality; principles arrive inactive and regulations disabled until an administrator switches them on; updates send users no notification | Like any self-built extension |

`<publisher>` is the publisher's GitHub login in lower case. An extension belongs to the GitHub
account that first submitted it, for good: only that account can publish updates.

### Why data extensions are safe to sign automatically

Turbo EA refuses any code, any grant and any non-data file in a `community-*` bundle, at
install and again at every start, and applies its data without overwriting or linking to
anything already there (the full list is in
[CONTRIBUTING.md](CONTRIBUTING.md#what-a-data-extension-may-do)). So even if this
repository's pipeline or its signing key were compromised, the worst a community
bundle could do is add rows an administrator did not want; it cannot run code on an instance.
That is what lets this repository sign data extensions without a human approving each one.

### How trust works for author-signed extensions

This repository never signs code. A publisher signs their bundle with their own key and
commits the public half in `publishers/<login>.json`. The listing shows that key and its
fingerprint. An instance installs the extension only after its operator has added the
publisher to the backend setting `EXTENSION_LOCAL_PUBLIC_KEYS`:

```
EXTENSION_LOCAL_PUBLIC_KEYS=alice=<alice's base64 public key>
```

A named entry like this verifies `local-alice--…` bundles and nothing else. Adding it means
trusting that publisher's code with the whole instance: backend code runs inside the Turbo EA
backend process, UI code runs in every user's browser session. If the publisher later changes
their key (see below), Turbo EA reports a key mismatch and installs nothing until the
operator updates the entry. The repository's checks (signature, bundle equals the committed source, scanners)
make sure that what you install is what is published here, readable, and free of the issues
the scanners know about; they do not make the code trustworthy. Third-party Python packages
an author-signed bundle ships (at most 20) are only proven identical to the files PyPI
serves for the pinned versions and hashes, and checked against known vulnerabilities;
**their code is not scanned**.

A publisher who replaces their key does so through a pull request the owner reviews by hand;
until you update your `EXTENSION_LOCAL_PUBLIC_KEYS` entry, your instance reports a key
mismatch for their new versions.

## Installing an extension (administrators)

1. In Turbo EA, open **Admin → Extensions → Community**. The list comes from this
   repository's `dist` branch (`index.json`), fetched by your instance.
2. Pick an extension, read its description and follow the link to its source here.
3. Data extension: **Install**, check the preview of the rows it adds, then apply.
4. Author-signed extension: if the publisher is not trusted yet, the page shows the line to
   add to `EXTENSION_LOCAL_PUBLIC_KEYS`. Read the source, add the line, restart the backend,
   then **Install**.

Air-gapped instances can download a bundle from the `dist` branch
(`bundles/<key>/<key>-<version>.teax`) and upload it on **Admin → Extensions → Installed**;
the same checks apply.

A listing found to be harmful is revoked here. It disappears from the catalogue and can no
longer be installed or updated; an instance that already has it shows it flagged, with the
reason, on the Installed tab and notifies its administrators once. Turbo EA does not disable
or remove it by itself: the administrator decides.

## Submitting an extension

See [CONTRIBUTING.md](CONTRIBUTING.md). In short: open a pull request that adds
`extensions/<your login>/<name>/` and `publishers/<your login>.json`; if every check passes,
it is merged automatically, and an extension of either kind is published 48 hours later (an
update usually 24 hours later, see [the wait](CONTRIBUTING.md#the-wait-before-publishing)).

## Repository layout

```
extensions/<login>/<name>/   one folder per extension (its own LICENSE inside)
publishers/<login>.json      {"github_id": …, "login": …, "key": …}, one per publisher
revoked.json                 revoked extensions and publishers (owner only)
tools/                       validators, auto-merge, publisher, vendored teax.py
.github/                     workflows, issue and pull request templates, CODEOWNERS
```

The published `index.json` and bundles live on the `dist` branch.

## Licences

The tooling and documentation in this repository are under the MIT licence ([LICENSE](LICENSE)).
Each extension is under the licence in its own folder's `LICENSE` file, chosen by its
publisher.

Security: see [SECURITY.md](SECURITY.md). Report a problem with a listing with the
[report form](../../issues/new?template=report.yml).
