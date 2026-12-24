// The "Move cards" mode of the map: who may use it, the panel, the messages.

import { NONE, isStructure, parseDimension } from "./model.js";
import { canMove, fieldMove, moveTargets, relationMove, saveCard, saveRelations } from "./moves.js";

const { React, mui, api, MaterialSymbol, relationLabel, useMetamodel } = window.TurboEA.sdk;
const h = React.createElement;

/** The rights of the person signed in; none until they are known. */
function useRights() {
  const [rights, setRights] = React.useState({});
  React.useEffect(() => {
    let current = true;
    api.get("/auth/me").then((me) => current && setRights(me.permissions || {})).catch(() => {});
    return () => {
      current = false;
    };
  }, []);
  return (name) => !!(rights["*"] || rights[name]);
}

// Above the full screen (1150) and the side panel of the card (a drawer, 1200).
const PANEL_LAYER = 1350;

/**
 * The open side panel of a card, if any. It holds the focus while it is open,
 * so the move panel is drawn inside it to stay usable.
 */
function useCardPanel() {
  const [paper, setPaper] = React.useState(null);
  React.useEffect(() => {
    // Only a modal panel holds the focus; beside a panel that does not, the page is enough.
    const find = () => setPaper(document.querySelector(".MuiDrawer-modal .MuiDrawer-paper"));
    find();
    const timer = window.setInterval(find, 250);
    return () => window.clearInterval(timer);
  }, []);
  return paper;
}

/**
 * Everything the report needs to move cards. `available`: the button is shown.
 * `move(group, key)` moves at once, or opens the dialog when a choice is left.
 */
export function useMoveCards({ on, setOn, roots, arrange, config, type, data, isAlive, reload, t, locale, grid = null }) {
  const can = useRights();
  const { relationTypes = [] } = useMetamodel();
  const [dialog, setDialog] = React.useState(null);
  const [busy, setBusy] = React.useState(false);
  const [message, setMessage] = React.useState(null);

  const kind = parseDimension(arrange)?.kind;
  const levels = [arrange, config.then, config.third];
  const available = canMove(levels, type?.fields_schema)
    && can(kind === "rel" ? "relations.manage" : "inventory.edit");
  // In the cross grid: each of the two axes, when a card can be moved along it.
  const axes = grid ? [grid.rows, grid.cols].map((value) => {
    const dimension = parseDimension(value);
    const ok = !!dimension && dimension.kind !== "self" && canMove([value], type?.fields_schema)
      && can(dimension.kind === "rel" ? "relations.manage" : "inventory.edit");
    return { dimension, ok };
  }) : [];
  const gridAvailable = axes.some((axis) => axis.ok);
  const active = on && (grid ? gridAvailable : available);
  const list = React.useMemo(() => (active ? moveTargets(roots, arrange) : []), [active, roots, arrange]);
  const targets = React.useMemo(() => (active ? new Map(list.map((entry) => [entry.key, entry])) : null), [active, list]);

  /** The links a card can have with the blocks, for a card without a place. */
  const links = React.useMemo(() => {
    const other = parseDimension(arrange)?.key;
    return kind !== "rel" ? [] : (data?.relation_types || []).filter((entry) => entry.other_type_key === other);
  }, [kind, arrange, data]);

  const save = async (group, target, link) => {
    const to = target ? target.node : { cardId: null };
    if (kind === "rel") {
      const all = await api.get(`/relations?card_id=${group.cardId}`);
      const placed = group.from !== NONE;
      const change = relationMove({
        relations: all.filter((relation) => isAlive(relation.lifecycle)),
        cardId: group.cardId,
        from: placed ? group.from : null,
        to: to.cardId,
        parents: new Map(data.structure.map((card) => [card.id, card.parent_id])),
      });
      if (!placed) {
        const isSource = link.source_type_key === type.key;
        change.create.push({
          type: link.key,
          source_id: isSource ? group.cardId : to.cardId,
          target_id: isSource ? to.cardId : group.cardId,
        });
      }
      // Without the right to see costs, the copy of a link would lose its own.
      const hidden = change.remove.some((relation) => relationTypes
        .find((entry) => entry.key === relation.type)?.attributes_schema?.some((field) => field.type === "cost"));
      if (hidden && !can("costs.view")) throw new Error(t("moveCosts"));
      if (!change.create.length && !change.remove.length) throw new Error(t("moveNothing"));
      const gone = new Set(change.remove);
      const ends = (relation) => [relation.source_id, relation.target_id];
      const blocks = new Set(data.structure.map((card) => card.id));
      const stays = !target && all.some((relation) => !gone.has(relation) && isAlive(relation.lifecycle)
        && ends(relation).some((id) => id !== group.cardId && blocks.has(id)));
      return { undo: await saveRelations(api, change), stays };
    }
    const card = await api.get(`/cards/${group.cardId}`);
    return saveCard(api, card, kind === "self" ? { parent_id: to.cardId } : fieldMove({
      card, dimensions: levels.map(parseDimension).filter(Boolean), values: to.values, schema: type.fields_schema,
    }));
  };

  /** One axis of the grid: from the value `from` to `to` (NONE: none). */
  const saveAxis = async (card, dimension, from, to) => {
    if (dimension.kind === "rel") {
      const all = await api.get(`/relations?card_id=${card.id}`);
      const change = relationMove({
        relations: all.filter((relation) => isAlive(relation.lifecycle)),
        cardId: card.id, from: from === NONE ? null : from, to: to === NONE ? null : to, parents: new Map(),
      });
      if (from === NONE && to !== NONE) {
        const link = (data?.relation_types || []).find((entry) => entry.other_type_key === dimension.key);
        if (!link) throw new Error(t("moveNothing"));
        const isSource = link.source_type_key === type.key;
        change.create.push({ type: link.key, source_id: isSource ? card.id : to, target_id: isSource ? to : card.id });
      }
      const hidden = change.remove.some((relation) => relationTypes
        .find((entry) => entry.key === relation.type)?.attributes_schema?.some((field) => field.type === "cost"));
      if (hidden && !can("costs.view")) throw new Error(t("moveCosts"));
      if (!change.create.length && !change.remove.length) throw new Error(t("moveNothing"));
      return { undo: await saveRelations(api, change) };
    }
    const fresh = await api.get(`/cards/${card.id}`);
    if (dimension.kind === "subtype") return saveCard(api, fresh, { subtype: to === NONE ? null : to });
    const patch = fieldMove({ card: fresh, dimensions: [dimension], values: [to], schema: type.fields_schema });
    if (to === NONE) patch.attributes = { ...patch.attributes, [dimension.key]: null };
    return saveCard(api, fresh, patch);
  };

  /** Move a card of the grid from the cell `from` ("row|column") to `to`. */
  const gridMove = (card, from, to, label) => {
    if (busy || from === to) return;
    const before = from.split("|");
    const after = to.split("|");
    const steps = axes.map((axis, at) => ({ ...axis, from: before[at], to: after[at] })).filter((step) => step.from !== step.to);
    if (steps.some((step) => !step.ok)) {
      setMessage({ id: Date.now(), severity: "error", text: t("gridMoveNo") });
      return;
    }
    run(async () => {
      const undos = [];
      let reapprove = false;
      try {
        for (const step of steps) {
          const done = await saveAxis(card, step.dimension, step.from, step.to);
          undos.unshift(done.undo);
          reapprove = reapprove || !!done.reapprove;
        }
      } catch (error) {
        for (const undo of undos) await undo().catch(() => {});
        throw error;
      }
      return { undo: async () => { for (const undo of undos) await undo(); }, reapprove };
    }, ({ undo, reapprove }) => ({
      text: t("moved", { card: card.name, block: label }) + (reapprove ? ` ${t("moveReapprove")}` : ""),
      undo,
    }));
  };

  const run = async (work, done) => {
    setBusy(true);
    try {
      setMessage({ id: Date.now(), severity: "success", ...done(await work()) });
    } catch (error) {
      setMessage({ id: Date.now(), severity: "error", text: t("moveFailed", { reason: error?.message || "" }) });
    }
    setBusy(false);
    reload();
  };

  /** Remove the link between a card and its block. */
  const unlink = (group) => {
    if (busy) return;
    setDialog(null);
    run(() => save(group, null), ({ undo, reapprove, stays }) => ({
      text: [
        t("moveUnlinked", { card: group.label, block: targets?.get(group.from)?.node.label || "" }),
        stays && t("moveStays"),
        reapprove && t("moveReapprove"),
      ].filter(Boolean).join(" "),
      undo,
    }));
  };

  const move = (group, key, link = links[0]) => {
    const target = targets?.get(key);
    if (!target || busy) return;
    if (target.outside) {
      unlink(group);
      return;
    }
    // Several kinds of link are possible: the person says which one.
    if (kind === "rel" && group.from === NONE && links.length > 1 && !dialog) {
      setDialog({ group, target: key });
      return;
    }
    setDialog(null);
    run(() => save(group, target, link), ({ undo, reapprove }) => ({
      text: t("moved", { card: group.label, block: target.node.label }) + (reapprove ? ` ${t("moveReapprove")}` : ""),
      undo,
    }));
  };
  const onMove = React.useRef(move);
  onMove.current = move;

  return {
    available: grid ? gridAvailable : available,
    active,
    axes: axes.map((axis) => axis.ok),
    gridMove,
    busy,
    targets,
    toggle: () => setOn(!on),
    move: React.useCallback((group, key) => onMove.current(group, key), []),
    pick: React.useCallback((group) => setDialog({ group, target: "" }), []),
    isOpen: !!dialog,
    parts: h(React.Fragment, null,
      dialog && h(MovePanel, {
        key: dialog.group.cardId,
        ...dialog, t, locale, busy,
        list: list.filter((entry) => !entry.outside && entry.key !== dialog.group.from),
        // Only a card drawn in another card's block has a link to remove.
        onUnlink: isStructure(arrange) && targets?.get(dialog.group.from)?.outside === false
          ? () => unlink(dialog.group) : null,
        links: dialog.group.from === NONE ? links : [],
        outgoing: (link) => link.source_type_key === type.key,
        onClose: () => setDialog(null),
        onMove: move,
      }),
      h(mui.Snackbar, {
        // A new message gets its full time, whatever is left of the last one.
        key: message?.id,
        open: !!message,
        autoHideDuration: message?.severity === "error" ? null : 12000,
        onClose: (_event, reason) => reason !== "clickaway" && setMessage(null),
        anchorOrigin: { vertical: "bottom", horizontal: "center" },
      }, message ? h(mui.Alert, {
        severity: message.severity,
        variant: "filled",
        onClose: () => setMessage(null),
        action: message.undo && h(React.Fragment, null,
          h(mui.Button, {
            color: "inherit", size: "small", disabled: busy,
            onClick: () => run(message.undo, () => ({ text: t("moveUndone") })),
          }, t("undo")),
          h(mui.IconButton, { color: "inherit", size: "small", "aria-label": t("close"), onClick: () => setMessage(null) },
            h(MaterialSymbol, { icon: "close", size: 18 }))),
      }, message.text) : undefined)),
  };
}

/**
 * Choose the block, and the kind of link when the card has none yet. A panel,
 * not a dialog: the card stays open beside it and can be read or edited.
 */
function MovePanel({ group, target: first, list, links, outgoing, busy, onClose, onMove, onUnlink, t, locale }) {
  const [target, setTarget] = React.useState(list.find((entry) => entry.key === first) || null);
  const { relationTypes = [] } = useMetamodel();
  const [link, setLink] = React.useState(links[0]?.key || "");
  const cardPanel = useCardPanel();
  return h(mui.Portal, { container: cardPanel || undefined }, h(mui.Paper, {
    elevation: 8,
    role: "region",
    "aria-label": t("moveCard", { card: group.label }),
    onKeyDown: (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
    },
    sx: {
      position: "fixed", left: 24, bottom: 24, zIndex: PANEL_LAYER,
      width: 380, maxWidth: "calc(100vw - 48px)", p: 2, display: "flex", flexDirection: "column", gap: 2,
    },
  },
    h(mui.Box, { sx: { display: "flex", alignItems: "center", gap: 1 } },
      h(MaterialSymbol, { icon: "pan_tool", size: 18 }),
      h(mui.Typography, { variant: "subtitle2", noWrap: true, sx: { flex: 1 } }, t("moveCard", { card: group.label })),
      h(mui.IconButton, { size: "small", onClick: onClose, "aria-label": t("close") }, h(MaterialSymbol, { icon: "close", size: 18 }))),
    h(mui.Autocomplete, {
      options: list,
      value: target,
      disablePortal: true,
      onChange: (_event, value) => setTarget(value),
      getOptionKey: (entry) => entry.key,
      getOptionLabel: (entry) => entry.label,
      isOptionEqualToValue: (a, b) => a.key === b.key,
      renderInput: (params) => h(mui.TextField, { ...params, size: "small", label: t("moveTo") }),
    }),
    links.length > 1 && h(mui.TextField, {
      select: true, size: "small", label: t("moveLink"), value: link, onChange: (event) => setLink(event.target.value),
      SelectProps: { MenuProps: { disablePortal: true } },
    }, links.map((entry) => h(mui.MenuItem, { key: entry.key, value: entry.key },
      relationLabel(relationTypes.find((known) => known.key === entry.key) || entry, locale, !outgoing(entry))))),
    h(mui.Box, { sx: { display: "flex", gap: 1, justifyContent: "flex-end" } },
      onUnlink && h(mui.Button, {
        color: "error", size: "small", disabled: busy, onClick: onUnlink, sx: { mr: "auto" },
        startIcon: h(MaterialSymbol, { icon: "link_off", size: 18 }),
      }, t("moveUnlink")),
      h(mui.Button, { size: "small", onClick: onClose }, t("cancel")),
      h(mui.Button, {
        size: "small", variant: "contained", disabled: !target || busy,
        onClick: () => onMove(group, target.key, links.find((entry) => entry.key === link)),
      }, t("moveAction")))));
}
