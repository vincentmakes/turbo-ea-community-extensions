// The network on screen, in SVG with zoom and pan. Pointing at a card brings
// its links forward; a click on it opens it.
//
// Many cards stay smooth: the links are drawn as a few long paths, the cards
// as one layer drawn again only when what is lit changes, and pointing at a
// card only draws it and its neighbours on top, over a veil.

import { ZoomStage } from "./chordview.js";

const { React, mui } = window.TurboEA.sdk;
const h = React.createElement;

const MARGIN = 60;

/** The links of `edges` as one path ("M x y L x y …"). */
function linesOf(edges, nodes, X, Y) {
  let d = "";
  for (const [a, b] of edges) {
    const from = nodes[a];
    const to = nodes[b];
    d += `M${X(from).toFixed(1)} ${Y(from).toFixed(1)}L${X(to).toFixed(1)} ${Y(to).toFixed(1)}`;
  }
  return d;
}

function nameOf(node, r, X, Y, palette, bold) {
  return h("text", {
    key: `t:${node.id}`,
    x: X(node), y: Y(node) + r + 12, textAnchor: "middle", fontSize: 11,
    fill: palette.text.primary, fontWeight: bold ? 700 : 400,
    stroke: palette.background.paper, strokeWidth: 3, paintOrder: "stroke", style: { pointerEvents: "none" },
  }, node.name);
}

/** Everything but the pointer: drawn again only when its props change. */
const Layer = React.memo(function Layer({ net, box, colorOf, sizeOf, lit, path, selected, labels, palette }) {
  const X = (node) => node.x - box.x;
  const Y = (node) => node.y - box.y;
  const onPath = new Set();
  for (let i = 1; i < (path || []).length; i += 1) onPath.add([path[i - 1], path[i]].sort().join("|"));
  const bright = [];
  const faded = [];
  const route = [];
  for (const edge of net.edges) {
    const a = net.nodes[edge[0]].id;
    const b = net.nodes[edge[1]].id;
    if (onPath.has([a, b].sort().join("|"))) route.push(edge);
    else if (lit && (!lit.has(a) || !lit.has(b))) faded.push(edge);
    else bright.push(edge);
  }
  const named = [];
  return h("g", null,
    h("g", { stroke: palette.text.secondary, strokeLinecap: "round", fill: "none", style: { pointerEvents: "none" } },
      faded.length > 0 && h("path", { d: linesOf(faded, net.nodes, X, Y), strokeWidth: 1, strokeOpacity: 0.04 }),
      bright.length > 0 && h("path", { d: linesOf(bright, net.nodes, X, Y), strokeWidth: 1, strokeOpacity: lit ? 0.7 : 0.35 }),
      route.length > 0 && h("path", { d: linesOf(route, net.nodes, X, Y), strokeWidth: 4, stroke: palette.primary.main })),
    h("g", null, net.nodes.map((node) => {
      const dim = !!lit && !lit.has(node.id);
      const chosen = node.id === selected;
      const r = sizeOf(node) / 2;
      if (chosen || (!dim && labels.has(node.id))) named.push([node, r, chosen]);
      return h("circle", {
        key: node.id,
        "data-node": node.id,
        role: "button",
        tabIndex: 0,
        "aria-label": node.name,
        cx: X(node), cy: Y(node), r,
        fill: colorOf(node),
        fillOpacity: dim ? 0.15 : 1,
        stroke: chosen ? palette.text.primary : palette.background.paper,
        strokeOpacity: dim ? 0.15 : 1,
        strokeWidth: chosen ? 3 : 1,
        style: { cursor: "pointer" },
      });
    })),
    h("g", null, named.map(([node, r, chosen]) => nameOf(node, r, X, Y, palette, chosen))));
});

/**
 * `colorOf(node)` and `sizeOf(node)` draw each card; `lit` (a Set of ids, or
 * null) keeps those cards bright and dims the others; `path` (ids) is drawn
 * as a thick line; `labels` (a Set of ids) are the names written.
 */
export function NetworkView({ net, inPage, colorOf, sizeOf, lit, path, selected, labels, onSelect, onOpen, t }) {
  const [hover, setHover] = React.useState(null);
  const { palette } = mui.useTheme();
  const box = React.useMemo(() => {
    if (!net.nodes.length) return { x: 0, y: 0, width: 400, height: 300 };
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const node of net.nodes) {
      minX = Math.min(minX, node.x);
      minY = Math.min(minY, node.y);
      maxX = Math.max(maxX, node.x);
      maxY = Math.max(maxY, node.y);
    }
    return { x: minX - MARGIN, y: minY - MARGIN, width: maxX - minX + 2 * MARGIN, height: maxY - minY + 2 * MARGIN };
  }, [net]);
  const at = React.useMemo(() => new Map(net.nodes.map((node, i) => [node.id, i])), [net]);
  const X = (node) => node.x - box.x;
  const Y = (node) => node.y - box.y;
  const nodeOf = (event) => {
    const id = event.target?.getAttribute?.("data-node");
    return id && at.has(id) ? net.nodes[at.get(id)] : null;
  };
  const pick = (node) => onSelect({ id: node.id, name: node.name, isCard: true });

  // Pointing at a card: it, its links and its neighbours, drawn on top.
  const point = React.useMemo(() => {
    if (!hover || !at.has(hover)) return null;
    const i = at.get(hover);
    const edges = net.edges.filter(([a, b]) => a === i || b === i);
    const near = [...new Set([i, ...edges.flat()])].map((j) => net.nodes[j]);
    return { node: net.nodes[i], edges, near };
  }, [hover, at, net]);

  return h(ZoomStage, {
    width: box.width, height: box.height, inPage, t, testId: "panorama-network", onClear: () => onSelect(null),
    overlay: !net.nodes.length && h(mui.Box, { sx: { position: "absolute", inset: 0, display: "grid", placeItems: "center", pointerEvents: "none" } },
      h(mui.Typography, { color: "text.secondary" }, t("noLinks"))),
  },
    h("g", {
      // One set of handlers for all the cards.
      onPointerOver: (event) => {
        const node = nodeOf(event);
        if (node) setHover(node.id);
      },
      onPointerOut: (event) => {
        const node = nodeOf(event);
        if (node) setHover((old) => (old === node.id ? null : old));
      },
      onFocus: (event) => {
        const node = nodeOf(event);
        if (node) setHover(node.id);
      },
      onBlur: () => setHover(null),
      onClick: (event) => {
        const node = nodeOf(event);
        if (!node) return;
        event.stopPropagation();
        pick(node);
      },
      onDoubleClick: (event) => {
        const node = nodeOf(event);
        if (!node) return;
        event.stopPropagation();
        onOpen(node.id);
      },
      onKeyDown: (event) => {
        const node = nodeOf(event);
        if (!node || (event.key !== " " && event.key !== "Enter")) return;
        event.preventDefault();
        pick(node);
      },
    },
      h(Layer, { net, box, colorOf, sizeOf, lit, path, selected, labels, palette }),
      point && h("g", { style: { pointerEvents: "none" } },
        h("rect", { x: 0, y: 0, width: box.width, height: box.height, fill: palette.background.paper, fillOpacity: 0.7 }),
        h("path", {
          d: linesOf(point.edges, net.nodes, X, Y), stroke: palette.text.secondary, strokeOpacity: 0.8, strokeWidth: 1.5, fill: "none",
        }),
        point.near.map((node) => h("circle", {
          key: node.id, cx: X(node), cy: Y(node), r: sizeOf(node) / 2, fill: colorOf(node),
          stroke: node === point.node ? palette.text.primary : palette.background.paper, strokeWidth: node === point.node ? 2 : 1,
        })),
        point.near.map((node) => nameOf(node, sizeOf(node) / 2, X, Y, palette, node === point.node)),
        h("text", {
          x: X(point.node), y: Y(point.node) - sizeOf(point.node) / 2 - 8, textAnchor: "middle", fontSize: 11,
          fill: palette.text.secondary, stroke: palette.background.paper, strokeWidth: 3, paintOrder: "stroke",
        }, `${point.node.typeLabel} · ${t("linkCount", { n: point.node.links })}`))));
}
