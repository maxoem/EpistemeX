/**
 * Canvas-integrated `.u-scrub-island` progression and run-diff scrubber.
 * Supports Episteme's temporal axes: pipeline stage / QBAF iteration replay
 * and Run-A-vs-Run-B ablation diff scrubbing.
 */

import React, { useEffect, useRef, useState } from "react";
import { Pause, Play, RotateCcw } from "lucide-react";
import type { ProgressionSnapshot } from "../store/runsStore";
import { useDiffStore } from "../store/diffStore";

export interface CanvasScrubIslandProps {
  snapshots: ProgressionSnapshot[];
  activeIndex: number;
  onChangeIndex: (index: number) => void;
  isPlaying: boolean;
  onTogglePlay: () => void;
  onResetLive?: () => void;
}

const BASE_FRAME_DELAY_MS = 750;

export const CanvasScrubIsland: React.FC<CanvasScrubIslandProps> = ({
  snapshots,
  activeIndex,
  onChangeIndex,
  isPlaying,
  onTogglePlay,
  onResetLive,
}) => {
  const { isDiffActive, scrubMode, setScrubMode } = useDiffStore();
  const [sweepKey, setSweepKey] = useState(0);
  const trackRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!isPlaying || snapshots.length <= 1) return;
    const timer = setInterval(() => {
      if (activeIndex >= snapshots.length - 1) {
        setSweepKey((k) => k + 1);
        onChangeIndex(0);
      } else {
        onChangeIndex(activeIndex + 1);
      }
    }, BASE_FRAME_DELAY_MS);
    return () => clearInterval(timer);
  }, [isPlaying, activeIndex, snapshots.length, onChangeIndex]);

  if ((!snapshots || snapshots.length === 0) && !isDiffActive) {
    return null;
  }

  const barCount = snapshots.length;
  const barGap = barCount > 120 ? "0px" : barCount > 48 ? "1px" : "2px";
  const pct = barCount > 1 ? (activeIndex / (barCount - 1)) * 100 : 100;
  const activeSnap = snapshots[activeIndex] ?? snapshots[snapshots.length - 1];

  return (
    <div
      className="u-scrub-island select-none"
      onPointerDown={(e) => e.stopPropagation()}
      onMouseDown={(e) => e.stopPropagation()}
    >
      {barCount > 0 && (
        <>
          <button
            type="button"
            onClick={onTogglePlay}
            className="p-1.5 rounded bg-app-subtle hover:bg-app-hover text-app-heading border border-app-border cursor-pointer shrink-0"
            title={isPlaying ? "Pause QBAF / Stage Replay" : "Play QBAF / Stage Replay"}
            aria-label={isPlaying ? "Pause replay" : "Play replay"}
          >
            {isPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
          </button>

          <div
            ref={trackRef}
            className="u-scrub-track"
            style={{ gap: barGap }}
            title={`Stage ${activeIndex + 1} / ${barCount}`}
          >
            {sweepKey > 0 && (
              <div
                key={sweepKey}
                className="u-sweep absolute inset-0 bg-app-hover/40 pointer-events-none rounded-sm"
              />
            )}
            {snapshots.map((snap, i) => {
              const heightPct = Math.max(20, Math.min(100, Math.round((snap.mean || 0.5) * 100)));
              const isPast = i < activeIndex;
              const isCurr = i === activeIndex;
              const bg = isCurr
                ? "var(--e-text)"
                : isPast
                  ? "var(--e-muted)"
                  : "var(--e-border)";
              return (
                <div
                  key={`${i}-${snap.timestamp ?? i}`}
                  className="u-bar"
                  style={{ height: `${heightPct}%`, backgroundColor: bg }}
                />
              );
            })}
            <div className="u-scrub-head" style={{ left: `${pct}%` }} />
            <input
              type="range"
              min={0}
              max={Math.max(0, barCount - 1)}
              value={activeIndex}
              onPointerDown={(e) => {
                e.currentTarget.setPointerCapture(e.pointerId);
              }}
              onChange={(e) => onChangeIndex(parseInt(e.target.value, 10))}
              className="scrubber-range"
              aria-label="Scrub pipeline or QBAF progression"
            />
          </div>

          <span className="text-fine font-mono text-app-muted u-num shrink-0 px-1">
            {activeIndex + 1}/{barCount}
            {activeSnap && Number.isFinite(activeSnap.mean)
              ? ` · ${(activeSnap.mean * 100).toFixed(0)}%`
              : ""}
          </span>

          {onResetLive && (
            <button
              type="button"
              onClick={onResetLive}
              className="px-2 py-1 rounded text-fine font-medium bg-app-bg hover:bg-app-subtle text-app-muted hover:text-app-heading border border-app-border-subtle cursor-pointer shrink-0 flex items-center gap-1"
              title="Jump to latest state"
            >
              <RotateCcw className="w-3 h-3" />
              <span>Now</span>
            </button>
          )}
        </>
      )}

      {isDiffActive && (
        <div
          role="group"
          aria-label="Run Diff Scrub Mode"
          className="inline-flex items-center p-0.5 bg-app-bg rounded border border-app-border gap-0.5 shrink-0"
        >
          {(["run_a", "diff", "run_b"] as const).map((mode) => (
            <button
              key={mode}
              type="button"
              onClick={() => setScrubMode(mode)}
              className={`px-2 py-0.5 rounded text-fine font-medium cursor-pointer ${
                scrubMode === mode
                  ? "bg-app-subtle text-app-heading border border-app-border"
                  : "text-app-muted hover:text-app-heading"
              }`}
            >
              {mode === "run_a" ? "Run A" : mode === "run_b" ? "Run B" : "Diff"}
            </button>
          ))}
        </div>
      )}
    </div>
  );
};
