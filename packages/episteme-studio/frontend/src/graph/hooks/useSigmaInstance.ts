/**
 * React hook managing the Sigma.js v3 WebGL instance, synchronized 2D world grid
 * and convex hull canvases, FA2 Web Worker, 4-layer nodes, and 5-state reducers.
 */

import { useCallback, useEffect, useRef } from "react";
import MultiGraph from "graphology";
import Sigma from "sigma";
import type { EdgeDisplayData, NodeDisplayData } from "sigma/types";
import type { GraphView, MetricResult, Overlay, StudioEdge, StudioNode } from "../../api/types";
import type { GraphSettings } from "../../store/graphSettingsStore";
import { resolveEntityColor } from "../../palette";
import type { ComputedNodeStyle } from "../styling/nodeStyling";
import type { ComputedEdgeStyle } from "../styling/edgeStyling";
import {
  attachDrag,
  buildSigmaOptions,
  centerNode,
  computeFourLayerColors,
  drawLast,
  focusNode,
  frameEndpoints,
  hoveredNode,
  killSigmaAndReleaseCanvases,
  mutedNode,
  neighborNodeState,
  NODE_TYPE_SHELL,
  NODE_TYPE_SQUARE,
  nudgeNodeIntoView,
  releaseOverlayCanvas,
  selectedNodeState,
  softMutedNode,
  syncGraph,
  syncOverlayCanvas,
  type FourLayerColors,
} from "../engine/graphCanvas";
import {
  drawClusterHulls,
  drawWorldGrid,
  lerpColor,
  refreshPalette,
  type ClusterHullSpec,
  type EpistemeNodeDisplayData,
  type GraphPalette,
} from "../engine/graphVisuals";
import { applyStaticLayout, FA2WorkerController, type LayoutType } from "../engine/layouts";
import { layOutParallelEdges } from "../engine/parallelEdges";

export type DungWorldview = "raw" | "grounded" | "preferred" | "stable";

export interface UseSigmaInstanceParams {
  graphData: GraphView | null;
  filteredNodes: StudioNode[];
  filteredEdges: StudioEdge[];
  getNodeStyle: (node: StudioNode) => ComputedNodeStyle;
  getEdgeStyle: (edge: StudioEdge) => ComputedEdgeStyle;
  layoutType: LayoutType;
  graphSettings: GraphSettings;
  isDark: boolean;
  selectedRunId: string | null;
  selectedNode: StudioNode | null;
  selectedEdge: StudioEdge | null;
  activeMetricResult: MetricResult | null;
  activeOverlay: Overlay | null;
  worldview: DungWorldview;
  worldviewNodeIds?: Set<string> | null;
  pinnedEdgeId?: string | null;
  pinnedNodeIds?: [string, string] | null;
  runtimeTypeColors?: Record<string, string>;
  onNodeClick: (node: StudioNode) => void;
  onEdgeClick: (edge: StudioEdge) => void;
  onNodeDblClick?: (nodeId: string) => void;
  onNodeContextMenu: (node: StudioNode, x: number, y: number) => void;
  onEdgeContextMenu: (edge: StudioEdge, x: number, y: number) => void;
  onCanvasClick: () => void;
}

const HULL_PALETTE = [
  "#2563eb",
  "#059669",
  "#d97706",
  "#7c3aed",
  "#0891b2",
  "#dc2626",
  "#4f46e5",
  "#0d9488",
  "#ea580c",
  "#9333ea",
];

export function useSigmaInstance({
  graphData,
  filteredNodes,
  filteredEdges,
  getNodeStyle,
  getEdgeStyle,
  layoutType,
  graphSettings,
  isDark,
  selectedRunId,
  selectedNode,
  selectedEdge,
  activeMetricResult,
  activeOverlay,
  worldview,
  worldviewNodeIds,
  pinnedEdgeId,
  pinnedNodeIds,
  runtimeTypeColors,
  onNodeClick,
  onEdgeClick,
  onNodeDblClick,
  onNodeContextMenu,
  onEdgeContextMenu,
  onCanvasClick,
}: UseSigmaInstanceParams) {
  const containerRef = useRef<HTMLDivElement>(null);
  const sigmaRef = useRef<Sigma | null>(null);
  const graphRef = useRef<MultiGraph>(new MultiGraph({ multi: true, allowSelfLoops: true }));
  const isGraphReadyRef = useRef(false);
  const fa2Ref = useRef<FA2WorkerController>(new FA2WorkerController());
  const gridCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const hullCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const hoveredNodeIdRef = useRef<string | null>(null);
  const paletteRef = useRef<GraphPalette>(refreshPalette(isDark));
  const nodePositionsRef = useRef<Map<string, { x: number; y: number }>>(new Map());
  const prevRunIdRef = useRef<string | null>(selectedRunId);
  const prevGraphDataRef = useRef<GraphView | null>(null);
  const pendingRunFitRef = useRef<boolean>(false);

  // Keep latest callbacks/state in refs for Sigma event listeners and reducers
  const nodesByIdRef = useRef<Map<string, StudioNode>>(new Map());
  const edgesByIdRef = useRef<Map<string, StudioEdge>>(new Map());
  const selectedNodeRef = useRef<StudioNode | null>(selectedNode);
  const selectedEdgeRef = useRef<StudioEdge | null>(selectedEdge);
  const pinnedEdgeIdRef = useRef<string | null | undefined>(pinnedEdgeId);
  const pinnedNodeIdsRef = useRef<[string, string] | null | undefined>(pinnedNodeIds);
  const worldviewRef = useRef<DungWorldview>(worldview);
  const worldviewNodeIdsRef = useRef<Set<string> | null | undefined>(worldviewNodeIds);
  const activeOverlayRef = useRef<Overlay | null>(activeOverlay);
  const activeMetricRef = useRef<MetricResult | null>(activeMetricResult);
  const showEdgeLabelsRef = useRef<boolean>(graphSettings.showEdgeLabels);
  const callbacksRef = useRef({
    onNodeClick,
    onEdgeClick,
    onNodeDblClick,
    onNodeContextMenu,
    onEdgeContextMenu,
    onCanvasClick,
  });

  selectedNodeRef.current = selectedNode;
  selectedEdgeRef.current = selectedEdge;
  pinnedEdgeIdRef.current = pinnedEdgeId;
  pinnedNodeIdsRef.current = pinnedNodeIds;
  worldviewRef.current = worldview;
  worldviewNodeIdsRef.current = worldviewNodeIds;
  activeOverlayRef.current = activeOverlay;
  activeMetricRef.current = activeMetricResult;
  showEdgeLabelsRef.current = graphSettings.showEdgeLabels;
  callbacksRef.current = {
    onNodeClick,
    onEdgeClick,
    onNodeDblClick,
    onNodeContextMenu,
    onEdgeContextMenu,
    onCanvasClick,
  };

  const renderOverlays = useCallback(() => {
    const sigma = sigmaRef.current;
    const container = containerRef.current;
    if (!sigma || !container) return;

    const width = container.clientWidth;
    const height = container.clientHeight;
    if (width === 0 || height === 0) return;

    const palette = paletteRef.current;

    // 1. Background world coordinate grid
    const gridCanvas = gridCanvasRef.current;
    if (gridCanvas) {
      const gCtx = syncOverlayCanvas(gridCanvas, width, height);
      if (gCtx) {
        drawWorldGrid(
          gCtx,
          width,
          height,
          (coords) => sigma.graphToViewport(coords),
          palette.inkRgb,
        );
      }
    }

    // 2. Synchronized 2D convex hull overlay (Leiden communities or Tenability clusters)
    const hullCanvas = hullCanvasRef.current;
    if (hullCanvas) {
      const overlay = activeOverlayRef.current;
      const metric = activeMetricRef.current;
      const showLeiden =
        overlay?.kind === "leiden" ||
        metric?.metric_id?.toLowerCase().includes("leiden");
      const showTenability =
        overlay?.kind === "tenability" ||
        metric?.metric_id?.toLowerCase().includes("tenability");

      if (!showLeiden && !showTenability) {
        // Free the full-viewport backing store whenever no hull overlay is active
        releaseOverlayCanvas(hullCanvas);
      } else {
        const hCtx = syncOverlayCanvas(hullCanvas, width, height);
        if (hCtx) {
          hCtx.clearRect(0, 0, width, height);
          const buckets = new Map<string, { points: { x: number; y: number }[]; label: string }>();
          const graph = graphRef.current;
          graph.forEachNode((nodeId, attrs) => {
            const studioNode = nodesByIdRef.current.get(nodeId);
            const clusterKey = showLeiden
              ? (overlay?.node_values?.[nodeId] !== undefined
                  ? String(overlay.node_values[nodeId])
                  : studioNode?.props?.leiden_community !== undefined
                    ? String(studioNode.props.leiden_community)
                    : undefined)
              : studioNode?.tenability?.cluster_id ||
                (studioNode?.props?.cluster_id ? String(studioNode.props.cluster_id) : undefined);

            if (!clusterKey) return;
            const vp = sigma.graphToViewport({
              x: Number(attrs.x ?? 0),
              y: Number(attrs.y ?? 0),
            });
            const existing = buckets.get(clusterKey);
            if (existing) {
              existing.points.push(vp);
            } else {
              buckets.set(clusterKey, {
                points: [vp],
                label: showLeiden ? `Community ${clusterKey}` : `Cluster ${clusterKey}`,
              });
            }
          });

          const specs: ClusterHullSpec[] = [];
          let idx = 0;
          for (const [id, b] of buckets.entries()) {
            if (b.points.length >= 2) {
              specs.push({
                id,
                label: b.label,
                color: HULL_PALETTE[idx % HULL_PALETTE.length],
                points: b.points,
              });
              idx++;
            }
          }
          drawClusterHulls(hCtx, specs, palette.isDark);
        }
      }
    }
  }, []);

  // Initialize Sigma instance once on mount
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const gridCanvas = document.createElement("canvas");
    gridCanvas.style.cssText =
      "position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:0;";
    const hullCanvas = document.createElement("canvas");
    hullCanvas.style.cssText =
      "position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:2;";

    container.appendChild(gridCanvas);
    container.appendChild(hullCanvas);
    gridCanvasRef.current = gridCanvas;
    hullCanvasRef.current = hullCanvas;

    const palette = refreshPalette(isDark);
    paletteRef.current = palette;

    const sigma = new Sigma(graphRef.current, container, {
      ...buildSigmaOptions({ palette }),
      defaultDrawNodeLabel: (ctx, data, settings) =>
        drawNodeLabelAdapter(ctx, data, settings, paletteRef.current, true, sigmaRef.current?.getCamera().ratio),
      defaultDrawNodeHover: (ctx, data, settings) =>
        drawHoverAdapter(ctx, data, settings, paletteRef.current, sigmaRef.current?.getCamera().ratio),
      nodeReducer: (node, data) => {
        const res = { ...data } as NodeDisplayData & EpistemeNodeDisplayData & FourLayerColors & {
          baseSize?: number;
          typeColor?: string;
          baseLabel?: string;
        };
        const baseSize = Number(res.baseSize ?? res.size ?? 6);
        const typeColor = String(res.typeColor || res.color || "#6366f1");
        const baseLabel = String(res.baseLabel ?? res.label ?? node);
        const pal = paletteRef.current;

        const selNode = selectedNodeRef.current;
        const selEdge = selectedEdgeRef.current;
        const hov = hoveredNodeIdRef.current;
        const pinnedIds = pinnedNodeIdsRef.current;
        const wv = worldviewRef.current;
        const wvIds = worldviewNodeIdsRef.current;

        // Dung worldview dimming when not in raw mode
        if (wv !== "raw" && wvIds && !wvIds.has(node)) {
          return {
            ...res,
            ...mutedNode(baseSize, pal),
          };
        }

        const activeFocusId = hov || selNode?.id || null;
        const isPinnedEndpoint = Boolean(pinnedIds && (pinnedIds[0] === node || pinnedIds[1] === node));
        const isSelectedEdgeEndpoint = Boolean(
          selEdge && (selEdge.source === node || selEdge.target === node),
        );

        if (hov === node) {
          return {
            ...res,
            ...hoveredNode(baseSize, typeColor, baseLabel, pal),
          };
        }

        if (selNode?.id === node || isPinnedEndpoint) {
          return {
            ...res,
            ...selectedNodeState(baseSize, typeColor, baseLabel, pal),
          };
        }

        if (isSelectedEdgeEndpoint) {
          return {
            ...res,
            ...neighborNodeState(baseSize, 1),
            label: baseLabel,
            forceLabel: true,
          };
        }

        if (activeFocusId && graphRef.current.hasNode(activeFocusId)) {
          if (graphRef.current.areNeighbors(activeFocusId, node)) {
            return {
              ...res,
              ...neighborNodeState(baseSize, 0.76),
              label: baseLabel,
            };
          }
          // Soft-mute during hover to prevent flicker; full mute during click selection
          if (hov && !selNode) {
            return {
              ...res,
              ...softMutedNode(
                baseSize,
                {
                  color: res.color,
                  shellColor: res.shellColor || res.color,
                  borderColor: res.borderColor || pal.nodeBorder,
                  ringColor: res.ringColor || "rgba(0,0,0,0)",
                },
                pal,
              ),
            };
          }
          return {
            ...res,
            ...mutedNode(baseSize, pal),
          };
        }

        return res;
      },
      edgeReducer: (edge, data) => {
        const res = { ...data } as EdgeDisplayData & {
          baseType?: string;
          baseLabel?: string;
          isContested?: boolean;
          baseColor?: string;
          dashed?: boolean;
        };
        const pal = paletteRef.current;
        const selNode = selectedNodeRef.current;
        const selEdge = selectedEdgeRef.current;
        const hov = hoveredNodeIdRef.current;
        const pinnedEdge = pinnedEdgeIdRef.current;
        const wv = worldviewRef.current;
        const wvIds = worldviewNodeIdsRef.current;

        const baseType = String(res.baseType || res.type || "line");
        const baseLabel = String(res.baseLabel ?? res.label ?? "");
        res.type = baseType;
        // Hide edge labels at rest to avoid clutter; 1-hop focus reveals them below
        res.label = showEdgeLabelsRef.current ? baseLabel : "";

        if (selEdge?.id === edge || pinnedEdge === edge) {
          res.type = drawLast(baseType);
          res.color = res.isContested ? pal.edgeContestFocus : pal.edgeFocus;
          res.size = Math.max(Number(res.size || 1.5) * 1.5, 2.5);
          res.label = baseLabel;
          res.forceLabel = true;
          res.zIndex = 5;
          return res;
        }

        const [src, tgt] = graphRef.current.extremities(edge);
        if (wv !== "raw" && wvIds && (!wvIds.has(src) || !wvIds.has(tgt))) {
          res.color = pal.edgeDim;
          res.label = "";
          res.zIndex = 0;
          return res;
        }

        const focusId = hov || selNode?.id;
        if (focusId) {
          if (src === focusId || tgt === focusId) {
            res.type = drawLast(baseType);
            res.color = res.isContested ? pal.edgeContestFocus : res.color;
            res.size = Math.max(Number(res.size || 1.5), res.dashed ? 1.8 : 2.2);
            // Suppress edge label on very short edges (<64px) so it doesn't collide with node pills
            let showShortLabel = true;
            const sigmaInst = sigmaRef.current;
            if (sigmaInst && graphRef.current.hasNode(src) && graphRef.current.hasNode(tgt)) {
              const sAttr = graphRef.current.getNodeAttributes(src);
              const tAttr = graphRef.current.getNodeAttributes(tgt);
              const sVp = sigmaInst.graphToViewport({ x: Number(sAttr.x ?? 0), y: Number(sAttr.y ?? 0) });
              const tVp = sigmaInst.graphToViewport({ x: Number(tAttr.x ?? 0), y: Number(tAttr.y ?? 0) });
              if (Math.hypot(tVp.x - sVp.x, tVp.y - sVp.y) < 64) {
                showShortLabel = false;
              }
            }
            res.label = showShortLabel ? baseLabel : "";
            res.forceLabel = showShortLabel;
            res.zIndex = 4;
            return res;
          }
          res.color = pal.edgeDim;
          res.label = "";
          res.zIndex = 0;
          return res;
        }

        if (res.isContested) {
          res.type = drawLast(baseType);
          res.zIndex = 3;
        }
        return res;
      },
    });

    sigmaRef.current = sigma;
    isGraphReadyRef.current = true;

    const detachDrag = attachDrag(sigma, graphRef.current, {
      onDragStart: (nodeId, pos) => {
        fa2Ref.current.setDraggedNode(nodeId, pos);
        if (layoutType === "fa2" || layoutType === "d3-force") {
          fa2Ref.current.wake(graphRef.current, 1200);
        }
      },
      onDragMove: (nodeId, pos) => {
        fa2Ref.current.setDraggedNode(nodeId, pos);
      },
      onDragEnd: () => {
        fa2Ref.current.setDraggedNode(null, null);
      },
    });

    sigma.on("afterRender", renderOverlays);
    sigma.on("enterNode", ({ node }) => {
      hoveredNodeIdRef.current = node;
      container.style.cursor = "pointer";
      sigma.refresh();
    });
    sigma.on("leaveNode", () => {
      hoveredNodeIdRef.current = null;
      container.style.cursor = "default";
      sigma.refresh();
    });
    sigma.on("clickNode", ({ node }) => {
      const studioNode = nodesByIdRef.current.get(node);
      if (studioNode) callbacksRef.current.onNodeClick(studioNode);
    });
    sigma.on("doubleClickNode", ({ node, event }) => {
      event.preventSigmaDefault();
      callbacksRef.current.onNodeDblClick?.(node);
    });
    sigma.on("rightClickNode", ({ node, event }) => {
      event.preventSigmaDefault();
      const studioNode = nodesByIdRef.current.get(node);
      const orig = event.original as MouseEvent;
      if (studioNode) {
        callbacksRef.current.onNodeContextMenu(studioNode, orig.clientX, orig.clientY);
      }
    });
    sigma.on("clickEdge", ({ edge }) => {
      const studioEdge = edgesByIdRef.current.get(edge);
      if (studioEdge) callbacksRef.current.onEdgeClick(studioEdge);
    });
    sigma.on("rightClickEdge", ({ edge, event }) => {
      event.preventSigmaDefault();
      const studioEdge = edgesByIdRef.current.get(edge);
      const orig = event.original as MouseEvent;
      if (studioEdge) {
        callbacksRef.current.onEdgeContextMenu(studioEdge, orig.clientX, orig.clientY);
      }
    });
    sigma.on("clickStage", () => {
      callbacksRef.current.onCanvasClick();
    });

    return () => {
      isGraphReadyRef.current = false;
      detachDrag();
      fa2Ref.current.stop();
      killSigmaAndReleaseCanvases(sigma, container);
      sigmaRef.current = null;
      gridCanvasRef.current = null;
      hullCanvasRef.current = null;
      gridCanvas.remove();
      hullCanvas.remove();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Refresh theme palette when `isDark` changes
  useEffect(() => {
    const palette = refreshPalette(isDark);
    paletteRef.current = palette;
    const sigma = sigmaRef.current;
    if (sigma) {
      sigma.setSetting("labelColor", { color: palette.text });
      sigma.setSetting("edgeLabelColor", { color: palette.textMuted });
      sigma.setSetting(
        "defaultDrawNodeLabel",
        (ctx, data, settings) => drawNodeLabelAdapter(ctx, data, settings, palette, true, sigma.getCamera().ratio),
      );
      sigma.setSetting(
        "defaultDrawNodeHover",
        (ctx, data, settings) => drawHoverAdapter(ctx, data, settings, palette, sigma.getCamera().ratio),
      );
      sigma.refresh();
    }
  }, [isDark]);

  // Sync filtered nodes & edges into Graphology MultiGraph
  useEffect(() => {
    const graph = graphRef.current;
    const sigma = sigmaRef.current;
    if (!sigma) return;

    const palette = paletteRef.current;
    const nextNodesById = new Map<string, StudioNode>();
    const nextEdgesById = new Map<string, StudioEdge>();

    const prevNodeCount = graph.order;
    if (selectedRunId !== prevRunIdRef.current) {
      prevRunIdRef.current = selectedRunId;
      pendingRunFitRef.current = true;
      nodePositionsRef.current.clear();
    } else {
      // Cache current node positions so stage scrubbing preserves layout coordinates
      graph.forEachNode((nid, attrs) => {
        if (typeof attrs.x === "number" && typeof attrs.y === "number") {
          nodePositionsRef.current.set(nid, { x: attrs.x, y: attrs.y });
        }
      });
    }

    const syncNodes = filteredNodes.map((node) => {
      nextNodesById.set(node.id, node);
      const computed = getNodeStyle(node);
      const typeColor = resolveEntityColor(node.type, runtimeTypeColors);

      // Map status ring (10%) from explicit style overrides, conformal/verification/tenability/ontology/retired flags
      let ringColor = "rgba(0,0,0,0)";
      if (computed.stroke && computed.lineWidth >= 3) {
        ringColor = computed.stroke;
      } else if (node.props?.is_retired) {
        ringColor = palette.danger;
      } else if (node.is_out_of_ontology || !node.resolved) {
        ringColor = palette.contest;
      } else if (node.decision_tier === "system2" || (node.conformal_set_size ?? 1) > 1) {
        ringColor = palette.warn;
      } else if (node.decision_tier === "system1" || node.decision_tier === "adjudicated") {
        ringColor = palette.ok;
      } else if (computed.stroke && computed.lineWidth >= 2.5) {
        ringColor = computed.stroke;
      }

      // Grounding / tau_0 shell tint modulation
      const tau0 = node.base_score ?? node.confidence ?? 0.6;
      const fourLayer = computeFourLayerColors(typeColor, palette, ringColor);
      const modulatedShell = lerpColor(fourLayer.shellColor, typeColor, Math.max(0, Math.min(0.28, tau0 * 0.25)));

      const deg = node.degree ?? 1;
      const baseSize = Math.max(
        6.5,
        Math.min(18, (7.5 + Math.min(10, Math.sqrt(deg) * 2.2)) * (graphSettings.nodeSizeMultiplier || 1)),
      );
      const isIterOrOverride = computed.lineWidth >= 3;
      const resolvedSize = isIterOrOverride
        ? Math.max(7, Math.min(20, computed.size * 0.55))
        : baseSize;
      const isSquare = Boolean(node.synthetic || node.type === "UNDERCUTS" || node.layer === 1);
      const cachedPos = nodePositionsRef.current.get(node.id);

      const fullClaim =
        String(
          node.props?.text ||
            node.props?.statement ||
            node.props?.claim_text ||
            node.props?.argument_statement ||
            node.props?.claim ||
            node.props?.proposition ||
            node.label ||
            node.id,
        );

      return {
        id: node.id,
        attributes: {
          ...(cachedPos ? { x: cachedPos.x, y: cachedPos.y } : {}),
          label: computed.labelText || node.label || node.id,
          baseLabel: computed.labelText || node.label || node.id,
          fullLabel: fullClaim,
          size: resolvedSize,
          baseSize: resolvedSize,
          type: isSquare ? NODE_TYPE_SQUARE : NODE_TYPE_SHELL,
          typeColor,
          color: activeOverlay || isIterOrOverride ? computed.fill : fourLayer.color,
          shellColor: isIterOrOverride ? computed.fill : modulatedShell,
          borderColor:
            node.partition === "B"
              ? lerpColor(fourLayer.borderColor, palette.ok, 0.35)
              : node.partition === "A"
                ? lerpColor(fourLayer.borderColor, palette.warn, 0.25)
                : fourLayer.borderColor,
          ringColor: fourLayer.ringColor,
          layer: node.layer,
          zIndex: 1,
        },
      };
    });

    const syncEdges = filteredEdges.map((edge) => {
      nextEdgesById.set(edge.id, edge);
      const computed = getEdgeStyle(edge);
      const isDashed = Boolean(computed.lineDash && computed.lineDash.length > 0);
      const isContested =
        edge.polarity === -1 ||
        edge.type === "CONTRADICTS" ||
        edge.type === "INHIBITS" ||
        edge.type.includes("UNDERCUT") ||
        edge.type.includes("ATTACK");

      const label = computed.labelText || edge.type;

      return {
        id: edge.id,
        source: edge.source,
        target: edge.target,
        attributes: {
          label,
          baseLabel: label,
          edgeType: edge.type,
          size: Math.max(0.8, computed.lineWidth * (graphSettings.edgeThicknessMultiplier || 1)),
          color: computed.stroke,
          baseColor: computed.stroke,
          dashed: isDashed,
          dashLength: computed.lineDash?.[0] ?? 5,
          dashGap: computed.lineDash?.[1] ?? 4,
          inferred: Boolean(edge.props?.inferred),
          isContested,
          zIndex: isContested ? 2 : 1,
        },
      };
    });

    nodesByIdRef.current = nextNodesById;
    edgesByIdRef.current = nextEdgesById;

    syncGraph(graph, syncNodes, syncEdges);
    layOutParallelEdges(graph);

    // Run layout and zoom out to fit the whole graph on initial load or run switch
    const isRunGraphArrival = pendingRunFitRef.current && graphData !== prevGraphDataRef.current;
    if (graph.order > 0 && (prevNodeCount === 0 || isRunGraphArrival)) {
      pendingRunFitRef.current = false;
      prevGraphDataRef.current = graphData;
      applyStaticLayout(graph, layoutType);
      if (layoutType === "fa2" || layoutType === "d3-force") {
        fa2Ref.current.start(graph);
      }
      sigma.refresh();
      void sigma.getCamera().animate({ x: 0.5, y: 0.5, ratio: 1.15 }, { duration: 250 });
    } else {
      sigma.refresh();
    }
  }, [
    selectedRunId,
    graphData,
    filteredNodes,
    filteredEdges,
    getNodeStyle,
    getEdgeStyle,
    graphSettings,
    activeOverlay,
    runtimeTypeColors,
    layoutType,
  ]);

  // Re-run layout when `layoutType` changes
  useEffect(() => {
    const graph = graphRef.current;
    const sigma = sigmaRef.current;
    if (!sigma || graph.order === 0) return;

    fa2Ref.current.stop();
    applyStaticLayout(graph, layoutType);
    if (layoutType === "fa2" || layoutType === "d3-force") {
      fa2Ref.current.start(graph);
    }
    sigma.refresh();
    void sigma.getCamera().animate({ x: 0.5, y: 0.5, ratio: 1.15 }, { duration: 300 });
  }, [layoutType]);

  // Refresh reducer states when selection / pinning / worldview changes
  useEffect(() => {
    sigmaRef.current?.refresh();
  }, [selectedNode, selectedEdge, pinnedEdgeId, pinnedNodeIds, worldview, worldviewNodeIds]);

  // Bidirectional pinning: smoothly frame pinned endpoints when pinnedNodeIds changes
  useEffect(() => {
    const sigma = sigmaRef.current;
    if (!sigma || !pinnedNodeIds) return;
    frameEndpoints(sigma, pinnedNodeIds[0], pinnedNodeIds[1]);
  }, [pinnedNodeIds]);

  const handleZoomIn = useCallback(() => {
    void sigmaRef.current?.getCamera().animatedZoom({ duration: 200 });
  }, []);

  const handleZoomOut = useCallback(() => {
    void sigmaRef.current?.getCamera().animatedUnzoom({ duration: 200 });
  }, []);

  const handleFitView = useCallback(() => {
    void sigmaRef.current?.getCamera().animatedReset({ duration: 250 });
  }, []);

  const handleFitCenter = useCallback(() => {
    void sigmaRef.current?.getCamera().animate({ x: 0.5, y: 0.5, ratio: 1 }, { duration: 250 });
  }, []);

  const focusElement = useCallback((nodeId: string, rightInsetPx = 0) => {
    if (sigmaRef.current) {
      focusNode(sigmaRef.current, nodeId, 0.45, rightInsetPx);
    }
  }, []);

  const centerElement = useCallback((nodeId: string, rightInsetPx = 0) => {
    if (sigmaRef.current) {
      centerNode(sigmaRef.current, nodeId, rightInsetPx);
    }
  }, []);

  const nudgeElementIntoView = useCallback((nodeId: string, rightInsetPx: number) => {
    if (sigmaRef.current) {
      nudgeNodeIntoView(sigmaRef.current, nodeId, rightInsetPx);
    }
  }, []);

  const frameEdgeEndpoints = useCallback((sourceId: string, targetId: string, rightInsetPx = 0) => {
    if (sigmaRef.current) {
      frameEndpoints(sigmaRef.current, sourceId, targetId, rightInsetPx);
    }
  }, []);

  const resetPositions = useCallback(() => {
    fa2Ref.current.stop();
    if (graphRef.current.order > 0) {
      applyStaticLayout(graphRef.current, layoutType);
      sigmaRef.current?.refresh();
    }
  }, [layoutType]);

  return {
    containerRef,
    sigmaRef,
    graphRef,
    hullCanvasRef,
    isGraphReadyRef,
    handleZoomIn,
    handleZoomOut,
    handleFitView,
    handleFitCenter,
    focusElement,
    centerElement,
    nudgeElementIntoView,
    frameEdgeEndpoints,
    resetPositions,
  };
}

// Local adapters to keep TypeScript strictness satisfied when calling setSetting
import { drawHoverCard, drawNodeLabel } from "../engine/graphVisuals";

function drawNodeLabelAdapter(
  ctx: CanvasRenderingContext2D,
  data: Partial<EpistemeNodeDisplayData>,
  settings: any,
  palette: GraphPalette,
  defer: boolean,
  cameraRatio?: number,
) {
  drawNodeLabel(ctx, data, settings, palette, defer, cameraRatio);
}

function drawHoverAdapter(
  ctx: CanvasRenderingContext2D,
  data: Partial<EpistemeNodeDisplayData>,
  settings: any,
  palette: GraphPalette,
  cameraRatio?: number,
) {
  drawHoverCard(ctx, data, settings, palette, cameraRatio);
}
