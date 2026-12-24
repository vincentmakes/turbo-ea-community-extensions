// The cross grid: the cards in rows and columns of two dimensions of choice.
// Pure functions: no React, no request.

import { NONE, NEUTRAL, dimensionValues, parseDimension } from "./model.js";

/** The values of a card on a dimension; "rel:<type>" are its related cards. */
export function cellValues(item, value, ctx) {
  const dimension = parseDimension(value);
  if (dimension?.kind === "rel") {
    const found = (item.relations || [])
      .filter((rel) => rel.related_type === dimension.key)
      .map((rel) => ({ key: rel.related_id, label: rel.related_name || "", rank: 0 }));
    const unique = [...new Map(found.map((entry) => [entry.key, entry])).values()];
    return unique.length ? unique : [{ key: NONE, label: ctx.t("notSet"), color: NEUTRAL, rank: Infinity }];
  }
  return dimensionValues(item, dimension, ctx);
}

const byRank = (a, b) => (a.rank - b.rank) || a.label.localeCompare(b.label, undefined, { sensitivity: "base", numeric: true });

/**
 * Rows, columns and, for each cell "row|column", its cards. A card with two
 * values is in each of their cells. `showEmpty` keeps the "Not set" row and
 * column.
 */
export function buildGrid(items, { rows, cols, ctx, showEmpty = false }) {
  const rowMap = new Map();
  const colMap = new Map();
  const cells = new Map();
  const places = new Map();
  for (const item of items) {
    const across = cellValues(item, rows, ctx);
    const down = cellValues(item, cols, ctx);
    for (const row of across) {
      if (row.key === NONE && !showEmpty) continue;
      for (const col of down) {
        if (col.key === NONE && !showEmpty) continue;
        if (!rowMap.has(row.key)) rowMap.set(row.key, row);
        if (!colMap.has(col.key)) colMap.set(col.key, col);
        const key = `${row.key}|${col.key}`;
        if (!cells.has(key)) cells.set(key, []);
        if (!cells.get(key).some((card) => card.id === item.id)) cells.get(key).push(item);
        if (!places.has(item.id)) places.set(item.id, new Set());
        places.get(item.id).add(key);
      }
    }
  }
  const sortCards = (list) => list.sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base", numeric: true }));
  for (const list of cells.values()) sortCards(list);
  const rowList = [...rowMap.values()].sort(byRank);
  const colList = [...colMap.values()].sort(byRank);
  const total = (key, axis) => {
    const ids = new Set();
    for (const [cell, list] of cells) {
      const [row, col] = cell.split("|");
      if ((axis === "row" ? row : col) === key) for (const card of list) ids.add(card.id);
    }
    return ids.size;
  };
  const max = Math.max(0, ...[...cells.values()].map((list) => list.length));
  return {
    rows: rowList.map((row) => ({ ...row, total: total(row.key, "row") })),
    cols: colList.map((col) => ({ ...col, total: total(col.key, "col") })),
    cells,
    places,
    max,
    placed: places.size,
    left: items.length - places.size,
  };
}

/** The grid as CSV text: one line per row, the card names in each cell. */
export function gridCsv(grid, { rowLabel = "", count = false } = {}) {
  const quote = (text) => {
    const value = String(text ?? "");
    // A spreadsheet reads a leading = + - @ as a formula.
    const safe = /^[=+\-@]/.test(value) ? `'${value}` : value;
    return /[",\n;]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
  };
  const lines = [[rowLabel, ...grid.cols.map((col) => col.label)].map(quote).join(",")];
  for (const row of grid.rows) {
    lines.push([row.label, ...grid.cols.map((col) => {
      const list = grid.cells.get(`${row.key}|${col.key}`) || [];
      return count ? (list.length || "") : list.map((card) => card.name).join("\n");
    })].map(quote).join(","));
  }
  return `${lines.join("\n")}\n`;
}
