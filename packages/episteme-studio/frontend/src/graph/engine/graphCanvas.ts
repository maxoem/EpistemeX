/**
 * Shared Sigma.js v3 WebGL Engine Core:
 * - `NODE_PROGRAMS` (4-layer circle + Chebyshev square)
 * - `EDGE_PROGRAM_CLASSES` with `withTopLayer` / `drawLast` cross-program z-ordering
 * - 4-layer color mixing & 5-state node reducer
 * - `focusNode`, `frameEndpoints`, `syncGraph`, and `attachDrag`
 */

import type MultiGraph from "graphology";
import type Sigma from "sigma";
import type { Settings } from "sigma/settings";
import {
  createEdgeArrowHeadProgram,
  createEdgeArrowProgram,
  createEdgeCompoundProgram,
} from "sigma/rendering";
import { createEdgeCurveProgram } from "@sigma/edge-curve";
import {
  CANVAS_LABEL_FONT,
  CANVAS_LABEL_SIZE,
  drawHoverCard,
  drawNodeLabel,
  type GraphPalette,
} from "./graphVisuals.ts";
import {
  NODE_TYPE_SHELL,
  NODE_TYPE_SQUARE,
  type EdgeProgramKey,
} from "./nodeReducers.ts";
import { createCircleShellProgram, SquareShellProgram } from "./squareShellProgram.ts";
import { DashedEdgeCurveProgram, DashedEdgeProgram } from "./dashedEdgeProgram.ts";

export {
  NODE_TYPE_SHELL,
  NODE_TYPE_SQUARE,
  MUTE_SCALE,
  HOVER_MUTE,
  NODE_CORE_MIX,
  NODE_TINT_MIX,
  NODE_BORDER_MIX,
  RING_HOVER_MIX,
  RING_SELECT_MIX,
  drawLast,
  computeFourLayerColors,
  mutedNode,
  softMutedNode,
  hoveredNode,
  selectedNodeState,
  neighborNodeState,
  type EdgeProgramKey,
  type FourLayerColors,
  type NodeReducerDisplayAttrs,
} from "./nodeReducers.ts";

export const NODE_PROGRAMS = {
  [NODE_TYPE_SHELL]: createCircleShellProgram(),
  [NODE_TYPE_SQUARE]: SquareShellProgram,
} as const;

const ARROW_HEAD_OPTIONS = {
  extremity: "target" as const,
  lengthToThicknessRatio: 5.5,
  widenessToThicknessRatio: 4.0,
};

const CustomEdgeArrowHeadProgram = createEdgeArrowHeadProgram(ARROW_HEAD_OPTIONS);
const CustomEdgeArrowProgram = createEdgeArrowProgram(ARROW_HEAD_OPTIONS);
const CustomEdgeCurvedArrowProgram = createEdgeCurveProgram({ arrowHead: ARROW_HEAD_OPTIONS });
const DashedEdgeArrowProgram = createEdgeCompoundProgram([DashedEdgeProgram, CustomEdgeArrowHeadProgram]);
const DashedEdgeCurvedArrowProgram = createEdgeCompoundProgram([DashedEdgeCurveProgram, CustomEdgeArrowHeadProgram]);

export const EDGE_PROGRAM_CLASSES = {
  line: CustomEdgeArrowProgram,
  curved: CustomEdgeCurvedArrowProgram,
  dashed: DashedEdgeArrowProgram,
  dashedCurved: DashedEdgeCurvedArrowProgram,
  // Top-layer duplicate registrations prevent cross-program z-fighting
  lineTop: CustomEdgeArrowProgram,
  curvedTop: CustomEdgeCurvedArrowProgram,
  dashedTop: DashedEdgeArrowProgram,
  dashedCurvedTop: DashedEdgeCurvedArrowProgram,
} as const;

export interface BuildSigmaOptionsParams {
  palette: GraphPalette;
  renderEdgeLabels?: boolean;
  minEdgeThickness?: number;
  defaultEdgeType?: EdgeProgramKey;
  minCameraRatio?: number;
  maxCameraRatio?: number;
}

export function buildSigmaOptions(opts: BuildSigmaOptionsParams): Partial<Settings> {
  const { palette } = opts;
  return {
    zIndex: true,
    allowInvalidContainer: true,
    defaultNodeType: NODE_TYPE_SHELL,
    nodeProgramClasses: NODE_PROGRAMS as never,
    edgeProgramClasses: EDGE_PROGRAM_CLASSES as never,
    defaultEdgeType: opts.defaultEdgeType ?? "line",
    enableEdgeEvents: true,
    renderEdgeLabels: opts.renderEdgeLabels ?? true,
    minEdgeThickness: opts.minEdgeThickness ?? 1,
    labelFont: CANVAS_LABEL_FONT,
    labelSize: CANVAS_LABEL_SIZE,
    labelColor: { color: palette.text },
    labelRenderedSizeThreshold: 5,
    labelDensity: 0.8,
    labelGridCellSize: 130,
    minCameraRatio: opts.minCameraRatio ?? 0.04,
    maxCameraRatio: opts.maxCameraRatio ?? 4,
    // Keep nodes, edges, and arrowheads sleek when zoomed in (avoid 2-3x bloat)
    zoomToSizeRatioFunction: (ratio: number) =>
      ratio < 1 ? Math.max(0.76, Math.pow(ratio, 0.18)) : Math.pow(ratio, 0.45),
    edgeLabelSize: CANVAS_LABEL_SIZE,
    edgeLabelColor: { color: palette.textMuted },
    edgeLabelFont: CANVAS_LABEL_FONT,
    defaultDrawNodeLabel: (ctx, data, settings) => drawNodeLabel(ctx, data, settings, palette, true),
    defaultDrawNodeHover: (ctx, data, settings) => drawHoverCard(ctx, data, settings, palette),
  };
}

/**
 * Compute the framed-graph X offset corresponding to shifting the viewport
 * center right by `rightInsetPx / 2` so targets center in the unoccluded left area.
 */
function framedOffsetForRightInset(
  sigma: Sigma,
  rightInsetPx: number,
  targetRatio: number,
): number {
  if (rightInsetPx <= 0) return 0;
  const { width, height } = sigma.getDimensions();
  if (width <= 0 || height <= 0) return 0;
  const camera = sigma.getCamera();
  const center = sigma.viewportToFramedGraph({ x: width / 2, y: height / 2 });
  const shifted = sigma.viewportToFramedGraph({
    x: width / 2 + rightInsetPx / 2,
    y: height / 2,
  });
  const scale = camera.ratio > 0 ? targetRatio / camera.ratio : 1;
  return (shifted.x - center.x) * scale;
}

/**
 * Pan the camera horizontally only when `nodeId` would be occluded by a
 * right-side floating panel of width `rightInsetPx`.
 */
export function nudgeNodeIntoView(
  sigma: Sigma,
  nodeId: string,
  rightInsetPx: number,
  paddingPx = 48,
): void {
  if (rightInsetPx <= 0) return;
  const pos = sigma.getNodeDisplayData(nodeId);
  if (!pos) return;

  const { width, height } = sigma.getDimensions();
  const safeMaxX = width - rightInsetPx - paddingPx;
  if (safeMaxX <= 80 || height <= 0) return;

  const vp = sigma.framedGraphToViewport({ x: pos.x, y: pos.y });
  if (vp.x <= safeMaxX) return;

  const deltaPx = vp.x - safeMaxX;
  const nextCenter = sigma.viewportToFramedGraph({
    x: width / 2 + deltaPx,
    y: height / 2,
  });
  void sigma.getCamera().animate(
    { x: nextCenter.x, y: nextCenter.y },
    { duration: 220 },
  );
}

/**
 * Smoothly center the camera around `nodeId` (accounting for `rightInsetPx`
 * so it centers in the unoccluded viewport) without changing zoom level.
 * Note: `sigma.getNodeDisplayData` already returns framed graph coordinates.
 */
export function centerNode(
  sigma: Sigma,
  nodeId: string,
  rightInsetPx = 0,
): void {
  const pos = sigma.getNodeDisplayData(nodeId);
  if (!pos) return;
  const camera = sigma.getCamera();
  const insetOffset = framedOffsetForRightInset(sigma, rightInsetPx, camera.ratio);
  void camera.animate(
    {
      x: pos.x + insetOffset,
      y: pos.y,
    },
    { duration: 250 },
  );
}

/**
 * Smoothly focus a single node using framed graph coordinates from
 * `sigma.getNodeDisplayData`.
 */
export function focusNode(
  sigma: Sigma,
  nodeId: string,
  maxRatio = 0.45,
  rightInsetPx = 0,
): void {
  const pos = sigma.getNodeDisplayData(nodeId);
  if (!pos) return;
  const camera = sigma.getCamera();
  const targetRatio = Math.min(camera.ratio, maxRatio);
  const insetOffset = framedOffsetForRightInset(sigma, rightInsetPx, targetRatio);
  void camera.animate(
    {
      x: pos.x + insetOffset,
      y: pos.y,
      ratio: targetRatio,
    },
    { duration: 300 },
  );
}

/**
 * Smoothly frame two endpoint nodes (`ratio = min(0.6, max(0.12, span * 1.3))`)
 * for bidirectional inspector-to-canvas pinning.
 */
export function frameEndpoints(
  sigma: Sigma,
  sourceId: string,
  targetId: string,
  rightInsetPx = 0,
): void {
  const sPos = sigma.getNodeDisplayData(sourceId);
  const tPos = sigma.getNodeDisplayData(targetId);
  if (!sPos && !tPos) return;
  if (!sPos) {
    focusNode(sigma, targetId, 0.45, rightInsetPx);
    return;
  }
  if (!tPos) {
    focusNode(sigma, sourceId, 0.45, rightInsetPx);
    return;
  }

  const cx = (sPos.x + tPos.x) / 2;
  const cy = (sPos.y + tPos.y) / 2;
  const span = Math.hypot(tPos.x - sPos.x, tPos.y - sPos.y);
  const ratio = Math.min(0.6, Math.max(0.12, span * 1.3));
  const insetOffset = framedOffsetForRightInset(sigma, rightInsetPx, ratio);

  void sigma.getCamera().animate({ x: cx + insetOffset, y: cy, ratio }, { duration: 300 });
}

export interface SyncNodeEntry {
  id: string;
  attributes: Record<string, unknown>;
}

export interface SyncEdgeEntry {
  id: string;
  source: string;
  target: string;
  attributes: Record<string, unknown>;
}

/**
 * In-place graphology diffing (`dropNode`, `replaceNodeAttributes`, `addNode`,
 * `dropEdge`, `replaceEdgeAttributes`, `addEdgeWithKey`) preserving GPU buffers,
 * camera state, and existing coordinates.
 */
export function syncGraph(
  graph: MultiGraph,
  nextNodes: SyncNodeEntry[],
  nextEdges: SyncEdgeEntry[],
): void {
  const nextNodeIds = new Set(nextNodes.map((n) => n.id));
  const nextEdgeIds = new Set(nextEdges.map((e) => e.id));

  for (const existingEdge of graph.edges()) {
    if (!nextEdgeIds.has(existingEdge)) {
      graph.dropEdge(existingEdge);
    }
  }
  for (const existingNode of graph.nodes()) {
    if (!nextNodeIds.has(existingNode)) {
      graph.dropNode(existingNode);
    }
  }

  for (const node of nextNodes) {
    if (graph.hasNode(node.id)) {
      const prev = graph.getNodeAttributes(node.id);
      const merged = {
        ...node.attributes,
        x: node.attributes.x ?? prev.x ?? 0,
        y: node.attributes.y ?? prev.y ?? 0,
      };
      graph.replaceNodeAttributes(node.id, merged);
    } else {
      graph.addNode(node.id, {
        x: 0,
        y: 0,
        ...node.attributes,
      });
    }
  }

  for (const edge of nextEdges) {
    if (!graph.hasNode(edge.source) || !graph.hasNode(edge.target)) continue;
    if (graph.hasEdge(edge.id)) {
      graph.replaceEdgeAttributes(edge.id, edge.attributes);
    } else {
      graph.addEdgeWithKey(edge.id, edge.source, edge.target, edge.attributes);
    }
  }
}

export interface AttachDragCallbacks {
  onDragStart?: (nodeId: string, pos: { x: number; y: number }) => void;
  onDragMove?: (nodeId: string, pos: { x: number; y: number }) => void;
  onDragEnd?: (nodeId: string, pos: { x: number; y: number }) => void;
}

/**
 * Attach thresholded node dragging (`>= 4px` pointer movement) with `setCustomBBox`
 * freeze so the camera does not jump while dragging near viewport edges.
 */
export function attachDrag(
  sigma: Sigma,
  graph: MultiGraph,
  callbacks: AttachDragCallbacks = {},
): () => void {
  let draggedNode: string | null = null;
  let isDragging = false;
  let downClient: { x: number; y: number } | null = null;

  const onDownNode = (e: { node: string; event: { original: MouseEvent | TouchEvent } }) => {
    draggedNode = e.node;
    isDragging = false;
    const orig = e.event.original;
    const pt = "touches" in orig && orig.touches[0] ? orig.touches[0] : (orig as MouseEvent);
    downClient = { x: pt.clientX, y: pt.clientY };
  };

  const onMoveBody = (e: { x: number; y: number; event: { original: MouseEvent | TouchEvent }; preventSigmaDefault: () => void }) => {
    if (!draggedNode || !graph.hasNode(draggedNode)) return;
    const orig = e.event.original;
    const pt = "touches" in orig && orig.touches[0] ? orig.touches[0] : (orig as MouseEvent);

    if (!isDragging && downClient) {
      const dist = Math.hypot(pt.clientX - downClient.x, pt.clientY - downClient.y);
      if (dist < 4) return;
      isDragging = true;
      sigma.setCustomBBox(sigma.getBBox());
      const startPos = sigma.viewportToGraph({ x: e.x, y: e.y });
      callbacks.onDragStart?.(draggedNode, startPos);
    }

    if (!isDragging) return;
    e.preventSigmaDefault();
    const pos = sigma.viewportToGraph({ x: e.x, y: e.y });
    graph.setNodeAttribute(draggedNode, "x", pos.x);
    graph.setNodeAttribute(draggedNode, "y", pos.y);
    callbacks.onDragMove?.(draggedNode, pos);
  };

  const onUp = () => {
    if (draggedNode && isDragging && graph.hasNode(draggedNode)) {
      const pos = {
        x: Number(graph.getNodeAttribute(draggedNode, "x") ?? 0),
        y: Number(graph.getNodeAttribute(draggedNode, "y") ?? 0),
      };
      sigma.setCustomBBox(null);
      callbacks.onDragEnd?.(draggedNode, pos);
    }
    draggedNode = null;
    isDragging = false;
    downClient = null;
  };

  sigma.on("downNode", onDownNode as never);
  sigma.getMouseCaptor().on("mousemovebody", onMoveBody as never);
  sigma.getMouseCaptor().on("mouseup", onUp);

  return () => {
    sigma.off("downNode", onDownNode as never);
    sigma.getMouseCaptor().off("mousemovebody", onMoveBody as never);
    sigma.getMouseCaptor().off("mouseup", onUp);
  };
}

/**
 * Resize an overlay 2D canvas (capped at `dpr <= 2`) only when dimensions change
 * and return its scaled 2D context.
 */
export function syncOverlayCanvas(
  canvas: HTMLCanvasElement,
  width: number,
  height: number,
  maxDpr = 2,
): CanvasRenderingContext2D | null {
  if (width <= 0 || height <= 0) return null;
  const rawDpr = typeof window !== "undefined" ? window.devicePixelRatio || 1 : 1;
  const dpr = Math.min(rawDpr, maxDpr);
  const targetW = Math.round(width * dpr);
  const targetH = Math.round(height * dpr);
  if (canvas.width !== targetW || canvas.height !== targetH) {
    canvas.width = targetW;
    canvas.height = targetH;
  }
  const ctx = canvas.getContext("2d");
  if (ctx) {
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  return ctx;
}

/**
 * Zero a canvas's dimensions so WebKit/Safari immediately frees its backing store
 * instead of waiting for garbage collection.
 */
export function releaseOverlayCanvas(canvas: HTMLCanvasElement | null | undefined): void {
  if (!canvas) return;
  if (canvas.width !== 0) canvas.width = 0;
  if (canvas.height !== 0) canvas.height = 0;
}

/**
 * Kill a Sigma instance and explicitly zero all canvas backing stores inside its
 * container so WebGL/2D IOSurface buffers are released promptly in Safari.
 */
export function killSigmaAndReleaseCanvases(sigma: Sigma, container: HTMLElement | null): void {
  const canvases = container ? Array.from(container.querySelectorAll("canvas")) : [];
  sigma.kill();
  for (const canvas of canvases) {
    releaseOverlayCanvas(canvas);
  }
}
