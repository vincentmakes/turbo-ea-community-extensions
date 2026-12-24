// The network: cards of several types on one map, the linked ones close
// together, with the groups the links form. Pure functions: no React, no
// request. The same data always gives the same picture.

/** Neighbours with weights, from a list of [a, b] index pairs. */
function adjacency(n, edges) {
  const adj = Array.from({ length: n }, () => new Map());
  for (const [a, b] of edges) {
    if (a === b) continue;
    adj[a].set(b, (adj[a].get(b) || 0) + 1);
    adj[b].set(a, (adj[b].get(a) || 0) + 1);
  }
  return adj;
}

/**
 * Groups of cards more linked to each other than to the rest (Louvain):
 * each card moves to the neighbouring group that raises the modularity, then
 * the groups are merged and it starts again. Fixed order: stable groups.
 */
export function communities(n, edges) {
  let adj = adjacency(n, edges);
  let self = Array(n).fill(0);
  let of = Array.from({ length: n }, (_, i) => i);
  for (let pass = 0; pass < 12; pass += 1) {
    const size = adj.length;
    const deg = adj.map((m, i) => self[i] + [...m.values()].reduce((s, w) => s + w, 0));
    const total = deg.reduce((s, d) => s + d, 0) || 1;
    const com = adj.map((_, i) => i);
    const sum = deg.slice();
    let moved = false;
    for (let turn = 0, again = true; again && turn < 30; turn += 1) {
      again = false;
      for (let i = 0; i < size; i += 1) {
        const near = new Map([[com[i], 0]]);
        for (const [j, w] of adj[i]) near.set(com[j], (near.get(com[j]) || 0) + w);
        sum[com[i]] -= deg[i];
        let best = com[i];
        let gain = near.get(com[i]) - (sum[com[i]] * deg[i]) / total;
        for (const [c, w] of near) {
          const g = w - (sum[c] * deg[i]) / total;
          if (g > gain + 1e-9) {
            gain = g;
            best = c;
          }
        }
        sum[best] += deg[i];
        if (best !== com[i]) {
          com[i] = best;
          again = true;
          moved = true;
        }
      }
    }
    if (!moved) break;
    const names = new Map();
    com.forEach((c) => names.has(c) || names.set(c, names.size));
    const next = Array.from({ length: names.size }, () => new Map());
    const own = Array(names.size).fill(0);
    adj.forEach((m, i) => {
      const a = names.get(com[i]);
      own[a] += self[i];
      for (const [j, w] of m) {
        const b = names.get(com[j]);
        if (a === b) own[a] += w;
        else next[a].set(b, (next[a].get(b) || 0) + w);
      }
    });
    of = of.map((c) => names.get(com[c]));
    adj = next;
    self = own;
  }
  return of;
}

/** How many shortest paths go through each card (Brandes): the bridges. */
export function bridges(n, edges) {
  const adj = adjacency(n, edges);
  const score = Array(n).fill(0);
  for (let s = 0; s < n; s += 1) {
    const dist = Array(n).fill(-1);
    const ways = Array(n).fill(0);
    const part = Array(n).fill(0);
    const from = Array.from({ length: n }, () => []);
    const order = [s];
    dist[s] = 0;
    ways[s] = 1;
    for (let k = 0; k < order.length; k += 1) {
      const v = order[k];
      for (const w of adj[v].keys()) {
        if (dist[w] < 0) {
          dist[w] = dist[v] + 1;
          order.push(w);
        }
        if (dist[w] === dist[v] + 1) {
          ways[w] += ways[v];
          from[w].push(v);
        }
      }
    }
    for (let k = order.length - 1; k > 0; k -= 1) {
      const w = order[k];
      for (const v of from[w]) part[v] += (ways[v] / ways[w]) * (1 + part[w]);
      score[w] += part[w];
    }
  }
  return score.map((value) => value / 2);
}

/** The cards at most `steps` links from `start`, with their distance. */
export function within(neighbours, start, steps) {
  const seen = new Map([[start, 0]]);
  const queue = [start];
  for (let k = 0; k < queue.length; k += 1) {
    const d = seen.get(queue[k]);
    if (d < steps) for (const j of neighbours.get(queue[k]) || []) if (!seen.has(j)) { seen.set(j, d + 1); queue.push(j); }
  }
  return seen;
}

/** A shortest chain of links from `a` to `b`, or null. */
export function shortestPath(neighbours, a, b) {
  const from = new Map([[a, null]]);
  const queue = [a];
  for (let k = 0; k < queue.length && !from.has(b); k += 1) {
    for (const j of neighbours.get(queue[k]) || []) if (!from.has(j)) { from.set(j, queue[k]); queue.push(j); }
  }
  if (!from.has(b)) return null;
  const path = [];
  for (let v = b; v !== null; v = from.get(v)) path.unshift(v);
  return path;
}

/**
 * Positions: the groups around a spiral, each card near its group, then a
 * force layout (linked cards attract, all repel). Deterministic.
 */
export function placeNodes(n, edges, group, { iterations = n > 3000 ? 100 : n > 1000 ? 150 : 220 } = {}) {
  const x = new Float64Array(n);
  const y = new Float64Array(n);
  if (!n) return { x, y };
  const sizes = new Map();
  group.forEach((g) => sizes.set(g, (sizes.get(g) || 0) + 1));
  const order = [...sizes.entries()].sort((a, b) => b[1] - a[1]).map(([g]) => g);
  const centre = new Map();
  const golden = Math.PI * (3 - Math.sqrt(5));
  order.forEach((g, i) => {
    const r = 35 * Math.sqrt(i);
    centre.set(g, [r * Math.cos(i * golden), r * Math.sin(i * golden)]);
  });
  const seen = new Map();
  for (let i = 0; i < n; i += 1) {
    const k = seen.get(group[i]) || 0;
    seen.set(group[i], k + 1);
    const [cx, cy] = centre.get(group[i]);
    const r = 6 * Math.sqrt(k);
    x[i] = cx + r * Math.cos(k * golden);
    y[i] = cy + r * Math.sin(k * golden);
  }
  const area = 1200 * n;
  const k = Math.sqrt(area / n);
  const dx = new Float64Array(n);
  const dy = new Float64Array(n);
  let temperature = Math.sqrt(area) / 10;
  for (let step = 0; step < iterations; step += 1) {
    dx.fill(0);
    dy.fill(0);
    // Far away cards do not push: quicker, and the groups stay apart. Each
    // card only meets those of its own square of the grid and the next ones.
    const reach = 3 * k;
    const cells = new Map();
    for (let i = 0; i < n; i += 1) {
      const key = Math.floor(x[i] / reach) * 65536 + Math.floor(y[i] / reach);
      if (!cells.has(key)) cells.set(key, []);
      cells.get(key).push(i);
    }
    for (let i = 0; i < n; i += 1) {
      const cx = Math.floor(x[i] / reach);
      const cy = Math.floor(y[i] / reach);
      for (let ox = -1; ox <= 1; ox += 1) {
        for (let oy = -1; oy <= 1; oy += 1) {
          for (const j of cells.get((cx + ox) * 65536 + cy + oy) || []) {
            if (j <= i) continue;
            let ex = x[i] - x[j];
            let ey = y[i] - y[j];
            let d2 = ex * ex + ey * ey;
            if (d2 < 0.01) {
              ex = 0.1 * ((i % 7) - 3);
              ey = 0.1 * ((j % 5) - 2);
              d2 = 0.01;
            }
            if (d2 > reach * reach) continue;
            const f = (k * k) / d2;
            dx[i] += ex * f;
            dy[i] += ey * f;
            dx[j] -= ex * f;
            dy[j] -= ey * f;
          }
        }
      }
    }
    for (const [a, b] of edges) {
      const ex = x[a] - x[b];
      const ey = y[a] - y[b];
      const d = Math.sqrt(ex * ex + ey * ey) || 0.01;
      const f = d / k;
      dx[a] -= ex * f;
      dy[a] -= ey * f;
      dx[b] += ex * f;
      dy[b] += ey * f;
    }
    for (let i = 0; i < n; i += 1) {
      // A little pull to the middle keeps lone groups in sight.
      dx[i] -= x[i] * 0.01;
      dy[i] -= y[i] * 0.01;
      const d = Math.sqrt(dx[i] * dx[i] + dy[i] * dy[i]) || 1;
      const move = Math.min(d, temperature);
      x[i] += (dx[i] / d) * move;
      y[i] += (dy[i] / d) * move;
    }
    temperature *= 0.985;
  }
  // A screen is wider than tall: spread the map the same way.
  let minX = Infinity; let maxX = -Infinity; let minY = Infinity; let maxY = -Infinity;
  for (let i = 0; i < n; i += 1) {
    minX = Math.min(minX, x[i]); maxX = Math.max(maxX, x[i]);
    minY = Math.min(minY, y[i]); maxY = Math.max(maxY, y[i]);
  }
  const wide = (maxX - minX) || 1;
  const tall = (maxY - minY) || 1;
  if (wide / tall < 1.6) for (let i = 0; i < n; i += 1) x[i] *= (1.6 * tall) / wide;
  return { x, y };
}

/**
 * The network of `viewIds` (the cards of the report) and of every card of the
 * `types` chosen, with the links between them. Cards with more than `hubs`
 * links are left out, as are cards without a link; both are counted.
 */
export function buildNetwork(index, { viewIds, types = [], hubs = 0 }) {
  const wanted = new Set(types);
  const ids = new Set([...viewIds].filter((id) => index.nodes.has(id)));
  for (const [id, node] of index.nodes) if (wanted.has(node.type)) ids.add(id);
  const degree = (id) => [...(index.links.get(id) || [])].filter((other) => ids.has(other)).length;
  const removed = [];
  if (hubs > 0) {
    for (const id of [...ids]) {
      if (degree(id) > hubs) removed.push(id);
    }
    for (const id of removed) ids.delete(id);
  }
  const lonely = [];
  for (const id of [...ids]) {
    if (!degree(id)) {
      lonely.push(id);
      ids.delete(id);
    }
  }
  const list = [...ids].sort((a, b) => (index.nodes.get(a).name || "").localeCompare(index.nodes.get(b).name || "") || (a < b ? -1 : 1));
  const at = new Map(list.map((id, i) => [id, i]));
  const edges = [];
  for (const id of list) {
    for (const other of index.links.get(id) || []) {
      if (at.has(other) && at.get(id) < at.get(other)) edges.push([at.get(id), at.get(other)]);
    }
  }
  const group = communities(list.length, edges);
  // Groups numbered by size, the largest first.
  const sizes = new Map();
  group.forEach((g) => sizes.set(g, (sizes.get(g) || 0) + 1));
  const rank = new Map([...sizes.entries()].sort((a, b) => b[1] - a[1] || a[0] - b[0]).map(([g], i) => [g, i]));
  const groups = group.map((g) => rank.get(g));
  const { x, y } = placeNodes(list.length, edges, groups);
  const links = new Array(list.length).fill(0);
  for (const [a, b] of edges) {
    links[a] += 1;
    links[b] += 1;
  }
  // A group is named after its most linked card.
  const names = [];
  list.forEach((id, i) => {
    const g = groups[i];
    if (!names[g] || links[i] > names[g].links) names[g] = { name: index.nodes.get(id).name, links: links[i], size: 0 };
  });
  groups.forEach((g) => { names[g].size += 1; });
  const neighbours = new Map(list.map((id) => [id, []]));
  for (const [a, b] of edges) {
    neighbours.get(list[a]).push(list[b]);
    neighbours.get(list[b]).push(list[a]);
  }
  return {
    nodes: list.map((id, i) => ({
      id, name: index.nodes.get(id).name, type: index.nodes.get(id).type,
      group: groups[i], links: links[i], x: x[i], y: y[i], inView: viewIds.has(id),
    })),
    edges,
    groups: names.map((entry) => ({ name: entry.name, size: entry.size })),
    neighbours,
    removed: removed.map((id) => index.nodes.get(id).name).sort(),
    lonely: lonely.length,
  };
}
