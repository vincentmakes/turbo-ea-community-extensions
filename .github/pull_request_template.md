<!--
Submitting or updating an extension? Read CONTRIBUTING.md first. A submission changes only
extensions/<your login>/<name>/ and publishers/<your login>.json, and nothing else.
Anything else (documentation, tools, workflows) is reviewed by the owner by hand.
-->

## What this adds or changes

<!-- One or two sentences: which extension, which version, what it does or what changed. -->

## Submission checklist

- [ ] This pull request changes only `extensions/<my login>/…` and `publishers/<my login>.json`.
- [ ] The extension key is `community-<my login>--<name>` (data) or `local-<my login>--<name>` (author-signed), and the folder is `extensions/<my login>/<name>/`.
- [ ] The version is higher than the one already merged (for an update), and `CHANGELOG.md` has a `## [<version>]` entry for it.
- [ ] The folder has a non-empty `LICENSE`, and I have the right to share everything in it under that licence.
- [ ] The name, description and content contain no advertising, links in the listing text, or personal data.
- [ ] Author-signed only: `dist/<key>-<version>.teax` is packed from exactly the committed files and signed with the key in my `publishers/<login>.json`; my private key is not in this pull request.
- [ ] I understand that a merged extension of either kind is published 48 hours after merge (an update after 24 hours, or 48 in the cases CONTRIBUTING.md lists), and that the owner can revoke a listing or a publisher at any time.
