// The map on screen: in the page at its real size, like the other reports, or
// fitted (in the page or in full screen) with everything in sight, zoom and pan.

import { FONT } from "./layout.js";
import { useCardDrag } from "./drag.js";

const { React, mui, MaterialSymbol } = window.TurboEA.sdk;
const h = React.createElement;

const MIN_SCALE = 0.05;
const MAX_SCALE = 6;
const CONTROLS = 54;

const at = (x, y, width, height) => ({ position: "absolute", left: x, top: y, width, height });

/** A shape of layout.js as page elements: the theme's font, real text. */
function Shape({ shape, block }) {
  if (shape.tag === "badge") {
    return h(mui.Chip, {
      size: "small",
      label: shape.text,
      style: { ...at(shape.x, shape.y, shape.width, shape.height), background: shape.fill, color: shape.ink, fontSize: shape.fontSize },
      sx: { fontWeight: 600, pointerEvents: "none", "& .MuiChip-label": { p: 0, width: "100%", textAlign: "center" } },
    });
  }
  if (shape.tag === "text") {
    const { x, y, text, fontSize, fontWeight, fill, textAnchor, vertical } = shape;
    const shift = { middle: "translateX(-50%)", end: "translateX(-100%)" }[textAnchor];
    return h("span", {
      style: {
        position: "absolute", left: x, whiteSpace: "pre", lineHeight: 1.2, fontSize, fontWeight, color: fill,
        ...(vertical
          ? { top: y, writingMode: "vertical-rl", transform: "translate(-50%, -50%) rotate(180deg)" }
          : { top: y - fontSize * 0.96, transform: shift }),
      },
    }, text);
  }
  const { x, y, width, height, fill, stroke, strokeWidth = 1, strokeDasharray, rx = 0, r } = shape;
  return h("div", {
    "data-block": block,
    style: {
      ...at(x, y, width, height),
      boxSizing: "border-box",
      background: fill,
      border: stroke ? `${strokeWidth}px ${strokeDasharray ? "dashed" : "solid"} ${stroke}` : undefined,
      borderRadius: shape.tag === "header" ? `${r}px ${r}px 0 0` : rx,
    },
  });
}

const CARD_STYLE = {
  fontWeight: 500,
  fontSize: 11,
  lineHeight: "14px",
  "&:hover": { opacity: 0.85 },
  "& .MuiChip-label": { px: "6px", width: "100%", display: "flex", justifyContent: "space-between", gap: "8px", overflow: "visible" },
};

/** A card, as the chip the other reports use. */
function CardChip({ group, index, onOpen, moving }) {
  const [box, text] = group.shapes;
  const isTile = box.rx !== box.height / 2;
  return h(mui.Tooltip, { title: group.title },
    h(mui.Chip, {
      size: "small",
      "data-card": "card",
      "data-index": index,
      onClick: () => onOpen(group.cardId, group),
      label: h(React.Fragment, null,
        h("span", { style: { whiteSpace: "pre", margin: isTile ? undefined : "0 auto" } }, group.name),
        group.count && h("b", null, group.count)),
      style: {
        ...at(box.x, box.y, box.width, box.height),
        background: box.fill, color: text.fill, border: `1px solid ${box.stroke}`, borderRadius: box.rx,
        cursor: moving ? "grab" : undefined,
      },
      sx: isTile ? { ...CARD_STYLE, alignItems: "flex-start", "& .MuiChip-label": { ...CARD_STYLE["& .MuiChip-label"], pt: "3px" } } : CARD_STYLE,
    }));
}

/** Everything on the map. Memoised: a pan never draws the elements again. */
const Shapes = React.memo(function Shapes({ groups, onOpen, moving }) {
  return groups.map((group, index) => {
    if (group.isCard) return h(CardChip, { key: index, group, index, onOpen, moving });
    const body = group.shapes.map((shape, i) => h(Shape, { key: i, shape, block: group.block }));
    if (!group.cardId) return h(React.Fragment, { key: index }, body);
    const open = () => onOpen(group.cardId);
    return h(
      "div",
      {
        key: index,
        role: "button",
        tabIndex: 0,
        title: group.title,
        "aria-label": group.title,
        "data-card": "title",
        style: { cursor: "pointer" },
        onClick: open,
        onKeyDown: (event) => {
          if (event.key !== "Enter" && event.key !== " ") return;
          event.preventDefault();
          open();
        },
      },
      body,
    );
  });
});

const TITLES = {
  // The title's box has no size of its own: its text carries the ring.
  "& [data-card=title]:focus-visible": { outline: "none" },
  "& [data-card=title]:focus-visible > span": { outline: "2px solid", outlineColor: "primary.main", outlineOffset: "2px" },
  "& [data-card=title]:hover > span": { textDecoration: "underline" },
};

/**
 * In the "Move cards" mode a card is dragged, or clicked: its card opens on the
 * side and the choice of its block stays beside it.
 */
function useMapActions(map, moves, onOpen) {
  const { start, overlay, justDragged } = useCardDrag({ groups: map.groups, targets: moves.targets, onMove: moves.move });
  const open = useStable((id, group) => {
    if (moves.active && group) {
      if (!justDragged.current) {
        onOpen(id);
        moves.pick(group);
      }
    } else onOpen(id);
  });
  return { start, overlay, open };
}

/** The same function on every render, so that the map is not drawn again. */
function useStable(callback) {
  const ref = React.useRef(callback);
  ref.current = callback;
  return React.useCallback((...args) => ref.current(...args), []);
}

/** The map as a part of the page: full width, real size, the page scrolls. */
export function MapPage({ map, moves, onWidth, onOpen }) {
  const { start, overlay, open } = useMapActions(map, moves, onOpen);
  const ref = React.useRef(null);
  React.useLayoutEffect(() => {
    const box = ref.current;
    const read = () => onWidth(box.clientWidth);
    read();
    const observer = new ResizeObserver(read);
    observer.observe(box);
    return () => observer.disconnect();
  }, [onWidth]);
  // A frame around the map, as around the dependency view.
  return h(mui.Box, { sx: { border: 1, borderColor: "divider", borderRadius: 1, bgcolor: "background.paper", p: 1.5 } },
    h(mui.Box, {
      ref,
      "data-testid": "panorama-page",
      onPointerDown: start,
      sx: { position: "relative", height: Math.max(map.height, 120), fontFamily: FONT, userSelect: moves.active ? "none" : undefined, ...TITLES },
    }, h(Shapes, { groups: map.groups, onOpen: open, moving: moves.active }), overlay));
}

/** The room left under the toolbar, so that the whole map is in sight. */
export function useRoomBelow(ref, active) {
  const [height, setHeight] = React.useState(440);
  React.useLayoutEffect(() => {
    if (!active) return undefined;
    const read = () => {
      const top = ref.current.getBoundingClientRect().top + window.scrollY;
      setHeight(Math.max(440, Math.floor(window.innerHeight - top - 40)));
    };
    read();
    // The toolbar above grows and shrinks with the filters and time travel.
    const observer = new ResizeObserver(read);
    observer.observe(document.body);
    document.querySelectorAll(".report-toolbar").forEach((toolbar) => observer.observe(toolbar));
    window.addEventListener("resize", read);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", read);
    };
  }, [ref, active]);
  return height;
}

export function MapCanvas({ map, moves, inPage, onSize, onOpen, t }) {
  const boxRef = React.useRef(null);
  const room = useRoomBelow(boxRef, inPage);
  const [size, setSize] = React.useState(null);
  // null = fitted to the screen; it stays fitted when the screen changes.
  const [view, setView] = React.useState(null);
  const drag = React.useRef(null);
  const dragged = React.useRef(false);
  const { start, overlay, open } = useMapActions(map, moves, (id) => {
    if (!dragged.current) onOpen(id);
  });

  React.useLayoutEffect(() => {
    const box = boxRef.current;
    const read = () => {
      const next = { width: box.clientWidth, height: box.clientHeight };
      setSize((old) => (old && old.width === next.width && old.height === next.height ? old : next));
    };
    read();
    const observer = new ResizeObserver(read);
    observer.observe(box);
    return () => observer.disconnect();
  }, []);

  React.useEffect(() => {
    if (size?.width && size?.height) onSize(size);
  }, [size, onSize]);

  // Another layout: show all of it again.
  React.useEffect(() => setView(null), [map.width, map.height]);

  const fitted = React.useMemo(() => {
    if (!size || !map.width) return { k: 1, x: 0, y: 0 };
    // Keep the zoom buttons beside the map, not on it.
    const width = Math.max(100, size.width - CONTROLS);
    const k = Math.min(width / map.width, size.height / map.height, 1.6);
    return { k, x: (width - map.width * k) / 2, y: Math.max(0, (size.height - map.height * k) / 2) };
  }, [size, map.width, map.height]);
  const current = view || fitted;
  const currentRef = React.useRef(current);
  currentRef.current = current;

  const zoomAt = React.useCallback((factor, px, py) => {
    const { k, x, y } = currentRef.current;
    const next = Math.min(MAX_SCALE, Math.max(MIN_SCALE, k * factor));
    setView({ k: next, x: px - ((px - x) * next) / k, y: py - ((py - y) * next) / k });
  }, []);

  // React's wheel listener is passive: the page would scroll as well.
  React.useEffect(() => {
    const box = boxRef.current;
    const onWheel = (event) => {
      // In the page the wheel scrolls; with Ctrl or a pinch it zooms.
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
    if (start(event)) return;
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
      // Only once it is a drag: capturing on press would steal the click.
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

  return h(
    mui.Box,
    {
      ref: boxRef,
      "data-testid": "panorama-canvas",
      onPointerDown,
      onPointerMove,
      onPointerUp: endDrag,
      onPointerCancel: endDrag,
      sx: {
        position: "relative",
        // A frame around the area that moves, as around the dependency view.
        bgcolor: "background.paper", border: 1, borderColor: "divider", borderRadius: 1,
        ...(inPage ? { height: room } : { flex: 1, minHeight: 0 }),
        overflow: "hidden",
        touchAction: "none",
        userSelect: "none",
        cursor: "grab",
        ...TITLES,
      },
    },
    h("div", {
      style: {
        position: "absolute", left: 0, top: 0, width: map.width, height: map.height, fontFamily: FONT,
        transformOrigin: "0 0", transform: `translate(${current.x}px, ${current.y}px) scale(${current.k})`,
      },
    }, h(Shapes, { groups: map.groups, onOpen: open, moving: moves.active }), overlay),
    h(
      mui.Paper,
      {
        elevation: 2,
        className: "report-actions",
        onPointerDown: (event) => event.stopPropagation(),
        sx: { position: "absolute", right: 10, bottom: 10, display: "flex", flexDirection: "column" },
      },
      button("add", t("zoomIn"), () => center(1.3)),
      button("remove", t("zoomOut"), () => center(1 / 1.3)),
      button("fit_screen", t("fit"), () => setView(null)),
    ),
  );
}
