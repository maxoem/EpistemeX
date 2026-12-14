import React, { useEffect, useRef, useState } from "react";
import { Eye, Layers, Users } from "lucide-react";
import { useEvaluationStore } from "../../../../store/evaluationStore";
import { Button } from "../../../../ui/Button";

export interface CanvasEvaluationHudProps {
  borderlineCount?: number;
}

const BOURBAKI_CLASSES = [
  { id: "Mp", label: "Mp", title: "Potential Models (Axiomatic framework)" },
  { id: "M", label: "M", title: "Actual Models (Specific laws)" },
  { id: "Mpp", label: "Mpp", title: "Partial Potential Models (Observables)" },
  { id: "C", label: "C", title: "Constraints (Cross-model connections)" },
  { id: "I", label: "I", title: "Intended Applications (Empirical claims)" },
];

export const CanvasEvaluationHud: React.FC<CanvasEvaluationHudProps> = ({
  borderlineCount = 0,
}) => {
  const {
    graphOverlay,
    alignmentFilters,
    toggleAlignmentFilter,
    ghostOpacity,
    setGhostOpacity,
    bourbakiHullEnabled,
    setBourbakiHullEnabled,
    selectedBourbakiClasses,
    toggleBourbakiClass,
    setIsAmbiguousDrawerOpen,
  } = useEvaluationStore();

  const [isOpacityOpen, setIsOpacityOpen] = useState(false);
  const opacityRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!isOpacityOpen) return;
    const handleClickOutside = (e: MouseEvent) => {
      if (opacityRef.current && !opacityRef.current.contains(e.target as Node)) {
        setIsOpacityOpen(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [isOpacityOpen]);

  const counts = graphOverlay?.summary_counts || {};
  const tpCount = (counts.tp_nodes ?? 0) + (counts.tp_edges ?? 0);
  const fpCount = (counts.fp_nodes ?? 0) + (counts.fp_edges ?? 0);
  const fnCount = (counts.fn_nodes ?? 0) + (counts.fn_edges ?? 0);
  const conflictCount = counts.conflict_edges ?? 0;
  const nodeCount = graphOverlay?.nodes?.length ?? 0;
  const edgeCount = graphOverlay?.edges?.length ?? 0;

  const filterPills = [
    {
      key: "tp" as const,
      label: "TP",
      title: "True Positives",
      count: tpCount,
      active: alignmentFilters.tp,
      dotClass: "bg-emerald-500",
    },
    {
      key: "fp" as const,
      label: "FP",
      title: "False Positives",
      count: fpCount,
      active: alignmentFilters.fp,
      dotClass: "bg-rose-500",
    },
    {
      key: "fn" as const,
      label: "Ghost",
      title: "Ghost Omissions (False Negatives)",
      count: fnCount,
      active: alignmentFilters.fn,
      dotClass: "border border-dashed border-zinc-400 dark:border-zinc-500 bg-zinc-400/30",
    },
    {
      key: "polarity" as const,
      label: "Conflicts",
      title: "Polarity Conflicts",
      count: conflictCount,
      active: alignmentFilters.polarity,
      dotClass: "bg-amber-500",
    },
  ];

  return (
    <>
      {/* 1. Top-Left Detached Floating Pills: Alignment Filters | Bourbaki Hulls | Ambiguous Halos */}
      <aside
        aria-label="Topological Alignment Filters"
        className="absolute top-3 left-3 z-20 flex items-center gap-2 flex-wrap text-small select-none pointer-events-none max-w-[calc(100%-220px)]"
      >
        {/* Alignment Filter Pills */}
        <div
          role="group"
          aria-label="Alignment Status Filters"
          className="pointer-events-auto flex items-center gap-1.5 shrink-0"
        >
          {filterPills.map((pill) => (
            <Button
              key={pill.key}
              variant="ghost"
              onClick={() => toggleAlignmentFilter(pill.key)}
              title={`${pill.title} (${pill.count})`}
              className={`h-7 px-2.5 rounded-full text-fine flex items-center gap-1.5 backdrop-blur-md shadow-sm transition-colors ${
                pill.active
                  ? "bg-app-surface/65 text-app-heading border-app-border font-medium hover:bg-app-hover/60"
                  : "bg-app-surface/35 text-app-muted border-app-border/50 opacity-70 hover:opacity-100 hover:bg-app-surface/55"
              }`}
            >
              <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${pill.dotClass}`} />
              <span>{pill.label}</span>
              <span className="font-mono u-num text-app-muted">{pill.count}</span>
            </Button>
          ))}
        </div>

        {/* Bourbaki Structuralist Hulls & Class Filter Pill */}
        <div
          role="group"
          aria-label="Bourbaki Model Classes"
          className="pointer-events-auto flex items-center gap-0.5 rounded-full bg-app-surface/60 backdrop-blur-md border border-app-border p-0.5 shadow-sm shrink-0"
        >
          <Button
            variant="ghost"
            onClick={() => setBourbakiHullEnabled(!bourbakiHullEnabled)}
            title="Toggle Bourbaki Convex Hulls"
            className={`h-6 px-2 rounded-full text-fine flex items-center gap-1 font-medium transition-colors ${
              bourbakiHullEnabled
                ? "bg-blue-600/15 text-blue-600 dark:text-blue-400 border-blue-500/30"
                : "text-app-muted border-transparent hover:text-app-heading hover:bg-app-hover/40"
            }`}
          >
            <Layers className="w-3 h-3 shrink-0" />
            <span>Hulls</span>
          </Button>
          <div className="h-3.5 w-px bg-app-border/70 mx-0.5" />
          {BOURBAKI_CLASSES.map((cls) => {
            const isSelected = selectedBourbakiClasses.has(cls.id);
            return (
              <Button
                key={cls.id}
                variant="ghost"
                onClick={() => toggleBourbakiClass(cls.id)}
                title={cls.title}
                className={`h-6 px-2 rounded-full text-fine font-mono font-medium transition-colors ${
                  isSelected
                    ? "bg-app-subtle/65 text-app-heading border-app-border/70"
                    : "text-app-muted border-transparent opacity-60 hover:opacity-100 hover:bg-app-hover/40"
                }`}
              >
                {cls.label}
              </Button>
            );
          })}
        </div>

        {/* Ambiguous Halos Trigger Pill */}
        {borderlineCount > 0 && (
          <Button
            variant="ghost"
            onClick={() => setIsAmbiguousDrawerOpen(true)}
            title="Resolve borderline alignments (τ ∈ [0.75, 0.88])"
            className="pointer-events-auto h-7 px-2.5 rounded-full text-fine flex items-center gap-1.5 bg-violet-500/10 text-violet-600 dark:text-violet-400 border border-violet-500/30 backdrop-blur-md shadow-sm hover:bg-violet-500/20 transition-colors"
          >
            <Users className="w-3.5 h-3.5 shrink-0" />
            <span>Halos</span>
            <span className="font-mono u-num font-semibold">{borderlineCount}</span>
          </Button>
        )}
      </aside>

      {/* 2. Top-Right Telemetry & Ghost Opacity Strip */}
      <aside
        ref={opacityRef}
        aria-label="Canvas Telemetry and Ghost Opacity"
        className="absolute top-3 right-3 z-20 flex items-center gap-1 bg-app-surface/60 backdrop-blur-md border border-app-border rounded-full px-2 py-0.5 shadow-sm text-small select-none"
      >
        <span className="px-1.5 font-mono u-num text-fine text-app-muted">
          {nodeCount}N · {edgeCount}E
        </span>
        <div className="h-3.5 w-px bg-app-border/70" />
        <Button
          variant="ghost"
          onClick={() => setIsOpacityOpen((v) => !v)}
          title="Adjust Ghost Omission Opacity"
          className={`h-6 px-2 rounded-full text-fine flex items-center gap-1.5 transition-colors ${
            isOpacityOpen
              ? "bg-app-subtle/65 text-app-heading border-app-border/70"
              : "text-app-text border-transparent hover:bg-app-hover/45"
          }`}
        >
          <Eye className="w-3.5 h-3.5 text-app-muted shrink-0" />
          <span className="font-mono u-num">{Math.round(ghostOpacity * 100)}%</span>
        </Button>

        {isOpacityOpen && (
          <div className="absolute top-full right-0 mt-1.5 w-52 p-3 bg-app-surface/95 backdrop-blur-md border border-app-border rounded-lg shadow-lg z-30 space-y-2">
            <div className="flex items-center justify-between text-fine">
              <span className="font-medium text-app-heading">Ghost Opacity</span>
              <span className="font-mono u-num text-app-muted">
                {Math.round(ghostOpacity * 100)}%
              </span>
            </div>
            <input
              type="range"
              min="0.10"
              max="1.0"
              step="0.05"
              value={ghostOpacity}
              onChange={(e) => setGhostOpacity(parseFloat(e.target.value))}
              className="w-full accent-blue-600 h-1 bg-app-border rounded-lg appearance-none cursor-pointer"
            />
          </div>
        )}
      </aside>
    </>
  );
};
