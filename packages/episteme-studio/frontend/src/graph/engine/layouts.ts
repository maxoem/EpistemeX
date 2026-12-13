/**
 * Non-blocking FA2Layout Web Worker and deterministic Episteme layouts
 * (L1->L2->L3 poset, spectral, concentric, radial, circular, grid, and @dagrejs/dagre)
 * normalized to `rescaleWorld(300)`.
 */

import dagre from "@dagrejs/dagre";
import type MultiGraph from "graphology";
import { circular } from "graphology-layout";
import forceAtlas2 from "graphology-layout-forceatlas2";
import FA2Layout from "graphology-layout-forceatlas2/worker";

export const WORLD_SCALE = 300;
export const FA2_BURST_MS = 2500;

export const FA2_SETTINGS = {
  gravity: 0.35,
  scalingRatio: 22,
  outboundAttractionDistribution: true,
  barnesHutOptimize: true,
  barnesHutTheta: 0.6,
  slowDown: 2,
} as const;

export type LayoutType =
  | "d3-force"
  | "fa2"
  | "dialectical"
  | "poset"
  | "spectral"
  | "concentric"
  | "radial"
  | "circular"
  | "grid"
  | "antv-dagre"
  | "dagre";

/**
 * Center coordinates around `(0, 0)` and normalize max half-extent to `targetScale`.
 */
export function rescaleWorld(graph: MultiGraph, targetScale = WORLD_SCALE): void {
  if (graph.order === 0) return;

  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;

  graph.forEachNode((_, attrs) => {
    const x = Number.isFinite(attrs.x) ? (attrs.x as number) : 0;
    const y = Number.isFinite(attrs.y) ? (attrs.y as number) : 0;
    if (x < minX) minX = x;
    if (x > maxX) maxX = x;
    if (y < minY) minY = y;
    if (y > maxY) maxY = y;
  });

  const cx = (minX + maxX) / 2;
  const cy = (minY + maxY) / 2;
  const spanX = (maxX - minX) / 2;
  const spanY = (maxY - minY) / 2;
  const maxSpan = Math.max(spanX, spanY, 1e-6);
  const factor = targetScale / maxSpan;

  graph.forEachNode((node, attrs) => {
    const x = Number.isFinite(attrs.x) ? (attrs.x as number) : 0;
    const y = Number.isFinite(attrs.y) ? (attrs.y as number) : 0;
    graph.setNodeAttribute(node, "x", (x - cx) * factor);
    graph.setNodeAttribute(node, "y", (y - cy) * factor);
  });
}

export function assignCircularLayout(graph: MultiGraph, scale = WORLD_SCALE): void {
  if (graph.order === 0) return;
  circular.assign(graph, { scale });
}

export function assignGridLayout(graph: MultiGraph, scale = WORLD_SCALE): void {
  const n = graph.order;
  if (n === 0) return;
  const cols = Math.max(1, Math.ceil(Math.sqrt(n)));
  const rows = Math.max(1, Math.ceil(n / cols));
  let idx = 0;
  graph.forEachNode((node) => {
    const col = idx % cols;
    const row = Math.floor(idx / cols);
    const x = cols > 1 ? (col / (cols - 1) - 0.5) * 2 * scale : 0;
    const y = rows > 1 ? (row / (rows - 1) - 0.5) * 2 * scale : 0;
    graph.setNodeAttribute(node, "x", x);
    graph.setNodeAttribute(node, "y", y);
    idx++;
  });
}

export function assignConcentricLayout(graph: MultiGraph, scale = WORLD_SCALE): void {
  const n = graph.order;
  if (n === 0) return;

  const nodes = graph.nodes().sort((a, b) => {
    const la = Number(graph.getNodeAttribute(a, "layer") ?? 2);
    const lb = Number(graph.getNodeAttribute(b, "layer") ?? 2);
    if (la !== lb) return lb - la; // L3 inner -> L1 outer
    return graph.degree(b) - graph.degree(a);
  });

  const buckets = new Map<number, string[]>();
  for (const id of nodes) {
    const layer = Number(graph.getNodeAttribute(id, "layer") ?? 2);
    const ring = layer === 3 ? 0 : layer === 2 ? 1 : 2;
    const list = buckets.get(ring);
    if (list) list.push(id);
    else buckets.set(ring, [id]);
  }

  const ringKeys = Array.from(buckets.keys()).sort((a, b) => a - b);
  const maxRing = Math.max(1, ringKeys.length);

  ringKeys.forEach((ringKey, ringIdx) => {
    const ringNodes = buckets.get(ringKey)!;
    const radius = ringNodes.length === 1 && ringIdx === 0 ? 0 : ((ringIdx + 0.5) / maxRing) * scale;
    ringNodes.forEach((id, i) => {
      const angle = (2 * Math.PI * i) / Math.max(1, ringNodes.length);
      graph.setNodeAttribute(id, "x", radius * Math.cos(angle));
      graph.setNodeAttribute(id, "y", radius * Math.sin(angle));
    });
  });
}

export function assignRadialLayout(graph: MultiGraph, scale = WORLD_SCALE): void {
  const n = graph.order;
  if (n === 0) return;

  let root = graph.nodes()[0];
  let bestDeg = -1;
  graph.forEachNode((node) => {
    const d = graph.degree(node);
    if (d > bestDeg) {
      bestDeg = d;
      root = node;
    }
  });

  const depthMap = new Map<string, number>();
  const queue: string[] = [root];
  depthMap.set(root, 0);

  let head = 0;
  while (head < queue.length) {
    const curr = queue[head++];
    const d = depthMap.get(curr)!;
    graph.forEachNeighbor(curr, (nbr) => {
      if (!depthMap.has(nbr)) {
        depthMap.set(nbr, d + 1);
        queue.push(nbr);
      }
    });
  }

  const maxReached = Array.from(depthMap.values()).reduce((m, v) => Math.max(m, v), 0);
  graph.forEachNode((node) => {
    if (!depthMap.has(node)) {
      depthMap.set(node, maxReached + 1);
    }
  });

  const rings = new Map<number, string[]>();
  for (const [node, d] of depthMap.entries()) {
    const list = rings.get(d);
    if (list) list.push(node);
    else rings.set(d, [node]);
  }

  const maxDepth = Math.max(1, ...rings.keys());
  for (const [d, list] of rings.entries()) {
    const radius = d === 0 ? 0 : (d / maxDepth) * scale;
    list.forEach((id, i) => {
      const angle = (2 * Math.PI * i) / Math.max(1, list.length);
      graph.setNodeAttribute(id, "x", radius * Math.cos(angle));
      graph.setNodeAttribute(id, "y", radius * Math.sin(angle));
    });
  }
}

/**
 * Deterministic L1 -> L2 -> L3 poset stratification with barycenter crossing minimization.
 */
export function assignPosetLayout(graph: MultiGraph, scale = WORLD_SCALE): void {
  if (graph.order === 0) return;

  const layers: Record<number, string[]> = { 1: [], 2: [], 3: [] };
  graph.forEachNode((node, attrs) => {
    const l = Number(attrs.layer ?? 2);
    if (l === 1 || l === 2 || l === 3) {
      layers[l].push(node);
    } else {
      layers[2].push(node);
    }
  });

  // Sort L1 deterministically by id/degree, then sweep L2 and L3 by neighbor barycenter
  layers[1].sort((a, b) => graph.degree(b) - graph.degree(a) || a.localeCompare(b));
  const posIndex = new Map<string, number>();
  layers[1].forEach((id, i) => posIndex.set(id, i));

  for (const l of [2, 3] as const) {
    layers[l].sort((a, b) => {
      const bary = (id: string) => {
        let sum = 0;
        let count = 0;
        graph.forEachNeighbor(id, (nbr) => {
          const p = posIndex.get(nbr);
          if (p !== undefined) {
            sum += p;
            count++;
          }
        });
        return count > 0 ? sum / count : Number.MAX_SAFE_INTEGER;
      };
      const ba = bary(a);
      const bb = bary(b);
      if (ba !== bb) return ba - bb;
      return graph.degree(b) - graph.degree(a) || a.localeCompare(b);
    });
    layers[l].forEach((id, i) => posIndex.set(id, i));
  }

  const activeLayers = ([3, 2, 1] as const).filter((l) => layers[l].length > 0);
  const yStep = activeLayers.length > 1 ? (2 * scale) / (activeLayers.length - 1) : 0;

  activeLayers.forEach((l, li) => {
    const row = layers[l];
    const y = activeLayers.length > 1 ? -scale + li * yStep : 0;
    const cols = row.length;
    row.forEach((id, ci) => {
      const x = cols > 1 ? (ci / (cols - 1) - 0.5) * 2 * scale : 0;
      graph.setNodeAttribute(id, "x", x);
      graph.setNodeAttribute(id, "y", y);
    });
  });

  rescaleWorld(graph, scale);
}

/**
 * Deterministic spectral-style layout using 2D Laplacian smoothing iterations
 * seeded from circular coordinates.
 */
export function assignSpectralLayout(graph: MultiGraph, scale = WORLD_SCALE): void {
  const n = graph.order;
  if (n === 0) return;

  circular.assign(graph, { scale });
  if (n <= 2) return;

  const nodes = graph.nodes();
  const x = new Map<string, number>();
  const y = new Map<string, number>();
  for (const id of nodes) {
    x.set(id, Number(graph.getNodeAttribute(id, "x") ?? 0));
    y.set(id, Number(graph.getNodeAttribute(id, "y") ?? 0));
  }

  for (let iter = 0; iter < 25; iter++) {
    const nextX = new Map<string, number>();
    const nextY = new Map<string, number>();
    for (const id of nodes) {
      let sx = 0;
      let sy = 0;
      let deg = 0;
      graph.forEachNeighbor(id, (nbr) => {
        sx += x.get(nbr) ?? 0;
        sy += y.get(nbr) ?? 0;
        deg++;
      });
      if (deg > 0) {
        nextX.set(id, 0.35 * (x.get(id) ?? 0) + 0.65 * (sx / deg));
        nextY.set(id, 0.35 * (y.get(id) ?? 0) + 0.65 * (sy / deg));
      } else {
        nextX.set(id, x.get(id) ?? 0);
        nextY.set(id, y.get(id) ?? 0);
      }
    }
    for (const id of nodes) {
      x.set(id, nextX.get(id)!);
      y.set(id, nextY.get(id)!);
    }
  }

  for (const id of nodes) {
    graph.setNodeAttribute(id, "x", x.get(id)!);
    graph.setNodeAttribute(id, "y", y.get(id)!);
  }
  rescaleWorld(graph, scale);
}

/**
 * Hierarchical Sugiyama/Dagre layout powered by `@dagrejs/dagre`, normalized via `rescaleWorld(300)`.
 */
export function assignDagreLayout(
  graph: MultiGraph,
  options: { rankdir?: "TB" | "LR"; nodesep?: number; ranksep?: number; scale?: number } = {},
): void {
  if (graph.order === 0) return;
  const g = new dagre.graphlib.Graph({ multigraph: true });
  g.setGraph({
    rankdir: options.rankdir ?? "TB",
    nodesep: options.nodesep ?? 36,
    ranksep: options.ranksep ?? 64,
  });
  g.setDefaultEdgeLabel(() => ({}));

  graph.forEachNode((node, attrs) => {
    const sz = Number(attrs.size ?? 8) * 2.5;
    g.setNode(node, { width: sz, height: sz });
  });

  graph.forEachEdge((edgeKey, _attrs, source, target) => {
    g.setEdge(source, target, {}, edgeKey);
  });

  dagre.layout(g);

  graph.forEachNode((node) => {
    const pos = g.node(node);
    if (pos) {
      graph.setNodeAttribute(node, "x", pos.x);
      graph.setNodeAttribute(node, "y", -pos.y);
    }
  });

  rescaleWorld(graph, options.scale ?? WORLD_SCALE);
}

/**
 * Argumentation-aware Dialectical DAG layout for L3 TheoryNets:
 * Uses generous rank/node spacing for readable multi-line claims and
 * prioritizes L3 dialectical edges (support/attack) when ranking premise → conclusion chains.
 */
export function assignDialecticalLayout(
  graph: MultiGraph,
  scale = WORLD_SCALE,
): void {
  if (graph.order === 0) return;
  const g = new dagre.graphlib.Graph({ multigraph: true, compound: false });
  g.setGraph({
    rankdir: "TB",
    nodesep: 52,
    ranksep: 92,
    edgesep: 24,
  });
  g.setDefaultEdgeLabel(() => ({}));

  // Group nodes deterministically by paradigm/cluster/layer so related claims sit together
  const sortedNodes = graph.nodes().sort((a, b) => {
    const la = Number(graph.getNodeAttribute(a, "layer") ?? 2);
    const lb = Number(graph.getNodeAttribute(b, "layer") ?? 2);
    if (la !== lb) return lb - la;
    const pa = String(graph.getNodeAttribute(a, "paradigm") ?? "");
    const pb = String(graph.getNodeAttribute(b, "paradigm") ?? "");
    if (pa !== pb) return pa.localeCompare(pb);
    return a.localeCompare(b);
  });

  for (const node of sortedNodes) {
    const attrs = graph.getNodeAttributes(node);
    const sz = Number(attrs.size ?? 8) * 3.2;
    g.setNode(node, { width: Math.max(40, sz), height: Math.max(28, sz) });
  }

  graph.forEachEdge((edgeKey, attrs, source, target) => {
    const isL3 = Number(graph.getNodeAttribute(source, "layer") ?? 2) === 3 || Number(graph.getNodeAttribute(target, "layer") ?? 2) === 3;
    g.setEdge(source, target, { weight: isL3 ? 2 : 1, minlen: attrs.isContested ? 2 : 1 }, edgeKey);
  });

  dagre.layout(g);

  graph.forEachNode((node) => {
    const pos = g.node(node);
    if (pos) {
      graph.setNodeAttribute(node, "x", pos.x);
      graph.setNodeAttribute(node, "y", -pos.y);
    }
  });

  rescaleWorld(graph, scale);
}

/**
 * Apply any deterministic non-worker layout synchronously.
 */
export function applyStaticLayout(graph: MultiGraph, layoutType: LayoutType): void {
  switch (layoutType) {
    case "dialectical":
      assignDialecticalLayout(graph, WORLD_SCALE);
      break;
    case "poset":
      assignPosetLayout(graph, WORLD_SCALE);
      break;
    case "spectral":
      assignSpectralLayout(graph, WORLD_SCALE);
      break;
    case "concentric":
      assignConcentricLayout(graph, WORLD_SCALE);
      break;
    case "radial":
      assignRadialLayout(graph, WORLD_SCALE);
      break;
    case "circular":
      assignCircularLayout(graph, WORLD_SCALE);
      break;
    case "grid":
      assignGridLayout(graph, WORLD_SCALE);
      break;
    case "dagre":
    case "antv-dagre":
      assignDagreLayout(graph, { scale: WORLD_SCALE });
      break;
    case "fa2":
    case "d3-force":
    default:
      circular.assign(graph, { scale: WORLD_SCALE });
      forceAtlas2.assign(graph, {
        iterations: 60,
        settings: { ...FA2_SETTINGS },
      });
      rescaleWorld(graph, WORLD_SCALE);
      break;
  }
}

/**
 * Manages the non-blocking `FA2Layout` Web Worker with `outputReducer` for
 * lag-free node dragging and 2500ms burst stabilization.
 */
export class FA2WorkerController {
  private worker: FA2Layout | null = null;
  private stopTimer: ReturnType<typeof setTimeout> | null = null;
  private draggedNode: string | null = null;
  private draggedPos: { x: number; y: number } | null = null;

  start(graph: MultiGraph, burstMs = FA2_BURST_MS): void {
    this.stop();
    if (graph.order <= 1) return;

    try {
      this.worker = new FA2Layout(graph, {
        settings: { ...FA2_SETTINGS },
        outputReducer: (key, attr) => {
          if (this.draggedNode === key && this.draggedPos) {
            return { ...attr, x: this.draggedPos.x, y: this.draggedPos.y };
          }
          return attr;
        },
      });
      this.worker.start();
      if (burstMs > 0) {
        this.stopTimer = setTimeout(() => {
          this.pause();
        }, burstMs);
      }
    } catch {
      // Fallback if Web Worker cannot be constructed in a test environment
      forceAtlas2.assign(graph, {
        iterations: 60,
        settings: { ...FA2_SETTINGS },
      });
    }
  }

  wake(graph: MultiGraph, burstMs = 1200): void {
    if (!this.worker) {
      this.start(graph, burstMs);
      return;
    }
    if (this.stopTimer) clearTimeout(this.stopTimer);
    if (!this.worker.isRunning()) {
      this.worker.start();
    }
    if (burstMs > 0) {
      this.stopTimer = setTimeout(() => {
        this.pause();
      }, burstMs);
    }
  }

  setDraggedNode(node: string | null, pos: { x: number; y: number } | null): void {
    this.draggedNode = node;
    this.draggedPos = pos;
  }

  pause(): void {
    if (this.stopTimer) {
      clearTimeout(this.stopTimer);
      this.stopTimer = null;
    }
    if (this.worker && this.worker.isRunning()) {
      this.worker.stop();
    }
  }

  stop(): void {
    this.pause();
    if (this.worker) {
      this.worker.kill();
      this.worker = null;
    }
    this.draggedNode = null;
    this.draggedPos = null;
  }
}
