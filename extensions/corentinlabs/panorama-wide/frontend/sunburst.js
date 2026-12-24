// The sunburst view: the map's tree as rings, its first level in the middle and
// the cards outside. Pure functions: no React, no request.

import { measure, wrap } from "./layout.js";

const FONT_SIZE = 11;
const CENTER = 70;

function mix(color, other, share) {
  const read = (value) => {
    const hex = String(value || "").replace("#", "");
    const n = /^[0-9a-f]{6}$/i.test(hex) ? parseInt(hex, 16) : 0x78909c;
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  };
  const a = read(color);
  const b = read(other);
  return `#${a.map((c, i) => Math.round(c + (b[i] - c) * share).toString(16).padStart(2, "0")).join("")}`;
}

const point = (r, angle) => [r * Math.sin(angle), -r * Math.cos(angle)];
const fmt = (n) => Math.round(n * 100) / 100;

function sector(cx, cy, inner, outer, from, to) {
  const at = (r, a) => {
    const [x, y] = point(r, a);
    return `${fmt(cx + x)} ${fmt(cy + y)}`;
  };
  // A whole ring cannot be one arc: two halves.
  if (to - from >= 2 * Math.PI - 1e-6) {
    const half = from + Math.PI;
    return `M${at(outer, from)}A${outer} ${outer} 0 1 1 ${at(outer, half)}A${outer} ${outer} 0 1 1 ${at(outer, from)}`
      + `M${at(inner, from)}A${inner} ${inner} 0 1 0 ${at(inner, half)}A${inner} ${inner} 0 1 0 ${at(inner, from)}Z`;
  }
  const large = to - from > Math.PI ? 1 : 0;
  return `M${at(outer, from)}A${outer} ${outer} 0 ${large} 1 ${at(outer, to)}`
    + `L${at(inner, to)}A${inner} ${inner} 0 ${large} 0 ${at(inner, from)}Z`;
}

/** Cards under a node, a card placed twice counting twice: the size of its slice. */
function weight(node) {
  return node.cards.length + node.children.reduce((sum, child) => sum + weight(child), 0);
}

function depthOf(node) {
  return 1 + Math.max(node.cards.length ? 1 : 0, ...node.children.map(depthOf));
}

/** The node at `path` (keys from the top), and the nodes on the way. */
export function findPath(roots, path) {
  const trail = [];
  let level = roots;
  for (const key of path || []) {
    const node = level.find((entry) => entry.key === key);
    if (!node) break;
    trail.push(node);
    level = node.children;
  }
  return trail;
}

/**
 * Where everything goes. `path` is the branch zoomed on (keys from the top);
 * the rings start under it. `look` gives a card's colour from "Colour cards by".
 */
export function layoutSunburst(roots, { path = [], look = () => ({}), colors, radius = 380 }) {
  const trail = findPath(roots, path);
  const focus = trail[trail.length - 1];
  const top = focus ? { children: focus.children, cards: focus.cards } : { children: roots, cards: [] };
  const levels = Math.max(1, depthOf(top) - 1);
  const ring = (radius - CENTER) / levels;
  const half = radius + 8;
  const cx = half;
  const cy = half;
  const total = weight(top);
  const arcs = [];

  const place = (node, depth, from, to, color, trailKeys) => {
    const inner = CENTER + depth * ring;
    const outer = inner + ring - 1.5;
    const own = color || node.color;
    const fill = depth === 0 ? own : mix(own, colors.paper, Math.min(0.6, depth * 0.18));
    arcs.push(makeArc({ key: node.key, path: [...trailKeys, node.key], ancestors: trailKeys, label: node.label, count: weight(node), fill, inner, outer, from, to, cx, cy, colors }));
    let at = from;
    const step = (to - from) / Math.max(1, weight(node));
    for (const child of node.children) {
      const share = weight(child) * step;
      if (share > 0) place(child, depth + 1, at, at + share, own, [...trailKeys, node.key]);
      at += share;
    }
    for (const card of node.cards) {
      placeCard(card, depth + 1, at, at + step, own, [...trailKeys, node.key]);
      at += step;
    }
  };
  const placeCard = (card, depth, from, to, color, ancestors) => {
    const inner = CENTER + depth * ring;
    // Cards take the outer ring whatever their depth: they line up.
    const outer = radius;
    arcs.push(makeArc({
      key: `${ancestors.join("/")}/${card.id}`, ancestors, cardId: card.id, label: card.name, fill: look(card).color || mix(color, colors.paper, 0.35),
      inner, outer, from, to, cx, cy, colors,
    }));
  };

  if (total > 0) {
    let at = 0;
    const step = (2 * Math.PI) / total;
    const keys = trail.map((node) => node.key);
    for (const node of top.children) {
      const share = weight(node) * step;
      if (share > 0) place(node, 0, at, at + share, focus ? focus.color : undefined, keys);
      at += share;
    }
    for (const card of top.cards) {
      placeCard(card, 0, at, at + step, focus?.color, keys);
      at += step;
    }
  }
  return {
    width: half * 2, height: half * 2, cx, cy, center: CENTER, arcs, trail, paper: colors.paper,
    svgGroups: [
      { shapes: [{ tag: "circle", cx, cy, r: CENTER - 2, fill: colors.paper, stroke: colors.muted || "#9ca3af" }] },
      ...arcs.map((arc) => ({ shapes: [{ tag: "path", d: arc.d, fill: arc.fill, stroke: colors.paper, strokeWidth: 1 }, ...(arc.text ? [arc.text] : [])], title: arc.title })),
    ],
  };
}

function makeArc({ key, path, ancestors = [], cardId, label, count, fill, inner, outer, from, to, cx, cy, colors }) {
  const mid = (from + to) / 2;
  const room = outer - inner - 8;
  // A label goes along the radius when the slice is tall enough for one line.
  const tall = ((inner + outer) / 2) * (to - from) >= FONT_SIZE + 2 && room > 24;
  let text = null;
  if (tall) {
    const line = wrap(label, room, FONT_SIZE, 400, 1)[0];
    const right = mid < Math.PI;
    const [x, y] = point(right ? inner + 4 : inner + 4 + Math.min(room, measure(line, FONT_SIZE)), mid);
    const degrees = (mid * 180) / Math.PI;
    text = {
      tag: "text", x: cx + x, y: cy + y, dy: 4, text: line, fontSize: FONT_SIZE,
      fill: readableOn(fill, colors), textAnchor: "start",
      transform: `rotate(${fmt(right ? degrees - 90 : degrees + 90)} ${fmt(cx + x)} ${fmt(cy + y)})`,
    };
  }
  return {
    key, path, ancestors, cardId, label, fill, from, to, mid,
    d: sector(cx, cy, inner, outer, from, to),
    text,
    title: count !== undefined ? `${label} (${count})` : label,
  };
}

function readableOn(fill, colors) {
  const hex = String(fill).replace("#", "");
  const n = parseInt(hex, 16);
  const lum = (0.299 * ((n >> 16) & 255) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255)) / 255;
  return lum > 0.6 ? "#1f2937" : colors.dark ? "#f9fafb" : "#ffffff";
}
