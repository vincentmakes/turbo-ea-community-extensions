// Turns cards into the tree the map draws. Pure functions: no React, no request.

export const NONE = "__none__";
export const STANDALONE = "__standalone__";
const MAX_STANDALONE_BLOCKS = 12;

export const PALETTE = [
  "#3949ab", "#00838f", "#1565c0", "#6a1b9a", "#c2410c",
  "#2e7d32", "#ad1457", "#5d4037", "#00695c", "#c62828",
];
// Further colours for the cards, when a field has more values than the palette.
const MORE = ["#0277bd", "#b45309", "#7c3aed", "#4d7c0f", "#db2777", "#0f766e", "#9a3412", "#4338ca", "#a16207", "#86198f"];
export const NEUTRAL = "#546e7a";
export const WHITE = "#ffffff";
/** The areas of the block view, as the user sees them in the editor. */
export const PLACES = ["top", "left", "center", "right", "bottom"];

const isRecord = (value) => !!value && typeof value === "object" && !Array.isArray(value);
const isColor = (value) => /^#[0-9a-f]{6}$/i.test(value);

/**
 * A saved report's settings, over the `defaults`. It may come from another
 * person or version: what does not have the expected form is left out.
 */
export function readConfig(saved, defaults) {
  const config = { ...defaults };
  if (!isRecord(saved)) return config;
  for (const [key, value] of Object.entries(defaults)) {
    if (typeof saved[key] === typeof value && isRecord(saved[key]) === isRecord(value)) config[key] = saved[key];
  }
  config.filters = Object.fromEntries(Object.entries(config.filters).filter(([, values]) => Array.isArray(values)));
  config.blocks = Object.fromEntries(Object.entries(config.blocks).filter(([, block]) => isRecord(block)).map(([key, block]) => {
    const { order, width, place, color } = block;
    return [key, {
      ...(Number.isFinite(order) && { order }),
      ...(width > 0 && width <= 100 && { width: Number(width) }),
      ...(PLACES.includes(place) && { place }),
      ...(isColor(color) && { color }),
    }];
  }));
  if (!isColor(config.colors) && !/^random:\d+$/.test(config.colors)) config.colors = "";
  if (Array.isArray(config.netTypes)) config.netTypes = config.netTypes.filter((type) => typeof type === "string").slice(0, 30);
  if ("netColor" in defaults && !["group", "type", "card"].includes(config.netColor)) config.netColor = defaults.netColor;
  if ("netSize" in defaults && !["links", "bridges"].includes(config.netSize)) config.netSize = defaults.netSize;
  if ("netHubs" in defaults && (!Number.isFinite(config.netHubs) || config.netHubs < 0)) config.netHubs = defaults.netHubs;
  if (Array.isArray(config.chain)) {
    config.chain = config.chain.filter(Array.isArray).map((types) => types.filter((type) => typeof type === "string")).slice(0, 9);
  }
  return config;
}

/** The palette in another order: the same seed always gives the same one. */
export function shuffled(seed) {
  const colors = [...PALETTE];
  let state = seed >>> 0;
  for (let i = colors.length - 1; i > 0; i -= 1) {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    const j = Math.floor((state / 2 ** 32) * (i + 1));
    [colors[i], colors[j]] = [colors[j], colors[i]];
  }
  return colors;
}

/** Levels of "number of linked cards", from none to many. */
export const COUNT_SCALE = [
  { max: 0, color: "#fddcd8", label: "0" },
  { max: 2, color: "#e3f2fd", label: "1–2" },
  { max: 5, color: "#90caf9", label: "3–5" },
  { max: 10, color: "#42a5f5", label: "6–10" },
  { max: Infinity, color: "#1565c0", label: "> 10" },
];

const GROUPING_TYPES = new Set(["single_select", "multiple_select", "boolean", "text"]);
export const FACET_TYPES = new Set(["single_select", "multiple_select", "boolean"]);

export function translated(entity, locale) {
  if (!entity) return "";
  return entity.translations?.[locale] || entity.label || entity.key || "";
}

export function allFields(schema) {
  return (schema || []).flatMap((section) => section.fields || []);
}

export function groupingFields(schema) {
  return allFields(schema).filter((field) => GROUPING_TYPES.has(field.type));
}

export function facetFields(schema) {
  return allFields(schema).filter((field) => FACET_TYPES.has(field.type));
}

/** "rel:Service" -> { kind: "rel", key: "Service" }; "" -> null. */
export function parseDimension(value) {
  if (!value) return null;
  const at = value.indexOf(":");
  return at < 0
    ? { kind: value, key: "" }
    : { kind: value.slice(0, at), key: value.slice(at + 1) };
}

export function isStructure(value) {
  const dim = parseDimension(value);
  return !!dim && (dim.kind === "rel" || dim.kind === "self");
}

function compareText(a, b) {
  return a.localeCompare(b, undefined, { numeric: true, sensitivity: "base" });
}

/**
 * The groups an item falls in for a dimension: `[{ key, label, color, rank }]`.
 * Always at least one entry; an item without a value gets the `NONE` group.
 */
export function dimensionValues(item, dimension, ctx) {
  const none = [{ key: NONE, label: ctx.t("notSet"), color: NEUTRAL, rank: Infinity }];
  if (!dimension) return none;
  if (dimension.kind === "subtype") {
    if (!item.subtype) return none;
    const index = (ctx.subtypes || []).findIndex((s) => s.key === item.subtype);
    const def = ctx.subtypes?.[index];
    return [{
      key: item.subtype,
      label: translated(def, ctx.locale) || item.subtype,
      color: def?.color,
      rank: index < 0 ? 999 : index,
    }];
  }
  if (dimension.kind === "tag") {
    const group = (ctx.tagGroups || []).find((g) => g.id === dimension.key);
    const found = (group?.tags || [])
      .map((tag, rank) => ({ key: tag.id, label: tag.name, color: tag.color, rank }))
      .filter((tag) => (item.tag_ids || []).includes(tag.key));
    return found.length ? found : none;
  }
  const field = allFields(ctx.schema).find((f) => f.key === dimension.key);
  const raw = item.attributes?.[dimension.key];
  if (!field || raw === undefined || raw === null || raw === "") return none;
  if (field.type === "boolean") {
    const yes = raw === true || raw === "true";
    return [{
      key: String(yes),
      label: ctx.t(yes ? "yes" : "no"),
      color: yes ? "#4caf50" : "#2196f3",
      rank: yes ? 0 : 1,
    }];
  }
  const values = (Array.isArray(raw) ? raw : [raw]).filter((v) => v !== "" && v !== null);
  if (!values.length) return none;
  return values.map((value) => {
    const index = (field.options || []).findIndex((o) => o.key === value);
    const option = field.options?.[index];
    return {
      key: String(value),
      label: option ? translated(option, ctx.locale) : String(value),
      color: option?.color,
      rank: index < 0 ? 999 : index,
    };
  });
}

function makeNode(key, label, extra) {
  return { key, label, children: [], cards: [], ...extra };
}

function sortGroups(nodes) {
  return nodes.sort((a, b) => (a.rank ?? 0) - (b.rank ?? 0) || compareText(a.label, b.label));
}

function sortCards(cards) {
  return cards.sort((a, b) => compareText(a.name, b.name));
}

/** Group items by one to three plain dimensions. */
function groupByDimensions(items, dimensions, ctx, path = "", above = []) {
  const [dimension, ...rest] = dimensions;
  const groups = new Map();
  for (const item of items) {
    for (const value of dimensionValues(item, dimension, ctx)) {
      const key = `${path}${value.key}`;
      if (!groups.has(key)) {
        groups.set(key, { node: makeNode(key, value.label, { color: value.color, rank: value.rank, values: [...above, value.key] }), items: [] });
      }
      groups.get(key).items.push(item);
    }
  }
  for (const { node, items: own } of groups.values()) {
    if (rest.length) node.children = groupByDimensions(own, rest, ctx, `${node.key}/`, node.values);
    else node.cards = sortCards(own);
  }
  return sortGroups([...groups.values()].map((g) => g.node));
}

/** Nodes of a card hierarchy; a parent outside the list makes the card a root. */
function hierarchy(cards) {
  const byId = new Map(
    cards.map((card) => [card.id, makeNode(card.id, card.name, { cardId: card.id, card })]),
  );
  const roots = [];
  for (const node of byId.values()) {
    const parent = node.card.parent_id && byId.get(node.card.parent_id);
    // A cycle would never be reached from a root; the walk below guards it.
    if (parent && parent !== node) parent.children.push(node);
    else roots.push(node);
  }
  const order = (nodes, seen) => {
    sortGroups(nodes);
    for (const node of nodes) {
      if (seen.has(node.key)) node.children = [];
      else order(node.children, new Set(seen).add(node.key));
    }
  };
  order(roots, new Set());
  return { roots, byId };
}

function groupRoots(roots, band, ctx) {
  const dimension = parseDimension(band);
  if (!dimension) return roots;
  const groups = new Map();
  for (const root of roots) {
    const value = root.key === NONE || !root.card
      ? { key: NONE, label: ctx.t("notSet"), color: NEUTRAL, rank: Infinity }
      : dimensionValues(root.card, dimension, ctx)[0];
    if (!groups.has(value.key)) {
      groups.set(value.key, makeNode(`band:${value.key}`, value.label, { color: value.color, rank: value.rank }));
    }
    groups.get(value.key).children.push(root);
  }
  return sortGroups([...groups.values()]);
}

function collectCards(node, into) {
  for (const card of node.cards) into.set(card.id, card);
  for (const child of node.children) collectCards(child, into);
  return into;
}

/** Keep `depth` container levels; deeper cards move up to the last one kept. */
function limitDepth(nodes, depth) {
  for (const node of nodes) {
    if (depth > 1) {
      limitDepth(node.children, depth - 1);
      continue;
    }
    node.cards = sortCards([...collectCards(node, new Map()).values()]);
    node.children = [];
  }
}

/** In a card's own hierarchy, cards without children are drawn as cards. */
function leavesToCards(node, depth) {
  const isLeaf = (child) => depth === 1 || !child.children.length;
  node.cards = sortCards(node.children.filter(isLeaf).map((child) => child.card));
  node.children = node.children.filter((child) => !isLeaf(child));
  for (const child of node.children) leavesToCards(child, depth ? depth - 1 : 0);
}

function pruneEmpty(nodes) {
  return nodes.filter((node) => {
    node.children = pruneEmpty(node.children);
    return node.children.length > 0 || node.cards.length > 0;
  });
}

/** Distinct cards under a node (a card placed twice counts once). */
export function countCards(node) {
  return collectCards(node, new Map()).size;
}

/** Levels of containers below and including `nodes`. */
export function treeDepth(nodes) {
  return nodes.reduce((max, node) => Math.max(max, 1 + treeDepth(node.children)), 0);
}

/**
 * Build the map's tree.
 *
 * `items` are the cards to show, already filtered; `allItems` the same type
 * unfiltered (only for "self", where an ancestor of a match stays as a
 * container). `structure` holds the cards of the related type for "rel".
 */
export function buildTree({ items, allItems, structure, config, ctx, structureCtx }) {
  const first = parseDimension(config.arrange);
  let roots;
  if (first?.kind === "self") {
    const keep = new Set(items.map((item) => item.id));
    const byId = new Map(allItems.map((item) => [item.id, item]));
    for (const item of items) {
      let parent = byId.get(item.parent_id);
      while (parent && !keep.has(parent.id)) {
        keep.add(parent.id);
        parent = byId.get(parent.parent_id);
      }
    }
    roots = hierarchy(allItems.filter((item) => keep.has(item.id))).roots;
    const singles = roots.filter((root) => !root.children.length);
    for (const root of roots) leavesToCards(root, config.depth || 0);
    if (singles.length > MAX_STANDALONE_BLOCKS) {
      roots = roots.filter((root) => !singles.includes(root));
      const bucket = makeNode(STANDALONE, ctx.t("standalone"), { color: NEUTRAL, rank: Infinity });
      bucket.cards = sortCards(singles.map((root) => root.card));
      roots.push(bucket);
    }
    roots = groupRoots(roots, config.then, structureCtx);
  } else if (first?.kind === "rel") {
    const tree = hierarchy(structure);
    const unplaced = [];
    for (const item of items) {
      const targets = new Set(
        (item.relations || [])
          .filter((r) => r.related_type === first.key && tree.byId.has(r.related_id))
          .map((r) => r.related_id),
      );
      // Linked to a block and to the one around it: keep the inner one only.
      for (const id of [...targets]) {
        const seen = new Set([id]);
        let parent = tree.byId.get(id)?.card.parent_id;
        while (parent && !seen.has(parent)) {
          seen.add(parent);
          targets.delete(parent);
          parent = tree.byId.get(parent)?.card.parent_id;
        }
      }
      if (!targets.size) unplaced.push(item);
      for (const id of targets) tree.byId.get(id).cards.push(item);
    }
    for (const node of tree.byId.values()) sortCards(node.cards);
    roots = tree.roots;
    if (config.depth) limitDepth(roots, config.depth);
    if (!config.showEmpty) roots = pruneEmpty(roots);
    roots = groupRoots(roots, config.then, structureCtx);
    if (config.showUnplaced && (unplaced.length || config.moving)) {
      const bucket = makeNode(NONE, ctx.t("notPlaced"), { color: NEUTRAL, rank: Infinity });
      bucket.cards = sortCards(unplaced);
      roots.push(bucket);
    }
  } else {
    const dimensions = [config.arrange, config.then, config.third].map(parseDimension).filter(Boolean);
    roots = groupByDimensions(items, dimensions, ctx);
    if (!config.showUnplaced) roots = roots.filter((root) => root.key !== NONE);
  }
  return applyBlocks(roots, config.blocks || {}, config.colors);
}

/**
 * The user's order, colour and width for the first level. `colors` is the
 * choice for the whole map: empty (varied), `random:<seed>` or one colour.
 */
export function applyBlocks(roots, blocks, colors = "") {
  const single = colors.startsWith("#") ? colors : "";
  const random = colors.startsWith("random:") ? shuffled(Number(colors.slice(7))) : null;
  // Options that all kept the same default colour say nothing: use the palette.
  const own = new Set(roots.filter((node) => node.color !== NEUTRAL).map((node) => node.color));
  const plain = roots.length > 1 && own.size === 1;
  const colorOf = (node) => (plain && node.color !== NEUTRAL ? undefined : node.color);
  const position = (node, index) => blocks[node.key]?.order ?? index;
  return roots
    .map((node, index) => ({ node, at: position(node, index), index }))
    .sort((a, b) => a.at - b.at || a.index - b.index)
    // The palette follows the first order: moving a block keeps its colour.
    .map(({ node, index }) => ({
      ...node,
      color: blocks[node.key]?.color || single
        || (random && node.key !== NONE && random[index % random.length])
        || colorOf(node) || PALETTE[index % PALETTE.length],
      width: blocks[node.key]?.width || 0,
      place: blocks[node.key]?.place || "",
    }));
}

/**
 * The colour of each value of `colorBy`: the metamodel's own, or one of the
 * palette where it defines none. Colours that are all the same say nothing and
 * count as none. The order is the metamodel's, so a value keeps its colour
 * when the map is filtered or its date changes.
 */
export function valueColors(items, colorBy, ctx) {
  const colors = new Map();
  const dimension = parseDimension(colorBy);
  if (!dimension || dimension.kind === "count") return colors;
  const defined = {
    subtype: () => ctx.subtypes,
    tag: () => (ctx.tagGroups || []).find((group) => group.id === dimension.key)?.tags,
  }[dimension.kind]?.() || allFields(ctx.schema).find((field) => field.key === dimension.key)?.options || [];
  for (const entry of defined) colors.set(entry.key ?? entry.id, entry.color);
  // Free text, and values the metamodel no longer has.
  const others = new Map();
  for (const item of items) {
    for (const value of dimensionValues(item, dimension, ctx)) {
      if (value.key !== NONE && !colors.has(value.key)) others.set(value.key, value);
    }
  }
  for (const value of sortGroups([...others.values()])) colors.set(value.key, value.color);

  const own = [...colors.values()].filter(Boolean).map((color) => color.toLowerCase());
  const same = own.length > 1 && own.length === colors.size && new Set(own).size === 1;
  const taken = new Set(same ? [] : own);
  const free = [...PALETTE, ...MORE].filter((color) => !taken.has(color));
  let next = 0;
  for (const [key, color] of colors) {
    if (color && !same) continue;
    colors.set(key, free[next % free.length]);
    next += 1;
  }
  return colors;
}

/** The colour and the number a card shows for `config.colorBy`. */
export function cardLook(item, colorBy, ctx, colors) {
  const dimension = parseDimension(colorBy);
  if (!dimension) return {};
  if (dimension.kind === "count") {
    const linked = new Set(
      (item.relations || []).filter((r) => r.related_type === dimension.key).map((r) => r.related_id),
    ).size;
    const step = COUNT_SCALE.find((s) => linked <= s.max);
    return { color: step.color, count: linked, label: String(linked) };
  }
  const [value] = dimensionValues(item, dimension, ctx);
  return { color: value.key === NONE ? "#cfd8dc" : colors?.get(value.key) || value.color || NEUTRAL, label: value.label };
}

export function matchesFilters(item, search, filters, ctx) {
  if (search && !item.name.toLowerCase().includes(search.toLowerCase())) return false;
  return Object.entries(filters || {}).every(([dimension, wanted]) => {
    if (!wanted?.length) return true;
    return dimensionValues(item, parseDimension(dimension), ctx).some((value) =>
      wanted.includes(value.key === NONE ? "__empty__" : value.key),
    );
  });
}
