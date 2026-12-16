import React, {useCallback, useEffect, useMemo, useState} from "react";
import {useRunsStore} from "../store/runsStore";
import {useThemeStore} from "../store/themeStore";
import {useGraphSettingsStore} from "../store/graphSettingsStore";
import {useDiffStore} from "../store/diffStore";
import {useViewOverlayStore} from "../store/viewOverlayStore";
import {useMetricsStore} from "../store/metricsStore";
import {useEngineSchema} from "../store/engineSettingsStore";
import {StudioEdge, StudioNode} from "../api/types";
import {AlertCircle, Check, Database, HardDrive, Loader2,} from "lucide-react";
import {UnmappedPredicatesPanel} from "../panels/UnmappedPredicatesPanel";
import {NodeInspectorPanel} from "../panels/NodeInspectorPanel";
import {MetricsDrawer} from "../panels/MetricsDrawer";
import {NodeContextMenu} from "./NodeContextMenu";
import {EdgeContextMenu} from "./EdgeContextMenu";
import {EdgeInspectorModal} from "../panels/EdgeInspectorModal";
import {EdgeInspectorPanel} from "../panels/EdgeInspectorPanel";
import {GraphCanvasHud, LayoutType} from "./GraphCanvasHud";
import {ConfigDiffDrawer} from "../panels/ConfigDiffDrawer";
import {PolarityInversionModal} from "../panels/PolarityInversionModal";
import {ViewOverlayDrawer} from "../panels/ViewOverlayDrawer";
import {ResizablePanel} from "../panels/ResizablePanel";
import {exportGraphImage, exportGraphToGexf, exportGraphToGraphML, exportGraphToJson,} from "./exportUtils";
import {CanvasScrubIsland} from "./CanvasScrubIsland";
import {
  buildIterationSnapshots,
  buildStageSnapshots,
  type ScrubberAxis,
} from "./progressionModel";

// Modular Domain Hooks & Pure Styling Pipeline
import {useGraphData} from "./hooks/useGraphData";
import {useGraphFiltering} from "./hooks/useGraphFiltering";
import {DungWorldview, useSigmaInstance} from "./hooks/useSigmaInstance";
import {computeNodeStyle} from "./styling/nodeStyling";
import {computeEdgeStyle} from "./styling/edgeStyling";
import {EdgeStyleContext, NodeStyleContext} from "./styling/types";

import type {GraphSearchParams} from "../router/searchParams";

interface GraphCanvasProps {
  onNavigateToCypher?: () => void;
  initialSearch?: GraphSearchParams;
  onUrlSync?: (next: GraphSearchParams) => void;
}

const VALID_WORLDVIEWS = new Set<DungWorldview>(["raw", "grounded", "preferred", "stable"]);

export const GraphCanvas: React.FC<GraphCanvasProps> = ({
  onNavigateToCypher,
  initialSearch,
  onUrlSync,
}) => {
  // Global Store Subscriptions
  const {
    selectedRunId,
    selectedRunDetail,
    setSearchableNodes,
    focusedNodeId,
    setFocusedNodeId,
  } = useRunsStore();

  const [activeAxis, setActiveAxis] = useState<ScrubberAxis>("stages");
  const [activeStageIdx, setActiveStageIdx] = useState(0);
  const [activeIterationIdx, setActiveIterationIdx] = useState(0);
  const [isProgressionPlaying, setIsProgressionPlaying] = useState(false);
  const { theme } = useThemeStore();
  const isDark = theme !== "light";
  const { settings: graphSettings } = useGraphSettingsStore();

  const {
    isDiffActive,
    diffData,
    scrubMode,
    activeFilter,
  } = useDiffStore();

  const {
    activeMask,
    activeOverlay,
    setActiveOverlay,
    isDrawerOpen: isViewOverlayDrawerOpen,
    openDrawer: openViewOverlayDrawer,
    closeDrawer: closeViewOverlayDrawer,
  } = useViewOverlayStore();

  const {
    activeMetricResult,
    instances: metricInstances,
    stylingVersion,
    scaleMode,
    isDrawerOpen: isMetricsDrawerOpen,
    openDrawer: openMetricsDrawer,
    closeDrawer: closeMetricsDrawer,
    clearMetricResult,
  } = useMetricsStore();

  // Engine Schema dynamic domain resolution
  const {
    getPolarity,
    getPartition,
    getNodeDefinition,
    getRelationDefinition,
  } = useEngineSchema();

  // Local UI State
  const [notification, setNotification] = useState<string | null>(null);
  const [showUnmapped, setShowUnmapped] = useState(false);
  const [selectedNode, setSelectedNode] = useState<StudioNode | null>(null);
  const [selectedEdge, setSelectedEdge] = useState<StudioEdge | null>(null);

  // Layer visibility toggles (D-20: L1 defaults to off on cardinality grounds)
  const initialLayers = initialSearch?.layer
    ? new Set(initialSearch.layer.split(",").map((s) => s.trim()))
    : null;
  const [showL1, setShowL1] = useState(initialLayers ? initialLayers.has("1") : false);
  const [showL2, setShowL2] = useState(initialLayers ? initialLayers.has("2") : true);
  const [showL3, setShowL3] = useState(initialLayers ? initialLayers.has("3") : true);

  // Graph layout, Dung worldview, pinning, and controls
  const [layoutType, setLayoutType] = useState<LayoutType>("fa2");
  const [worldview, setWorldview] = useState<DungWorldview>(
    initialSearch?.worldview && VALID_WORLDVIEWS.has(initialSearch.worldview as DungWorldview)
      ? (initialSearch.worldview as DungWorldview)
      : "raw",
  );
  const [pinnedEdge, setPinnedEdge] = useState<{ id: string; source: string; target: string } | null>(null);
  const [hoveredPinEdge, setHoveredPinEdge] = useState<{ id: string; source: string; target: string } | null>(null);
  const [searchTerm, setSearchTerm] = useState("");

  // Context menus and inspectors
  const [nodeContextMenu, setNodeContextMenu] = useState<{
    node: StudioNode;
    x: number;
    y: number;
  } | null>(null);

  const [edgeContextMenu, setEdgeContextMenu] = useState<{
    edge: StudioEdge;
    x: number;
    y: number;
  } | null>(null);

  const [inspectedEdge, setInspectedEdge] = useState<StudioEdge | null>(null);

  // 1. Data Layer: Graph Data loading, expansion & fallback
  const {
    graphData,
    isLoading,
    isExpanding,
    neo4jError,
    loadGraph,
    handleExpandNode,
    dataSource,
    isNeo4j,
  } = useGraphData({ onNotify: setNotification });

  // Contextual progression axes (Stages P1..P8 and Refinement/QBAF Iter 0..N)
  const stageSnapshots = useMemo(
    () =>
      buildStageSnapshots(graphData, selectedRunDetail, {
        showL1,
        showL2,
        showL3,
      }),
    [graphData, selectedRunDetail, showL1, showL2, showL3],
  );

  const iterationSnapshots = useMemo(
    () =>
      buildIterationSnapshots(graphData, selectedRunDetail, {
        forceCompute: activeOverlay?.kind === "gradual_strength",
      }),
    [graphData, selectedRunDetail, activeOverlay?.kind],
  );

  // Reset indices to full/converged state when run or snapshot counts change
  useEffect(() => {
    setActiveStageIdx(Math.max(0, stageSnapshots.length - 1));
    setIsProgressionPlaying(false);
  }, [selectedRunId, stageSnapshots.length]);

  useEffect(() => {
    setActiveIterationIdx(Math.max(0, iterationSnapshots.length - 1));
    setIsProgressionPlaying(false);
  }, [selectedRunId, iterationSnapshots.length]);

  // Auto-focus Diff axis when entering diff mode, or Stages when exiting
  useEffect(() => {
    if (isDiffActive) {
      setActiveAxis("diff");
      setIsProgressionPlaying(false);
    } else if (activeAxis === "diff") {
      setActiveAxis(stageSnapshots.length > 1 ? "stages" : "iterations");
    }
  }, [isDiffActive, activeAxis, stageSnapshots.length]);

  const effectiveAxis: ScrubberAxis | null = useMemo(() => {
    if (activeAxis === "diff" && isDiffActive) return "diff";
    if (activeAxis === "iterations" && iterationSnapshots.length > 1) return "iterations";
    if (activeAxis === "stages" && stageSnapshots.length > 1) return "stages";
    if (stageSnapshots.length > 1) return "stages";
    if (iterationSnapshots.length > 1) return "iterations";
    if (isDiffActive) return "diff";
    return null;
  }, [activeAxis, isDiffActive, stageSnapshots.length, iterationSnapshots.length]);

  const activeStageSnapshot =
    effectiveAxis === "stages" && stageSnapshots.length > 1
      ? stageSnapshots[Math.min(activeStageIdx, stageSnapshots.length - 1)] ?? null
      : null;

  const activeIterationSnapshot =
    effectiveAxis === "iterations" && iterationSnapshots.length > 1
      ? iterationSnapshots[Math.min(activeIterationIdx, iterationSnapshots.length - 1)] ?? null
      : null;

  // 2. Filter Layer: Pure multi-layer, subgraph mask, diff & search filtering
  const { filteredNodes, filteredEdges } = useGraphFiltering({
    graphData,
    showL1,
    showL2,
    showL3,
    activeMask,
    searchTerm,
    isDiffActive,
    diffData,
    scrubMode,
    activeFilter,
    getPolarity,
    getPartition,
    activeStageNodeIds: activeStageSnapshot?.includedNodeIds ?? null,
    activeStageEdgeIds: activeStageSnapshot?.includedEdgeIds ?? null,
  });

  // Type aggregates for HUD & lens dropdowns
  const nodeTypesInGraph = useMemo(() => {
    if (!graphData) return [];
    return Array.from(new Set(graphData.nodes.map((n) => n.type))).sort();
  }, [graphData]);

  const edgeTypesInGraph = useMemo(() => {
    if (!graphData) return [];
    return Array.from(new Set(graphData.edges.map((e) => e.type))).sort();
  }, [graphData]);

  // 3. Styling Layer: Pure functions consuming domain contexts
  // Decoupled from idle cards and drawer UI state via stylingVersion
  const activeCompletedMetricInstances = useMemo(() => {
    return metricInstances.filter(
      (inst) => inst.status === "completed" && inst.result && inst.styling?.enabled !== false
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stylingVersion]);

  const nodeStyleCtx = useMemo<NodeStyleContext>(
    () => ({
      isDark,
      activeOverlay,
      activeMetricResult,
      metricInstances: activeCompletedMetricInstances,
      scaleMode,
      isDiffActive,
      diffData,
      graphSettings,
      getPartition,
      getNodeDefinition,
      activeIterationSnapshot,
    }),
    [
      isDark,
      activeOverlay,
      activeMetricResult,
      activeCompletedMetricInstances,
      scaleMode,
      isDiffActive,
      diffData,
      graphSettings,
      getPartition,
      getNodeDefinition,
      activeIterationSnapshot,
    ]
  );

  const edgeStyleCtx = useMemo<EdgeStyleContext>(
    () => ({
      isDark,
      activeOverlay,
      activeMetricResult,
      metricInstances: activeCompletedMetricInstances,
      isDiffActive,
      diffData,
      graphSettings,
      getPolarity,
      getRelationDefinition,
    }),
    [
      isDark,
      activeOverlay,
      activeMetricResult,
      activeCompletedMetricInstances,
      isDiffActive,
      diffData,
      graphSettings,
      getPolarity,
      getRelationDefinition,
    ]
  );

  const getNodeStyle = useCallback(
    (node: StudioNode) => computeNodeStyle(node, nodeStyleCtx),
    [nodeStyleCtx]
  );

  const getEdgeStyle = useCallback(
    (edge: StudioEdge) => computeEdgeStyle(edge, edgeStyleCtx),
    [edgeStyleCtx]
  );

  // Compute Dung worldview node membership (raw vs. grounded/preferred/stable)
  const { worldviewNodeIds, worldviewCounts } = useMemo(() => {
    if (!graphData) {
      return { worldviewNodeIds: null, worldviewCounts: undefined };
    }
    const allIds = new Set<string>();
    const groundedIds = new Set<string>();
    const preferredIds = new Set<string>();
    const stableIds = new Set<string>();

    for (const n of graphData.nodes) {
      allIds.add(n.id);
      const tau = n.qbaf_tau ?? n.confidence ?? 0.5;
      const isAdmissible = n.props?.is_admissible !== false && !n.props?.is_retired;
      if (isAdmissible && tau >= 0.65 && n.decision_tier !== "system2") {
        groundedIds.add(n.id);
      }
      if (isAdmissible && tau >= 0.5) {
        preferredIds.add(n.id);
      }
      if (isAdmissible && tau >= 0.55 && !n.is_out_of_ontology) {
        stableIds.add(n.id);
      }
    }

    const activeSet =
      worldview === "grounded"
        ? groundedIds
        : worldview === "preferred"
          ? preferredIds
          : worldview === "stable"
            ? stableIds
            : null;

    return {
      worldviewNodeIds: activeSet,
      worldviewCounts: {
        raw: allIds.size,
        grounded: groundedIds.size,
        preferred: preferredIds.size,
        stable: stableIds.size,
      },
    };
  }, [graphData, worldview]);

  const activePin = hoveredPinEdge || pinnedEdge;

  // 4. Canvas Engine Layer: Sigma.js v3 WebGL lifecycle, 4-layer nodes, hulls & reducers
  const {
    containerRef,
    sigmaRef,
    graphRef,
    isGraphReadyRef,
    handleZoomIn,
    handleZoomOut,
    handleFitView,
    handleFitCenter,
    centerElement,
    frameEdgeEndpoints,
    resetPositions,
  } = useSigmaInstance({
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
    pinnedEdgeId: activePin?.id ?? null,
    pinnedNodeIds: activePin ? [activePin.source, activePin.target] : null,
    onNodeClick: (node) => {
      setSelectedNode(node);
      setSelectedEdge(null);
      setPinnedEdge(null);
      setShowUnmapped(false);
      setNodeContextMenu(null);
      setEdgeContextMenu(null);
    },
    onEdgeClick: (edge) => {
      setSelectedEdge(edge);
      setSelectedNode(null);
      setPinnedEdge({ id: edge.id, source: edge.source, target: edge.target });
      setShowUnmapped(false);
      setNodeContextMenu(null);
      setEdgeContextMenu(null);
    },
    onNodeDblClick: (nodeId) => {
      if (dataSource === "neo4j") {
        handleExpandNode(nodeId);
      }
    },
    onNodeContextMenu: (node, x, y) => {
      setNodeContextMenu({ node, x, y });
      setEdgeContextMenu(null);
    },
    onEdgeContextMenu: (edge, x, y) => {
      setEdgeContextMenu({ edge, x, y });
      setNodeContextMenu(null);
    },
    onCanvasClick: () => {
      setSelectedNode(null);
      setSelectedEdge(null);
      setPinnedEdge(null);
      setHoveredPinEdge(null);
      setNodeContextMenu(null);
      setEdgeContextMenu(null);
    },
  });

  const [floatingInspectorWidth, setFloatingInspectorWidth] = useState(384);
  const isDockedDrawerOpen = isMetricsDrawerOpen || isViewOverlayDrawerOpen;
  const isFloatingInspectorOpen = Boolean(
    (selectedNode || selectedEdge) && graphData && !isDockedDrawerOpen,
  );
  const floatingInsetPx = isFloatingInspectorOpen ? floatingInspectorWidth + 12 : 0;

  useEffect(() => {
    if (!selectedNode || !isFloatingInspectorOpen) return;
    const rafId = requestAnimationFrame(() => {
      centerElement(selectedNode.id, floatingInspectorWidth + 12);
    });
    return () => cancelAnimationFrame(rafId);
  }, [selectedNode, isFloatingInspectorOpen, floatingInspectorWidth, centerElement]);

  // Sync searchable nodes to global header search
  useEffect(() => {
    if (graphData?.nodes) {
      setSearchableNodes(graphData.nodes);
    }
  }, [graphData?.nodes, setSearchableNodes]);

  // Handle URL-first node/edge deep-linking & global search focus
  useEffect(() => {
    if (!graphData) return;
    const targetNodeId = focusedNodeId || initialSearch?.node;
    if (targetNodeId) {
      const target = graphData.nodes.find((n) => n.id === targetNodeId);
      if (target) {
        setSelectedNode(target);
        setSelectedEdge(null);
        if (isGraphReadyRef.current) {
          centerElement(target.id, floatingInspectorWidth + 12);
        }
      }
      if (focusedNodeId) {
        setFocusedNodeId(null);
      }
      return;
    }
    if (initialSearch?.edge) {
      const targetEdge = graphData.edges.find((e) => e.id === initialSearch.edge);
      if (targetEdge) {
        setSelectedEdge(targetEdge);
        setSelectedNode(null);
      }
    }
  }, [focusedNodeId, initialSearch?.node, initialSearch?.edge, graphData, setFocusedNodeId, centerElement, isGraphReadyRef]);

  useEffect(() => {
    if (!onUrlSync) return;
    const layers = [showL1 ? "1" : null, showL2 ? "2" : null, showL3 ? "3" : null]
      .filter(Boolean)
      .join(",");
    onUrlSync({
      node: selectedNode?.id,
      edge: selectedEdge?.id,
      worldview: worldview === "raw" ? undefined : worldview,
      layer: layers !== "2,3" ? layers : undefined,
    });
  }, [selectedNode?.id, selectedEdge?.id, worldview, showL1, showL2, showL3, onUrlSync]);

  // Auto-dismiss notification toast
  useEffect(() => {
    if (!notification) return;
    const t = setTimeout(() => setNotification(null), 3500);
    return () => clearTimeout(t);
  }, [notification]);

  // Export handlers
  const handleExportFormat = useCallback(
    async (format: "json" | "graphml" | "gexf" | "png" | "svg") => {
      if (!graphData) {
        setNotification("No active graph data to export.");
        return;
      }
      try {
        if (format === "json") {
          exportGraphToJson(graphData, selectedRunId);
          setNotification("Exported raw graph topology to JSON.");
        } else if (format === "graphml") {
          exportGraphToGraphML(graphData, selectedRunId);
          setNotification("Exported scientific GraphML topology.");
        } else if (format === "gexf") {
          exportGraphToGexf(graphData, selectedRunId);
          setNotification("Exported GEXF network model.");
        } else if (format === "png" || format === "svg") {
          await exportGraphImage(graphRef.current, sigmaRef.current, containerRef.current, format, selectedRunId, isDark);
          setNotification(`Exported high-resolution ${format.toUpperCase()} render.`);
        }
      } catch (err: any) {
        setNotification(`Export failed: ${err.message || err}`);
      }
    },
    [graphData, selectedRunId, graphRef, sigmaRef, containerRef, isDark]
  );

  useEffect(() => {
    const handleExport = (e: Event) => {
      const format = (e as CustomEvent).detail?.format ?? "json";
      handleExportFormat(format);
    };
    window.addEventListener("episteme-export-graph", handleExport);
    return () => window.removeEventListener("episteme-export-graph", handleExport);
  }, [handleExportFormat]);

  const handleLayoutChange = useCallback(
    (newLayout: LayoutType) => {
      resetPositions();
      setLayoutType(newLayout);
    },
    [resetPositions]
  );

  const handleClearMetric = useCallback(() => {
    if (
      activeMetricResult &&
      activeOverlay?.id === `metric-overlay-${activeMetricResult.execution_id}`
    ) {
      setActiveOverlay(null);
    }
    clearMetricResult();
  }, [activeMetricResult, activeOverlay, clearMetricResult, setActiveOverlay]);

  const handleToggleMetricsDrawer = useCallback(() => {
    if (isMetricsDrawerOpen) {
      closeMetricsDrawer();
    } else {
      closeViewOverlayDrawer();
      openMetricsDrawer(selectedNode ? "single_node" : "global", undefined, selectedNode?.id);
    }
  }, [isMetricsDrawerOpen, closeMetricsDrawer, closeViewOverlayDrawer, openMetricsDrawer, selectedNode]);

  const handleToggleViewOverlayDrawer = useCallback(() => {
    if (isViewOverlayDrawerOpen) {
      closeViewOverlayDrawer();
    } else {
      closeMetricsDrawer();
      openViewOverlayDrawer();
    }
  }, [isViewOverlayDrawerOpen, closeViewOverlayDrawer, closeMetricsDrawer, openViewOverlayDrawer]);

  return (
    <div className="flex-1 flex h-full bg-app-bg overflow-hidden relative">
      {/* Interactive Canvas Container */}
      <div
        style={{ "--graph-floating-inset": `${floatingInsetPx}px` } as React.CSSProperties}
        className={`flex-1 bg-app-surface relative overflow-hidden flex flex-col ${
          isDockedDrawerOpen || (showUnmapped && !isFloatingInspectorOpen)
            ? "u-canvas-chrome-docked"
            : ""
        }`}
      >
        <ConfigDiffDrawer />

        {/* Floating Canvas HUD: Layout, Viewport, Layers, Overlay & Metrics */}
        <GraphCanvasHud
          layoutType={layoutType}
          onLayoutChange={handleLayoutChange}
          searchTerm={searchTerm}
          onSearchChange={setSearchTerm}
          onZoomIn={handleZoomIn}
          onZoomOut={handleZoomOut}
          onFitView={handleFitView}
          onFitCenter={handleFitCenter}
          onRefresh={loadGraph}
          isLoading={isLoading}
          isExpanding={isExpanding}
          showL1={showL1}
          showL2={showL2}
          showL3={showL3}
          layerCounts={graphData?.layer_counts}
          onToggleL1={() => setShowL1(!showL1)}
          onToggleL2={() => setShowL2(!showL2)}
          onToggleL3={() => setShowL3(!showL3)}
          onResetLayers={() => {
            setShowL1(false);
            setShowL2(true);
            setShowL3(true);
          }}
          onShowAllLayers={() => {
            setShowL1(true);
            setShowL2(true);
            setShowL3(true);
          }}
          runId={selectedRunId}
          graphVersion={graphData?.graph_version}
          activeOverlay={activeOverlay}
          onOverlayChange={setActiveOverlay}
          nodeTypesInGraph={nodeTypesInGraph}
          edgeTypesInGraph={edgeTypesInGraph}
          onNavigateToCypher={onNavigateToCypher}
          isViewOverlayDrawerOpen={isViewOverlayDrawerOpen}
          onToggleViewOverlayDrawer={handleToggleViewOverlayDrawer}
          isMetricsDrawerOpen={isMetricsDrawerOpen}
          activeMetricResult={activeMetricResult}
          activeMetricInstancesCount={metricInstances.filter((i) => i.status === "completed").length}
          onToggleMetricsDrawer={handleToggleMetricsDrawer}
          onClearMetric={handleClearMetric}
          worldview={worldview}
          onWorldviewChange={setWorldview}
          worldviewCounts={worldviewCounts}
          nodeCount={filteredNodes.length}
          edgeCount={filteredEdges.length}
          unmappedCount={graphData?.unmapped_predicates ? Object.keys(graphData.unmapped_predicates).length : 0}
          showUnmapped={showUnmapped}
          onToggleUnmapped={() => {
            setShowUnmapped((v) => !v);
            if (!showUnmapped) setSelectedNode(null);
          }}
          dataSource={dataSource}
        />

        {/* Notification Toast */}
        {notification && (
          <div
            style={isFloatingInspectorOpen ? { right: `${floatingInsetPx + 12}px` } : undefined}
            className="absolute top-14 right-3 z-30 flex items-center gap-1.5 px-3 py-1.5 bg-emerald-500/20 text-emerald-600 dark:text-emerald-300 border border-emerald-500/40 rounded shadow-lg text-fine backdrop-blur-xs transition-[right] duration-200"
          >
            <Check className="w-3.5 h-3.5" />
            <span>{notification}</span>
          </div>
        )}

        {/* Canvas Display & Empty States */}
        {!isNeo4j && !selectedRunId ? (
          <div className="flex-1 flex flex-col items-center justify-center text-xs text-app-muted space-y-3 p-6 text-center">
            <HardDrive className="w-8 h-8 text-app-muted/50 mb-1" />
            <div className="font-semibold text-app-heading">No Pipeline Run Selected</div>
            <p className="max-w-md">
              Select a run from the left panel to visualize its immutable artifact graph snapshot, or connect Neo4j in the Cypher Console for live cross-run exploration.
            </p>
            {onNavigateToCypher && (
              <button
                onClick={onNavigateToCypher}
                className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-medium text-xs transition-colors shadow-xs cursor-pointer flex items-center gap-1.5"
              >
                <Database className="w-3.5 h-3.5" />
                Connect Neo4j in Cypher Console
              </button>
            )}
          </div>
        ) : isLoading ? (
          <div className="flex-1 flex flex-col items-center justify-center text-xs text-app-muted space-y-2">
            <Loader2 className="w-6 h-6 animate-spin text-blue-500 dark:text-blue-400" />
            <div>
              {dataSource === "neo4j"
                ? "Querying live graph projection from Neo4j..."
                : "Materializing graph projection from artifacts..."}
            </div>
          </div>
        ) : neo4jError && dataSource === "neo4j" ? (
          <div className="flex-1 flex flex-col items-center justify-center text-xs text-red-500 dark:text-red-400 space-y-2 p-6 text-center">
            <AlertCircle className="w-6 h-6 mb-1" />
            <div className="font-semibold text-app-heading">Failed to load graph from Neo4j</div>
            <p className="max-w-md text-xs">{neo4jError}</p>
            <div className="flex gap-2 mt-2">
              <button
                onClick={loadGraph}
                className="px-3 py-1 bg-app-surface text-app-heading rounded border border-app-border hover:bg-app-subtle cursor-pointer"
              >
                Retry Query
              </button>
              {onNavigateToCypher && (
                <button
                  onClick={onNavigateToCypher}
                  className="px-3 py-1 bg-emerald-600 text-white rounded hover:bg-emerald-500 cursor-pointer"
                >
                  Reconfigure in Cypher Console
                </button>
              )}
            </div>
          </div>
        ) : filteredNodes.length === 0 && graphData ? (
          <div className="flex-1 flex flex-col items-center justify-center text-xs text-app-muted space-y-2">
            <div>No nodes match the current layer filters or search term.</div>
            <button
              onClick={() => {
                setShowL1(true);
                setShowL2(true);
                setShowL3(true);
                setSearchTerm("");
              }}
              className="px-3 py-1 bg-blue-600/20 text-blue-500 dark:text-blue-400 rounded border border-blue-500/30 hover:bg-blue-600/30 cursor-pointer"
            >
              Reset Layer Filters
            </button>
          </div>
        ) : (
          <div ref={containerRef} className="w-full h-full relative cursor-grab active:cursor-grabbing" />
        )}

        {/* Canvas-Integrated .u-scrub-island Epistemic Progression & Diff Scrubber */}
        <CanvasScrubIsland
          activeAxis={effectiveAxis ?? "stages"}
          onChangeAxis={(axis) => {
            setIsProgressionPlaying(false);
            setActiveAxis(axis);
          }}
          stageSnapshots={stageSnapshots}
          activeStageIndex={activeStageIdx}
          onChangeStageIndex={(idx) => setActiveStageIdx(idx)}
          iterationSnapshots={iterationSnapshots}
          activeIterationIndex={activeIterationIdx}
          onChangeIterationIndex={(idx) => setActiveIterationIdx(idx)}
          isPlaying={isProgressionPlaying}
          onTogglePlay={() => {
            if (!isProgressionPlaying) {
              if (effectiveAxis === "stages" && activeStageIdx >= stageSnapshots.length - 1) {
                setActiveStageIdx(0);
              } else if (
                effectiveAxis === "iterations" &&
                activeIterationIdx >= iterationSnapshots.length - 1
              ) {
                setActiveIterationIdx(0);
              }
            }
            setIsProgressionPlaying((p) => !p);
          }}
          onResetFull={() => {
            setIsProgressionPlaying(false);
            if (effectiveAxis === "stages" && stageSnapshots.length > 0) {
              setActiveStageIdx(stageSnapshots.length - 1);
            } else if (effectiveAxis === "iterations" && iterationSnapshots.length > 0) {
              setActiveIterationIdx(iterationSnapshots.length - 1);
            }
          }}
          isRunRunning={selectedRunDetail?.status === "running"}
        />

        {/* Floating Right Node Inspector Panel (overlays canvas without resizing it) */}
        {selectedNode && graphData && !isMetricsDrawerOpen && !isViewOverlayDrawerOpen && (
          <ResizablePanel
            floating
            storageKey="episteme.panel-nodeinspector-width"
            onWidthChange={setFloatingInspectorWidth}
          >
            <NodeInspectorPanel
              node={selectedNode}
              runId={dataSource === "artifacts" ? selectedRunId : null}
              allNodes={graphData.nodes}
              edges={graphData.edges}
              activeOverlay={activeOverlay}
              isNeo4j={dataSource === "neo4j"}
              onExpand={handleExpandNode}
              onCalculateMetrics={(n) => openMetricsDrawer("single_node", undefined, n.id)}
              onClose={() => setSelectedNode(null)}
              onSelectNode={(nodeId) => {
                const target = graphData.nodes.find((n) => n.id === nodeId);
                if (target) setSelectedNode(target);
              }}
              onHoverEdge={(edge) => {
                setHoveredPinEdge(edge ? { id: edge.id, source: edge.source, target: edge.target } : null);
              }}
              onPinEdge={(edge) => {
                setPinnedEdge({ id: edge.id, source: edge.source, target: edge.target });
                frameEdgeEndpoints(edge.source, edge.target, floatingInsetPx);
              }}
              onNotify={setNotification}
            />
          </ResizablePanel>
        )}

        {/* Floating Right Edge Inspector Panel (overlays canvas without resizing it) */}
        {selectedEdge && graphData && !isMetricsDrawerOpen && !isViewOverlayDrawerOpen && (
          <ResizablePanel
            floating
            storageKey="episteme.panel-edgeinspector-width"
            onWidthChange={setFloatingInspectorWidth}
          >
            <EdgeInspectorPanel
              edge={selectedEdge}
              allNodes={graphData.nodes}
              allEdges={graphData.edges}
              activeMetricResult={activeMetricResult}
              onClose={() => setSelectedEdge(null)}
              onSelectNode={(nodeId) => {
                const target = graphData.nodes.find((n) => n.id === nodeId);
                if (target) {
                  setSelectedEdge(null);
                  setSelectedNode(target);
                }
              }}
              onFrameEdge={() => {
                frameEdgeEndpoints(selectedEdge.source, selectedEdge.target, floatingInsetPx);
              }}
              onNotify={setNotification}
            />
          </ResizablePanel>
        )}
      </div>

      {/* Docked Right Metrics Panel */}
      {isMetricsDrawerOpen && (
        <ResizablePanel storageKey="episteme.panel-metrics-width">
          <MetricsDrawer
            selectedNode={selectedNode}
            onSelectNode={(nodeId) => {
              const target = graphData?.nodes.find((n) => n.id === nodeId);
              if (target) setSelectedNode(target);
            }}
            dataSource={dataSource}
            runId={selectedRunId}
            graphVersion={graphData?.graph_version}
            nodeTypesInGraph={nodeTypesInGraph}
            edgeTypesInGraph={edgeTypesInGraph}
          />
        </ResizablePanel>
      )}

      {/* Docked Right Views & Overlays Panel */}
      {isViewOverlayDrawerOpen && !isMetricsDrawerOpen && (
        <ResizablePanel storageKey="episteme.panel-viewoverlay-width">
          <ViewOverlayDrawer
            graphData={graphData}
            runId={dataSource === "artifacts" ? selectedRunId : null}
            graphVersion={graphData?.graph_version}
            dataSource={dataSource}
            nodeTypesInGraph={nodeTypesInGraph}
            edgeTypesInGraph={edgeTypesInGraph}
            onNavigateToCypher={onNavigateToCypher}
            onClose={closeViewOverlayDrawer}
          />
        </ResizablePanel>
      )}

      {/* Docked Right Unmapped Predicates Panel */}
      {showUnmapped && !selectedNode && !selectedEdge && !isMetricsDrawerOpen && !isViewOverlayDrawerOpen && (
        <ResizablePanel storageKey="episteme.panel-unmapped-width">
          <UnmappedPredicatesPanel graphView={graphData} />
        </ResizablePanel>
      )}

      {/* Node Context Menu */}
      {nodeContextMenu && (
        <NodeContextMenu
          node={nodeContextMenu.node}
          x={nodeContextMenu.x}
          y={nodeContextMenu.y}
          onExpand={(nodeId) => {
            if (dataSource === "neo4j") {
              handleExpandNode(nodeId);
            } else {
              setNotification("Neighborhood expansion requires live Neo4j store.");
            }
          }}
          onCalculateMetrics={(node) => {
            setSelectedNode(node);
            setSelectedEdge(null);
            openMetricsDrawer("single_node", undefined, node.id);
          }}
          onInspect={(node) => {
            setSelectedNode(node);
            setSelectedEdge(null);
            setShowUnmapped(false);
          }}
          onClose={() => setNodeContextMenu(null)}
          onNotify={setNotification}
        />
      )}

      {/* Edge Context Menu */}
      {edgeContextMenu && (
        <EdgeContextMenu
          edge={edgeContextMenu.edge}
          x={edgeContextMenu.x}
          y={edgeContextMenu.y}
          onInspect={(edge) => {
            setSelectedEdge(edge);
            setSelectedNode(null);
            setShowUnmapped(false);
          }}
          onFilterPath={(edge) => {
            const src = graphData?.nodes.find((n) => n.id === edge.source);
            if (src) setSelectedNode(src);
            setNotification(`Focusing path around edge: ${edge.source} → ${edge.target}`);
          }}
          onClose={() => setEdgeContextMenu(null)}
          onNotify={setNotification}
        />
      )}

      {/* Edge Inspector Modal */}
      {inspectedEdge && graphData && (
        <EdgeInspectorModal
          edge={inspectedEdge}
          allNodes={graphData.nodes}
          onClose={() => setInspectedEdge(null)}
          onSelectNode={(nodeId) => {
            const target = graphData.nodes.find((n) => n.id === nodeId);
            if (target) setSelectedNode(target);
            setInspectedEdge(null);
          }}
          onNotify={setNotification}
        />
      )}

      {/* Polarity Inversion Modal */}
      <PolarityInversionModal
        onFocusEndpoints={(sourceId) => {
          const target = graphData?.nodes.find((n) => n.id === sourceId);
          if (target) {
            setSelectedNode(target);
            if (isGraphReadyRef.current) {
              centerElement(target.id, floatingInspectorWidth + 12);
            }
          }
        }}
      />
    </div>
  );
};
