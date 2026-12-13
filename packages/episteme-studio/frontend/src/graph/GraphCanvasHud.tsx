import React, { useEffect, useRef, useState } from "react";
import {
  Activity,
  AlertCircle,
  GitFork,
  Info,
  Layers,
  Loader2,
  Maximize2,
  MoreHorizontal,
  Orbit,
  RefreshCw,
  RotateCcw,
  Search,
  Sliders,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { Overlay } from "../api/types";
import { useViewOverlayStore } from "../store/viewOverlayStore";
import { Button, IconButton } from "../ui/Button";
import { Input } from "../ui/Field";
import type { LayoutType } from "./engine/layouts";
import type { DungWorldview } from "./hooks/useSigmaInstance";

export type { LayoutType };

const LAYOUT_OPTIONS: Array<{ value: LayoutType; label: string; hint: string }> = [
  { value: "fa2", label: "ForceAtlas2 (WebGL)", hint: "Exploratory L2 entity webs" },
  { value: "dialectical", label: "Dialectical DAG", hint: "L3 premise → conclusion chains" },
  { value: "poset", label: "Poset (L1 → L2 → L3)", hint: "Stratified epistemic layers" },
  { value: "dagre", label: "Dagre (Hierarchical)", hint: "Directed acyclic hierarchy" },
  { value: "spectral", label: "Spectral", hint: "Eigenvector clustering" },
  { value: "concentric", label: "Concentric", hint: "Layer-ring centrality" },
  { value: "radial", label: "Radial", hint: "Hub-outward radial tree" },
  { value: "circular", label: "Circular", hint: "Uniform ring" },
  { value: "grid", label: "Grid", hint: "Compact matrix" },
];

export interface GraphCanvasHudProps {
  // Layout
  layoutType: LayoutType;
  onLayoutChange: (layout: LayoutType) => void;
  // Search
  searchTerm?: string;
  onSearchChange?: (term: string) => void;
  // Viewport
  onZoomIn: () => void;
  onZoomOut: () => void;
  onFitView: () => void;
  onFitCenter: () => void;
  onRefresh?: () => void;
  isLoading?: boolean;
  isExpanding?: boolean;
  // Layers
  showL1: boolean;
  showL2: boolean;
  showL3: boolean;
  layerCounts?: Record<number, number>;
  onToggleL1: () => void;
  onToggleL2: () => void;
  onToggleL3: () => void;
  onResetLayers?: () => void;
  onShowAllLayers?: () => void;
  // Overlays
  runId?: string | null;
  graphVersion?: string;
  activeOverlay: Overlay | null;
  onOverlayChange: (overlay: Overlay | null) => void;
  onNavigateToCypher?: () => void;
  nodeTypesInGraph?: string[];
  edgeTypesInGraph?: string[];
  // Views & Overlays Drawer
  isViewOverlayDrawerOpen?: boolean;
  onToggleViewOverlayDrawer?: () => void;
  // Metrics
  isMetricsDrawerOpen: boolean;
  activeMetricResult: any;
  activeMetricInstancesCount?: number;
  onToggleMetricsDrawer: () => void;
  onClearMetric: () => void;
  // Dung Worldview Switcher
  worldview?: DungWorldview;
  onWorldviewChange?: (wv: DungWorldview) => void;
  worldviewCounts?: Partial<Record<DungWorldview, number>>;
  // Legend & Telemetry Popover
  nodeCount?: number;
  edgeCount?: number;
  unmappedCount?: number;
  showUnmapped?: boolean;
  onToggleUnmapped?: () => void;
  dataSource?: "artifacts" | "neo4j";
}

export const GraphCanvasHud: React.FC<GraphCanvasHudProps> = ({
  layoutType,
  onLayoutChange,
  searchTerm = "",
  onSearchChange,
  onZoomIn,
  onZoomOut,
  onFitView,
  onFitCenter,
  onRefresh,
  isLoading = false,
  isExpanding = false,
  showL1,
  showL2,
  showL3,
  layerCounts,
  onToggleL1,
  onToggleL2,
  onToggleL3,
  activeOverlay,
  onOverlayChange,
  isViewOverlayDrawerOpen,
  onToggleViewOverlayDrawer,
  isMetricsDrawerOpen,
  activeMetricResult,
  activeMetricInstancesCount = 0,
  onToggleMetricsDrawer,
  onClearMetric,
  worldview = "raw",
  onWorldviewChange,
  worldviewCounts,
  nodeCount = 0,
  edgeCount = 0,
  unmappedCount = 0,
  showUnmapped = false,
  onToggleUnmapped,
  dataSource = "artifacts",
}) => {
  const {
    activeMask,
    activeOverlay: storeOverlay,
    isDrawerOpen: storeDrawerOpen,
    toggleDrawer,
    clearOverlay,
  } = useViewOverlayStore();

  const [isLayoutOpen, setIsLayoutOpen] = useState(false);
  const [isLegendOpen, setIsLegendOpen] = useState(false);
  const layoutRef = useRef<HTMLDivElement>(null);
  const legendRef = useRef<HTMLDivElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      const target = e.target as Node;
      if (layoutRef.current && !layoutRef.current.contains(target)) {
        setIsLayoutOpen(false);
      }
      if (legendRef.current && !legendRef.current.contains(target)) {
        setIsLegendOpen(false);
      }
    };
    if (isLayoutOpen || isLegendOpen) {
      document.addEventListener("mousedown", handleClickOutside);
    }
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [isLayoutOpen, isLegendOpen]);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        // Focus graph quick filter when inside graph view
        if (searchInputRef.current) {
          e.preventDefault();
          searchInputRef.current.focus();
        }
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  const hasActiveOverlay = Boolean(activeOverlay || storeOverlay);
  const hasActiveLens = Boolean(activeMask.lensId && activeMask.lensId !== "all");
  const hasActiveMetric = Boolean(activeMetricResult || activeMetricInstancesCount > 0);

  return (
    <>
      {/* 1. Top-Left Detached Floating Pills: Search | L1/L2/L3 | Dung Worldview */}
      <aside
        aria-label="Graph Filter and Worldview Controls"
        className="absolute top-3 left-3 z-20 flex items-center gap-2 flex-wrap text-small select-none pointer-events-none max-w-[calc(100%-240px)]"
      >
        {/* Quick Node Filter Pill */}
        {onSearchChange && (
          <div className="pointer-events-auto relative flex items-center bg-app-surface/60 backdrop-blur-md border border-app-border rounded-full px-1 py-0.5 shadow-sm">
            <Search className="w-3.5 h-3.5 text-app-muted absolute left-2.5 pointer-events-none" />
            <Input
              ref={searchInputRef}
              type="text"
              value={searchTerm}
              onChange={(e) => onSearchChange(e.target.value)}
              placeholder="Filter nodes…"
              aria-label="Filter graph nodes"
              className="h-6 w-36 pl-7 pr-6 text-fine bg-transparent border-transparent focus:border-transparent rounded-full"
            />
            {searchTerm && (
              <IconButton
                aria-label="Clear node filter"
                size="compact"
                onClick={() => onSearchChange("")}
                className="absolute right-1 text-app-muted hover:text-app-heading"
              >
                <X className="w-3 h-3" />
              </IconButton>
            )}
          </div>
        )}

        {/* Detached Layer Filter Pills (L1, L2, L3) */}
        <div role="group" aria-label="Ontological Layers" className="pointer-events-auto flex items-center gap-1.5 shrink-0">
          {[
            { key: "L1", active: showL1, count: layerCounts?.[1] ?? 0, onToggle: onToggleL1, dotClass: "bg-blue-500", title: "L1 Chunks & Evidence" },
            { key: "L2", active: showL2, count: layerCounts?.[2] ?? 0, onToggle: onToggleL2, dotClass: "bg-purple-500", title: "L2 Entities & Relations" },
            { key: "L3", active: showL3, count: layerCounts?.[3] ?? 0, onToggle: onToggleL3, dotClass: "bg-emerald-500", title: "L3 TheoryNet Claims" },
          ].map((layer) => (
            <Button
              key={layer.key}
              variant="ghost"
              onClick={layer.onToggle}
              title={`${layer.title} (${layer.count})`}
              className={`h-7 px-2.5 rounded-full text-fine flex items-center gap-1.5 backdrop-blur-md shadow-sm transition-colors ${
                layer.active
                  ? "bg-app-surface/65 text-app-heading border-app-border font-medium hover:bg-app-hover/60"
                  : "bg-app-surface/35 text-app-muted border-app-border/50 opacity-70 hover:opacity-100 hover:bg-app-surface/55"
              }`}
            >
              <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${layer.dotClass}`} />
              <span>{layer.key}</span>
              <span className="font-mono u-num text-app-muted">{layer.count}</span>
            </Button>
          ))}
        </div>

        {/* Detached Dung Worldview Pill */}
        {onWorldviewChange && (
          <div
            role="group"
            aria-label="Dung Argumentation Worldview"
            className="pointer-events-auto flex items-center gap-0.5 rounded-full bg-app-surface/60 backdrop-blur-md border border-app-border p-0.5 shadow-sm shrink-0"
          >
            {(["raw", "grounded", "preferred", "stable"] as const).map((wv) => {
              const active = worldview === wv;
              const count = worldviewCounts?.[wv];
              const label =
                wv === "raw"
                  ? "Raw"
                  : wv === "grounded"
                    ? "Grounded"
                    : wv === "preferred"
                      ? "Preferred"
                      : "Stable";
              return (
                <Button
                  key={wv}
                  variant="ghost"
                  onClick={() => onWorldviewChange(wv)}
                  className={`h-6 px-2 rounded-full text-fine font-medium transition-colors ${
                    active
                      ? "bg-app-subtle/65 text-app-heading border-app-border/70"
                      : "text-app-muted border-transparent hover:text-app-heading hover:bg-app-hover/40"
                  }`}
                  title={`Switch Dung extension worldview: ${label}`}
                >
                  <span>{label}</span>
                  {count !== undefined && <span className="font-mono u-num ml-1 text-app-muted">{count}</span>}
                </Button>
              );
            })}
          </div>
        )}

        {isExpanding && (
          <span className="pointer-events-auto flex items-center gap-1 px-2.5 h-7 rounded-full bg-app-surface/60 backdrop-blur-md border border-app-border shadow-sm text-fine text-app-muted font-mono">
            <Loader2 className="w-3 h-3 animate-spin" />
            <span>Expanding…</span>
          </span>
        )}
      </aside>

      {/* 2. Top-Right Drawer Trigger Strip: Views & Overlays | Algorithms */}
      <aside
        aria-label="Graph Overlays and Analysis Drawers"
        className="absolute top-3 right-3 z-20 flex items-center gap-1 bg-app-surface/60 backdrop-blur-md border border-app-border rounded-full px-1.5 py-0.5 shadow-sm text-small select-none"
      >
        <div className="flex items-center gap-0.5">
          <Button
            variant="ghost"
            onClick={() => {
              if (onToggleViewOverlayDrawer) {
                onToggleViewOverlayDrawer();
              } else {
                toggleDrawer();
              }
            }}
            className={`h-6 px-2 rounded-full text-fine flex items-center gap-1.5 transition-colors ${
              isViewOverlayDrawerOpen || storeDrawerOpen || hasActiveOverlay || hasActiveLens
                ? "bg-app-subtle/65 text-app-heading border-app-border/70"
                : "text-app-text border-transparent hover:bg-app-hover/45"
            }`}
            title="Open Views, Lenses & Overlays Drawer"
          >
            <Sliders className="w-3.5 h-3.5 text-app-muted shrink-0" />
            <span>
              {hasActiveLens
                ? `Lens: ${activeMask.lensId?.replace(/^theory_/, "").replace(/[_-]/g, " ")}`
                : hasActiveOverlay
                  ? `Overlay: ${(activeOverlay || storeOverlay)?.kind}`
                  : "Overlays"}
            </span>
          </Button>
          {hasActiveOverlay && (
            <IconButton
              aria-label="Clear active overlay"
              size="compact"
              onClick={() => {
                clearOverlay();
                onOverlayChange(null);
              }}
              title="Clear active overlay"
            >
              <X className="w-3 h-3" />
            </IconButton>
          )}
        </div>

        <div className="h-3.5 w-px bg-app-border shrink-0" />

        <div className="flex items-center gap-0.5">
          <Button
            variant="ghost"
            onClick={onToggleMetricsDrawer}
            className={`h-6 px-2 rounded-full text-fine flex items-center gap-1.5 transition-colors ${
              isMetricsDrawerOpen || hasActiveMetric
                ? "bg-app-subtle/65 text-app-heading border-app-border/70"
                : "text-app-text border-transparent hover:bg-app-hover/45"
            }`}
            title="Open Graph Analysis & Stackable Algorithms"
          >
            <Activity className="w-3.5 h-3.5 text-app-muted shrink-0" />
            <span>
              {activeMetricInstancesCount > 0
                ? `Metrics (${activeMetricInstancesCount})`
                : activeMetricResult
                  ? activeMetricResult.metric_id
                  : "Metrics"}
            </span>
          </Button>
          {activeMetricResult && (
            <IconButton
              aria-label="Clear active metric results"
              size="compact"
              onClick={onClearMetric}
              title="Clear active metric results"
            >
              <X className="w-3 h-3" />
            </IconButton>
          )}
        </div>
      </aside>

      {/* 3. Bottom-Left Grouped Vertical Pill Rail: Hover-to-expand labels + translucent glass */}
      <aside
        aria-label="Canvas Viewport and Layout Rail"
        className="absolute bottom-3 left-3 z-20 flex flex-col items-start gap-2 select-none pointer-events-none"
      >
        {/* Group 1: Semantic Toggles, Legend & Refresh */}
        <div className="group/rail pointer-events-auto flex flex-col items-stretch gap-0.5 bg-app-surface/60 backdrop-blur-md border border-app-border e-hud-rail p-1 shadow-sm transition-all duration-150">
          <div className="relative" ref={legendRef}>
            <Button
              aria-label="Toggle Legend and Telemetry"
              variant="ghost"
              onClick={() => {
                setIsLegendOpen((v) => !v);
                setIsLayoutOpen(false);
              }}
              title="Metadata & Legend"
              className={`w-full justify-start h-7 px-1.5 rounded-full gap-0 group-hover/rail:gap-2 transition-all duration-150 ${
                isLegendOpen ? "bg-app-subtle/65 text-app-heading border-app-border/70" : "text-app-muted hover:text-app-heading hover:bg-app-hover/45 border-transparent"
              }`}
            >
              <Info className="w-3.5 h-3.5 shrink-0" />
              <span className="max-w-0 overflow-hidden whitespace-nowrap opacity-0 group-hover/rail:max-w-[110px] group-hover/rail:opacity-100 group-hover/rail:pr-1 transition-all duration-150 text-fine font-medium">
                Legend
              </span>
            </Button>

            {isLegendOpen && (
              <div className="absolute bottom-0 left-full ml-2 w-64 p-2.5 bg-app-surface/95 backdrop-blur-md border border-app-border rounded shadow-lg z-30 space-y-2 text-fine text-app-muted">
                <div className="flex items-center justify-between font-semibold text-app-heading border-b border-app-border-subtle pb-1.5">
                  <span>Metadata & Legend</span>
                  <span className="font-mono u-num text-app-muted">
                    {nodeCount}n · {edgeCount}e
                  </span>
                </div>

                {unmappedCount > 0 && onToggleUnmapped && (
                  <Button
                    variant={showUnmapped ? "secondary" : "ghost"}
                    onClick={onToggleUnmapped}
                    className="w-full justify-between h-6 px-2 text-fine border border-app-border-subtle"
                  >
                    <span className="flex items-center gap-1.5 text-app-heading">
                      <AlertCircle className="w-3 h-3 text-amber-500 shrink-0" />
                      <span>Unmapped predicates</span>
                    </span>
                    <span className="font-mono u-num text-app-muted">{unmappedCount}</span>
                  </Button>
                )}

                <div className="grid grid-cols-2 gap-x-2 gap-y-1">
                  <div className="flex items-center gap-1.5">
                    <span className="w-2 h-2 rounded-full bg-blue-500 inline-block shrink-0" />
                    <span>L1 Chunks</span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="w-2 h-2 rounded-full bg-purple-500 inline-block shrink-0" />
                    <span>L2 Entities</span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="w-2 h-2 rounded-full bg-emerald-500 inline-block shrink-0" />
                    <span>L3 TheoryNet</span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="w-2 h-2 rounded-full bg-amber-600 inline-block shrink-0" />
                    <span>Unresolved</span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="w-3.5 h-0.5 bg-emerald-600 dark:bg-emerald-400 inline-block shrink-0" />
                    <span>Support (+1)</span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="w-3.5 h-0.5 bg-red-600 dark:bg-red-400 inline-block shrink-0" />
                    <span>Attack (-1)</span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="w-3.5 h-0.5 bg-slate-500 inline-block shrink-0" />
                    <span>Neutral (0)</span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="w-3.5 h-0.5 border-b border-dashed border-slate-500 inline-block shrink-0" />
                    <span>Unmapped</span>
                  </div>
                </div>

                <div className="text-fine text-app-muted border-t border-app-border-subtle pt-1.5">
                  {dataSource === "neo4j"
                    ? "Click to inspect. Double-click or right-click to expand 1-hop."
                    : "Click node or edge to inspect evidence trail and attributes."}
                </div>
              </div>
            )}
          </div>

          {unmappedCount > 0 && onToggleUnmapped && (
            <Button
              aria-label="Toggle Unmapped Predicates"
              variant="ghost"
              onClick={onToggleUnmapped}
              title={`Unmapped predicates (${unmappedCount})`}
              className={`w-full justify-start h-7 px-1.5 rounded-full gap-0 group-hover/rail:gap-2 transition-all duration-150 ${
                showUnmapped ? "bg-app-subtle/65 text-app-heading border-app-border/70" : "text-app-muted hover:text-app-heading hover:bg-app-hover/45 border-transparent"
              }`}
            >
              <AlertCircle className="w-3.5 h-3.5 text-amber-500 shrink-0" />
              <span className="max-w-0 overflow-hidden whitespace-nowrap opacity-0 group-hover/rail:max-w-[110px] group-hover/rail:opacity-100 group-hover/rail:pr-1 transition-all duration-150 text-fine font-medium">
                Unmapped
              </span>
            </Button>
          )}

          {onRefresh && (
            <Button
              aria-label="Refresh Graph"
              variant="ghost"
              onClick={onRefresh}
              disabled={isLoading || isExpanding}
              title="Refresh Graph"
              className="w-full justify-start h-7 px-1.5 rounded-full gap-0 group-hover/rail:gap-2 transition-all duration-150 text-app-muted hover:text-app-heading border-transparent"
            >
              <RefreshCw className={`w-3.5 h-3.5 shrink-0 ${isLoading ? "animate-spin" : ""}`} />
              <span className="max-w-0 overflow-hidden whitespace-nowrap opacity-0 group-hover/rail:max-w-[110px] group-hover/rail:opacity-100 group-hover/rail:pr-1 transition-all duration-150 text-fine font-medium">
                Refresh
              </span>
            </Button>
          )}
        </div>

        {/* Group 2: Layout Switchers (Visible at a glance + hover labels + full popover) */}
        <div
          ref={layoutRef}
          className="group/rail pointer-events-auto relative flex flex-col items-stretch gap-0.5 bg-app-surface/60 backdrop-blur-md border border-app-border e-hud-rail p-1 shadow-sm transition-all duration-150"
        >
          {[
            { id: "fa2" as const, label: "ForceAtlas2", title: "ForceAtlas2 (Exploratory L2)", icon: <Orbit className="w-3.5 h-3.5 shrink-0" /> },
            { id: "dialectical" as const, label: "Dialectical", title: "Dialectical DAG (L3 Chains)", icon: <GitFork className="w-3.5 h-3.5 shrink-0" /> },
            { id: "poset" as const, label: "Poset", title: "Poset (L1 → L2 → L3)", icon: <Layers className="w-3.5 h-3.5 shrink-0" /> },
          ].map((item) => {
            const active = layoutType === item.id;
            return (
              <Button
                key={item.id}
                aria-label={`${item.label} Layout`}
                variant="ghost"
                onClick={() => onLayoutChange(item.id)}
                title={item.title}
                className={`w-full justify-start h-7 px-1.5 rounded-full gap-0 group-hover/rail:gap-2 transition-all duration-150 ${
                  active ? "bg-app-subtle/65 text-app-heading border-app-border/70" : "text-app-muted hover:text-app-heading hover:bg-app-hover/45 border-transparent"
                }`}
              >
                {item.icon}
                <span className="max-w-0 overflow-hidden whitespace-nowrap opacity-0 group-hover/rail:max-w-[110px] group-hover/rail:opacity-100 group-hover/rail:pr-1 transition-all duration-150 text-fine font-medium">
                  {item.label}
                </span>
              </Button>
            );
          })}
          <Button
            aria-label="More Graph Layouts"
            variant="ghost"
            onClick={() => {
              setIsLayoutOpen((v) => !v);
              setIsLegendOpen(false);
            }}
            title={`More Layouts (Current: ${LAYOUT_OPTIONS.find((l) => l.value === layoutType)?.label ?? layoutType})`}
            className={`w-full justify-start h-7 px-1.5 rounded-full gap-0 group-hover/rail:gap-2 transition-all duration-150 ${
              isLayoutOpen || !["fa2", "dialectical", "poset"].includes(layoutType)
                ? "bg-app-subtle/65 text-app-heading border-app-border/70"
                : "text-app-muted hover:text-app-heading hover:bg-app-hover/45 border-transparent"
            }`}
          >
            <MoreHorizontal className="w-3.5 h-3.5 shrink-0" />
            <span className="max-w-0 overflow-hidden whitespace-nowrap opacity-0 group-hover/rail:max-w-[110px] group-hover/rail:opacity-100 group-hover/rail:pr-1 transition-all duration-150 text-fine font-medium">
              Layouts…
            </span>
          </Button>

          {isLayoutOpen && (
            <div className="absolute bottom-0 left-full ml-2 w-60 p-1.5 bg-app-surface/95 backdrop-blur-md border border-app-border rounded shadow-lg z-30 space-y-0.5">
              <div className="px-2 py-1 text-fine font-semibold text-app-heading border-b border-app-border-subtle mb-1">
                Layout Algorithm
              </div>
              {LAYOUT_OPTIONS.map((opt) => {
                const active = layoutType === opt.value;
                return (
                  <Button
                    key={opt.value}
                    variant={active ? "secondary" : "ghost"}
                    onClick={() => {
                      onLayoutChange(opt.value);
                      setIsLayoutOpen(false);
                    }}
                    className={`w-full justify-between px-2 py-1.5 h-auto text-left flex items-center ${
                      active ? "bg-app-subtle text-app-heading border-app-border" : "border-transparent"
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="text-fine font-medium text-app-heading truncate">{opt.label}</div>
                      <div className="text-fine text-app-muted truncate">{opt.hint}</div>
                    </div>
                    {active && <span className="w-1.5 h-1.5 rounded-full bg-app-heading shrink-0 ml-2" />}
                  </Button>
                );
              })}
            </div>
          )}
        </div>

        {/* Group 3: Viewport Controls */}
        <div className="group/rail pointer-events-auto flex flex-col items-stretch gap-0.5 bg-app-surface/60 backdrop-blur-md border border-app-border e-hud-rail p-1 shadow-sm transition-all duration-150">
          {[
            { label: "Zoom in", aria: "Zoom In", onClick: onZoomIn, icon: <ZoomIn className="w-3.5 h-3.5 shrink-0" /> },
            { label: "Zoom out", aria: "Zoom Out", onClick: onZoomOut, icon: <ZoomOut className="w-3.5 h-3.5 shrink-0" /> },
            { label: "Fit view", aria: "Fit Graph to Screen", onClick: onFitView, icon: <Maximize2 className="w-3.5 h-3.5 shrink-0" /> },
            { label: "Recenter", aria: "Recenter View", onClick: onFitCenter, icon: <RotateCcw className="w-3.5 h-3.5 shrink-0" /> },
          ].map((ctrl) => (
            <Button
              key={ctrl.aria}
              aria-label={ctrl.aria}
              variant="ghost"
              onClick={ctrl.onClick}
              title={ctrl.aria}
              className="w-full justify-start h-7 px-1.5 rounded-full gap-0 group-hover/rail:gap-2 transition-all duration-150 text-app-muted hover:text-app-heading border-transparent"
            >
              {ctrl.icon}
              <span className="max-w-0 overflow-hidden whitespace-nowrap opacity-0 group-hover/rail:max-w-[110px] group-hover/rail:opacity-100 group-hover/rail:pr-1 transition-all duration-150 text-fine font-medium">
                {ctrl.label}
              </span>
            </Button>
          ))}
        </div>
      </aside>
    </>
  );
};
