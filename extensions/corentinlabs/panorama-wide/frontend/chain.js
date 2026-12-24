// The chain of links: the first link ("Linked by"), then the next ones the
// user adds, each one a choice of card types, up to MAX_LEVELS. Pure
// functions: no React, no request.

import { DIRECT, parseLinks } from "./chord.js";

export const MAX_LEVELS = 30;

/** Which way the links are followed: both, with the flows, or against them. */
export const BOTH = "both";
export const DOWN = "down";
export const UP = "up";

/**
 * The types of each level: the first from "Linked by", then the chain. With
 * `repeat` the whole chain starts again after its last level, up to
 * MAX_LEVELS: the walk itself stops where nothing new is reached.
 */
export function chainSteps(links, chain, cardType, { repeat = false } = {}) {
  const first = parseLinks(links);
  if (!first) return [];
  const steps = [first.kind === DIRECT ? [cardType] : [first.key]];
  for (const types of chain || []) {
    const kept = (types || []).filter(Boolean);
    if (!kept.length || steps.length >= MAX_LEVELS) break;
    steps.push(kept);
  }
  if (repeat) {
    const pattern = steps.slice();
    while (steps.length < MAX_LEVELS) steps.push(pattern[steps.length % pattern.length]);
  }
  return steps;
}

/**
 * The way a relation lets the data go, from the `flowDirection` of its
 * attributes ("forward": from the relation's source to its target,
 * "reverse": the other way). Without it, or "bidirectional", both ways.
 */
function flowOf(item, rel) {
  const way = rel.attributes?.flowDirection;
  if (way !== "forward" && way !== "reverse") return null;
  // The relation's source is the card listing it when it goes out from it.
  const source = rel.direction === "incoming" ? rel.related_id : item.id;
  const target = source === item.id ? rel.related_id : item.id;
  return way === "forward" ? [source, target] : [target, source];
}

/**
 * Who is linked to whom, both ways. `lists` holds cards with their relations
 * ({ type, items: [{ id, name, relations }] }); a relation listed on one card
 * only still links both.
 */
export function linkIndex(lists) {
  const nodes = new Map();
  const links = new Map();
  // Who the data goes to (`down`) and comes from (`up`): both for links
  // without a direction.
  const down = new Map();
  const up = new Map();
  const oneWay = new Set();
  const node = (id, name, type) => {
    const known = nodes.get(id);
    if (!known) nodes.set(id, { id, name: name || "", type });
    else if (!known.name && name) known.name = name;
    if (!links.has(id)) {
      links.set(id, new Set());
      down.set(id, new Set());
      up.set(id, new Set());
    }
  };
  const go = (a, b) => {
    down.get(a).add(b);
    up.get(b).add(a);
  };
  for (const { type, items } of lists) {
    for (const item of items || []) {
      node(item.id, item.name, type);
      for (const rel of item.relations || []) {
        if (!rel.related_id || rel.related_id === item.id) continue;
        node(rel.related_id, rel.related_name, rel.related_type);
        links.get(item.id).add(rel.related_id);
        links.get(rel.related_id).add(item.id);
        const pair = item.id < rel.related_id ? `${item.id}|${rel.related_id}` : `${rel.related_id}|${item.id}`;
        const flow = flowOf(item, rel);
        if (flow) {
          oneWay.add(pair);
          go(flow[0], flow[1]);
        } else if (!oneWay.has(pair)) {
          go(item.id, rel.related_id);
          go(rel.related_id, item.id);
        }
      }
    }
  }
  return { nodes, links, down, up, flows: oneWay.size > 0 };
}

/** The neighbours of `id` the walk may go to, the way it goes. */
export function onward(index, id, way = BOTH) {
  if (way === DOWN) return index.down?.get(id) || index.links.get(id) || [];
  if (way === UP) return index.up?.get(id) || index.links.get(id) || [];
  return index.links.get(id) || [];
}

/**
 * Level after level from `start`: for each level, each element reached and
 * the elements of the level before that lead to it. Going straight back to
 * the only element one comes from does not count, and an element already
 * reached at an earlier level is not reached again: a loop ends the chain.
 * From a single element, that element is not reached again either.
 * `way` follows the flows (DOWN), goes against them (UP) or both ways.
 * `through`, a set of ids, keeps only the elements of the type `carrier`
 * linked to one of them: the flows that carry a given data object.
 */
export function walkChain(start, steps, index, { way = BOTH, through = null, carrier = null } = {}) {
  const levels = [];
  let edge = new Map([...start].map((id) => [id, new Set()]));
  // From one element, coming back to it ends the chain too. From all the
  // cards of the view, the others are still reached as linked cards.
  const seen = new Set(edge.size === 1 ? edge.keys() : []);
  const carries = (id) => {
    if (!through || !through.size || index.nodes.get(id)?.type !== carrier) return true;
    for (const other of index.links.get(id) || []) if (through.has(other)) return true;
    return false;
  };
  for (const types of steps) {
    const wanted = new Set(types);
    const next = new Map();
    for (const [from, came] of edge) {
      for (const to of onward(index, from, way)) {
        // Straight back only when that is the one way here: through a card
        // shared by several, one goes on to the others.
        if (to === from || (came.size === 1 && came.has(to)) || seen.has(to)) continue;
        if (!wanted.has(index.nodes.get(to)?.type) || !carries(to)) continue;
        if (!next.has(to)) next.set(to, new Set());
        next.get(to).add(from);
      }
    }
    if (!next.size) break;
    levels.push(next);
    for (const id of next.keys()) seen.add(id);
    edge = next;
  }
  return levels;
}

/** The types linked to what the last level reached, most linked first. */
export function nextTypes(levels, index, way = BOTH) {
  const last = levels[levels.length - 1];
  const seen = new Set(levels.flatMap((level) => [...level.keys()]));
  const counts = new Map();
  for (const [id, came] of last || []) {
    for (const to of onward(index, id, way)) {
      if ((came.size === 1 && came.has(to)) || seen.has(to)) continue;
      const type = index.nodes.get(to)?.type;
      if (type) counts.set(type, (counts.get(type) || 0) + 1);
    }
  }
  return [...counts.entries()].sort((a, b) => b[1] - a[1]).map(([type, count]) => ({ type, count }));
}

/**
 * The pairs of cards of the view joined by the chain: a card of the view
 * reached at the last level is linked straight to it; other elements of the
 * last level link the cards that reach them, their names kept in `via`.
 */
export function chainPairs(cards, steps, index, walk = {}) {
  const known = new Set(cards.map((card) => card.id));
  const pairs = new Map();
  const add = (a, b, name) => {
    if (a === b || !known.has(a) || !known.has(b)) return;
    const key = a < b ? `${a}|${b}` : `${b}|${a}`;
    if (!pairs.has(key)) pairs.set(key, { a: a < b ? a : b, b: a < b ? b : a, via: [] });
    const pair = pairs.get(key);
    if (name !== undefined && !pair.via.includes(name)) pair.via.push(name);
  };
  const reachers = new Map();
  for (const card of cards) {
    const levels = walkChain([card.id], steps, index, walk);
    if (!levels.length || (!walk.repeat && levels.length < steps.length)) continue;
    for (const id of levels[levels.length - 1].keys()) {
      if (known.has(id)) add(card.id, id);
      else {
        if (!reachers.has(id)) reachers.set(id, new Set());
        reachers.get(id).add(card.id);
      }
    }
  }
  for (const [id, linked] of reachers) {
    const list = [...linked];
    const name = index.nodes.get(id)?.name || "";
    for (let i = 0; i < list.length; i += 1) for (let j = i + 1; j < list.length; j += 1) add(list[i], list[j], name);
  }
  return [...pairs.values()].map((pair) => ({ ...pair, weight: Math.max(1, pair.via.length) }));
}

/**
 * Nodes and flows for ECharts: the blocks, the cards, then one column per
 * level of the chain. `typeColor(type)` gives the colour of a linked card.
 */
export function buildSankeyChain(roots, { steps, index, look = () => ({}), typeColor = () => "#78909c", walking = {}, from = null }) {
  const nodes = new Map();
  const flows = new Map();
  const add = (key, node) => {
    if (!nodes.has(key)) nodes.set(key, { name: key, ...node });
  };
  const flow = (source, target) => {
    const key = `${source}>${target}`;
    if (flows.has(key)) flows.get(key).value += 1;
    else flows.set(key, { source, target, value: 1 });
  };
  const cards = new Map();
  const walk = (node, color) => {
    if (node.cards.length) {
      add(`b:${node.key}`, { display: node.label, depth: 0, color, blockKey: node.key, cardId: node.cardId });
      for (const card of node.cards) {
        if (!cards.has(card.id)) cards.set(card.id, { card, color });
        flow(`b:${node.key}`, `c:${card.id}`);
      }
    }
    for (const child of node.children) walk(child, color);
  };
  for (const root of roots) walk(root, root.color);
  // Centred on one card or one linked element: only its chain, from it.
  if (from) {
    for (const key of [...cards.keys()]) if (key !== from) cards.delete(key);
    for (const key of [...flows.keys()]) if (!key.endsWith(`>c:${from}`)) flows.delete(key);
    for (const key of [...nodes.keys()]) if (![...flows.values()].some((flow) => flow.source === key)) nodes.delete(key);
    if (!cards.has(from) && index.nodes.has(from)) {
      const known = index.nodes.get(from);
      cards.set(from, { card: { id: from, name: known.name, type: known.type }, color: typeColor(known.type), outside: true });
    }
  }
  for (const { card, color, outside } of cards.values()) {
    add(`c:${card.id}`, { display: card.name, depth: 1, color: outside ? color : look(card).color || color, cardId: card.id, isCard: !outside });
  }
  const levels = walkChain(cards.keys(), steps, index, walking);
  levels.forEach((level, at) => {
    const from = at ? `l${at}:` : "c:";
    for (const [id, came] of level) {
      const known = index.nodes.get(id);
      const inView = cards.get(id);
      add(`l${at + 1}:${id}`, {
        display: known?.name || inView?.card.name || "", depth: at + 2, level: at + 1, cardId: id,
        color: inView ? look(inView.card).color || inView.color : typeColor(known?.type),
      });
      for (const source of came) flow(`${from}${source}`, `l${at + 1}:${id}`);
    }
  });
  const list = [...nodes.values()];
  const columns = [];
  for (const node of list) columns[node.depth] = (columns[node.depth] || 0) + 1;
  return { nodes: list, flows: [...flows.values()], columns: [...columns].map((n) => n || 0), levels };
}

/** Only the paths through `name`: what leads to it and what it leads to. */
export function centerSankey(sankey, name) {
  if (!sankey || !sankey.nodes.some((node) => node.name === name)) return null;
  const reach = (forward) => {
    const seen = new Set([name]);
    let edge = new Set([name]);
    while (edge.size) {
      const next = new Set();
      for (const flow of sankey.flows) {
        const [from, to] = forward ? [flow.source, flow.target] : [flow.target, flow.source];
        if (edge.has(from) && !seen.has(to)) {
          seen.add(to);
          next.add(to);
        }
      }
      edge = next;
    }
    return seen;
  };
  const before = reach(false);
  const after = reach(true);
  const flows = sankey.flows.filter((flow) => (before.has(flow.source) && before.has(flow.target))
    || (after.has(flow.source) && after.has(flow.target)));
  const kept = new Set([name, ...flows.flatMap((flow) => [flow.source, flow.target])]);
  const nodes = sankey.nodes.filter((node) => kept.has(node.name));
  const columns = [];
  for (const node of nodes) columns[node.depth] = (columns[node.depth] || 0) + 1;
  return { ...sankey, nodes, flows, columns: [...columns].map((n) => n || 0), focus: { node: name } };
}
