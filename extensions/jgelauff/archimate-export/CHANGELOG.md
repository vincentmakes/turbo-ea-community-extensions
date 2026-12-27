# Changelog

## [0.6.4] - 2026-12-27

### Changed
- Diagram XML is parsed through an expat parser that refuses any DOCTYPE/entity declaration and never expands parameter entities, so a crafted diagram cannot expand entities or reference external resources when the export runs (the earlier string check in 0.6.3 also satisfies CodeQL's xml-bomb query only for one of the two calls; this replaces it). Diagram payloads without a DTD behave exactly as before.


## [0.6.3] - 2026-12-27

### Changed
- Diagram XML is parsed with a guard: a DOCTYPE/ENTITY declaration in a diagram payload is refused (the page simply shows no views for it), so a crafted diagram cannot expand entities or reference external resources when the export runs.


## [0.6.2] - 2026-12-27

### Changed
- README is now a user guide: what the page offers, how diagrams become views, the link back to the card. The technical/developer notes moved to `DEVELOPING.md`.


## [0.6.1] - 2026-12-27

### Changed
- The language picker on the page is gone: the extension always follows Turbo EA's own language setting.
- Text bundles for all built-in Turbo EA locales (de, fr, es, it, pt, zh, ru, da, ar) and the community languages Dutch (nl) and Swedish (sv); every bundle has the same keys, fallback is English.
- The export options are stacked under each other; the two diagram options are indented under "Export diagrams as views" and disabled while that is off.
- The wording of the loose-shapes option: "Create ArchiMate elements in the export for ArchiMate shapes in diagrams without a link to Turbo EA cards".

### Removed
- The page-level language selector and its strings (`language.*`).


## [0.6.0] - 2026-12-27

### Added
- Every exported element carries a property with the link to its card in Turbo EA: `propertyDefinitions` gains `prop-turboea-card` ("Turbo EA card", type string) and each `<element>` gets `<properties><property propertyDefinitionRef="prop-turboea-card"><value>https://<turbo-ea-host>/cards/<card-id></value></property></properties>`. The base URL is the origin the extension page is loaded from (`window.location.origin`), sent by the frontend as `base_url`; without it the value is the relative path `/cards/<card-id>`. Synthetic elements for loose ArchiMate stencils have no card and therefore no card link.


## [0.5.1] - 2026-12-27

### Added
- Optional "ArchiMate shapes without a card as elements". With "Export diagrams as views" on, a draw.io ArchiMate stencil that has no Turbo EA card behind it (for example the Product / Collaboration boxes in the GPP Woo diagram) becomes a real element of the model instead of a plain Container node: the element type is read from the stencil (`shape=mxgraph.archimate4.element;appType=…;archiDomain=…`, also the ArchiMate 3 stencil names), a synthetic `shape-…` identifier is added to `<elements>`, and the view node gets an `elementRef` to it. Off by default, so the standard export is unchanged.
- The report counts the loose ArchiMate shapes that became elements (`views.loose_archimate`).


## [0.5.0] - 2026-12-27

### Added
- Optional "Export diagrams as views": the Turbo EA DrawIO diagrams are added to the exchange file as ArchiMate views (`<views><diagrams>`). Card cells become `Element` nodes with an `elementRef` to the exported element, relation lines become `Relationship` connections with a `relationshipRef` (or a loose `Line` with its label when the drawn line does not match an exported relation), and free shapes become named `Container` nodes. Multi-page diagrams yield one view per page.
- Second option "Only diagrams in ArchiMate notation" (only diagrams whose `notation` is `archimate`).

### Changed
- The diagram payloads are fetched by the frontend with the signed-in user's session (`GET /diagrams` and `GET /diagrams/{id}`), because the SDK has no diagrams bridge (no `core.diagrams.read` grant).
- Report shows the view counts (views, nodes, connections, loose lines).

## [0.4.0] - 2026-12-26

### Added
- Logo: three stacked layer bars in the ArchiMate colours (business, application, technology) with a purple motivation accent and an export arrow.

## [0.3.0] - 2026-12-26

### Changed
- The extension is shown as "ArchiMate Export"; the page title follows the same name.
- Vendor set to Jos Gelauff.

## [0.2.0] - 2026-12-26

### Added
- Dutch translation in `frontend/nl.js`, English as the source language in `frontend/en.js`, and `frontend/i18n.js` with the bundles and helpers.

### Changed
- The UI follows Turbo EA's own language setting through `useTranslation()`, with a language picker on the page to override it.

## [0.1.0] - 2026-12-26

### Added
- Export of cards and relations to the ArchiMate Exchange File Format.
