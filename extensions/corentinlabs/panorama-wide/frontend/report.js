// The Panorama report page.

import { translate } from "./i18n.js";
import { LIGHT, layoutMap, measure } from "./layout.js";
import { MapCanvas, MapPage } from "./canvas.js";
import { ChordView, SunburstView } from "./chordview.js";
import { SankeyView } from "./sankeyview.js";
import { GridView } from "./gridview.js";
import { NetworkView } from "./networkview.js";
import { buildGrid, cellValues, gridCsv } from "./grid.js";
import { buildNetwork, bridges, shortestPath, within } from "./network.js";
import { layoutSunburst } from "./sunburst.js";
import { BOTH, DOWN, MAX_LEVELS, UP, buildSankeyChain, centerSankey, chainPairs, chainSteps, linkIndex, nextTypes, walkChain } from "./chain.js";
import { DIRECT, layoutChord } from "./chord.js";
import { useMoveCards } from "./movecards.js";
import { KEY } from "./key.js";
import { BlocksDialog } from "./blocks.js";
import { download, toSvg } from "./svg.js";
import {
  COUNT_SCALE,
  NONE,
  PALETTE,
  buildTree,
  cardLook,
  dimensionValues,
  facetFields,
  groupingFields,
  isStructure,
  matchesFilters,
  parseDimension,
  readConfig,
  translated,
  treeDepth,
  valueColors,
} from "./model.js";

const sdk = window.TurboEA.sdk;
const {
  React, mui, api, MaterialSymbol, ReportShell, FilterSelect, SaveReportDialog,
  CardDetailSidePanel, ReportLegend, useMetamodel, useSavedReport, useThumbnailCapture,
  useTranslation, useDateFormat, typeLabel,
} = sdk;
const h = React.createElement;

export const REPORT_TYPE = `ext:${KEY}:map`;

const DEFAULTS = {
  cardType: "Application",
  arrange: "",
  then: "",
  third: "",
  layout: "plan",
  // How the chord view links the cards: "direct" or "via:<type>"; empty = the usual one.
  links: "",
  // The next links after the first one, each a list of card types.
  chain: [],
  // Which way the links are followed ("down" with the flows, "up", "both"),
  // the chain repeated to its end, and the cards the flows must carry.
  flowWay: "down",
  chainRepeat: false,
  through: [],
  // The cross grid: its rows and columns ("rel:<type>", "attr:<field>", …).
  gridRows: "",
  gridCols: "",
  gridCount: false,
  gridEmpty: true,
  // The network: the types of cards shown with the report's own, how cards
  // are coloured and sized, and above how many links a card is left out.
  netTypes: [],
  netColor: "group",
  netSize: "links",
  netHubs: 0,
  depth: 0,
  colorBy: "",
  background: "soft",
  showCounts: true,
  showEmpty: true,
  showUnplaced: true,
  showTimeline: true,
  showSubtype: false,
  fitScreen: false,
  search: "",
  filters: {},
  // The map is the point: the filters start folded, as on the PPM board.
  filtersCollapsed: true,
  colors: "",
  blocks: {},
};

// Above the app bar (1100), below the card panel (1200) and the menus (1300).
const FULLSCREEN_LAYER = 1150;

/** The report's cards, and the cards of the type that gives the levels. */
function useMapData(cardType, arrange) {
  const [state, setState] = React.useState({ key: "", data: null, error: false });
  const dimension = parseDimension(arrange);
  // Nothing chosen yet: the card's own hierarchy tells which default suits.
  const needs = dimension?.kind === "rel" ? dimension.key : !dimension || dimension.kind === "self" ? cardType : "";
  const key = `${cardType}|${needs}`;
  const [attempt, setAttempt] = React.useState(0);

  React.useEffect(() => {
    if (!cardType) return undefined;
    let current = true;
    const list = (type) =>
      api.get(`/cards?type=${encodeURIComponent(type)}&status=ACTIVE&page_size=10000`).then((res) => res.items);
    Promise.all([
      api.get(`/reports/app-portfolio?type=${encodeURIComponent(cardType)}`),
      needs ? list(needs).catch(() => null) : Promise.resolve([]),
    ])
      .then(([portfolio, listed]) => {
        if (!current) return;
        const parents = new Map((needs === cardType && listed ? listed : []).map((c) => [c.id, c.parent_id]));
        const items = portfolio.items.map((item) => ({ ...item, parent_id: parents.get(item.id) || null }));
        // Without the right to list the related type, keep what the report sends.
        const structure = listed || portfolio.groupable_types?.[needs] || [];
        setState({ key, error: false, data: { ...portfolio, items, structure, limited: !listed } });
      })
      .catch(() => current && setState({ key, data: null, error: true }));
    return () => {
      current = false;
    };
  }, [cardType, needs, key, attempt]);

  const reload = React.useCallback(() => setAttempt((n) => n + 1), []);
  const ready = state.key === key;
  return { data: ready ? state.data : null, error: ready && state.error, reload };
}

/** The cards of the types the chain of links goes through, with their relations. */
function useChainData(types) {
  const [loaded, setLoaded] = React.useState({});
  const wanted = types.join(",");
  React.useEffect(() => {
    let current = true;
    for (const type of wanted ? wanted.split(",") : []) {
      if (loaded[type]) continue;
      api.get(`/reports/app-portfolio?type=${encodeURIComponent(type)}`)
        .then((res) => current && setLoaded((old) => ({ ...old, [type]: res.items || [] })))
        // Without the right to read them, those links are just not followed.
        .catch(() => current && setLoaded((old) => ({ ...old, [type]: [] })));
    }
    return () => {
      current = false;
    };
    // Each type is asked once; `loaded` only says which.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wanted]);
  return loaded;
}

/** A level of the chain: one or more card types. */
function PickTypes({ label, value, options, onChange, onRemove, removeLabel }) {
  const known = value.filter((key) => options.some((option) => option.value === key));
  return h(mui.Box, { sx: { display: "flex", alignItems: "center" } },
    h(mui.TextField, {
      select: true,
      size: "small",
      label,
      value: known,
      onChange: (event) => onChange(event.target.value),
      sx: { minWidth: 170, maxWidth: 320 },
      slotProps: {
        inputLabel: { shrink: true },
        select: {
          multiple: true,
          renderValue: (keys) => keys.map((key) => options.find((option) => option.value === key)?.label || key).join(", "),
        },
      },
    },
    options.map((option) => h(mui.MenuItem, { key: option.value, value: option.value },
      h(mui.Checkbox, { size: "small", checked: known.includes(option.value), sx: { p: 0.25, mr: 1 } }),
      option.icon && h(MaterialSymbol, { icon: option.icon, size: 18, color: option.color, style: { marginInlineEnd: 6 } }),
      option.label))),
    onRemove && h(mui.Tooltip, { title: removeLabel },
      h(mui.IconButton, { size: "small", "aria-label": removeLabel, onClick: onRemove },
        h(MaterialSymbol, { icon: "close", size: 18 }))));
}

function useTimelineTools() {
  const [tools, setTools] = React.useState(null);
  React.useEffect(() => {
    let current = true;
    sdk.loadTimeline().then((loaded) => current && setTools(() => loaded)).catch(() => {});
    return () => {
      current = false;
    };
  }, []);
  return tools;
}

function slug(text) {
  return text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9]+/gi, "-").replace(/^-|-$/g, "").toLowerCase();
}

function Pick({ label, value, options, onChange, width = 190 }) {
  // A saved value the metamodel no longer offers shows as empty.
  const known = options.some((option) => option.value === value);
  return h(
    mui.TextField,
    {
      select: true,
      size: "small",
      label,
      value: known ? value : "",
      onChange: (event) => onChange(event.target.value),
      sx: { minWidth: width },
      slotProps: { inputLabel: { shrink: true }, select: { displayEmpty: true } },
    },
    options.map((option) =>
      option.header
        ? h(mui.ListSubheader, { key: `h:${option.header}` }, option.header)
        : h(mui.MenuItem, { key: option.value, value: option.value },
            option.icon
              ? h(mui.Box, { component: "span", sx: { display: "flex", alignItems: "center", gap: 1 } },
                  h(MaterialSymbol, { icon: option.icon, size: 18, color: option.color }), option.label)
              : option.label)),
  );
}

/** The views, by family: maps of the blocks, links between cards, a grid. */
const VIEWS = [
  { family: "familyMap", views: [["plan", "view_quilt", "layoutPlan"], ["columns", "view_column", "layoutColumns"], ["sunburst", "data_usage", "layoutSunburst"]] },
  { family: "familyLinks", views: [["chord", "donut_large", "layoutChord"], ["sankey", "account_tree", "layoutSankey"], ["network", "hub", "layoutNetwork"]] },
  { family: "familyCross", views: [["grid", "grid_on", "layoutGrid"]] },
];

/** One menu for all the views, grouped by family, with a line on each. */
function ViewPicker({ value, onChange, t, compact }) {
  const options = VIEWS.flatMap(({ family, views }) => [
    { header: t(family) },
    ...views.map(([key, icon, text]) => ({ value: key, icon, label: t(text), help: t(`${text}Help`) })),
  ]);
  const current = options.find((option) => option.value === value) || options[1];
  return h(mui.TextField, {
    select: true,
    size: "small",
    label: compact ? undefined : t("view"),
    value: current.value,
    onChange: (event) => onChange(event.target.value),
    "data-testid": "panorama-view",
    sx: { minWidth: compact ? 170 : 190 },
    slotProps: {
      inputLabel: { shrink: true },
      select: {
        renderValue: () => h(mui.Box, { component: "span", sx: { display: "flex", alignItems: "center", gap: 1 } },
          h(MaterialSymbol, { icon: current.icon, size: 18, color: "primary" }), current.label),
        MenuProps: { slotProps: { paper: { sx: { maxWidth: 360 } } } },
      },
    },
  },
  options.map((option) => (option.header
    ? h(mui.ListSubheader, { key: `h:${option.header}`, sx: { lineHeight: "32px" } }, option.header)
    : h(mui.MenuItem, { key: option.value, value: option.value, sx: { alignItems: "flex-start", gap: 1.25, py: 0.75 } },
        h(MaterialSymbol, { icon: option.icon, size: 20, style: { marginTop: 2 } }),
        h(mui.Box, { sx: { minWidth: 0 } },
          h(mui.Typography, { variant: "body2", fontWeight: 500 }, option.label),
          h(mui.Typography, { variant: "caption", color: "text.secondary", sx: { whiteSpace: "normal", display: "block" } }, option.help))))));
}

/** A small panel over a view, in its top left corner. */
function Overlay({ children, testId }) {
  return h(mui.Paper, {
    elevation: 3,
    "data-testid": testId,
    sx: {
      position: "absolute", top: 8, insetInlineStart: 8, zIndex: 2, maxWidth: "min(440px, calc(100% - 64px))",
      px: 1.25, py: 0.75, display: "flex", flexDirection: "column", gap: 0.75,
    },
  }, children);
}

/** Over the network: what a click does, then around the card and a path from it. */
function NetworkTools({ net, pick, level, onLevel, pathTo, onPathTo, found, onClear, t }) {
  // Only the cards a chain of links reaches, the nearest first: the others
  // have no path to offer.
  const options = React.useMemo(() => {
    if (!pick) return [];
    const far = within(net.neighbours, pick.id, Infinity);
    const byId = new Map(net.nodes.map((node) => [node.id, node]));
    return [...far.entries()].filter(([id]) => id !== pick.id)
      .map(([id, steps]) => ({ id, label: byId.get(id)?.name || "", type: byId.get(id)?.typeLabel || "", steps }))
      .sort((a, b) => a.steps - b.steps || a.label.localeCompare(b.label));
  }, [net, pick]);
  if (!pick) {
    return h(Overlay, { testId: "panorama-network-tools" },
      h(mui.Typography, { variant: "caption", color: "text.secondary", sx: { display: "flex", alignItems: "center", gap: 0.75 } },
        h(MaterialSymbol, { icon: "touch_app", size: 16 }), t("netHint")));
  }
  const names = new Map(net.nodes.map((node) => [node.id, node.name]));
  return h(Overlay, { testId: "panorama-network-tools" },
    h(mui.Box, { sx: { display: "flex", alignItems: "center", gap: 0.75 } },
      h(MaterialSymbol, { icon: "ads_click", size: 18 }),
      h(mui.Typography, { variant: "subtitle2", noWrap: true, sx: { flex: 1, minWidth: 0 } }, pick.name),
      h(mui.IconButton, { size: "small", onClick: onClear, "aria-label": t("clearSelection") }, h(MaterialSymbol, { icon: "close", size: 18 }))),
    !pathTo && h(mui.Box, { sx: { display: "flex", alignItems: "center", gap: 0.25 } },
      h(mui.Typography, { variant: "body2", color: "text.secondary", sx: { flex: 1 } }, t("netAroundLabel")),
      h(mui.Tooltip, { title: t("netLess") }, h("span", null,
        h(mui.IconButton, { size: "small", disabled: level <= 1, onClick: () => onLevel(level - 1), "aria-label": t("netLess") },
          h(MaterialSymbol, { icon: "remove", size: 18 })))),
      h(mui.Typography, { variant: "body2", fontWeight: 600, sx: { minWidth: 24, textAlign: "center" } }, level),
      h(mui.Tooltip, { title: t("netMore") }, h("span", null,
        h(mui.IconButton, { size: "small", disabled: level >= 6, onClick: () => onLevel(level + 1), "aria-label": t("netMore") },
          h(MaterialSymbol, { icon: "add", size: 18 }))))),
    options.length > 0
      ? h(mui.Autocomplete, {
          size: "small",
          options,
          value: options.find((option) => option.id === pathTo) || null,
          onChange: (_event, option) => onPathTo(option?.id || null),
          isOptionEqualToValue: (a, b) => a.id === b.id,
          renderOption: (props, option) => h("li", { ...props, key: option.id },
            h(mui.Box, { sx: { display: "flex", width: "100%", gap: 1 } },
              h(mui.Box, { sx: { flex: 1, minWidth: 0 } }, option.label,
                h(mui.Typography, { component: "span", variant: "caption", color: "text.secondary", sx: { ml: 0.75 } }, option.type)),
              h(mui.Typography, { variant: "caption", color: "text.secondary" }, t("netSteps", { n: option.steps })))),
          sx: { width: 320, maxWidth: "100%" },
          renderInput: (params) => h(mui.TextField, { ...params, label: t("netPathTo"), slotProps: { inputLabel: { shrink: true } } }),
        })
      : h(mui.Typography, { variant: "caption", color: "text.secondary" }, t("netAlone")),
    // The path, one card a line: names of flows hold arrows of their own.
    found && h(mui.Box, { component: "ol", sx: { m: 0, pl: 2.5, typography: "caption", lineHeight: 1.6, maxHeight: 220, overflow: "auto" } },
      found.map((id) => h("li", { key: id }, names.get(id)))));
}

/** Over the Sankey once a node was clicked: back, forward, the whole view and the card. */
function SankeyTrail({ pick, back, forward, onBack, onForward, onWhole, onOpen, t }) {
  return h(Overlay, { testId: "panorama-sankey-trail" },
    h(mui.Box, { sx: { display: "flex", alignItems: "center", gap: 0.5, flexWrap: "wrap" } },
      h(mui.Tooltip, { title: t("back") }, h("span", null,
        h(mui.IconButton, { size: "small", disabled: !back, onClick: onBack, "aria-label": t("back") }, h(MaterialSymbol, { icon: "arrow_back", size: 18 })))),
      h(mui.Tooltip, { title: t("forward") }, h("span", null,
        h(mui.IconButton, { size: "small", disabled: !forward, onClick: onForward, "aria-label": t("forward") }, h(MaterialSymbol, { icon: "arrow_forward", size: 18 })))),
      h(mui.Typography, { variant: "subtitle2", noWrap: true, sx: { maxWidth: 220, mx: 0.5 } }, pick ? pick.name : t("wholeView")),
      pick?.id && h(mui.Button, { size: "small", startIcon: h(MaterialSymbol, { icon: "open_in_new", size: 18 }), onClick: onOpen }, t("openCard")),
      pick && h(mui.Button, { size: "small", startIcon: h(MaterialSymbol, { icon: "zoom_out_map", size: 18 }), onClick: onWhole }, t("wholeView"))));
}

/** Under the network: the groups found (a click keeps one), or the types. */
function NetworkFoot({ net, colorBy, groupColor, onlyGroup, onGroup, typeColor, t }) {
  const chip = (key, color, label, active, onClick) => h(mui.Chip, {
    key, size: "small", variant: active ? "filled" : "outlined", onClick, label,
    icon: h(mui.Box, { component: "span", sx: { width: 10, height: 10, borderRadius: "50%", bgcolor: color, ml: "8px !important" } }),
  });
  let chips = [];
  if (colorBy === "group") {
    const shown = net.groups.map((group, index) => ({ ...group, index })).filter((group) => group.size > 1).slice(0, 18);
    chips = shown.map((group) => chip(group.index, groupColor(group.index), `${group.name} · ${group.size}`, onlyGroup === group.index,
      () => onGroup(onlyGroup === group.index ? null : group.index)));
  } else if (colorBy === "type") {
    const types = new Map();
    for (const node of net.nodes) types.set(node.type, { label: node.typeLabel, n: (types.get(node.type)?.n || 0) + 1 });
    chips = [...types.entries()].map(([key, { label, n }]) => chip(key, typeColor(key), `${label} · ${n}`, false));
  }
  const notes = [
    t("netCounts", { cards: net.nodes.length, links: net.edges.length, groups: net.groups.length }),
    net.lonely ? t("netLonely", { n: net.lonely }) : "",
    net.removed.length ? t("netRemoved", { names: net.removed.slice(0, 6).join(", ") + (net.removed.length > 6 ? "…" : "") }) : "",
  ].filter(Boolean);
  return h(mui.Box, { sx: { mt: 1, display: "flex", flexDirection: "column", gap: 0.75 } },
    chips.length > 0 && h(mui.Box, { sx: { display: "flex", flexWrap: "wrap", gap: 0.5, alignItems: "center" } },
      colorBy === "group" && h(mui.Typography, { variant: "caption", color: "text.secondary", sx: { mr: 0.5 } }, t("netGroupsHint")),
      chips),
    h(mui.Typography, { variant: "caption", color: "text.secondary" }, notes.join(" · ")));
}

/** A hand that grips: Material Symbols only has open ones. */
function GrabIcon() {
  return h(mui.SvgIcon, { sx: { fontSize: 20 } }, h("path", {
    d: "M7 13V8.9a1.6 1.6 0 0 1 3.2 0V7.6a1.6 1.6 0 0 1 3.2 0V8a1.6 1.6 0 0 1 3.2 0v1.2a1.6 1.6 0 0 1 3.2 0V14a6.2 6.2 0 0 1-6.2 6.2h-1.2a6.2 6.2 0 0 1-4.7-2.2l-3-3.4a1.6 1.6 0 0 1 2.3-2.2zM10.2 8.9v2.6M13.4 8v3.5M16.6 9.2v2.3",
    fill: "none", stroke: "currentColor", strokeWidth: 1.7, strokeLinecap: "round", strokeLinejoin: "round",
  }));
}

function MapTable({ roots, colorLabel, look, onOpen, t }) {
  const depth = Math.max(1, treeDepth(roots));
  const rows = [];
  const walk = (node, path) => {
    const here = [...path, node.label];
    for (const card of node.cards) rows.push({ path: here, card });
    if (!node.cards.length && !node.children.length) rows.push({ path: here });
    node.children.forEach((child) => walk(child, here));
  };
  roots.forEach((root) => walk(root, []));
  const levels = Array.from({ length: depth }, (_, i) => i);
  return h(
    mui.TableContainer,
    { component: mui.Paper, variant: "outlined" },
    h(
      mui.Table,
      { size: "small" },
      h(mui.TableHead, null, h(mui.TableRow, null,
        levels.map((i) => h(mui.TableCell, { key: i }, t("level", { n: i + 1 }))),
        h(mui.TableCell, null, t("card")),
        colorLabel && h(mui.TableCell, null, colorLabel))),
      h(mui.TableBody, null, rows.map(({ path, card }, index) =>
        h(mui.TableRow, { key: index, hover: true },
          levels.map((i) => h(mui.TableCell, { key: i }, path[i] || "")),
          h(mui.TableCell, null, card
            ? h(mui.Link, { component: "button", type: "button", variant: "body2", sx: { textAlign: "left" }, onClick: () => onOpen(card.id) }, card.name)
            : ""),
          colorLabel && h(mui.TableCell, null, (card && look(card).label) || "")))),
    ),
  );
}

/** The filter block of the core reports, which the SDK does not share. */
function FilterBlock({ label, clearLabel, count, collapsed, onToggle, onClear, children }) {
  const id = React.useId();
  const grey = sdk.tokens.STATUS_COLORS.neutral;
  return h(mui.Box, { sx: { width: "100%", pt: 0.5 } },
    h(mui.Box, { sx: { display: "flex", alignItems: "center", gap: 1 } },
      h(mui.ButtonBase, {
        id: `${id}-header`,
        onClick: onToggle,
        "aria-expanded": !collapsed,
        "aria-controls": `${id}-body`,
        sx: {
          display: "flex", alignItems: "center", gap: 1, px: 0.5, py: 0.25, borderRadius: 1,
          "&:hover": { bgcolor: "action.hover" },
          "&.Mui-focusVisible": { outline: "2px solid", outlineColor: "primary.main", outlineOffset: 2 },
        },
      },
      h(MaterialSymbol, { icon: collapsed ? "chevron_right" : "expand_more", size: 16, color: grey }),
      h(MaterialSymbol, { icon: "filter_alt", size: 16, color: grey }),
      h(mui.Typography, { variant: "caption", color: "text.secondary", sx: { fontWeight: 600 } }, label),
      !!count && h(mui.Chip, { component: "span", size: "small", color: "primary", label: count, sx: { height: 18, fontSize: 11 } })),
      !!count && h(mui.Chip, { size: "small", variant: "outlined", label: clearLabel, onClick: onClear, onDelete: onClear, sx: { fontSize: "0.7rem", height: 22 } })),
    h(mui.Collapse, { in: !collapsed, id: `${id}-body`, role: "region", "aria-labelledby": `${id}-header` },
      h(mui.Box, { sx: { pt: 1, display: "flex", gap: 2, flexWrap: "wrap" } }, children)));
}

export function PanoramaReport() {
  const tools = useTimelineTools();
  const { types, loading } = useMetamodel();
  if (!tools || loading) return h(mui.LinearProgress, null);
  return h(Report, { tools, types });
}

function Report({ tools, types }) {
  const { i18n } = useTranslation();
  const locale = i18n.language;
  const t = React.useCallback((key, values) => translate(locale, key, values), [locale]);
  const { formatDate } = useDateFormat();
  const saved = useSavedReport(REPORT_TYPE);
  const timeline = tools.useTimeline();
  const [config, setConfig] = React.useState(DEFAULTS);
  const [table, setTable] = React.useState(false);
  const [openCard, setOpenCard] = React.useState(null);
  const [blocksOpen, setBlocksOpen] = React.useState(false);
  const [saveOpen, setSaveOpen] = React.useState(false);
  const [full, setFull] = React.useState(false);
  const [moving, setMoving] = React.useState(false);
  const [aspect, setAspect] = React.useState(16 / 8);
  const [pageWidth, setPageWidth] = React.useState(0);
  const { chartRef, thumbnail, captureAndSave } = useThumbnailCapture(() => setSaveOpen(true));

  const visibleTypes = React.useMemo(() => types.filter((type) => !type.is_hidden), [types]);
  const update = React.useCallback((patch) => setConfig((old) => ({ ...old, ...patch })), []);

  // ── Saved settings ─────────────────────────────────────────────────────
  const { consumeConfig, persistConfig } = saved;
  React.useEffect(() => {
    const stored = consumeConfig();
    if (!stored) return;
    setConfig(readConfig(stored, DEFAULTS));
    timeline.restore(stored.timelineDate);
    // `restore` is a new function on each render; the config is read once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [consumeConfig]);
  const toSave = { ...config, timelineDate: timeline.persistValue };
  const serialized = JSON.stringify(toSave);
  React.useEffect(() => persistConfig(JSON.parse(serialized)), [persistConfig, serialized]);

  const cardType = visibleTypes.some((type) => type.key === config.cardType)
    ? config.cardType
    : visibleTypes[0]?.key || "";
  const type = visibleTypes.find((entry) => entry.key === cardType);

  // ── What the pickers offer ─────────────────────────────────────────────
  const { data, error, reload } = useMapData(cardType, config.arrange);
  // The side panel leaves the page in use, so Escape closes it as before.
  React.useEffect(() => {
    if (!openCard) return undefined;
    const onKey = (event) => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      if (event.target.closest?.("input, textarea, [contenteditable=true], [role=dialog], [role=listbox], [role=menu]")) return;
      setOpenCard(null);
      reload();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [openCard, reload]);

  const contextOf = React.useCallback((entry, tagGroups) => ({
    schema: entry?.fields_schema || [],
    subtypes: entry?.subtypes || [],
    tagGroups: tagGroups || [],
    locale,
    t,
  }), [locale, t]);
  const ctx = React.useMemo(() => contextOf(type, data?.tag_groups), [contextOf, type, data]);

  const plain = React.useCallback((entry, tagGroups) => [
    ...(entry?.subtypes?.length ? [{ value: "subtype", label: t("subtype") }] : []),
    ...groupingFields(entry?.fields_schema).map((field) => ({ value: `attr:${field.key}`, label: translated(field, locale) })),
    ...(tagGroups || []).map((group) => ({ value: `tag:${group.id}`, label: group.name })),
  ], [locale, t]);

  const relatedTypes = React.useMemo(() => {
    const keys = new Set((data?.relation_types || []).map((rel) => rel.other_type_key));
    keys.delete(cardType);
    return visibleTypes.filter((entry) => keys.has(entry.key));
  }, [data, cardType, visibleTypes]);

  const typeOptions = visibleTypes.map((entry) => ({
    value: entry.key, label: typeLabel(entry, locale), icon: entry.icon, color: entry.color,
  }));
  const cardOptions = plain(type, data?.tag_groups);
  const arrangeOptions = [
    ...(type?.has_hierarchy ? [{ value: "self", label: t("ownHierarchy") }] : []),
    ...relatedTypes.map((entry) => ({
      value: `rel:${entry.key}`, label: typeLabel(entry, locale), icon: entry.icon, color: entry.color,
    })),
    ...cardOptions,
  ];
  const arrange = config.arrange || "";
  // Until the user picks one: the hierarchy most cards are already placed in.
  React.useEffect(() => {
    if (arrange || !data) return;
    const placed = (entry) =>
      data.items.filter((item) => item.relations.some((rel) => rel.related_type === entry.key)).length;
    const [best] = relatedTypes
      .filter((entry) => entry.has_hierarchy)
      .map((entry) => ({ value: `rel:${entry.key}`, count: placed(entry) }))
      .sort((x, y) => y.count - x.count);
    // Cards that mostly have a parent, such as capabilities, read best by themselves.
    const nested = data.items.filter((item) => item.parent_id).length;
    const useSelf = type.has_hierarchy && (nested >= data.items.length / 2 || !best?.count);
    const value = useSelf ? "self" : best?.count ? best.value : arrangeOptions[0]?.value;
    if (value) update({ arrange: value });
    // The options follow `data`; running on it alone is enough.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [arrange, data]);

  const structured = isStructure(arrange);
  const structureType = arrange.startsWith("rel:")
    ? visibleTypes.find((entry) => `rel:${entry.key}` === arrange)
    : type;
  const none = { value: "", label: t("none") };
  // The list of a related type carries no tag ids: attributes and subtype only.
  const thenOptions = [none, ...(structured
    ? plain(structureType, arrange === "self" ? data?.tag_groups : [])
    : cardOptions.filter((option) => option.value !== arrange))];
  const thirdOptions = [none, ...cardOptions.filter((option) => ![arrange, config.then].includes(option.value))];

  const linkOptions = [
    { value: DIRECT, label: t("linkDirect") },
    ...relatedTypes.map((entry) => ({
      value: `via:${entry.key}`, label: t("linkVia", { name: typeLabel(entry, locale) }), icon: entry.icon, color: entry.color,
    })),
  ];
  // Flows go through interfaces in the usual metamodel: the first choice when there are some.
  const links = linkOptions.some((option) => option.value === config.links)
    ? config.links
    : linkOptions.find((option) => option.value === "via:Interface")?.value || DIRECT;
  const chordOn = config.layout === "chord";
  const sunburstOn = config.layout === "sunburst";
  const sankeyOn = config.layout === "sankey";
  const gridOn = config.layout === "grid";
  const networkOn = config.layout === "network";
  // The views drawn from the links or as rings: no moving, no fitting.
  const drawn = chordOn || sunburstOn || sankeyOn || gridOn || networkOn;
  // Views whose blocks come from "Arrange by".
  const blocky = !gridOn && !networkOn;
  const chain = config.chain || [];
  const chainTypes = React.useMemo(() => [...new Set([
    ...(links.startsWith("via:") ? [links.slice(4)] : []),
    ...chain.flat(),
  ])].filter((key) => key !== cardType), [links, chain, cardType]);
  const netTypes = React.useMemo(() => {
    if (config.netTypes.length) return config.netTypes;
    // At first: the type that carries the flows, as for the links.
    return links.startsWith("via:") ? [links.slice(4)] : [];
  }, [config.netTypes, links]);
  const chainData = useChainData((chordOn || sankeyOn) ? chainTypes : networkOn ? netTypes.filter((key) => key !== cardType) : []);

  const colorOptions = [
    { value: "", label: t("blockColor") },
    ...cardOptions,
    ...relatedTypes.map((entry) => ({ value: `count:${entry.key}`, label: t("countOf", { name: typeLabel(entry, locale) }) })),
  ];

  // ── Time travel ────────────────────────────────────────────────────────
  const date = timeline.timelineDate;
  const lifecycles = React.useMemo(() => (data?.items || []).map((item) => item.lifecycle), [data]);
  const range = React.useMemo(
    () => tools.computeTimelineRange(lifecycles, timeline.todayMs),
    [tools, lifecycles, timeline.todayMs],
  );
  const milestones = React.useMemo(() => tools.computeTimelineMilestones(lifecycles), [tools, lifecycles]);

  const alive = React.useMemo(() => {
    const visible = { persistRetired: false, previewPlanned: false };
    const isThere = (lifecycle) => tools.isVisibleAtDate(lifecycle || {}, date, visible);
    return {
      items: (data?.items || []).filter((item) => isThere(item.lifecycle)).map((item) => ({
        ...item,
        relations: (item.relations || []).filter((rel) => !rel.lifecycle || isThere(rel.lifecycle)),
      })),
      structure: (data?.structure || []).filter((card) => isThere(card.lifecycle)),
    };
  }, [data, date, tools]);

  const delta = React.useMemo(() => {
    let arriving = 0;
    let retiring = 0;
    if (date > timeline.todayMs) {
      for (const lifecycle of lifecycles) {
        const now = sdk.isAliveAtDate(lifecycle || {}, timeline.todayMs);
        const then = sdk.isAliveAtDate(lifecycle || {}, date);
        if (then && !now) arriving += 1;
        if (now && !then) retiring += 1;
      }
    }
    return { arriving, retiring };
  }, [lifecycles, date, timeline.todayMs]);

  // ── The chain of links ─────────────────────────────────────────────────
  const steps = React.useMemo(() => chainSteps(links, chain, cardType), [links, chain, cardType]);
  // To the end of the chain: the same levels again, until nothing new is reached.
  const walkSteps = React.useMemo(
    () => (config.chainRepeat ? chainSteps(links, chain, cardType, { repeat: true }) : steps),
    [config.chainRepeat, links, chain, cardType, steps],
  );
  const linkData = React.useMemo(() => {
    const isThere = (lifecycle) => !tools || tools.isVisibleAtDate(lifecycle || {}, date, { persistRetired: false, previewPlanned: false });
    const lists = [{ type: cardType, items: alive.items }];
    for (const [type, list] of Object.entries(chainData)) {
      if (type === cardType) continue;
      lists.push({
        type,
        items: list.filter((item) => isThere(item.lifecycle)).map((item) => ({
          ...item, relations: (item.relations || []).filter((rel) => !rel.lifecycle || isThere(rel.lifecycle)),
        })),
      });
    }
    return linkIndex(lists);
  }, [alive, chainData, cardType, tools, date]);
  // The type the flows go through ("Linked by"), and what it is linked to
  // besides the cards: the data objects a flow carries, for instance.
  const carrier = links.startsWith("via:") ? links.slice(4) : null;
  const carried = React.useMemo(() => {
    if (!carrier) return [];
    const found = new Map();
    for (const [id, node] of linkData.nodes) {
      if (node.type !== carrier) continue;
      for (const other of linkData.links.get(id) || []) {
        const known = linkData.nodes.get(other);
        if (!known || known.type === carrier || known.type === cardType) continue;
        if (!found.has(other)) found.set(other, { id: other, name: known.name, type: known.type, n: 0 });
        found.get(other).n += 1;
      }
    }
    return [...found.values()];
  }, [carrier, linkData, cardType]);
  const through = React.useMemo(
    () => new Set((config.through || []).filter((id) => carried.some((one) => one.id === id))),
    [config.through, carried],
  );
  // The chord joins cards, whatever the way: the direction is for the Sankey.
  const way = !sankeyOn ? BOTH : [DOWN, UP, BOTH].includes(config.flowWay) ? config.flowWay : DOWN;
  const walking = React.useMemo(
    () => ({ way, through: through.size ? through : null, carrier, repeat: config.chainRepeat }),
    [way, through, carrier, config.chainRepeat],
  );

  // ── Tree, colours, geometry ────────────────────────────────────────────
  const items = React.useMemo(
    () => alive.items.filter((item) => matchesFilters(item, config.search.trim(), config.filters, ctx)),
    [alive, config.search, config.filters, ctx],
  );
  const roots = React.useMemo(() => {
    if (!data || !arrange) return [];
    return buildTree({
      items,
      allItems: alive.items,
      structure: alive.structure,
      // While cards are moved, those without a place are in reach.
      config: { ...config, arrange, moving, showUnplaced: config.showUnplaced || moving },
      ctx,
      structureCtx: contextOf(structureType, data.tag_groups),
    });
  }, [data, arrange, items, alive, config, moving, ctx, contextOf, structureType]);

  const colors = React.useMemo(() => valueColors(data?.items || [], config.colorBy, ctx), [data, config.colorBy, ctx]);
  const look = React.useCallback((card) => cardLook(card, config.colorBy, ctx, colors), [config.colorBy, ctx, colors]);
  const hasBands = !!config.then;
  const { palette } = mui.useTheme();
  const isDark = palette.mode === "dark";
  const paper = palette.background.paper;
  const structureSubtypes = structured ? structureType?.subtypes : undefined;
  const subtypeOf = React.useCallback((node) => {
    const key = config.showSubtype && node.card?.subtype;
    return key ? translated(structureSubtypes?.find((s) => s.key === key), locale) || key : "";
  }, [config.showSubtype, structureSubtypes, locale]);
  const draw = React.useCallback((colors) => layoutMap(roots, {
    ...(full || config.fitScreen ? { aspect } : { width: pageWidth || 1400 }), subtypeOf,
    layout: config.layout, colors, background: config.background, showCounts: config.showCounts, hasBands, look, t,
  }), [roots, config.layout, full, config.fitScreen, aspect, pageWidth, subtypeOf, config.background, config.showCounts, hasBands, look, t]);
  const map = React.useMemo(
    () => draw(isDark ? { paper, ink: "#e5e7eb", muted: "#9ca3af", dark: true } : LIGHT),
    [draw, isDark, paper],
  );
  // What is selected in the chord, sunburst and Sankey views; `centered` keeps
  // only it and its links, up to `level` links away.
  const [pick, setPick] = React.useState(null);
  React.useEffect(() => setPick(null), [cardType, arrange, config.layout]);
  // The chord centres on a card and the cards it is linked to.
  const focus = pick?.centered ? { id: pick.isCard ? pick.id : null, node: pick.node, level: 1 } : null;
  const pairs = React.useMemo(
    () => (walkSteps.length > 1 || through.size ? (cards) => chainPairs(cards, walkSteps, linkData, walking) : null),
    [walkSteps, linkData, walking, way, through],
  );
  const drawChord = React.useCallback((colors) => layoutChord(roots, {
    links, pairs, cardType, look, colors, groupColor: (root) => root.color, focus,
  }), [roots, links, pairs, cardType, look, focus?.id]);
  const chord = React.useMemo(
    () => (chordOn ? drawChord(isDark ? { ink: "#e5e7eb" } : LIGHT) : null),
    [chordOn, drawChord, isDark],
  );
  const [burstPath, setBurstPath] = React.useState([]);
  // Other cards or another arrangement: the whole picture again.
  React.useEffect(() => setBurstPath([]), [cardType, arrange, config.then]);
  const drawBurst = React.useCallback((colors) => layoutSunburst(roots, { path: burstPath, look, colors }), [roots, burstPath, look]);
  const burst = React.useMemo(
    () => (sunburstOn ? drawBurst(isDark ? { paper, ink: "#e5e7eb", dark: true } : LIGHT) : null),
    [sunburstOn, drawBurst, isDark, paper],
  );
  const typeLabelOf = (key) => {
    const entry = visibleTypes.find((one) => one.key === key);
    return entry ? typeLabel(entry, locale) : key;
  };
  const typeColor = React.useCallback(
    (key) => visibleTypes.find((entry) => entry.key === key)?.color || type?.color,
    [visibleTypes, type],
  );
  const wholeSankey = React.useMemo(
    () => (sankeyOn ? buildSankeyChain(roots, { steps: walkSteps, index: linkData, look, typeColor, walking }) : null),
    [sankeyOn, roots, walkSteps, linkData, look, typeColor, walking],
  );
  // Centred on a card or a linked element: its own chain, from it, as far
  // as the levels go. On a block: only the paths through it.
  const focusCard = focus?.node && !focus.node.startsWith("b:") ? focus.node.slice(focus.node.indexOf(":") + 1) : null;
  const sankey = React.useMemo(() => {
    if (!wholeSankey || !focus?.node) return wholeSankey;
    if (focusCard && linkData.nodes.has(focusCard)) {
      const own = buildSankeyChain(roots, { steps: walkSteps, index: linkData, look, typeColor, walking, from: focusCard });
      return { ...own, focus: { node: `c:${focusCard}` } };
    }
    return centerSankey(wholeSankey, focus.node) || wholeSankey;
  }, [wholeSankey, focus?.node, focusCard, roots, walkSteps, linkData, look, typeColor, walking]);
  // What each level reached, for the types the next one can offer.
  const reached = React.useMemo(() => {
    if (!(chordOn || sankeyOn) || !steps.length) return [];
    const start = items.map((item) => item.id);
    return walkChain(start, steps, linkData, { ...walking, repeat: false });
  }, [chordOn, sankeyOn, steps, linkData, items, walking]);
  const typeOption = (key) => {
    const entry = visibleTypes.find((one) => one.key === key);
    return entry && { value: key, label: typeLabel(entry, locale), icon: entry.icon, color: entry.color };
  };
  // The types linked to each level, for the level after it.
  const chainOptions = chain.map((types, at) => {
    const offered = (reached.length > at ? nextTypes(reached.slice(0, at + 1), linkData, way) : [])
      .map(({ type: key }) => typeOption(key)).filter(Boolean);
    for (const key of types) if (!offered.some((option) => option.value === key)) { const one = typeOption(key); if (one) offered.push(one); }
    return offered;
  });
  const canAdd = steps.length === chain.length + 1 && steps.length < MAX_LEVELS
    && reached.length === steps.length && nextTypes(reached, linkData, way).some(({ type: key }) => typeOption(key));
  const addLevel = () => {
    const [best] = nextTypes(reached, linkData, way).filter(({ type: key }) => typeOption(key));
    if (best) update({ chain: [...chain, [best.type]] });
  };
  const sankeyChart = React.useRef(null);

  const filterCount = Object.values(config.filters).filter((values) => values.length).length;

  // ── The cross grid ─────────────────────────────────────────────────────
  // Rows and columns: what "Arrange by" offers, without the card's own tree.
  const gridOptions = arrangeOptions.filter((option) => option.value !== "self");
  const known = (value) => gridOptions.some((option) => option.value === value);
  // At first: the blocks of the map as rows, and as columns the field most
  // cards have filled in, with two to twelve values.
  const gridRows = known(config.gridRows) ? config.gridRows
    : known(arrange) ? arrange : gridOptions[0]?.value || "";
  const gridCols = React.useMemo(() => {
    if (known(config.gridCols)) return config.gridCols;
    if (!gridOn) return "";
    const spread = gridOptions
      .filter((option) => option.value && option.value !== gridRows && !option.value.startsWith("rel:"))
      .map((option) => {
        const values = new Set();
        let covered = 0;
        for (const item of items) {
          let has = false;
          for (const value of cellValues(item, option.value, ctx)) if (value.key !== NONE) { values.add(value.key); has = true; }
          if (has) covered += 1;
        }
        return { value: option.value, n: values.size, covered };
      })
      // The field that most cards have filled in, in a few values.
      .filter((entry) => entry.n >= 2 && entry.n <= 12)
      .sort((a, b) => b.covered - a.covered || b.n - a.n);
    return spread[0]?.value || gridOptions.find((option) => option.value && option.value !== gridRows)?.value || "";
    // The options follow the data and the card type.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [config.gridCols, gridOn, gridRows, items, ctx, cardType]);
  const grid = React.useMemo(
    () => (gridOn && data ? buildGrid(items, { rows: gridRows, cols: gridCols, ctx, showEmpty: config.gridEmpty }) : null),
    [gridOn, data, items, gridRows, gridCols, ctx, config.gridEmpty],
  );

  // ── The network ────────────────────────────────────────────────────────
  const net = React.useMemo(() => {
    if (!networkOn || !data) return null;
    const built = buildNetwork(linkData, { viewIds: new Set(alive.items.map((item) => item.id)), types: netTypes, hubs: config.netHubs });
    for (const node of built.nodes) {
      const entry = visibleTypes.find((one) => one.key === node.type);
      node.typeLabel = entry ? typeLabel(entry, locale) : node.type;
    }
    return built;
  }, [networkOn, data, linkData, alive, netTypes, config.netHubs, visibleTypes, locale]);
  const bridgeScore = React.useMemo(() => {
    if (!net || config.netSize !== "bridges") return null;
    const score = bridges(net.nodes.length, net.edges);
    const top = Math.max(1, ...score);
    return new Map(net.nodes.map((node, i) => [node.id, score[i] / top]));
  }, [net, config.netSize]);
  const [netLevel, setNetLevel] = React.useState(1);
  const [pathTo, setPathTo] = React.useState(null);
  const [onlyGroup, setOnlyGroup] = React.useState(null);
  React.useEffect(() => { setPathTo(null); }, [pick?.id]);
  React.useEffect(() => { setOnlyGroup(null); }, [net]);
  const itemById = React.useMemo(() => new Map(alive.items.map((item) => [item.id, item])), [alive]);
  const netPath = React.useMemo(
    () => (net && pick?.id && pathTo ? shortestPath(net.neighbours, pick.id, pathTo) : null),
    [net, pick?.id, pathTo],
  );
  const filtering = !!config.search.trim() || filterCount > 0;
  const lit = React.useMemo(() => {
    if (!net) return null;
    if (netPath) return new Set(netPath);
    if (pick?.id && net.neighbours.has(pick.id)) return new Set(within(net.neighbours, pick.id, netLevel).keys());
    if (onlyGroup !== null) return new Set(net.nodes.filter((node) => node.group === onlyGroup).map((node) => node.id));
    if (!filtering) return null;
    // Search and filters: the matching cards and what they are linked to.
    const keep = new Set(items.map((item) => item.id).filter((id) => net.neighbours.has(id)));
    for (const id of [...keep]) for (const other of net.neighbours.get(id)) if (!itemById.has(other)) keep.add(other);
    return keep;
  }, [net, netPath, pick?.id, netLevel, onlyGroup, filtering, items, itemById]);
  const groupColor = (group) => PALETTE[group % PALETTE.length];
  const colorOfNode = React.useCallback((node) => {
    if (config.netColor === "group") return groupColor(node.group);
    if (config.netColor === "card" && itemById.has(node.id)) return look(itemById.get(node.id)).color || type?.color;
    return visibleTypes.find((entry) => entry.key === node.type)?.color || "#78909c";
  }, [config.netColor, itemById, look, type, visibleTypes]);
  const sizeOfNode = React.useCallback((node) => (bridgeScore
    ? 6 + 26 * Math.sqrt(bridgeScore.get(node.id) || 0)
    : 8 + 4 * Math.sqrt(node.links)), [bridgeScore]);
  const netLabels = React.useMemo(() => {
    if (!net) return new Set();
    if (lit && lit.size <= 40) return lit;
    const size = (node) => (bridgeScore ? bridgeScore.get(node.id) : node.links);
    return new Set([...net.nodes].sort((a, b) => size(b) - size(a)).slice(0, 15).map((node) => node.id));
  }, [net, lit, bridgeScore]);
  // A new selection keeps the centring and its level, on the new card.
  // In the chord, the sunburst, the grid and the network a click opens the
  // card on the side, the page still in use, and keeps it marked.
  const chooseOpen = React.useCallback((next) => {
    setPick(next ? { ...next, centered: false } : null);
    if (next?.id) setOpenCard(next.id);
  }, []);
  // The Sankey keeps the way it went, for back and forward.
  const [trail, setTrail] = React.useState({ list: [], at: -1 });
  React.useEffect(() => setTrail({ list: [], at: -1 }), [cardType, arrange, config.layout]);
  const chooseSankey = React.useCallback((next) => {
    if (!next) return;
    const entry = { ...next, centered: true };
    setPick(entry);
    setTrail((old) => {
      const list = [...old.list.slice(0, old.at + 1), entry];
      return { list, at: list.length - 1 };
    });
  }, []);
  const wholeAgain = () => {
    setPick(null);
    setTrail((old) => {
      const list = [...old.list.slice(0, old.at + 1), null];
      return { list, at: list.length - 1 };
    });
  };
  const goTrail = (step) => {
    const at = trail.at + step;
    if (at < -1 || at >= trail.list.length) return;
    setTrail({ ...trail, at });
    setPick(at < 0 ? null : trail.list[at]);
  };
  const onSize = React.useCallback((size) => {
    // Small changes (a scrollbar, a chip row) keep the current arrangement.
    setAspect((old) => {
      const next = size.width / size.height;
      return Math.abs(next / old - 1) > 0.04 ? next : old;
    });
  }, []);

  const legend = React.useMemo(() => {
    const dimension = parseDimension(config.colorBy);
    if (!dimension) return [];
    if (dimension.kind === "count") return COUNT_SCALE.map(({ color, label }) => ({ color, label }));
    const found = new Map();
    for (const item of items) {
      const { color, label } = cardLook(item, config.colorBy, ctx, colors);
      const rank = dimensionValues(item, dimension, ctx)[0].rank;
      found.set(label, { color, label, rank });
    }
    return [...found.values()].sort((a, b) => a.rank - b.rank).slice(0, 24);
  }, [config.colorBy, items, ctx, colors]);

  // ── Moving cards ───────────────────────────────────────────────────────
  const moves = useMoveCards({
    on: moving, setOn: setMoving, roots, arrange, config, type, data, reload, t, locale,
    grid: gridOn ? { rows: gridRows, cols: gridCols } : null,
    isAlive: (lifecycle) => tools.isVisibleAtDate(lifecycle || {}, timeline.todayMs, { persistRetired: false, previewPlanned: false }),
  });
  const moveButton = () => moves.available && (!drawn || gridOn) && icon(h(GrabIcon), t("moveCards"), () => {
    // The change is made to the cards of today, whatever date was shown.
    timeline.reset();
    setTable(false);
    moves.toggle();
  }, moves.active);
  const moveHint = moves.active && !table && h(
    mui.Alert,
    { severity: "info", sx: { mb: full ? 0 : 1, py: 0 }, onClose: moves.toggle },
    gridOn ? t("moveHintGrid") : structured ? `${t("moveHint")} ${t("moveHintUnlink")}` : t("moveHint"),
  );

  // ── Actions ────────────────────────────────────────────────────────────
  const heading = `${typeLabel(type, locale)} · ${arrangeOptions.find((o) => o.value === arrange)?.label || ""}`;
  const pageTitle = saved.name || `${t("title")} — ${heading}`;
  const exportSvg = () => {
    // The view is in the name, so that the exports of one page do not replace one another.
    const fileBase = slug(`panorama ${saved.name || heading}${!saved.name && config.layout !== "plan" ? ` ${config.layout}` : ""}`);
    // The file is read on a white page, whatever the theme on screen.
    const day = new Date(date).toISOString().slice(0, 10);
    if (gridOn) {
      if (!grid) return;
      const text = gridCsv(grid, { rowLabel: gridOptions.find((option) => option.value === gridRows)?.label, count: config.gridCount });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(new Blob([`\ufeff${text}`], { type: "text/csv;charset=utf-8" }));
      link.download = `${fileBase}-${day}.csv`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      return;
    }
    if (networkOn) {
      // The SVG on screen, as a whole and without the zoom.
      const svg = document.querySelector("[data-testid=panorama-network] svg");
      const inner = svg?.querySelector("g");
      if (!svg || !inner) return;
      const copy = svg.cloneNode(true);
      const box = inner.getBBox();
      copy.querySelector("g").removeAttribute("transform");
      copy.setAttribute("xmlns", "http://www.w3.org/2000/svg");
      copy.setAttribute("viewBox", `${box.x - 20} ${box.y - 20} ${box.width + 40} ${box.height + 40}`);
      copy.setAttribute("width", String(Math.round(box.width + 40)));
      copy.setAttribute("height", String(Math.round(box.height + 40)));
      const paper = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      Object.entries({ x: box.x - 20, y: box.y - 20, width: box.width + 40, height: box.height + 40, fill: palette.background.paper })
        .forEach(([key, value]) => paper.setAttribute(key, String(value)));
      copy.insertBefore(paper, copy.firstChild);
      download(new XMLSerializer().serializeToString(copy), `${fileBase}-${day}.svg`);
      return;
    }
    if (sankeyOn) {
      // Drawn on a canvas by ECharts: a picture, on a white page.
      const chart = sankeyChart.current;
      if (!chart || chart.isDisposed?.()) return;
      const link = document.createElement("a");
      link.href = chart.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: "#ffffff" });
      link.download = `${fileBase}-${day}.png`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      return;
    }
    const light = chordOn ? drawChord(LIGHT) : sunburstOn ? drawBurst(LIGHT) : null;
    const groupsLegend = chordOn ? light.groups.map((g) => ({ color: g.color, label: g.label })) : [];
    const content = toSvg(light ? { width: light.width, height: light.height, groups: light.svgGroups } : isDark ? draw(LIGHT) : map, {
      title: saved.name || heading,
      subtitle: `${t("asOf", { date: formatDate(new Date(date).toISOString()) })} · ${t("cardCount", { n: items.length })}`
        + (chordOn ? ` · ${linkOptions.find((option) => option.value === links)?.label}` : ""),
      legend: [...groupsLegend, ...legend].map((entry) => ({ ...entry, width: measure(entry.label, 12) })),
    });
    download(content, `${fileBase}-${day}.svg`);
  };

  const enterFull = () => {
    setTable(false);
    setFull(true);
    // The whole document: the card panel and the menus live outside the map.
    document.documentElement.requestFullscreen?.().catch(() => {});
  };
  const leaveFull = React.useCallback(() => {
    setFull(false);
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  }, []);
  React.useEffect(() => {
    if (!full) return undefined;
    const onChange = () => !document.fullscreenElement && setFull(false);
    const onKey = (event) => {
      if (event.key === "Escape" && !event.defaultPrevented && !openCard && !blocksOpen && !moves.isOpen) leaveFull();
    };
    document.addEventListener("fullscreenchange", onChange);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("fullscreenchange", onChange);
      document.removeEventListener("keydown", onKey);
    };
  }, [full, openCard, blocksOpen, moves.isOpen, leaveFull]);
  // Leaving the page must not leave the browser in full screen.
  React.useEffect(() => () => {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  }, []);

  const reset = () => {
    saved.resetAll();
    setConfig(DEFAULTS);
    timeline.reset();
  };

  const icon = (name, title, onClick, active) =>
    h(mui.Tooltip, { key: title, title },
      h(mui.IconButton, { size: "small", onClick, "aria-label": title, color: active ? "primary" : "default" },
        typeof name === "string" ? h(MaterialSymbol, { icon: name, size: 20 }) : name));

  const settings = icon("tune", t("appearance"), () => setBlocksOpen(true));

  // ── Page ───────────────────────────────────────────────────────────────
  const slider = range.hasLifecycleData && config.showTimeline && !moves.active && h(tools.TimelineSlider, {
    value: date,
    onChange: timeline.setTimelineDate,
    dateRange: range.dateRange,
    yearMarks: range.yearMarks,
    todayMs: timeline.todayMs,
    milestones,
    delta,
  });

  const facets = [
    ...(type?.subtypes?.length
      ? [{ key: "subtype", label: t("subtype"), options: type.subtypes.map((s) => ({ key: s.key, label: translated(s, locale) })) }]
      : []),
    ...facetFields(type?.fields_schema).map((field) => ({
      key: `attr:${field.key}`,
      label: translated(field, locale),
      options: field.type === "boolean"
        ? [{ key: "true", label: t("yes") }, { key: "false", label: t("no") }]
        : (field.options || []).map((o) => ({ key: o.key, label: translated(o, locale), color: o.color })),
    })),
    ...(data?.tag_groups || []).map((group) => ({
      key: `tag:${group.id}`,
      label: group.name,
      options: group.tags.map((tag) => ({ key: tag.id, label: tag.name, color: tag.color })),
    })),
  ];

  const switchView = (value) => {
    setTable(false);
    if (!["plan", "columns", "grid"].includes(value) && moves.active) moves.toggle();
    update({ layout: value });
  };
  const relatedOptions = relatedTypes.map((entry) => ({
    value: entry.key, label: typeLabel(entry, locale), icon: entry.icon, color: entry.color,
  }));
  const linkViews = chordOn || sankeyOn;
  const toolbar = h(
    React.Fragment,
    null,
    h(ViewPicker, { value: config.layout, onChange: switchView, t }),
    h(Pick, {
      label: t("cards"),
      value: cardType,
      options: typeOptions,
      onChange: (value) => update({ cardType: value, arrange: "", then: "", third: "", colorBy: "", filters: {}, blocks: {}, depth: 0, gridRows: "", gridCols: "", netTypes: [] }),
    }),
    h(mui.TextField, {
      size: "small",
      label: t("search"),
      value: config.search,
      onChange: (event) => update({ search: event.target.value }),
      sx: { width: 200 },
      slotProps: { input: { startAdornment: h(MaterialSymbol, { icon: "search", size: 18, color: sdk.tokens.STATUS_COLORS.neutral, style: { marginInlineEnd: 6 } }) } },
    }),
    // What follows belongs to the view shown: kept together, on the next
    // line when the page is too narrow.
    h(mui.Box, {
      "data-testid": "panorama-view-settings",
      sx: {
        display: "flex", flexWrap: "wrap", alignItems: "center", gap: 1.5,
        borderInlineStart: 1, borderColor: "divider", paddingInlineStart: 1.5,
      },
    },
    // How the blocks are made: the map views, and the chord and Sankey groups.
    blocky && h(Pick, {
      label: t("arrangeBy"),
      value: arrange,
      options: arrangeOptions,
      onChange: (value) => update({ arrange: value, then: "", third: "", blocks: {}, depth: 0 }),
    }),
    blocky && h(Pick, {
      label: t(structured ? "bandBy" : "thenBy"),
      value: config.then,
      options: thenOptions,
      onChange: (value) => update({ then: value, third: "", blocks: {} }),
    }),
    blocky && !structured && config.then && h(Pick, {
      label: t("thenBy"),
      value: config.third,
      options: thirdOptions,
      onChange: (value) => update({ third: value }),
    }),
    blocky && structured && h(Pick, {
      label: t("levels"),
      value: config.depth,
      width: 90,
      options: [{ value: 0, label: t("allLevels") }, ...[1, 2, 3, 4].map((n) => ({ value: n, label: String(n) }))],
      onChange: (value) => update({ depth: value }),
    }),
    // The grid: rows, columns, then what a cell shows.
    gridOn && h(Pick, { label: t("gridRows"), value: gridRows, options: gridOptions, onChange: (value) => update({ gridRows: value }) }),
    gridOn && h(mui.Tooltip, { title: t("gridSwap") },
      h(mui.IconButton, { size: "small", "aria-label": t("gridSwap"), onClick: () => update({ gridRows: gridCols, gridCols: gridRows }) },
        h(MaterialSymbol, { icon: "swap_horiz", size: 20 }))),
    gridOn && h(Pick, { label: t("gridCols"), value: gridCols, options: gridOptions, onChange: (value) => update({ gridCols: value }) }),
    // The network: which cards join the report's own.
    networkOn && h(PickTypes, {
      label: t("netWith"),
      value: netTypes,
      options: relatedOptions,
      onChange: (value) => update({ netTypes: value.length ? value : [cardType] }),
    }),
    (blocky || gridOn || (networkOn && config.netColor === "card")) && h(Pick, {
      label: t("colorBy"),
      value: config.colorBy,
      // Outside the blocks, no block colour: the colour of the card type.
      options: blocky ? colorOptions : [{ value: "", label: t("netType") }, ...colorOptions.slice(1)],
      onChange: (value) => update({ colorBy: value }),
    }),
    networkOn && h(Pick, {
      label: t("netColor"),
      value: config.netColor,
      width: 150,
      options: [{ value: "group", label: t("netGroups") }, { value: "type", label: t("netType") }, { value: "card", label: t("netCard") }],
      onChange: (value) => update({ netColor: value }),
    }),
    networkOn && h(Pick, {
      label: t("netSize"),
      value: config.netSize,
      width: 150,
      options: [{ value: "links", label: t("netSizeLinks") }, { value: "bridges", label: t("netSizeBridges") }],
      onChange: (value) => update({ netSize: value }),
    }),
    networkOn && h(Pick, {
      label: t("netHubs"),
      value: config.netHubs,
      width: 150,
      options: [{ value: 0, label: t("netHubsKeep") }, ...[30, 20, 10].map((n) => ({ value: n, label: t("netHubsAbove", { n }) }))],
      onChange: (value) => update({ netHubs: value }),
    }),
    gridOn && h(Pick, {
      label: t("gridCells"),
      value: config.gridCount ? "count" : "cards",
      width: 120,
      options: [{ value: "cards", label: t("gridCards") }, { value: "count", label: t("gridCount") }],
      onChange: (value) => update({ gridCount: value === "count" }),
    }),
    gridOn && h(mui.FormControlLabel, {
      sx: { mx: 0 },
      control: h(mui.Switch, { size: "small", checked: config.gridEmpty, onChange: (event) => update({ gridEmpty: event.target.checked }) }),
      label: h(mui.Typography, { variant: "body2" }, t("gridEmpty")),
    }),
    // The links: the first one, then the chain.
    linkViews && h(Pick, { label: t("linkedBy"), value: links, options: linkOptions, onChange: (value) => update({ links: value, chain: [] }) }),
    ...(linkViews ? chain.map((types, at) => h(PickTypes, {
      key: `chain${at}`,
      label: t("thenLinkedTo", { n: at + 2 }),
      value: types,
      options: chainOptions[at],
      removeLabel: t("removeLevel"),
      // A level left empty stops the chain there until a type is chosen again.
      onChange: (value) => update({ chain: chain.map((types, i) => (i === at ? value : types)) }),
      onRemove: () => update({ chain: chain.slice(0, at) }),
    })) : []),
    linkViews && canAdd && h(mui.Tooltip, { title: t("addLevel") },
      h(mui.IconButton, { size: "small", "aria-label": t("addLevel"), onClick: addLevel, "data-testid": "panorama-add-level" },
        h(MaterialSymbol, { icon: "add_link", size: 20 }))),
    linkViews && h(mui.Tooltip, { title: t(config.chainRepeat ? "repeatOn" : "repeatOff") },
      h(mui.ToggleButton, {
        value: "repeat", size: "small", selected: !!config.chainRepeat, "aria-label": t("repeatOff"), "data-testid": "panorama-repeat",
        onChange: () => update({ chainRepeat: !config.chainRepeat }),
        sx: { py: 0.5, px: 1, gap: 0.5, textTransform: "none" },
      }, h(MaterialSymbol, { icon: "repeat", size: 18 }), t("repeat"))),
    sankeyOn && h(Pick, {
      label: t("flowWay"), value: way, width: 170,
      options: [
        { value: DOWN, label: t("flowDown"), icon: "east" },
        { value: UP, label: t("flowUp"), icon: "west" },
        { value: BOTH, label: t("flowBoth"), icon: "sync_alt" },
      ],
      onChange: (value) => update({ flowWay: value }),
    }),
    linkViews && carried.length > 0 && h(mui.Autocomplete, {
      multiple: true, size: "small", limitTags: 1, disableCloseOnSelect: true,
      options: carried.slice().sort((a, b) => (a.type === b.type ? a.name.localeCompare(b.name) : a.type.localeCompare(b.type))),
      groupBy: (option) => typeLabelOf(option.type),
      getOptionLabel: (option) => option.name,
      isOptionEqualToValue: (a, b) => a.id === b.id,
      value: carried.filter((one) => through.has(one.id)),
      onChange: (_event, value) => update({ through: value.map((one) => one.id) }),
      sx: { minWidth: 220, maxWidth: 320 },
      renderInput: (params) => h(mui.TextField, { ...params, label: t("throughLabel"), placeholder: through.size ? "" : t("throughAny"), slotProps: { inputLabel: { shrink: true } } }),
    })),
    slider && !full && h(mui.Box, { sx: { width: "100%" } }, slider),
    h(FilterBlock, {
      label: t("filters"),
      clearLabel: t("clearFilters"),
      count: filterCount,
      collapsed: config.filtersCollapsed,
      onToggle: () => update({ filtersCollapsed: !config.filtersCollapsed }),
      onClear: () => update({ filters: {} }),
    }, facets.map((facet) => h(FilterSelect, {
      key: facet.key,
      label: facet.label,
      options: facet.options,
      value: config.filters[facet.key] || [],
      onChange: (values) => update({ filters: { ...config.filters, [facet.key]: values } }),
    }))),
  );

  let content;
  if (error) {
    content = h(mui.Alert, {
      severity: "error",
      action: h(mui.IconButton, { size: "small", color: "inherit", onClick: reload, "aria-label": t("retry"), title: t("retry") }, h(MaterialSymbol, { icon: "refresh", size: 18 })),
    }, t("loadError"));
  } else if (!data) {
    content = h(mui.LinearProgress, { "aria-label": t("loading") });
  } else if (table) {
    content = h(MapTable, {
      roots, look, t, onOpen: setOpenCard,
      colorLabel: config.colorBy && colorOptions.find((o) => o.value === config.colorBy)?.label,
    });
  } else {
    content = h(
      mui.Box,
      {
        sx: full
          ? {
              position: "fixed", inset: 0, zIndex: FULLSCREEN_LAYER, p: 1.5, gap: 1,
              bgcolor: "background.default", display: "flex", flexDirection: "column",
            }
          : {},
      },
      full && h(mui.Box, { sx: { display: "flex", alignItems: "center", gap: 1 } },
        h(mui.Typography, { variant: "h6", noWrap: true, sx: { flex: 1, minWidth: 0 } }, pageTitle),
        h(ViewPicker, { value: config.layout, onChange: switchView, t, compact: true }),
        moveButton(),
        blocky && settings,
        icon("download", t("exportSvg"), exportSvg),
        icon("fullscreen_exit", t("exitFullscreen"), leaveFull)),
      full && slider && h(mui.Box, null, slider),
      moveHint,
      moves.busy && h(mui.LinearProgress, { sx: { position: "fixed", top: 0, left: 0, right: 0, zIndex: "tooltip" } }),
      h(mui.Box, {
        sx: { position: "relative", ...(full ? { flex: 1, minHeight: 0, display: "flex", flexDirection: "column" } : {}) },
      },
        sankeyOn && trail.list.length > 0 && h(SankeyTrail, {
          pick, t, back: trail.at >= 0, forward: trail.at < trail.list.length - 1,
          onBack: () => goTrail(-1), onForward: () => goTrail(1), onWhole: wholeAgain,
          onOpen: () => pick?.id && setOpenCard(pick.id),
        }),
        networkOn && net?.nodes.length > 0 && h(NetworkTools, {
          net, pick: pick && net.neighbours.has(pick.id) ? pick : null, level: netLevel, onLevel: setNetLevel,
          pathTo, onPathTo: setPathTo, found: netPath, onClear: () => setPick(null), t,
        }),
        gridOn && grid
          ? h(GridView, {
              grid, count: config.gridCount, look: (card) => ({ color: look(card).color || type?.color }), selected: pick?.id, onSelect: chooseOpen, onOpen: setOpenCard, inPage: !full, t,
              moving: moves.active, axes: moves.axes, onMove: moves.gridMove,
            })
          : networkOn && net
          ? h(NetworkView, {
              key: full ? "full" : "page", net, inPage: !full, t, colorOf: colorOfNode, sizeOf: sizeOfNode, lit, path: netPath,
              selected: pick?.id, labels: netLabels, onSelect: chooseOpen, onOpen: setOpenCard,
            })
          : (gridOn || networkOn)
          ? h(mui.LinearProgress, null)
          : sunburstOn
          ? h(SunburstView, { key: full ? "full" : "page", burst, inPage: !full, t, selected: pick?.id, onSelect: chooseOpen, onOpen: setOpenCard, onPath: setBurstPath })
          : sankeyOn
          ? h(SankeyView, {
              key: full ? "full" : "page", sankey, inPage: !full, t, onOpen: setOpenCard,
              selected: pick ? pick.node || `c:${pick.id}` : null, onSelect: chooseSankey, barGap: trail.list.length > 0,
              onChart: (chart) => { sankeyChart.current = chart; },
            })
          : chordOn
          ? h(ChordView, {
              key: full ? "full" : "page", chord, inPage: !full, t, onOpen: setOpenCard, selected: pick?.id, onSelect: chooseOpen,
              groupsLegend: chord.groups,
            })
          : full || config.fitScreen
          ? h(MapCanvas, { key: full ? "full" : "page", map, moves, inPage: !full, t, onSize, onOpen: setOpenCard })
          : h(MapPage, { map, moves, onWidth: setPageWidth, onOpen: setOpenCard }),
        !drawn && !roots.length && h(mui.Box, { sx: { position: "absolute", inset: 0, display: "grid", placeItems: "center", pointerEvents: "none" } },
          h(mui.Typography, { color: "text.secondary" }, t("nothing")))),
      networkOn && net && h(NetworkFoot, {
        net, colorBy: config.netColor, groupColor, onlyGroup, onGroup: setOnlyGroup, typeColor, t,
      }),
      gridOn && grid && grid.left > 0 && h(mui.Typography, { variant: "caption", color: "text.secondary", sx: { mt: 0.5, display: "block" } },
        t("gridLeft", { n: grid.left })),
      full && legend.length > 0 && (blocky || gridOn || config.netColor === "card") && h(ReportLegend, { items: legend }),
    );
  }

  return h(
    mui.Box,
    { sx: { p: { xs: 1, sm: 2 } } },
    h(
      ReportShell,
      {
        title: t("title"),
        icon: "map",
        maxWidth: "100%",
        toolbar,
        legend: legend.length > 0 && !full && (blocky || gridOn || (networkOn && config.netColor === "card")) ? h(ReportLegend, { items: legend, title: colorOptions.find((o) => o.value === config.colorBy)?.label }) : undefined,
        view: table ? "table" : "chart",
        onViewChange: (view) => setTable(view === "table"),
        chartRef,
        onSaveReport: captureAndSave,
        savedReportName: saved.name || undefined,
        onResetSavedReport: saved.resetSavedReport,
        onReset: reset,
        printParams: [
          { label: t("cards"), value: heading },
          ...(timeline.printParam ? [timeline.printParam] : []),
        ],
        // On a phone they wrap instead of pushing core's own icons out.
        actions: h(mui.Box, { sx: { display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "flex-end", gap: 0.5 } },
          moveButton(),
          blocky && settings,
          icon("download", t(gridOn ? "exportCsv" : sankeyOn ? "exportPng" : "exportSvg"), exportSvg),
          !drawn && icon("fit_screen", t(config.fitScreen ? "realSize" : "fitScreen"), () => {
            setTable(false);
            update({ fitScreen: !config.fitScreen });
          }, config.fitScreen),
          icon("fullscreen", t("fullscreen"), enterFull)),
      },
      data?.limited && structured && h(mui.Alert, { severity: "info", sx: { mb: 1 } }, t("structureLimited")),
      content,
    ),
    h(BlocksDialog, { open: blocksOpen, onClose: () => setBlocksOpen(false), roots, config, update, t,
      hasTimeline: range.hasLifecycleData,
      hasSubtypes: !!structureSubtypes?.length,
      onTimeline: (shown) => {
        update({ showTimeline: shown });
        // Without the slider nothing says which date is shown: back to today.
        if (!shown) timeline.reset();
      },
    }),
    moves.parts,
    h(SaveReportDialog, {
      open: saveOpen,
      onClose: () => setSaveOpen(false),
      reportType: REPORT_TYPE,
      config: toSave,
      thumbnail,
    }),
    h(CardDetailSidePanel, {
      cardId: openCard,
      open: !!openCard,
      // The page beside it stays in use: another click shows another card.
      nonModal: true,
      onClose: () => {
        setOpenCard(null);
        reload();
      },
    }),
  );
}
