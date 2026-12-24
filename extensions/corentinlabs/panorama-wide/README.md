# Panorama Wide for Turbo EA

**Screenshots, full guide and source code:** https://github.com/CorentinLabs/turbo-ea-panorama

Panorama Wide adds three things to Turbo EA:

1. the **Panorama** report, which shows a whole landscape on one screen;
2. a **full-screen view for cards**;
3. **larger reports**, for the reports Turbo EA already has.

It runs in the browser only. It has no server code, asks for no special access, creates no table and
contacts no other service. Everyone sees and changes only what their own rights allow.

Needs Turbo EA 2.247.0 or later.

## Install

1. On the server, add the publisher's public key to `.env`, then run `docker compose up -d`:

   ```
   EXTENSION_LOCAL_PUBLIC_KEYS=corentinlabs=dTiIuQKZvW/MuPYfrZdxmABiO/T6cV++8Hprj70nqpM=
   ```

   If the variable already holds keys, add this one after a comma.
2. In Turbo EA, open Admin, Extensions and install Panorama Wide: from the community list, or from the
   `.teax` file.
3. Reload the page. **Panorama** is in the Reports menu.

## The Panorama report

### Choose what is shown

- **Cards**: any visible card type, such as applications, processes or IT components.
- **Arrange by**: what the blocks are. The card's own hierarchy, a related card type (applications by
  business capability, for example), the subtype, a field, or a tag group.
- **Then by**: when the blocks come from a field, a subtype or a tag group, one or two more levels.
- **Band by**: when the blocks are cards, groups the first level by one of their fields.
- **Levels**: how many levels of the hierarchy are drawn. Cards from deeper levels move up.
- **Search** and **Filters**: by name, subtype, fields and tags.
- **Time travel**: the landscape at any past or future date, from the lifecycles of the cards and links.
  The slider can be hidden.

### Choose the view

The **View** menu, first on the left, groups the views by family. The cards, the search, the filters and
time travel are shared by every view; the settings of the view shown come after them.

- **Maps**
  - **Block view**: blocks of different sizes, placed on the page.
  - **Capability map**: columns side by side, in bands if there are any.
  - **Sunburst**: the blocks as rings. Click a block to zoom on it, the middle to go back up.
- **Links**: **Linked by** chooses the links (direct, through interfaces or through any related type),
  and the link button adds levels, up to 30, each offering only the types the level before reaches.
  **To the end** repeats those levels until the chain ends: a card is shown once, so a loop stops it.
  **Only flows linked to** keeps the flows that carry a given data object (or are linked to another card).
  - **Chord diagram**: the cards around a circle, grouped by the first level of the map, a ribbon
    between each pair of linked cards. **Centre on it** keeps a card and the cards it is joined to.
  - **Sankey diagram**: the blocks, the cards, then one column per level of links. **Direction** follows
    the flows (from the flow direction of the links to interfaces), goes against them, or both ways. One
    click centres it on any node and shows its own chain from it: with **To the end**, everything it
    feeds, application after application. The panel in the corner goes back, forward, or to the whole
    view. Exported as PNG.
  - **Network**: the report's cards and those of the types chosen in **With the cards of**, on one map
    where linked cards stand close. The **groups** the links form are found and coloured; click a group
    below the map to keep only it. **Size** by number of links or by **bridge between groups**;
    **Hubs** leaves out the cards with too many links, which hide the groups. Click a card to see what
    lies within 1 to 6 links, or the shortest **path** to another card (only the cards it can reach are offered). Search and filters fade the
    rest without moving anything.
- **Cross grid**: the cards in the cells of two dimensions (related cards, fields, subtype or tags).
  "Not set" is shown too, and can be hidden. Swap rows and columns, show the cards or their number,
  click a row or column title to keep only it, drag the empty parts to move around. A card clicked
  is marked in all its cells. Exported as CSV. With the hand in the title bar, drag a card to another
  cell: its link (related cards) or its value (subtype, single-choice or yes/no field) changes on the
  card, with undo, as described under **Move cards**.
- **Table** (beside the chart icon): the same content as rows.

In the chord, sunburst, network and grid a click opens the card on the side, and the page stays in use:
a click on another card shows that one. In the Sankey a click centres instead.

- **Colour cards by**: subtype, field, tag or number of linked cards, with a legend. Values without a
  colour in the metamodel get one.
- **Blocks and colours** (the settings icon, for the maps):
  - drag the blocks to the top, left, centre, right or bottom of the page;
  - set the order, the width and the colour of each block;
  - use varied, random, white or single colours for the whole map, and choose the strength of the backgrounds;
  - show or hide the counts, the empty blocks, the cards without a place, the subtypes and time travel.

### Work with the map

- Click a card or a block's title to open the card in the side panel.
- **Fit the map to the screen** shows everything at once, inside the page.
- **Full screen** uses the whole display. Zoom with the wheel or the buttons, and drag to move around.
- **Export** gives an SVG file that stays sharp at any size (PNG for the Sankey, CSV for the grid). Print is there too.
- **Save** keeps every setting as a saved report, to open again or to share.

### Move cards

The hand in the title bar switches this mode on and off.

- **Drag** a card to another block: its link is replaced, and keeps its attributes, description and dates.
- Or **click** the card: it opens on the side, where you can read and edit it, and a small panel at the bottom of the page lets you choose its block. This also works by keyboard and on touch screens.
- **Remove the link**: drop the card among those not placed, or use the button in the same window.
- **Undo** is offered after each change.

It works when the blocks come from related cards, from the card's own hierarchy, from the subtype or from a
single-choice or yes/no field.

Good to know:

- The change is made on the card itself, for everyone, and appears in its history.
- It needs the right to manage relations, or to edit cards for a hierarchy, a subtype or a field. Without
  it the hand is not shown.
- A new link does not end a card's approval. A new parent, subtype or field value does, as anywhere in
  Turbo EA. Undo gives the value back, not the approval.
- A card can be in several blocks. Only the link with the block it is taken from changes.
- A link with costs you are not allowed to see is not touched.

## Full-screen view for cards

A card takes the whole width and its sections are laid out in columns.

- On a card's page: in the "⋮" menu. The browser remembers the choice.
- In the side panel, from the inventory or a report: the icon next to "open the full page".

## Larger reports

A button in the title bar gives the report the whole page. The browser remembers the choice for each
report: application portfolio, flexible portfolio, capability map, lifecycle, dependencies, costs, end of
life and data quality.

The dependency tree also has a button for the full screen.

## Languages and themes

Arabic, Chinese, Danish, English, French, German, Italian, Portuguese, Russian and Spanish; light and dark.

## Limits

- Turbo EA has no official place for an extension in its reports or around a card's sections. The
  full-screen cards and larger reports therefore rely on the page as it is drawn today. If a later
  version changes it, their buttons may disappear; the cards and the reports themselves are not affected.
- Dragging a card needs a mouse or a pen. On a touch screen, tap the card instead.
- Saved Panorama reports need the extension. Uninstalling it changes no card.

## Licence

MIT, see `LICENSE`.
