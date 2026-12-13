/**
 * Canvas-integrated `.u-scrub-island` contextual epistemic progression scrubber.
 *
 * Supports Episteme's native sequential axes:
 * - Mode A: Pipeline Stage Progression (P1 -> P8)
 * - Mode B: Refinement & D-QBAF Solver Convergence (Iter 0 -> Iter N)
 * - Mode C: A/B Run Diff (Run A / Diff / Run B)
 *
 * Auto-hides on static runs with <= 1 progression snapshot and no active diff.
 */

import React, { useEffect, useMemo, useRef, useState } from "react";
import { Pause, Play, RotateCcw } from "lucide-react";
import type { IterationSnapshot, ScrubberAxis, StageSnapshot } from "./progressionModel";
import { useDiffStore } from "../store/diffStore";
import { Button, IconButton } from "../ui/Button";
import { Input } from "../ui/Field";

export interface CanvasScrubIslandProps {
  activeAxis: ScrubberAxis;
  onChangeAxis: (axis: ScrubberAxis) => void;
  stageSnapshots: StageSnapshot[];
  activeStageIndex: number;
  onChangeStageIndex: (index: number) => void;
  iterationSnapshots: IterationSnapshot[];
  activeIterationIndex: number;
  onChangeIterationIndex: (index: number) => void;
  isPlaying: boolean;
  onTogglePlay: () => void;
  onResetFull: () => void;
  isRunRunning?: boolean;
}

const BASE_FRAME_DELAY_MS = 800;

export const CanvasScrubIsland: React.FC<CanvasScrubIslandProps> = ({
  activeAxis,
  onChangeAxis,
  stageSnapshots,
  activeStageIndex,
  onChangeStageIndex,
  iterationSnapshots,
  activeIterationIndex,
  onChangeIterationIndex,
  isPlaying,
  onTogglePlay,
  onResetFull,
  isRunRunning = false,
}) => {
  const { isDiffActive, scrubMode, setScrubMode, diffData } = useDiffStore();
  const [sweepKey, setSweepKey] = useState(0);
  const [isDragging, setIsDragging] = useState(false);
  const trackRef = useRef<HTMLDivElement>(null);

  const availableModes = useMemo<ScrubberAxis[]>(() => {
    const modes: ScrubberAxis[] = [];
    if (stageSnapshots.length > 1) modes.push("stages");
    if (iterationSnapshots.length > 1) modes.push("iterations");
    if (isDiffActive) modes.push("diff");
    return modes;
  }, [stageSnapshots.length, iterationSnapshots.length, isDiffActive]);

  const effectiveAxis: ScrubberAxis | null = useMemo(() => {
    if (availableModes.length === 0) return null;
    if (availableModes.includes(activeAxis)) return activeAxis;
    return availableModes[0];
  }, [availableModes, activeAxis]);

  const currentCount =
    effectiveAxis === "stages"
      ? stageSnapshots.length
      : effectiveAxis === "iterations"
        ? iterationSnapshots.length
        : 0;
  const currentIndex =
    effectiveAxis === "stages"
      ? Math.max(0, Math.min(activeStageIndex, Math.max(0, stageSnapshots.length - 1)))
      : effectiveAxis === "iterations"
        ? Math.max(0, Math.min(activeIterationIndex, Math.max(0, iterationSnapshots.length - 1)))
        : 0;

  // Deterministic interval playback for Stages and Iterations modes
  useEffect(() => {
    if (!isPlaying || currentCount <= 1 || effectiveAxis === "diff" || !effectiveAxis) return;
    const timer = setInterval(() => {
      const nextIdx = currentIndex >= currentCount - 1 ? 0 : currentIndex + 1;
      if (nextIdx === 0) setSweepKey((k) => k + 1);
      if (effectiveAxis === "stages") {
        onChangeStageIndex(nextIdx);
      } else if (effectiveAxis === "iterations") {
        onChangeIterationIndex(nextIdx);
      }
    }, BASE_FRAME_DELAY_MS);
    return () => clearInterval(timer);
  }, [
    isPlaying,
    currentCount,
    currentIndex,
    effectiveAxis,
    onChangeStageIndex,
    onChangeIterationIndex,
  ]);

  const maxStageDelta = useMemo(() => {
    if (stageSnapshots.length === 0) return 1;
    return Math.max(1, ...stageSnapshots.map((s) => s.deltaNodes + s.deltaEdges));
  }, [stageSnapshots]);

  const diffStats = useMemo(() => {
    if (!diffData) return null;
    let gained = 0;
    let lost = 0;
    for (const status of Object.values(diffData.node_diff || {})) {
      if (status === "gained") gained += 1;
      else if (status === "lost") lost += 1;
    }
    return { gained, lost };
  }, [diffData]);

  // Strict contextual visibility: hide completely on static runs with <= 1 snapshot and no diff
  if (!effectiveAxis || availableModes.length === 0) {
    return null;
  }

  const barCount = currentCount;
  const barGap = barCount > 48 ? "1px" : "2px";
  const pct = barCount > 1 ? (currentIndex / (barCount - 1)) * 100 : 100;

  const activeStage = effectiveAxis === "stages" ? stageSnapshots[currentIndex] : null;
  const activeIter = effectiveAxis === "iterations" ? iterationSnapshots[currentIndex] : null;

  const isPinned = isPlaying || isDragging;

  return (
    <div
      className="u-scrub-dock select-none"
      data-pinned={isPinned ? "true" : "false"}
      onPointerDown={(e) => e.stopPropagation()}
      onMouseDown={(e) => e.stopPropagation()}
    >
      {/* Visual clue at bottom edge (macOS Dock style) */}
      <div className="u-scrub-handle" aria-hidden="true">
        <div className="u-scrub-handle-bar" />
      </div>

      <div
        className="u-scrub-island"
        role="region"
        aria-label="Epistemic progression scrubber"
      >
      {/* Play / Pause button for sequential axes */}
      {effectiveAxis !== "diff" && barCount > 1 && (
        <IconButton
          aria-label={isPlaying ? "Pause replay" : "Play replay"}
          variant="secondary"
          size="compact"
          onClick={onTogglePlay}
          className="p-1.5"
          title={
            isPlaying
              ? "Pause progression replay"
              : effectiveAxis === "stages"
                ? "Play pipeline stage build-up"
                : "Play QBAF / refinement convergence"
          }
        >
          {isPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
        </IconButton>
      )}

      {/* Axis Switcher Pill (only shown when > 1 axis is populated) */}
      {availableModes.length > 1 && (
        <div
          role="group"
          aria-label="Progression Axis"
          className="u-scrub-seg"
        >
          {availableModes.map((mode) => {
            const label = mode === "stages" ? "Stages" : mode === "iterations" ? "Iters" : "Diff";
            const isSelected = effectiveAxis === mode;
            return (
              <Button
                key={mode}
                variant="ghost"
                data-active={isSelected ? "true" : "false"}
                onClick={() => onChangeAxis(mode)}
                className="u-scrub-seg-btn"
              >
                {label}
              </Button>
            );
          })}
        </div>
      )}

      {/* Mode A & Mode B: Sequential Histogram Track */}
      {effectiveAxis !== "diff" && barCount > 1 && (
        <>
          <div
            ref={trackRef}
            className="u-scrub-track"
            style={{ gap: barGap }}
            title={
              activeStage
                ? `${activeStage.shortLabel}: ${activeStage.label} (+${activeStage.deltaNodes} nodes, +${activeStage.deltaEdges} edges)`
                : activeIter
                  ? `${activeIter.label}: mean ${(activeIter.meanStrength * 100).toFixed(1)}% (Δmax ${activeIter.maxDelta})`
                  : undefined
            }
          >
            {sweepKey > 0 && (
              <div
                key={sweepKey}
                className="u-sweep absolute inset-0 bg-app-hover/40 pointer-events-none rounded-sm"
              />
            )}

            {effectiveAxis === "stages"
              ? stageSnapshots.map((snap, i) => {
                  const delta = snap.deltaNodes + snap.deltaEdges;
                  const heightPct = Math.max(22, Math.min(100, Math.round((delta / maxStageDelta) * 100)));
                  const isCurr = i === currentIndex;
                  const isPast = i < currentIndex;
                  const bgClass = isCurr
                    ? "bg-app-heading"
                    : isPast
                      ? "bg-app-muted"
                      : "bg-app-border";
                  return (
                    <div
                      key={snap.key}
                      className={`u-bar ${bgClass}`}
                      style={{ height: `${heightPct}%` }}
                    />
                  );
                })
              : iterationSnapshots.map((snap, i) => {
                  const heightPct = Math.max(20, Math.min(100, Math.round(snap.meanStrength * 100)));
                  const isCurr = i === currentIndex;
                  const isPast = i < currentIndex;
                  const bgClass = isCurr
                    ? "bg-app-heading"
                    : isPast
                      ? "bg-app-muted"
                      : "bg-app-border";
                  return (
                    <div
                      key={snap.iteration}
                      className={`u-bar ${bgClass}`}
                      style={{ height: `${heightPct}%` }}
                    />
                  );
                })}

            <div className="u-scrub-head" style={{ left: `${pct}%` }} />
            <Input
              type="range"
              min={0}
              max={Math.max(0, barCount - 1)}
              value={currentIndex}
              onPointerDown={(e) => {
                setIsDragging(true);
                e.currentTarget.setPointerCapture(e.pointerId);
              }}
              onPointerUp={() => setIsDragging(false)}
              onPointerCancel={() => setIsDragging(false)}
              onChange={(e) => {
                const idx = parseInt(e.target.value, 10);
                if (effectiveAxis === "stages") onChangeStageIndex(idx);
                else onChangeIterationIndex(idx);
              }}
              className="scrubber-range"
              aria-label={
                effectiveAxis === "stages"
                  ? "Scrub pipeline stages"
                  : "Scrub refinement and QBAF iterations"
              }
            />
          </div>

          {/* Active State Readout */}
          {activeStage && (
            <span
              className="text-fine font-mono text-app-heading u-num shrink-0 px-2"
              title={activeStage.label}
            >
              {activeStage.shortLabel}
              <span className="text-app-muted ml-1.5">
                +{activeStage.deltaNodes}n +{activeStage.deltaEdges}e
              </span>
            </span>
          )}

          {activeIter && (
            <span className="text-fine font-mono text-app-heading u-num shrink-0 px-2">
              {activeIter.label}
            </span>
          )}

          <div className="w-px h-4 bg-app-border-subtle shrink-0" />

          <Button
            variant="ghost"
            onClick={onResetFull}
            className="h-7 px-2.5 text-fine font-medium border border-app-border-subtle shrink-0 flex items-center gap-1.5"
            title={isRunRunning ? "Jump to latest live state" : "Jump to full converged graph"}
          >
            <RotateCcw className="w-3 h-3" />
            <span>{isRunRunning ? "Live" : "Full"}</span>
          </Button>
        </>
      )}

      {/* Mode C: A/B Run Diff */}
      {effectiveAxis === "diff" && isDiffActive && (
        <div className="flex items-center gap-2">
          <div
            role="group"
            aria-label="Run Diff Scrub Mode"
            className="inline-flex items-center p-0.5 bg-app-bg rounded border border-app-border gap-0.5 shrink-0"
          >
            {(["run_a", "diff", "run_b"] as const).map((mode) => (
              <Button
                key={mode}
                variant={scrubMode === mode ? "secondary" : "ghost"}
                onClick={() => setScrubMode(mode)}
                className={`h-5 px-2 text-fine font-medium ${
                  scrubMode === mode
                    ? "bg-app-subtle text-app-heading border-app-border"
                    : "text-app-muted border-transparent hover:text-app-heading"
                }`}
              >
                {mode === "run_a" ? "Run A" : mode === "run_b" ? "Run B" : "Diff"}
              </Button>
            ))}
          </div>
          {diffStats && (
            <span className="text-fine font-mono u-num shrink-0 flex items-center gap-1.5 px-1 border-l border-app-border-subtle">
              <span className="text-emerald-500">+{diffStats.gained}</span>
              <span className="text-rose-500">-{diffStats.lost}</span>
            </span>
          )}
        </div>
      )}
      </div>
    </div>
  );
};
