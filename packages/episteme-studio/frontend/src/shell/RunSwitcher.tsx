import React, { useEffect, useMemo, useRef, useState } from "react";
import { Check, ChevronDown, GitCompare, Layers, Search, X } from "lucide-react";
import { useRunsStore } from "../store/runsStore";
import { useDiffStore } from "../store/diffStore";
import type { RunSummary } from "../api/types";

export interface RunSwitcherProps {
  activeRunId: string | null;
  onSelectRun: (runId: string) => void;
  onOpenRunsCatalog: () => void;
  onOpenConfigDiff?: (baseRunId: string, targetRunId: string) => void;
}

const getRunLabel = (run: RunSummary): string => {
  if (run.primary_input) {
    return run.primary_input.split(/[/\\]/).pop() || run.primary_input;
  }
  if (run.input_sources && run.input_sources[0]) {
    return run.input_sources[0].split(/[/\\]/).pop() || run.input_sources[0];
  }
  return run.run_id.slice(0, 12);
};

const getStatusDot = (status: string) => {
  switch (status) {
    case "completed":
      return <span className="w-2 h-2 rounded-full bg-emerald-600 dark:bg-emerald-500 shrink-0" />;
    case "running":
      return (
        <span className="relative flex h-2 w-2 shrink-0">
          <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-blue-500 opacity-75" />
          <span className="relative inline-flex rounded-full h-2 w-2 bg-blue-600" />
        </span>
      );
    case "failed":
      return <span className="w-2 h-2 rounded-full bg-rose-600 dark:bg-rose-500 shrink-0" />;
    case "aborted":
      return <span className="w-2 h-2 rounded-full bg-amber-600 dark:bg-amber-500 shrink-0" />;
    default:
      return <span className="w-2 h-2 rounded-full bg-app-border shrink-0" />;
  }
};

export const RunSwitcher: React.FC<RunSwitcherProps> = ({
  activeRunId,
  onSelectRun,
  onOpenRunsCatalog,
  onOpenConfigDiff,
}) => {
  const [isOpen, setIsOpen] = useState(false);
  const [query, setQuery] = useState("");
  const containerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const { runs } = useRunsStore();
  const {
    isDiffActive,
    baseRunId,
    targetRunId,
    setIsCompareModalOpen,
    closeDiff,
  } = useDiffStore();

  const activeRun = useMemo(
    () => runs.find((r) => r.run_id === activeRunId) ?? null,
    [runs, activeRunId],
  );

  const filteredRuns = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return runs.slice(0, 30);
    return runs
      .filter((r) => {
        const label = getRunLabel(r).toLowerCase();
        return (
          r.run_id.toLowerCase().includes(q) ||
          label.includes(q) ||
          r.status.toLowerCase().includes(q)
        );
      })
      .slice(0, 30);
  }, [runs, query]);

  useEffect(() => {
    if (!isOpen) return;
    const handleOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setIsOpen(false);
      }
    };
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === "Escape") setIsOpen(false);
    };
    document.addEventListener("mousedown", handleOutside);
    window.addEventListener("keydown", handleEsc);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      window.removeEventListener("keydown", handleEsc);
    };
  }, [isOpen]);

  useEffect(() => {
    if (isOpen) {
      setTimeout(() => inputRef.current?.focus(), 20);
    } else {
      setQuery("");
    }
  }, [isOpen]);

  return (
    <div className="flex items-center gap-2 shrink-0">
      <div ref={containerRef} className="relative">
        <button
          type="button"
          onClick={() => setIsOpen((v) => !v)}
          className="app-control h-7 px-2.5 inline-flex items-center gap-2 rounded-control border border-app-border bg-app-bg hover:bg-app-subtle text-small text-app-heading transition-colors cursor-pointer max-w-[240px]"
          title={activeRun ? `${getRunLabel(activeRun)} (${activeRun.run_id})` : "Switch active run (⌘P)"}
          aria-expanded={isOpen}
          aria-haspopup="listbox"
        >
          {activeRun ? getStatusDot(activeRun.status) : <Layers className="w-3.5 h-3.5 text-app-muted shrink-0" />}
          <span className="truncate font-medium">
            {activeRun ? getRunLabel(activeRun) : activeRunId ? activeRunId.slice(0, 12) : "Select Run"}
          </span>
          {activeRun && (
            <span className="font-mono text-fine text-app-muted hidden xl:inline shrink-0">
              {activeRun.run_id.slice(0, 8)}
            </span>
          )}
          <ChevronDown className="w-3.5 h-3.5 text-app-muted shrink-0" />
        </button>

        {isOpen && (
          <div className="absolute left-0 mt-1.5 w-80 rounded-lg border border-app-border bg-app-surface shadow-xl z-50 overflow-hidden flex flex-col">
            <div className="flex items-center gap-2 px-3 py-2 border-b border-app-border bg-app-bg">
              <Search className="w-3.5 h-3.5 text-app-muted shrink-0" />
              <input
                ref={inputRef}
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Filter runs by ID, input, status..."
                className="w-full bg-transparent text-small text-app-heading placeholder:text-app-muted focus:outline-none"
              />
            </div>

            <div className="max-h-72 overflow-y-auto py-1" role="listbox">
              {filteredRuns.length === 0 ? (
                <div className="px-3 py-4 text-center text-fine text-app-muted">
                  No matching runs
                </div>
              ) : (
                filteredRuns.map((run) => {
                  const selected = run.run_id === activeRunId;
                  return (
                    <button
                      key={run.run_id}
                      type="button"
                      role="option"
                      aria-selected={selected}
                      onClick={() => {
                        setIsOpen(false);
                        onSelectRun(run.run_id);
                      }}
                      className={`w-full px-3 py-1.5 text-left flex items-center justify-between gap-2 transition-colors cursor-pointer ${
                        selected
                          ? "bg-app-subtle text-app-heading"
                          : "hover:bg-app-subtle/60 text-app-text"
                      }`}
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        {getStatusDot(run.status)}
                        <div className="min-w-0">
                          <div className="text-small font-medium truncate">
                            {getRunLabel(run)}
                          </div>
                          <div className="text-fine font-mono text-app-muted truncate">
                            {run.run_id}
                          </div>
                        </div>
                      </div>
                      {selected && <Check className="w-3.5 h-3.5 text-app-heading shrink-0" />}
                    </button>
                  );
                })
              )}
            </div>

            <div className="border-t border-app-border bg-app-bg px-3 py-1.5 flex items-center justify-between">
              <button
                type="button"
                onClick={() => {
                  setIsOpen(false);
                  onOpenRunsCatalog();
                }}
                className="text-fine font-medium text-app-muted hover:text-app-heading cursor-pointer"
              >
                All Runs ({runs.length})
              </button>
              <span className="text-fine font-mono text-app-muted">⌘P</span>
            </div>
          </div>
        )}
      </div>

      {/* A/B Diff Pill */}
      {isDiffActive && baseRunId && targetRunId ? (
        <div className="inline-flex items-center rounded-control border border-blue-500/30 bg-blue-500/10 text-blue-600 dark:text-blue-400 text-fine font-medium overflow-hidden">
          <button
            type="button"
            onClick={() => onOpenConfigDiff?.(baseRunId, targetRunId)}
            className="px-2 h-7 inline-flex items-center gap-1.5 hover:bg-blue-500/15 cursor-pointer"
            title={`Open A/B Config Diff (${baseRunId} vs ${targetRunId})`}
          >
            <GitCompare className="w-3.5 h-3.5 shrink-0" />
            <span className="font-mono">
              {baseRunId.slice(0, 6)}⇄{targetRunId.slice(0, 6)}
            </span>
          </button>
          <button
            type="button"
            onClick={() => closeDiff()}
            className="px-1.5 h-7 hover:bg-blue-500/20 border-l border-blue-500/20 cursor-pointer"
            title="Exit A/B Diff"
            aria-label="Exit A/B Diff"
          >
            <X className="w-3 h-3" />
          </button>
        </div>
      ) : (
        <button
          type="button"
          onClick={() => setIsCompareModalOpen(true)}
          className="app-control h-7 px-2 inline-flex items-center gap-1.5 rounded-control border border-app-border bg-transparent hover:bg-app-subtle text-fine font-medium text-app-muted hover:text-app-heading transition-colors cursor-pointer"
          title="Compare two runs (A/B Diff)"
        >
          <GitCompare className="w-3.5 h-3.5 shrink-0" />
          <span className="hidden lg:inline">A/B Diff</span>
        </button>
      )}
    </div>
  );
};
