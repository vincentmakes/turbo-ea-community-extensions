// The Sankey view on screen, drawn by the ECharts that Turbo EA lends to its
// extensions. Pointing at a node brings its flows forward; a click on a card
// opens it.

import { useRoomBelow } from "./canvas.js";

const { React, mui, loadECharts } = window.TurboEA.sdk;
const h = React.createElement;

const escape = (text) => String(text ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

function useECharts() {
  const [tools, setTools] = React.useState(null);
  React.useEffect(() => {
    let current = true;
    loadECharts().then((loaded) => current && setTools(() => loaded)).catch(() => {});
    return () => {
      current = false;
    };
  }, []);
  return tools;
}

export function SankeyView({ sankey, inPage, selected, onSelect, onOpen, onChart, barGap, t }) {
  const tools = useECharts();
  const boxRef = React.useRef(null);
  const room = useRoomBelow(boxRef, inPage);
  const [width, setWidth] = React.useState(1200);
  React.useLayoutEffect(() => {
    const box = boxRef.current;
    if (!box) return undefined;
    const read = () => setWidth((old) => (Math.abs(old - box.clientWidth) > 40 ? box.clientWidth : old));
    read();
    const observer = new ResizeObserver(read);
    observer.observe(box);
    return () => observer.disconnect();
  }, []);
  const { palette } = mui.useTheme();
  const tall = Math.max(...sankey.columns, 1) * 18 + 40;
  const names = React.useMemo(() => new Map(sankey.nodes.map((node) => [node.name, node.display])), [sankey]);
  const chartRef = React.useRef(null);
  const handlers = React.useRef({});
  handlers.current = { onOpen, onSelect };
  const option = React.useMemo(() => ({
    animation: false,
    tooltip: {
      trigger: "item",
      confine: true,
      formatter: (item) => (item.dataType === "edge"
        ? `${escape(names.get(item.data.source))} → ${escape(names.get(item.data.target))}`
        : `${escape(item.data.display)} (${item.value})`),
    },
    series: [{
      type: "sankey",
      left: 8,
      right: 230,
      // Room for the back and forward panel in the corner.
      top: barGap ? 60 : 12,
      bottom: 12,
      nodeGap: 6,
      nodeWidth: 14,
      layoutIterations: 32,
      emphasis: { focus: "adjacency" },
      // Each label fits in its column: long names are cut, the tooltip has them.
      label: {
        color: palette.text.primary, fontSize: 11, formatter: (item) => item.data.display,
        width: Math.max(60, Math.floor((width - 250) / Math.max(1, sankey.columns.length - 1)) - 24), overflow: "truncate",
      },
      lineStyle: { color: "gradient", opacity: 0.3, curveness: 0.5 },
      data: sankey.nodes.map((node) => {
        const chosen = node.name === selected;
        return {
          ...node,
          itemStyle: { color: node.color, borderWidth: 0 },
          label: chosen || node.name === sankey.focus?.node ? { fontWeight: 700 } : undefined,
        };
      }),
      links: sankey.flows,
    }],
  }), [sankey, names, palette.text.primary, selected, barGap, width]);
  // The selected card keeps its flows forward, as when it is pointed at.
  React.useEffect(() => {
    const chart = chartRef.current;
    if (!chart || chart.isDisposed?.()) return undefined;
    chart.dispatchAction({ type: "downplay", seriesIndex: 0 });
    // Centred, everything shown is about the card already: nothing is dimmed.
    const node = selected && !sankey.focus && sankey.nodes.find((entry) => entry.name === selected);
    // After ECharts has drawn the new option.
    const timer = node && window.setTimeout(() => !chart.isDisposed?.() && chart.dispatchAction({ type: "highlight", seriesIndex: 0, name: node.name }), 50);
    return () => window.clearTimeout(timer);
  }, [option, selected, sankey]);

  return h(mui.Box, {
    ref: boxRef,
    "data-testid": "panorama-sankey",
    sx: inPage
      // Few nodes do not need the whole screen: thick bands read badly.
      ? {
          height: Math.min(4000, Math.max(Math.min(room, Math.max(...sankey.columns, 1) * 56 + 60), tall, 180) + (barGap ? 48 : 0)),
          overflow: "auto", border: 1, borderColor: "divider", borderRadius: 1, bgcolor: "background.paper",
        }
      : { flex: 1, minHeight: 0, overflow: "auto", bgcolor: "background.paper", border: 1, borderColor: "divider", borderRadius: 1 },
  },
    !sankey.flows.length
      ? h(mui.Box, { sx: { height: "100%", display: "grid", placeItems: "center" } }, h(mui.Typography, { color: "text.secondary" }, t("nothing")))
      : tools
        ? h(mui.Box, { sx: { height: inPage ? "100%" : Math.max(tall, 300), minHeight: "100%" } },
            h(tools.EChart, {
              // A new drawing for each centring: ECharts keeps no pointer on
              // the nodes of the one before.
              key: sankey.focus?.node || "whole",
              option,
              ariaLabel: t("layoutSankey"),
              onInit: (chart) => {
                chartRef.current = chart;
                onChart?.(chart);
                chart.on("dblclick", (item) => item.dataType === "node" && item.data.cardId && handlers.current.onOpen(item.data.cardId));
                // A click on the empty page clears the selection.
                chart.getZr().on("click", (event) => !event.target && handlers.current.onSelect(null));
              },
              onClick: (item) => {
                if (item.dataType !== "node") return;
                // A click centres the Sankey on the node, whatever its column,
                // once ECharts is done with the click on the current drawing.
                const data = item.data;
                window.setTimeout(() => handlers.current.onSelect({
                  id: data.cardId, node: data.name, name: data.display, center: true,
                  isCard: !!data.isCard || data.name.startsWith("c:"),
                }), 0);
              },
            }))
        : h(mui.LinearProgress, null));
}
