# Security

## Reporting

- **A vulnerability in an extension, or in this repository's automation** (a way to get
  something merged or published that should not be, to update someone else's extension, to
  reach the signing key): report it privately through
  [Security → Report a vulnerability](https://github.com/vincentmakes/turbo-ea-community-extensions/security/advisories/new).
  Do not open a public issue. Include the extension key or the file, what you found and how
  to reproduce it.
- **A harmful, spam or broken listing** that is not a vulnerability: use the
  [report form](https://github.com/vincentmakes/turbo-ea-community-extensions/issues/new?template=report.yml).
- **A vulnerability in Turbo EA itself**: report it to
  [Turbo EA](https://github.com/vincentmakes/turbo-ea/security), not here.

The owner can revoke an extension, a version or a publisher at once. On an instance's next
index fetch the listing leaves the catalogue and installing or updating it is refused; an
installed copy is flagged on the Installed tab with the reason and administrators get one
notification from the daily check. Turbo EA never disables or uninstalls an extension
because of a revocation: the administrator decides.

## What the automation guarantees

- A pull request is merged without a person only when it changes nothing but its author's
  own extension folder and publisher record, comes from the GitHub account recorded for that
  publisher, and passed every required check on the exact commit that is merged.
- A data extension's bundle contains only data and was signed by this repository's pipeline
  from the files on `main`.
- A version of either kind of extension is listed only after its files sat on `main` for 48
  hours, or for 24 hours when it is an update of a listed extension that adds no capability or
  grant, keeps its backend dependency pins and the listed signing key, and has no revoked
  version. An update that cannot be compared with the listed version waits 48 hours.
- An author-signed bundle verifies against the publisher's recorded key, and every file in
  it is the committed source (wheels: every `.py` byte-equal to the committed source, or a
  third-party wheel byte-equal to the file PyPI publishes).
- A published bundle file is never replaced; a new version gets a new file.
- No job that handles pull request content has a secret or a write token.

## What it does not guarantee

- That an extension is correct, useful, maintained or safe to run. The scanners find known
  patterns (secrets, malware signatures, known-vulnerable dependencies, a short list of
  dangerous code constructs); they do not understand what code does. An author-signed
  extension can do anything its operator lets it do once its key is trusted.
- That a publisher is who they say they are. A publisher is a GitHub account, nothing more.
  A compromised account can publish a harmful update to its own extensions: a data update is
  still data-only and append-only in Turbo EA, and an author-signed update needs the
  publisher's private key as well (a new key shows as a key mismatch on instances).
- That data is accurate. Data extensions are applied append-only, so they never overwrite
  what an instance already has, but they can add misleading rows.
- Anything about a bundle obtained from somewhere other than this repository's `dist` branch.

How each check works and what it blocks: [SECURITY_PIPELINE.md](SECURITY_PIPELINE.md).
