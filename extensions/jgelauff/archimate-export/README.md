# ArchiMate Export for Turbo EA

This extension adds a page **ArchiMate Export** (under Reports) to Turbo EA. It writes the
repository to a single XML file in The Open Group's *ArchiMate Model Exchange File Format*,
which you can open in Archi and other ArchiMate tools.

The export follows the ArchiMate mapping that already exists in your metamodel: each card
type has an ArchiMate element type and each relation type an ArchiMate relationship (set in
Admin → Metamodel). Cards of a type without a mapping are skipped and listed in the report.
Every exported element carries a property with a link back to the card in Turbo EA.

## Install

The extension is published in the Turbo EA community extensions library and the bundle is
signed with the publisher's own key. An instance only installs it once its operator trusts
that key.

1. On the server, add the publisher's public key to `.env`:

   ```
   EXTENSION_LOCAL_PUBLIC_KEYS=jgelauff=u6lO4xGZnahrG/jVEcnqWJcRe8sCYogBFQ2WzqaI5Qg=
   ```

   If the variable already holds keys, add this one after a comma. Restart the backend so
   the new setting is read (`docker compose up -d backend`).
2. In Turbo EA open **Admin → Extensions → Community**, pick **ArchiMate Export** and
   install it. On an instance without access to the community list, download the `.teax`
   bundle from the release page and use **Admin → Extensions → Installed → Install from
   file**.
3. Give the permission `ext.local-jgelauff--archimate-export.export` to the roles that may
   export (Admin → Users & Roles). Users without it do not see the page.
4. Reload the page. **ArchiMate Export** is in the Reports menu.

## Using the page

The page has four checkboxes and a **Download XML** button. All are off by default, so the
plain export contains the elements and relationships only.

| Option | What it does |
|---|---|
| Include archived cards | Also exports cards that are archived. |
| Export diagrams as views | Adds every Turbo EA diagram as an ArchiMate view, so the drawings come along with the model. A diagram with more than one page gives one view per page. |
| Only diagrams in ArchiMate notation | Limits the views to diagrams that are drawn in ArchiMate notation. Only available when diagrams are exported. |
| Create ArchiMate elements in the export for ArchiMate shapes in diagrams without a link to Turbo EA cards | For diagrams that contain ArchiMate shapes that are not linked to a card: the shape becomes a real ArchiMate element in the model instead of a grouped box. Only available when diagrams are exported. |

After the download the page shows a short report: how many elements and relationships were
written, how many cards were skipped and why (card types or relation types without an
ArchiMate mapping), and, when diagrams are included, how many views, nodes, connections
and loose lines the file holds.

### Diagrams as views

A drawing in Turbo EA is a diagram of shapes and lines. When it was made by placing cards
on the canvas, the export can link every shape back to its card and every line to the
relationship it represents:

- a card on the canvas becomes an element node that refers to the exported element, so it
  shows with its ArchiMate symbol in Archi;
- a line between two cards becomes a relationship connection. Its direction follows the
  ArchiMate direction of the relationship (the relation type's "inverse" setting is taken
  into account);
- a line that does not correspond to a stored relationship in the repository is kept as a
  plain line with its label, so nothing is lost from the drawing;
- a shape without a card (a layer box, a text label, a plain rectangle) is kept as a group
  with its text as label.

Diagrams in which the shapes are not linked to cards — for example a drawing built from
free ArchiMate stencils such as Product or Business Collaboration — show up as group boxes
unless the fourth option is on. With that option the stencil is recognised and each such
shape becomes a real element of the model, with its own type and the text on the shape as
its name. Those elements are only part of the export file: they do not exist in Turbo EA,
so importing the file into Archi adds them as new elements. Leave the option off if the
file should contain the repository and nothing more.

### Link back to the card

Every element that comes from a card gets the property **Turbo EA card** with the URL of
that card on your instance (for example `https://turbo.example/cards/<id>`). In Archi you
find it on an element under **Properties**; copy the value into a browser to open the card.
The URL is built from the address the Turbo EA page was opened on, so it works for any
host name. Elements that come from loose ArchiMate shapes (the fourth option) have no card
and therefore no link property.

## Notes and limits

- The exchange file follows the ArchiMate 3.1 XSD that The Open Group publishes for the
  Model Exchange File Format; there is no separate schema for ArchiMate 4. The type names
  in the file come from the ArchiMate mapping of the metamodel, which in current Turbo EA
  releases follows ArchiMate 4. Archi opens the file as a normal 3.x exchange model.
- Cards of a card type without an ArchiMate element, and relations of a relation type
  without an ArchiMate relationship, are skipped and counted in the report; the file stays
  valid.
- A card that is not exported (hidden card type, archived when archived cards are
  excluded) is left out of the views as well.
- The extension reads cards and relations through the Turbo EA extension SDK
  (`core.cards.read`) and fetches the metamodel and the diagrams with the signed-in user's
  own session. It changes nothing in the repository and writes to no other service.
- The page follows the language setting of Turbo EA: English, Dutch, Swedish, German,
  French, Spanish, Italian, Portuguese, Chinese, Russian, Danish and Arabic.
- If two diagrams in Turbo EA carry the same name, both appear as views in the file; the
  export does not merge diagrams.

## Licence

MIT, see `LICENSE`. Source code and developer notes: see the `turbo-ea-archimate-export`
repository of `jgelauff` on GitHub.
