// The chord view on screen: fitted to the page or the full screen, with zoom
// and pan. Pointing at a card brings its links forward; a click opens it.

import { FONT } from "./layout.js";
import { useRoomBelow } from "./canvas.js";

const { React, mui, MaterialSymbol } = window.TurboEA.sdk;
const h = React.createElement;

const MIN_SCALE = 0.2;
const MAX_SCALE = 8;

/**
 * A picture fitted to the page or the full screen, with zoom and pan. `onClear`
 * runs on a click on the empty background.
 */
export function ZoomStage({ width, height, inPage, t, onClear, testId, overlay, footer, children }) {
  const boxRef = React.useRef(null);
  const room = useRoomBelow(boxRef, inPage);
  const [size, setSize] = React.useState(null);
  const [view, setView] = React.useState(null);
  const drag = React.useRef(null);
  const dragged = React.useRef(false);
  React.useLayoutEffect(() => {
    const box = boxRef.current;
    const read = () => setSize((old) => {
      const next = { width: box.clientWidth, height: box.clientHeight };
      return old && old.width === next.width && old.height === next.height ? old : next;
    });
    read();
    const observer = new ResizeObserver(read);
    observer.observe(box);
    return () => observer.disconnect();
  }, []);
  React.useEffect(() => setView(null), [width, height]);

  const fitted = React.useMemo(() => {
    if (!size || !width) return { k: 1, x: 0, y: 0 };
    const k = Math.min(size.width / width, size.height / height, 2);
    return { k, x: (size.width - width * k) / 2, y: (size.height - height * k) / 2 };
  }, [size, width, height]);
  const current = view || fitted;
  const currentRef = React.useRef(current);
  currentRef.current = current;
  const zoomAt = React.useCallback((factor, px, py) => {
    const { k, x, y } = currentRef.current;
    const next = Math.min(MAX_SCALE, Math.max(MIN_SCALE, k * factor));
    setView({ k: next, x: px - ((px - x) * next) / k, y: py - ((py - y) * next) / k });
  }, []);
  React.useEffect(() => {
    const box = boxRef.current;
    const onWheel = (event) => {
      if (inPage && !event.ctrlKey && !event.metaKey) return;
      event.preventDefault();
      const rect = box.getBoundingClientRect();
      const delta = Math.max(-60, Math.min(60, event.deltaY));
      zoomAt(Math.exp(-delta * 0.006), event.clientX - rect.left, event.clientY - rect.top);
    };
    box.addEventListener("wheel", onWheel, { passive: false });
    return () => box.removeEventListener("wheel", onWheel);
  }, [inPage, zoomAt]);

  const onPointerDown = (event) => {
    if (event.button !== 0) return;
    dragged.current = false;
    drag.current = { x: event.clientX, y: event.clientY, from: currentRef.current };
  };
  const onPointerMove = (event) => {
    const start = drag.current;
    if (!start) return;
    const dx = event.clientX - start.x;
    const dy = event.clientY - start.y;
    if (!dragged.current && Math.hypot(dx, dy) < 5) return;
    if (!dragged.current) {
      dragged.current = true;
      boxRef.current.setPointerCapture?.(event.pointerId);
    }
    setView({ k: start.from.k, x: start.from.x + dx, y: start.from.y + dy });
  };
  const endDrag = () => {
    drag.current = null;
  };

  const center = (factor) => zoomAt(factor, size.width / 2, size.height / 2);
  const button = (icon, title, onClick) =>
    h(mui.Tooltip, { key: icon, title, placement: "left" },
      h(mui.IconButton, { size: "small", onClick, "aria-label": title }, h(MaterialSymbol, { icon, size: 20 })));

  return h(mui.Box, { sx: inPage ? {} : { flex: 1, minHeight: 0, display: "flex", flexDirection: "column" } },
    h(mui.Box, {
      ref: boxRef,
      "data-testid": testId,
      onPointerDown,
      onPointerMove,
      onPointerUp: endDrag,
      onPointerCancel: endDrag,
      onClickCapture: (event) => {
        // The click that ends a drag opens nothing.
        if (dragged.current) {
          event.stopPropagation();
          dragged.current = false;
        }
      },
      onClick: (event) => {
        if (event.target === event.currentTarget.querySelector("svg")) onClear?.();
      },
      sx: {
        position: "relative", overflow: "hidden", touchAction: "none", userSelect: "none", cursor: "grab",
        // No frame around a clicked element; a thin line marks it for the keyboard.
        "& g[tabindex]:focus": { outline: "none" },
        "& g[tabindex]:focus-visible > path": { stroke: "currentColor", strokeWidth: 1.5 },
        bgcolor: "background.paper", border: 1, borderColor: "divider", borderRadius: 1,
        ...(inPage ? { height: room } : { flex: 1, minHeight: 0 }),
      },
    },
      h("svg", { width: "100%", height: "100%", style: { display: "block", fontFamily: FONT } },
        h("g", { transform: `translate(${current.x} ${current.y}) scale(${current.k})` }, children)),
      overlay,
      h(mui.Paper, {
        elevation: 2,
        className: "report-actions",
        onPointerDown: (event) => event.stopPropagation(),
        sx: { position: "absolute", right: 10, bottom: 10, display: "flex", flexDirection: "column" },
      },
        button("add", t("zoomIn"), () => center(1.3)),
        button("remove", t("zoomOut"), () => center(1 / 1.3)),
        button("fit_screen", t("fit"), () => setView(null)))),
    footer);
}

export function ChordView({ chord, inPage, selected, onSelect, onOpen, t, groupsLegend }) {
  const [hover, setHover] = React.useState(null);
  const chosen = chord.nodes.some((node) => node.id === selected) ? selected : null;

  // The chosen card wins over the one pointed at.
  const focus = chosen || hover;
  const near = React.useMemo(() => {
    if (!focus) return null;
    const ids = new Set([focus]);
    for (const r of chord.ribbons) if (r.a === focus || r.b === focus) ids.add(r.a === focus ? r.b : r.a);
    return ids;
  }, [focus, chord.ribbons]);
  const pick = (node) => onSelect({ id: node.id, name: node.card.name, isCard: true });

  return h(ZoomStage, {
    width: chord.width, height: chord.height, inPage, t, testId: "panorama-chord", onClear: () => onSelect(null),
    overlay: !chord.nodes.length && h(mui.Box, { sx: { position: "absolute", inset: 0, display: "grid", placeItems: "center", pointerEvents: "none" } },
      h(mui.Typography, { color: "text.secondary" }, t("noLinks"))),
    footer: h(mui.Box, { sx: { display: "flex", flexWrap: "wrap", alignItems: "center", gap: 1.5, mt: 1, color: "text.secondary", fontSize: 12 } },
      groupsLegend.map((g) => h(mui.Box, { key: g.key, sx: { display: "flex", alignItems: "center", gap: 0.75 } },
        h(mui.Box, { sx: { width: 12, height: 12, borderRadius: "3px", bgcolor: g.color } }), `${g.label} (${g.count})`)),
      chord.hidden > 0 && h(mui.Box, { sx: { ml: "auto", fontStyle: "italic" } }, t("unlinkedHidden", { n: chord.hidden }))),
  },
    h("g", null, chord.ribbons.map((r) => {
      const lit = near && (r.a === focus || r.b === focus);
      return h("path", {
        key: `${r.a}|${r.b}`, d: r.d, fill: r.color,
        fillOpacity: near ? (lit ? 0.85 : 0.06) : 0.5,
        style: { transition: "fill-opacity 120ms" },
      }, h("title", null, r.title));
    })),
    chord.groups.map((g) => h("path", { key: g.key, d: g.d, fill: g.color }, h("title", null, `${g.label} (${g.count})`))),
    chord.nodes.map((node) => h("g", {
      key: node.id,
      "data-card": "chord",
      "aria-label": node.card.name,
      role: "button",
      tabIndex: 0,
      style: { cursor: "pointer", opacity: near && !near.has(node.id) ? 0.3 : 1 },
      onPointerEnter: () => setHover(node.id),
      onPointerLeave: () => setHover((old) => (old === node.id ? null : old)),
      onFocus: () => setHover(node.id),
      onBlur: () => setHover(null),
      onClick: (event) => {
        event.stopPropagation();
        pick(node);
      },
      onDoubleClick: (event) => {
        event.stopPropagation();
        onOpen(node.id);
      },
      onKeyDown: (event) => {
        if (event.key === " ") {
          event.preventDefault();
          pick(node);
        } else if (event.key === "Enter") {
          event.preventDefault();
          onOpen(node.id);
        }
      },
    },
      h("title", null, `${node.card.name} · ${t("linkCount", { n: node.links })}`),
      h("path", { d: node.d, fill: node.color }),
      h("text", {
        x: node.label.x, y: node.label.y, dy: node.label.dy, fontSize: node.label.fontSize,
        fill: node.label.fill, textAnchor: node.label.textAnchor, transform: node.label.transform,
        fontWeight: focus === node.id || chord.focus?.id === node.id ? 700 : 400,
      }, node.label.text))));
}

/**
 * The sunburst on screen. A click on a block zooms on it, a click in the middle
 * goes back up, a click on a card opens it.
 */
export function SunburstView({ burst, inPage, selected, onSelect, onOpen, onPath, t }) {
  const [hover, setHover] = React.useState(null);
  const lit = hover && burst.arcs.find((arc) => arc.key === hover);
  const up = burst.trail.length ? burst.trail.slice(0, -1).map((node) => node.key) : null;
  const act = (arc) => (arc.cardId ? onSelect({ id: arc.cardId, name: arc.label, isCard: true }) : onPath(arc.path));
  const label = burst.trail.length ? burst.trail[burst.trail.length - 1].label : t("allBlocks");
  return h(ZoomStage, {
    width: burst.width, height: burst.height, inPage, t, testId: "panorama-sunburst",
    overlay: !burst.arcs.length && h(mui.Box, { sx: { position: "absolute", inset: 0, display: "grid", placeItems: "center", pointerEvents: "none" } },
      h(mui.Typography, { color: "text.secondary" }, t("nothing"))),
    footer: h(mui.Box, { sx: { display: "flex", flexWrap: "wrap", alignItems: "center", gap: 0.5, mt: 1, color: "text.secondary", fontSize: 12 } },
      h(mui.Link, { component: "button", underline: "hover", onClick: () => onPath([]) }, t("allBlocks")),
      burst.trail.map((node, index) => h(React.Fragment, { key: node.key }, " › ",
        h(mui.Link, { component: "button", underline: "hover", onClick: () => onPath(burst.trail.slice(0, index + 1).map((n) => n.key)) }, node.label))),
      h(mui.Box, { sx: { ml: "auto", fontStyle: "italic" } }, t("sunburstHint"))),
  },
    h("g", {
      role: "button", tabIndex: 0, "aria-label": up ? t("zoomOutBlock") : label, "data-sunburst": "center",
      style: { cursor: up ? "pointer" : "default" },
      onClick: (event) => {
        event.stopPropagation();
        if (up) onPath(up);
      },
      onKeyDown: (event) => {
        if ((event.key === "Enter" || event.key === " ") && up) onPath(up);
      },
    },
      h("circle", { cx: burst.cx, cy: burst.cy, r: burst.center - 2, fill: "transparent", stroke: "currentColor", strokeOpacity: 0.25 }),
      h("text", { x: burst.cx, y: burst.cy + (up ? -2 : 4), textAnchor: "middle", fontSize: 13, fontWeight: 600, fill: "currentColor" },
        label.length > 18 ? `${label.slice(0, 17)}…` : label),
      up && h("text", { x: burst.cx, y: burst.cy + 16, textAnchor: "middle", fontSize: 11, fill: "currentColor", opacity: 0.7 }, `↑ ${t("zoomOutBlock")}`)),
    burst.arcs.map((arc) => h("g", {
      key: arc.key,
      role: "button",
      tabIndex: 0,
      "data-card": arc.cardId ? "sunburst" : undefined,
      "data-block": arc.cardId ? undefined : "sunburst",
      "aria-label": arc.label,
      style: { cursor: "pointer", opacity: lit && !(arc.key === lit.key || arc.ancestors.includes(lit.key) || lit.ancestors.includes(arc.key)) ? 0.45 : 1 },
      onPointerEnter: () => setHover(arc.key),
      onPointerLeave: () => setHover((old) => (old === arc.key ? null : old)),
      onClick: (event) => {
        event.stopPropagation();
        act(arc);
      },
      onDoubleClick: (event) => {
        event.stopPropagation();
        if (arc.cardId) onOpen(arc.cardId);
      },
      onKeyDown: (event) => {
        if (event.key === " ") {
          event.preventDefault();
          act(arc);
        } else if (event.key === "Enter") {
          event.preventDefault();
          if (arc.cardId) onOpen(arc.cardId);
          else act(arc);
        }
      },
    },
      h("title", null, arc.title),
      h("path", {
        d: arc.d, fill: arc.fill,
        stroke: arc.cardId && arc.cardId === selected ? "currentColor" : burst.paper,
        strokeWidth: arc.cardId && arc.cardId === selected ? 2.5 : 1,
      }),
      arc.text && h("text", {
        x: arc.text.x, y: arc.text.y, dy: arc.text.dy, fontSize: arc.text.fontSize, fill: arc.text.fill,
        textAnchor: arc.text.textAnchor, transform: arc.text.transform, style: { pointerEvents: "none" },
      }, arc.text.text))));
}
