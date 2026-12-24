// The chord view: the cards around a circle, grouped as on the map, and a
// ribbon for each pair of linked cards. Pure functions: no React, no request.

import { measure, wrap } from "./layout.js";
import { NEUTRAL } from "./model.js";

export const DIRECT = "direct";
const FONT_SIZE = 11;
const MAX_LABEL = 170;

/** "direct", or "via:<type>" for cards linked through a card of that type. */
export function parseLinks(value) {
  if (value === DIRECT) return { kind: DIRECT };
  if (typeof value === "string" && value.startsWith("via:") && value.length > 4) return { kind: "via", key: value.slice(4) };
  return null;
}

/** The cards of the map once each, in the order of the map, with their block. */
export function cardsInOrder(roots) {
  const seen = new Set();
  const nodes = [];
  const walk = (node, group) => {
    for (const card of node.cards) {
      if (seen.has(card.id)) continue;
      seen.add(card.id);
      nodes.push({ card, group });
    }
    for (const child of node.children) walk(child, group);
  };
  roots.forEach((root, index) => walk(root, index));
  return nodes;
}

/**
 * The pairs of linked cards among `cards`. Direct: a relation between two of
 * them. Through a type: both linked to the same card of that type, whose names
 * are kept in `via`.
 */
export function chordLinks(cards, links, cardType) {
  const known = new Set(cards.map((card) => card.id));
  const pairs = new Map();
  const add = (a, b, name) => {
    if (a === b || !known.has(a) || !known.has(b)) return;
    const key = a < b ? `${a}|${b}` : `${b}|${a}`;
    if (!pairs.has(key)) pairs.set(key, { a: a < b ? a : b, b: a < b ? b : a, via: [] });
    const pair = pairs.get(key);
    if (name !== undefined && !pair.via.includes(name)) pair.via.push(name);
  };
  if (links?.kind === DIRECT) {
    for (const card of cards) {
      for (const rel of card.relations || []) if (rel.related_type === cardType) add(card.id, rel.related_id);
    }
  } else if (links?.kind === "via") {
    const through = new Map();
    for (const card of cards) {
      for (const rel of card.relations || []) {
        if (rel.related_type !== links.key) continue;
        if (!through.has(rel.related_id)) through.set(rel.related_id, { name: rel.related_name || "", cards: new Set() });
        through.get(rel.related_id).cards.add(card.id);
      }
    }
    for (const { name, cards: linked } of through.values()) {
      const list = [...linked];
      for (let i = 0; i < list.length; i += 1) for (let j = i + 1; j < list.length; j += 1) add(list[i], list[j], name);
    }
  }
  return [...pairs.values()].map((pair) => ({ ...pair, weight: Math.max(1, pair.via.length) }));
}

/**
 * The cards at most `level` links away from `id`, and whether one more level
 * would bring others.
 */
export function neighbourhood(pairs, id, level) {
  const next = new Map();
  for (const { a, b } of pairs) {
    if (!next.has(a)) next.set(a, []);
    if (!next.has(b)) next.set(b, []);
    next.get(a).push(b);
    next.get(b).push(a);
  }
  const seen = new Set([id]);
  let edge = [id];
  for (let step = 0; step < level && edge.length; step += 1) {
    const found = [];
    for (const from of edge) for (const to of next.get(from) || []) if (!seen.has(to)) { seen.add(to); found.push(to); }
    edge = found;
  }
  const more = edge.some((from) => (next.get(from) || []).some((to) => !seen.has(to)));
  return { ids: seen, more };
}

const point = (r, angle) => [r * Math.sin(angle), -r * Math.cos(angle)];
const fmt = (n) => Math.round(n * 100) / 100;
const xy = ([x, y], cx, cy) => `${fmt(cx + x)} ${fmt(cy + y)}`;

function sector(cx, cy, inner, outer, from, to) {
  const large = to - from > Math.PI ? 1 : 0;
  return `M${xy(point(outer, from), cx, cy)}A${outer} ${outer} 0 ${large} 1 ${xy(point(outer, to), cx, cy)}`
    + `L${xy(point(inner, to), cx, cy)}A${inner} ${inner} 0 ${large} 0 ${xy(point(inner, from), cx, cy)}Z`;
}

function ribbon(cx, cy, r, [a0, a1], [b0, b1]) {
  const c = `${fmt(cx)} ${fmt(cy)}`;
  return `M${xy(point(r, a0), cx, cy)}A${r} ${r} 0 0 1 ${xy(point(r, a1), cx, cy)}`
    + `Q${c} ${xy(point(r, b0), cx, cy)}A${r} ${r} 0 0 1 ${xy(point(r, b1), cx, cy)}Q${c} ${xy(point(r, a0), cx, cy)}Z`;
}

/**
 * Where everything goes. `roots` is the map's tree, its first level gives the
 * groups; `look` the colour a card takes from "Colour cards by"; `colors` the
 * page (paper, ink, muted). Cards without any link are left out and counted.
 */
export function layoutChord(roots, { links: choice, pairs, cardType, look = () => ({}), colors, groupColor = () => NEUTRAL, focus = null }) {
  let placed = cardsInOrder(roots);
  // `pairs` (a chain of links) gives the pairs itself, from the cards of the view.
  let links = pairs ? pairs(placed.map((entry) => entry.card)) : chordLinks(placed.map((entry) => entry.card), parseLinks(choice), cardType);
  // Centred on a card: only the cards up to `focus.level` links away.
  let more = false;
  if (focus && placed.some((entry) => entry.card.id === focus.id)) {
    const near = neighbourhood(links, focus.id, focus.level);
    more = near.more;
    placed = placed.filter((entry) => near.ids.has(entry.card.id));
    links = links.filter((link) => near.ids.has(link.a) && near.ids.has(link.b));
  } else focus = null;
  const degree = new Map();
  for (const link of links) {
    degree.set(link.a, (degree.get(link.a) || 0) + link.weight);
    degree.set(link.b, (degree.get(link.b) || 0) + link.weight);
  }
  const shown = placed.filter((entry) => degree.has(entry.card.id) || entry.card.id === focus?.id);
  const hidden = placed.length - shown.length;
  const usedGroups = [...new Set(shown.map((entry) => entry.group))];

  const labels = new Map(shown.map(({ card }) => [card.id, wrap(card.name, MAX_LABEL, FONT_SIZE, 400, 1)[0]]));
  const widest = Math.max(40, ...[...labels.values()].map((text) => measure(text, FONT_SIZE)));
  const radius = Math.max(220, (shown.length * 15) / (2 * Math.PI));
  const outer = radius;
  const inner = radius - 12;
  const half = outer + 18 + widest + 12;
  const cx = half;
  const cy = half;

  // Angles: a gap between groups, a smaller one between cards.
  const groupGap = usedGroups.length > 1 ? Math.min(0.05, Math.PI / usedGroups.length / 4) : 0;
  const span = shown.length ? (2 * Math.PI - groupGap * usedGroups.length) / shown.length : 0;
  const nodes = [];
  let angle = groupGap / 2;
  let previous = shown[0]?.group;
  for (const { card, group } of shown) {
    if (group !== previous) angle += groupGap;
    previous = group;
    const pad = Math.min(span * 0.12, 0.01);
    nodes.push({ id: card.id, card, group, from: angle + pad, to: angle + span - pad, mid: angle + span / 2 });
    angle += span;
  }
  const byId = new Map(nodes.map((node) => [node.id, node]));

  // Each card's arc is shared among its links, nearest ones at the ends.
  const ends = new Map();
  for (const node of nodes) {
    const own = links.filter((link) => link.a === node.id || link.b === node.id).map((link) => {
      const other = byId.get(link.a === node.id ? link.b : link.a);
      const offset = (other.mid - node.mid + 4 * Math.PI) % (2 * Math.PI);
      return { link, offset };
    }).sort((x, y) => y.offset - x.offset);
    const total = own.reduce((sum, entry) => sum + entry.link.weight, 0);
    let start = node.from;
    for (const { link } of own) {
      const width = ((node.to - node.from) * link.weight) / total;
      ends.set(`${link.a}|${link.b}|${node.id}`, [start, start + width]);
      start += width;
    }
  }

  const nodeColor = (node) => look(node.card).color || groupColor(roots[node.group], node.group);
  const ribbons = links.map((link) => {
    const a = byId.get(link.a);
    const b = byId.get(link.b);
    const first = a.mid <= b.mid ? a : b;
    return {
      ...link,
      color: groupColor(roots[first.group], first.group),
      d: ribbon(cx, cy, inner, ends.get(`${link.a}|${link.b}|${a.id}`), ends.get(`${link.a}|${link.b}|${b.id}`)),
      title: `${a.card.name} ↔ ${b.card.name}${link.via.length ? `\n${link.via.join(", ")}` : ""}`,
    };
  });

  const drawn = nodes.map((node) => {
    const degrees = (node.mid * 180) / Math.PI;
    const right = node.mid < Math.PI;
    const [x, y] = point(outer + 14, node.mid);
    return {
      ...node,
      color: nodeColor(node),
      d: sector(cx, cy, inner, outer, node.from, node.to),
      label: {
        tag: "text", x: cx + x, y: cy + y, dy: 4, text: labels.get(node.id), fontSize: FONT_SIZE, fill: colors.ink,
        textAnchor: right ? "start" : "end",
        transform: `rotate(${fmt(right ? degrees - 90 : degrees + 90)} ${fmt(cx + x)} ${fmt(cy + y)})`,
      },
      links: links.filter((link) => link.a === node.id || link.b === node.id).length,
    };
  });

  const groups = usedGroups.map((index) => {
    const own = drawn.filter((node) => node.group === index);
    const root = roots[index];
    return {
      key: root.key, label: root.label, color: groupColor(root, index), count: own.length,
      d: sector(cx, cy, outer + 3, outer + 7, own[0].from, own[own.length - 1].to),
    };
  });

  // The same picture as shapes of layout.js, for the SVG file.
  const shapes = [
    ...ribbons.map((r) => ({ shapes: [{ tag: "path", d: r.d, fill: r.color, "fill-opacity": 0.55 }], title: r.title })),
    ...groups.map((g) => ({ shapes: [{ tag: "path", d: g.d, fill: g.color }], title: g.label })),
    ...drawn.map((n) => ({ shapes: [{ tag: "path", d: n.d, fill: n.color }, n.label], title: n.card.name })),
  ];
  return { width: half * 2, height: half * 2, nodes: drawn, ribbons, groups, hidden: focus ? 0 : hidden, focus, more, svgGroups: shapes };
}
