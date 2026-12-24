// The cross grid on screen: a table whose cells hold the cards. A click on a
// card opens it and marks all its places. A click on a row or column title
// keeps only that row or column. The empty parts drag the grid around.

import { textOn } from "./layout.js";

const { React, mui, MaterialSymbol } = window.TurboEA.sdk;
const h = React.createElement;

const HEAD = 180;

function Title({ entry, active, onClick, t, vertical }) {
  return h(mui.ButtonBase, {
    onClick,
    "aria-pressed": active,
    title: t(active ? "gridShowAll" : "gridOnlyThis"),
    sx: {
      display: "flex", alignItems: "center", gap: 0.75, width: "100%", textAlign: "start", justifyContent: "flex-start",
      px: 1, py: 0.75, borderRadius: 1, typography: "body2", fontWeight: 600,
      bgcolor: active ? "action.selected" : "transparent", "&:hover": { bgcolor: "action.hover" },
      ...(vertical ? { minHeight: "100%" } : {}),
    },
  },
    entry.color && h(mui.Box, { component: "span", sx: { width: 10, height: 10, borderRadius: "50%", bgcolor: entry.color, flex: "none" } }),
    h(mui.Box, { component: "span", sx: { flex: 1, minWidth: 0, overflowWrap: "anywhere" } }, entry.label),
    h(mui.Box, { component: "span", sx: { color: "text.secondary", fontWeight: 400 } }, entry.total),
    active && h(MaterialSymbol, { icon: "filter_alt", size: 16 }));
}

/** Drag the empty parts of a box to scroll it, as a map is moved. */
function useDragScroll() {
  const ref = React.useRef(null);
  const drag = React.useRef(null);
  const onPointerDown = (event) => {
    const box = ref.current;
    if (!box || event.button !== 0 || event.pointerType === "touch") return;
    // Cards and titles keep their own click.
    if (event.target.closest("button, a, input, [data-card]")) return;
    drag.current = { x: event.clientX, y: event.clientY, left: box.scrollLeft, top: box.scrollTop, moved: false };
    box.setPointerCapture?.(event.pointerId);
  };
  const onPointerMove = (event) => {
    const box = ref.current;
    const at = drag.current;
    if (!box || !at) return;
    const dx = event.clientX - at.x;
    const dy = event.clientY - at.y;
    if (!at.moved && Math.abs(dx) + Math.abs(dy) < 4) return;
    at.moved = true;
    box.scrollLeft = at.left - dx;
    box.scrollTop = at.top - dy;
  };
  const onPointerUp = (event) => {
    if (drag.current?.moved) event.preventDefault();
    drag.current = null;
  };
  return { ref, onPointerDown, onPointerMove, onPointerUp, onPointerCancel: onPointerUp };
}

export function GridView({ grid, count, look, selected, onSelect, onOpen, inPage, moving, axes = [], onMove, t }) {
  const [only, setOnly] = React.useState(null);
  // While cards are moved: the card dragged, from which cell, and the cell under it.
  const [dragged, setDragged] = React.useState(null);
  const [over, setOver] = React.useState(null);
  const accepts = (to) => {
    if (!dragged || to === dragged.from) return false;
    const [r1, c1] = dragged.from.split("|");
    const [r2, c2] = to.split("|");
    return (r1 === r2 || axes[0]) && (c1 === c2 || axes[1]);
  };
  const dragging = useDragScroll();
  // Other rows or columns: what was kept may no longer exist.
  React.useEffect(() => setOnly(null), [grid]);
  const { palette } = mui.useTheme();
  const rows = only?.axis === "row" ? grid.rows.filter((row) => row.key === only.key) : grid.rows;
  const cols = only?.axis === "col" ? grid.cols.filter((col) => col.key === only.key) : grid.cols;
  const mine = selected ? grid.places.get(selected) : null;
  const toggle = (axis, key) => setOnly((old) => (old?.axis === axis && old.key === key ? null : { axis, key }));

  if (!grid.rows.length || !grid.cols.length) {
    return h(mui.Box, { sx: { py: 8, display: "grid", placeItems: "center" } }, h(mui.Typography, { color: "text.secondary" }, t("nothing")));
  }
  const cell = (row, col) => {
    const key = `${row.key}|${col.key}`;
    const list = grid.cells.get(key) || [];
    const marked = mine?.has(key);
    const drop = moving && !count ? {
      onDragOver: (event) => {
        if (!accepts(key)) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "move";
        if (over !== key) setOver(key);
      },
      onDragLeave: () => setOver((old) => (old === key ? null : old)),
      onDrop: (event) => {
        event.preventDefault();
        const card = dragged?.card;
        const from = dragged?.from;
        setDragged(null);
        setOver(null);
        if (card && accepts(key)) onMove(card, from, key, `${row.label} · ${col.label}`);
      },
    } : {};
    if (count) {
      const share = list.length / (grid.max || 1);
      return h("td", { key: col.key, "data-cell": key },
        list.length > 0 && h(mui.Box, {
          sx: {
            m: 0.25, height: 40, borderRadius: 1, display: "grid", placeItems: "center", fontWeight: 600,
            bgcolor: `color-mix(in srgb, ${palette.primary.main} ${Math.round(10 + 75 * share)}%, transparent)`,
            color: share > 0.5 ? palette.primary.contrastText : "text.primary",
          },
        }, list.length));
    }
    const target = over === key;
    return h("td", { key: col.key, "data-cell": key, ...drop },
      h(mui.Box, {
        sx: {
          display: "flex", flexWrap: "wrap", gap: 0.5, p: 0.5, maxHeight: 220, overflow: "auto", borderRadius: 1,
          minHeight: moving ? 32 : undefined,
          outline: target ? `2px dashed ${palette.primary.main}` : marked ? `2px solid ${palette.primary.main}` : "none",
          bgcolor: target ? "action.hover" : undefined,
        },
      }, list.map((card) => {
        const color = look(card).color || palette.grey[500];
        const isIt = card.id === selected;
        return h(mui.ButtonBase, {
          key: card.id,
          "data-card": card.id,
          draggable: !!moving,
          onDragStart: moving ? (event) => {
            event.dataTransfer.effectAllowed = "move";
            event.dataTransfer.setData("text/plain", card.name);
            setDragged({ card, from: key });
          } : undefined,
          onDragEnd: () => {
            setDragged(null);
            setOver(null);
          },
          onClick: (event) => {
            event.stopPropagation();
            onSelect({ id: card.id, name: card.name, isCard: true });
          },
          title: card.name,
          sx: {
            px: 0.75, py: 0.25, borderRadius: 1, typography: "caption", lineHeight: 1.4, maxWidth: 200,
            cursor: moving ? "grab" : "pointer",
            overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", display: "block",
            bgcolor: color, color: textOn(color),
            opacity: selected && !isIt ? 0.45 : 1,
            boxShadow: isIt ? `0 0 0 2px ${palette.text.primary}` : "none",
          },
        }, card.name);
      })));
  };

  return h(mui.Box, {
    "data-testid": "panorama-grid",
    ...dragging,
    sx: {
      cursor: "grab", "& th button": { cursor: "pointer" }, "&:active": { cursor: "grabbing" }, userSelect: "none",
      overflow: "auto", maxHeight: inPage ? "75vh" : "100%", flex: inPage ? undefined : 1, minHeight: 0,
      border: 1, borderColor: "divider", borderRadius: 1, bgcolor: "background.paper",
      "& table": { borderCollapse: "separate", borderSpacing: 0, minWidth: "100%" },
      "& th, & td": { borderBottom: 1, borderRight: 1, borderColor: "divider", verticalAlign: "top", p: 0 },
      "& thead th": { position: "sticky", top: 0, zIndex: 2, bgcolor: "background.paper", minWidth: 140 },
      "& tbody th": { position: "sticky", insetInlineStart: 0, zIndex: 1, bgcolor: "background.paper", width: HEAD, minWidth: HEAD },
      "& thead th:first-of-type": { insetInlineStart: 0, zIndex: 3 },
    },
  },
    h("table", null,
      h("thead", null, h("tr", null,
        h("th", { scope: "col" }),
        cols.map((col) => h("th", { key: col.key, scope: "col" },
          h(Title, { entry: col, active: only?.axis === "col", onClick: () => toggle("col", col.key), t }))))),
      h("tbody", null, rows.map((row) => h("tr", { key: row.key },
        h("th", { scope: "row" }, h(Title, { entry: row, active: only?.axis === "row", onClick: () => toggle("row", row.key), t, vertical: true })),
        cols.map((col) => cell(row, col)))))));
}
