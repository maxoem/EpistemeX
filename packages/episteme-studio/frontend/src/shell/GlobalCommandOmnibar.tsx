import React, {useCallback, useEffect, useMemo, useRef, useState} from "react";
import {Command} from "cmdk";
import {Button} from "@/ui/Button";
import {Dialog, DialogClose} from "@/ui/Dialog";
import {
    Activity,
    ArrowRight,
    BringToFront,
    CheckSquare,
    Circle,
    Cpu,
    Database,
    Download,
    FileCode,
    FileSpreadsheet,
    FileText,
    Image,
    Layers,
    Network,
    Play,
    Search,
    Settings,
    Shapes,
} from "lucide-react";
import type {RunSummary, SearchHit, StudioNode} from "../api/types";
import {useSearchQuery} from "../api/queries";
import {useRunsStore} from "../store/runsStore";
import {useProjectSettingsStore} from "../store/projectSettingsStore";
import {useDocViewerStore} from "../store/docViewerStore";
import {
  formatLayerBadge,
  resolveSearchHitAction,
  SEARCH_DEBOUNCE_MS,
  splitSnippetHighlights,
} from "./omnibarSearch";

import type {StudioTab} from "../router/searchParams";

interface GlobalCommandOmnibarProps {
  nodes?: StudioNode[];
  onSelectNode: (node: StudioNode) => void;
  activeTab: StudioTab;
  setActiveTab: (tab: StudioTab) => void;
  onOpenSettings: (opener: HTMLElement | null) => void;
  onOpenCreds: () => void;
  className?: string;
}

const INITIAL_SWITCHER_RUNS = 20;
const SWITCHER_RUNS_STEP = 30;

const getRunDocName = (run: RunSummary): string => {
  if (run.primary_input) {
    return run.primary_input.split(/[/\\]/).pop() || run.primary_input;
  }
  if (run.input_sources && run.input_sources[0]) {
    return run.input_sources[0].split(/[/\\]/).pop() || run.input_sources[0];
  }
  return "default";
};

const getRunSearchText = (run: RunSummary, docName: string): string => {
  const tags = run.tags && run.tags.length > 0 ? run.tags.join(" ") : "";
  return `${run.run_id} ${run.primary_input || ""} ${docName} ${run.status} ${tags}`.trim();
};

const matchesRunQuery = (run: RunSummary, query: string): boolean => {
  const tokens = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (tokens.length === 0) return true;
  const haystack = getRunSearchText(run, getRunDocName(run)).toLowerCase();
  return tokens.every((token) => haystack.includes(token));
};

const formatDuration = (seconds?: number | null): string => {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 1) return `${Math.round(seconds * 1000)}ms`;
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  if (m < 60) return `${m}m ${s}s`;
  const h = Math.floor(m / 60);
  const rm = Math.round(m % 60);
  return `${h}h ${rm}m`;
};

const getStatusPip = (status: string) => {
  switch (status) {
    case "completed":
      return <span className="w-2 h-2 rounded-full bg-[#059669] shrink-0" />;
    case "running":
      return (
        <span className="relative flex h-2 w-2 shrink-0">
          <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-[#2563EB] opacity-75" />
          <span className="relative inline-flex rounded-full h-2 w-2 bg-[#2563EB]" />
        </span>
      );
    case "failed":
      return <span className="w-2 h-2 rounded-full bg-[#E11D48] shrink-0" />;
    case "aborted":
      return <span className="w-2 h-2 rounded-full bg-[#D97706] shrink-0" />;
    default:
      return <span className="w-2 h-2 rounded-full bg-[#64748B] dark:bg-[#A1A1AA] shrink-0" />;
  }
};

export const GlobalCommandOmnibar: React.FC<GlobalCommandOmnibarProps> = ({
  nodes = [],
  onSelectNode,
  activeTab,
  setActiveTab,
  onOpenSettings,
  onOpenCreds,
  className,
}) => {
  const [isOpen, setIsOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const returnFocusRef = useRef<HTMLElement | null>(null);
  const afterCloseRef = useRef<(() => void) | null>(null);
  const [paletteMode, setPaletteMode] = useState<"all" | "runs">("all");
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [switcherLimit, setSwitcherLimit] = useState(INITIAL_SWITCHER_RUNS);
  const {
    runs,
    selectRun,
    selectedRunId,
    selectedRunDetail,
    setFocusedNodeId,
    capabilities,
    activeDataSource,
    setActiveDataSource,
  } = useRunsStore();
  const { openProjectSettings } = useProjectSettingsStore();
  const { openDocViewer } = useDocViewerStore();

  useEffect(() => {
    const trimmed = search.trim();
    if (!trimmed) {
      setDebouncedSearch("");
      return;
    }
    const timer = setTimeout(() => {
      setDebouncedSearch(trimmed);
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [search]);

  const searchQuery = useSearchQuery({
    q: paletteMode === "all" && isOpen ? debouncedSearch : "",
    runId: selectedRunId,
    layers: "0,1,2,3",
    limit: 50,
  });
  const serverHits = searchQuery.data?.hits ?? [];

  /** Open another dialog after Radix releases the palette's focus scope. */
  const closeAndOpen = useCallback((openDialog: () => void) => {
    afterCloseRef.current = openDialog;
    setIsOpen(false);
  }, []);

  const openPreferences = useCallback(() => {
    const opener = returnFocusRef.current;
    onOpenSettings(opener?.isConnected ? opener : triggerRef.current);
  }, [onOpenSettings]);

  useEffect(() => {
    const openFrom = (mode: "all" | "runs", opener: Element | null) => {
      if (!isOpen) {
        returnFocusRef.current = opener instanceof HTMLElement && opener !== document.body
          ? opener
          : triggerRef.current;
      }
      setPaletteMode(mode);
      setIsOpen(true);
    };

    const handleKeyDown = (e: KeyboardEvent) => {
      const target = e.target instanceof HTMLElement ? e.target : null;
      const modal = target?.closest('[aria-modal="true"]');
      if (e.defaultPrevented || (modal && !modal.contains(searchInputRef.current))) return;

      const searchInput = searchInputRef.current;
      if ((e.key === "p" || e.key === "P") && (e.metaKey || e.ctrlKey) && !e.shiftKey) {
        e.preventDefault();
        openFrom("runs", document.activeElement);
        searchInput?.focus();
      } else if (
        (e.key === "k" && (e.metaKey || e.ctrlKey)) ||
        (e.key === "/" &&
          !isOpen &&
          !target?.isContentEditable &&
          !(e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement))
      ) {
        e.preventDefault();
        if (isOpen) {
          setPaletteMode("all");
          setIsOpen(false);
        } else {
          openFrom("all", document.activeElement);
        }
      } else if (isOpen && (e.metaKey || e.ctrlKey) && e.key === ",") {
        e.preventDefault();
        closeAndOpen(openPreferences);
      }
    };

    const handleOpenRunSwitcher = (event: Event) => {
      const opener = event instanceof CustomEvent && event.detail instanceof HTMLElement
        ? event.detail
        : document.activeElement;
      openFrom("runs", opener);
    };

    window.addEventListener("keydown", handleKeyDown, true);
    window.addEventListener("episteme-open-run-switcher", handleOpenRunSwitcher);
    return () => {
      window.removeEventListener("keydown", handleKeyDown, true);
      window.removeEventListener("episteme-open-run-switcher", handleOpenRunSwitcher);
    };
  }, [closeAndOpen, isOpen, openPreferences]);

  useEffect(() => {
    setSwitcherLimit(INITIAL_SWITCHER_RUNS);
  }, [isOpen, paletteMode, search]);

  // Group nodes by layer for structured search results
  const l3Nodes = nodes.filter((n) => n.layer === 3);
  const l2Nodes = nodes.filter((n) => n.layer === 2 || !n.layer);
  const l1Nodes = nodes.filter((n) => n.layer === 1);

  // Filter all runs by search query before capping so older/demo runs remain searchable
  const trimmedSearch = search.trim();
  const matchingRuns = useMemo(
    () => (trimmedSearch ? runs.filter((r) => matchesRunQuery(r, trimmedSearch)) : runs),
    [runs, trimmedSearch],
  );
  const recentRuns = trimmedSearch ? matchingRuns.slice(0, 20) : matchingRuns.slice(0, 5);
  const switcherRuns = matchingRuns.slice(0, switcherLimit);

  const isUsingNeo4j = activeDataSource === "neo4j" && Boolean(capabilities?.neo4j);

  return (
    <>
      {/* Collapsed Omnipresent Command Trigger: Borderless with Search icon + ⌘K */}
      <button
        ref={triggerRef}
        type="button"
        onClick={() => {
          returnFocusRef.current = triggerRef.current;
          setIsOpen(true);
        }}
        className={
          className ||
          "app-control h-7 px-2 inline-flex items-center gap-1.5 text-app-muted hover:text-app-heading rounded-control border-0 bg-transparent hover:bg-app-subtle/50 transition-colors cursor-pointer shrink-0 select-none"
        }
        title="Command Palette (⌘K)"
        aria-label="Command Palette"
        aria-haspopup="dialog"
        aria-expanded={isOpen}
      >
        <Search className="w-3.5 h-3.5 text-app-heading transition-colors shrink-0" />
        <span className="font-mono text-fine text-app-muted/80 tracking-tight select-none">
          ⌘K
        </span>
      </button>

      <Dialog
        variant="palette"
        open={isOpen}
        onOpenChange={setIsOpen}
        returnFocusRef={returnFocusRef}
        initialFocusRef={searchInputRef}
        title="Command Palette"
        description="Search for commands, runs, and graph nodes."
        onCloseAutoFocus={(event) => {
          const openDialog = afterCloseRef.current;
          if (openDialog) {
            afterCloseRef.current = null;
            event.preventDefault();
            openDialog();
          } else if (!returnFocusRef.current?.isConnected) {
            returnFocusRef.current = triggerRef.current;
          }
        }}
      >
              <Command className="w-full min-h-0 flex flex-col" label="Command search" loop>
                {/* Search Input Bar */}
                <div
                  className="flex shrink-0 items-center px-4 border-b border-app-border bg-app-surface gap-2"
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && event.target instanceof HTMLButtonElement) {
                      event.stopPropagation();
                    }
                  }}
                >
                  <Search className="w-4 h-4 text-app-heading shrink-0" />
                  <Command.Input
                    ref={searchInputRef}
                    value={search}
                    onValueChange={setSearch}
                    placeholder={
                      paletteMode === "runs"
                        ? "Switch active run by document or hash (↑ ↓ to navigate, ↵ to switch)..."
                        : "Type a command, Cypher query, node label, or run ID..."
                    }
                    className="flex-1 min-w-0 w-full py-3 bg-transparent text-app-heading text-body placeholder:text-app-muted focus:outline-none font-sans"
                  />
                  <div className="flex items-center gap-1 shrink-0">
                    <button
                      type="button"
                      aria-pressed={paletteMode === "all"}
                      onClick={() => setPaletteMode("all")}
                      className={`px-2 py-0.5 rounded text-fine transition-colors cursor-pointer ${
                        paletteMode === "all"
                          ? "bg-app-heading text-app-bg font-semibold"
                          : "text-app-muted hover:text-app-heading bg-app-subtle/50 border border-app-border"
                      }`}
                    >
                      Commands (⌘K)
                    </button>
                    <button
                      type="button"
                      aria-pressed={paletteMode === "runs"}
                      onClick={() => setPaletteMode("runs")}
                      className={`px-2 py-0.5 rounded text-fine transition-colors cursor-pointer ${
                        paletteMode === "runs"
                          ? "bg-app-heading text-app-bg font-semibold"
                          : "text-app-muted hover:text-app-heading bg-app-subtle/50 border border-app-border"
                      }`}
                    >
                      Runs (⌘P)
                    </button>
                  </div>
                  <DialogClose asChild>
                    <Button variant="ghost" aria-label="Close command palette" className="ml-1 shrink-0 border-app-border bg-app-subtle px-1.5 py-0.5 font-mono text-fine text-app-muted">
                      Esc
                    </Button>
                  </DialogClose>
                </div>

              {/* Categorical Results & Actions List */}
              <Command.List
                onScroll={(e) => {
                  if (paletteMode !== "runs" || switcherLimit >= matchingRuns.length) return;
                  const el = e.currentTarget;
                  if (el.scrollTop + el.clientHeight >= el.scrollHeight - 48) {
                    setSwitcherLimit((prev) => Math.min(prev + SWITCHER_RUNS_STEP, matchingRuns.length));
                  }
                }}
                className="min-h-0 max-h-96 overflow-y-auto p-2 scrollbar-thin"
              >
                <Command.Empty className="p-6 text-center text-small text-app-muted">
                  No matching results or actions found.
                </Command.Empty>

                {/* Dedicated Run Switcher Grid View (Linear-style high density) */}
                {paletteMode === "runs" && (
                  <Command.Group
                    heading={`Switch Active Pipeline Run (${matchingRuns.length} available)`}
                    className="px-2 py-1.5 [&_[cmdk-group-heading]]:text-fine [&_[cmdk-group-heading]]:font-semibold [&_[cmdk-group-heading]]:text-app-muted [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-wider [&_[cmdk-group-heading]]:mb-1.5"
                  >
                    {/* Linear-style Grid Column Headers */}
                    <div className="px-3 py-1 text-fine uppercase text-app-muted flex items-center justify-between border-b border-app-border mb-1">
                      <div className="flex items-center gap-2 flex-1">
                        <span>Target Document / Run</span>
                      </div>
                      <div className="flex items-center gap-4 text-right">
                        <span className="w-16">Yield</span>
                        <span className="w-16">Duration</span>
                        <span className="w-16">Cache</span>
                        <span className="w-20 text-center">Status</span>
                      </div>
                    </div>

                    {switcherRuns.map((r: RunSummary) => {
                      const docName = getRunDocName(r);
                      const durStr = formatDuration(r.duration_seconds);
                      const isSelected = selectedRunId === r.run_id;

                      return (
                        <Command.Item
                          key={r.run_id}
                          value={getRunSearchText(r, docName)}
                          onSelect={() => {
                            selectRun(r.run_id);
                            if (activeTab !== "runs" && activeTab !== "graph") {
                              setActiveTab("runs");
                            }
                            setIsOpen(false);
                          }}
                          className="flex items-center justify-between px-3 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                        >
                          <div className="flex items-center gap-2.5 min-w-0 flex-1">
                            {getStatusPip(r.status)}
                            <span className="font-medium truncate max-w-[240px] text-app-heading">
                              {docName}
                            </span>
                            <span className="font-mono text-fine text-app-muted shrink-0">
                              #{r.run_id.slice(0, 8)}
                            </span>
                            {isSelected && (
                              <span className="px-1.5 py-0.2 rounded text-fine bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20 shrink-0">
                                active
                              </span>
                            )}
                          </div>

                          <div className="flex items-center gap-4 text-fine u-num shrink-0 text-right">
                            <span className="w-16 text-app-muted">
                              {r.artifact_count.toLocaleString()} art
                            </span>
                            <span className="w-16 text-app-muted">
                              {durStr}
                            </span>
                            <span className="w-16 text-app-muted">
                              {r.reused_phase_count !== undefined && r.reused_phase_count > 0 ? (
                                <span className="text-cyan-600 dark:text-cyan-400">cached</span>
                              ) : (
                                "—"
                              )}
                            </span>
                            <div className="w-20 flex justify-center">
                              <span
                                className={`px-1.5 py-0.5 rounded text-fine uppercase font-semibold border ${
                                  r.status === "completed"
                                    ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/30"
                                    : r.status === "running"
                                    ? "bg-blue-500/10 text-blue-600 dark:text-blue-400 border-blue-500/30"
                                    : r.status === "failed"
                                    ? "bg-rose-500/10 text-rose-600 dark:text-rose-400 border-rose-500/30"
                                    : "bg-app-subtle text-app-muted border-app-border"
                                }`}
                              >
                                {r.status}
                              </span>
                            </div>
                          </div>
                        </Command.Item>
                      );
                    })}
                    {switcherRuns.length < matchingRuns.length && (
                      <div className="px-3 py-2 text-center">
                        <button
                          type="button"
                          onClick={() =>
                            setSwitcherLimit((prev) =>
                              Math.min(prev + SWITCHER_RUNS_STEP, matchingRuns.length),
                            )
                          }
                          className="text-fine text-app-muted hover:text-app-heading transition-colors cursor-pointer"
                        >
                          Showing {switcherRuns.length} of {matchingRuns.length} runs · Scroll or click to load more
                        </button>
                      </div>
                    )}
                  </Command.Group>
                )}

                {/* In "all" mode, render standard command groups */}
                {paletteMode === "all" && (
                  <>

                {/* Categorical Header: System Actions */}
                <Command.Group
                  heading="Actions & Workflows"
                  className="px-2 py-1.5 [&_[cmdk-group-heading]]:text-fine [&_[cmdk-group-heading]]:font-semibold [&_[cmdk-group-heading]]:text-app-muted [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-wider [&_[cmdk-group-heading]]:mb-1.5"
                >
                  <Command.Item
                    value="Launch Staged Pipeline Run New Run Execution"
                    onSelect={() => {
                      setIsOpen(false);
                      if (activeTab !== "config") {
                        setActiveTab("config");
                      }
                      window.dispatchEvent(new CustomEvent("episteme-launch-run"));
                    }}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Play className="w-3.5 h-3.5 text-blue-500 shrink-0" />
                      <span className="font-medium truncate">Run Pipeline / Launch Execution</span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">
                      Action
                    </span>
                  </Command.Item>

                  <Command.Item
                    value="Export Graph Snapshot GraphML Gephi Scientific Topology"
                    onSelect={() => {
                      setIsOpen(false);
                      window.dispatchEvent(
                        new CustomEvent("episteme-export-graph", { detail: { format: "graphml" } })
                      );
                    }}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <FileCode className="w-3.5 h-3.5 text-purple-400 shrink-0" />
                      <span className="font-medium truncate">Export Graph ML (.graphml)</span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">
                      Gephi/yEd
                    </span>
                  </Command.Item>

                  <Command.Item
                    value="Export Graph Snapshot GEXF NetworkX Network Model"
                    onSelect={() => {
                      setIsOpen(false);
                      window.dispatchEvent(
                        new CustomEvent("episteme-export-graph", { detail: { format: "gexf" } })
                      );
                    }}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <FileSpreadsheet className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                      <span className="font-medium truncate">Export Graph GEXF (.gexf)</span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">
                      NetworkX
                    </span>
                  </Command.Item>

                  <Command.Item
                    value="Export Graph Snapshot Raw JSON Topology Nodes Edges"
                    onSelect={() => {
                      setIsOpen(false);
                      window.dispatchEvent(
                        new CustomEvent("episteme-export-graph", { detail: { format: "json" } })
                      );
                    }}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Download className="w-3.5 h-3.5 text-app-muted shrink-0" />
                      <span className="font-medium truncate">Export Raw Node/Edge JSON</span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">
                      Native
                    </span>
                  </Command.Item>

                  <Command.Item
                    value="Export Graph Snapshot High Resolution PNG Raster Render"
                    onSelect={() => {
                      setIsOpen(false);
                      window.dispatchEvent(
                        new CustomEvent("episteme-export-graph", { detail: { format: "png" } })
                      );
                    }}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Image className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                      <span className="font-medium truncate">Export High-Res PNG Render</span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">
                      Raster
                    </span>
                  </Command.Item>

                  <Command.Item
                    value="Export Graph Snapshot Vector SVG Publication Render"
                    onSelect={() => {
                      setIsOpen(false);
                      window.dispatchEvent(
                        new CustomEvent("episteme-export-graph", { detail: { format: "svg" } })
                      );
                    }}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Image className="w-3.5 h-3.5 text-pink-400 shrink-0" />
                      <span className="font-medium truncate">Export Vector SVG Render</span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">
                      Vector
                    </span>
                  </Command.Item>

                  <Command.Item
                    value="Switch Active Data Source Neo4j Live Artifact Store"
                    disabled={selectedRunDetail?.status === "running"}
                    onSelect={() => {
                      setIsOpen(false);
                      if (selectedRunDetail?.status === "running") {
                        return;
                      }
                      if (capabilities?.neo4j) {
                        setActiveDataSource(isUsingNeo4j ? "artifacts" : "neo4j");
                      }
                    }}
                    className={`flex items-center justify-between px-2.5 py-2 rounded-md text-small text-app-text transition-colors ${
                      selectedRunDetail?.status === "running"
                        ? "opacity-50 cursor-not-allowed"
                        : "cursor-pointer hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading"
                    }`}
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Database className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
                      <span className="font-medium truncate">
                        {selectedRunDetail?.status === "running"
                          ? "Data Source: Locked to Neo4j (Run in progress)"
                          : `Switch Data Source: ${isUsingNeo4j ? "Artifact Store" : "Neo4j Live"}`}
                      </span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">
                      Storage
                    </span>
                  </Command.Item>

                  <Command.Item
                    value="Configure Project Infrastructure & Langfuse Telemetry"
                    onSelect={() => closeAndOpen(openProjectSettings)}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Activity className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                      <span className="font-medium truncate">Project Infrastructure & Telemetry Settings</span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">
                      Settings
                    </span>
                  </Command.Item>

                  <Command.Item
                    value="Studio Preferences Theme Appearance Physics Graph Settings"
                    onSelect={() => closeAndOpen(openPreferences)}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Settings className="w-3.5 h-3.5 text-app-muted shrink-0" />
                      <span className="font-medium truncate">Studio Preferences & Visual Physics</span>
                    </div>
                    <span className="text-fine font-mono text-app-muted shrink-0">
                      ⌘,
                    </span>
                  </Command.Item>

                  <Command.Item
                    value="Configure Neo4j Database Connection Credentials Bolt"
                    onSelect={() => closeAndOpen(onOpenCreds)}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Database className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
                      <span className="font-medium truncate">Configure Neo4j Connection & Credentials</span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">
                      Auth
                    </span>
                  </Command.Item>
                </Command.Group>

                {/* Categorical Header: Navigation Modules */}
                <Command.Group
                  heading="Run Workbench"
                  className="px-2 py-1.5 mt-2 [&_[cmdk-group-heading]]:text-fine [&_[cmdk-group-heading]]:font-semibold [&_[cmdk-group-heading]]:text-app-muted [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-wider [&_[cmdk-group-heading]]:mb-1.5"
                >
                  <Command.Item
                    value="Go to Run Overview Corpus Pipeline History"
                    onSelect={() => {
                      setActiveTab("runs");
                      setIsOpen(false);
                    }}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Layers className="w-3.5 h-3.5 text-purple-400 shrink-0" />
                      <span className="font-medium truncate">Overview</span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">Run</span>
                  </Command.Item>

                  <Command.Item
                    value="Go to Graph Explorer Network Visualization"
                    onSelect={() => {
                      setActiveTab("graph");
                      setIsOpen(false);
                    }}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Network className="w-3.5 h-3.5 text-blue-500 shrink-0" />
                      <span className="font-medium truncate">Graph</span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">Run</span>
                  </Command.Item>

                  <Command.Item
                    value="Go to Docs L1 Source Documents Chunks Viewer"
                    onSelect={() => {
                      setActiveTab("docs");
                      setIsOpen(false);
                    }}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <FileText className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                      <span className="font-medium truncate">Docs</span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">Run</span>
                  </Command.Item>

                  <Command.Item
                    value="Go to Review HITL Epistemic Queues Triage"
                    onSelect={() => {
                      setActiveTab("review");
                      setIsOpen(false);
                    }}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <CheckSquare className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
                      <span className="font-medium truncate">Review</span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">Run</span>
                  </Command.Item>

                  <Command.Item
                    value="Go to Search FTS5 Corpus Lookup"
                    onSelect={() => {
                      setActiveTab("search");
                      setIsOpen(false);
                    }}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Search className="w-3.5 h-3.5 text-cyan-400 shrink-0" />
                      <span className="font-medium truncate">Search</span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">Run</span>
                  </Command.Item>
                </Command.Group>

                <Command.Group
                  heading="Lab & Global"
                  className="px-2 py-1.5 mt-2 [&_[cmdk-group-heading]]:text-fine [&_[cmdk-group-heading]]:font-semibold [&_[cmdk-group-heading]]:text-app-muted [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-wider [&_[cmdk-group-heading]]:mb-1.5"
                >
                  <Command.Item
                    value="Go to Execute Pipeline Phase Configuration ConfigEditor"
                    onSelect={() => {
                      setActiveTab("config");
                      setIsOpen(false);
                    }}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <BringToFront className="w-3.5 h-3.5 text-red-400 shrink-0" />
                      <span className="font-medium truncate">Execute</span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">Lab</span>
                  </Command.Item>

                  <Command.Item
                    value="Go to Evaluate Knowledge Graph Evaluation Workbench Benchmarks Calibration Leaderboard"
                    onSelect={() => {
                      setActiveTab("evaluation");
                      setIsOpen(false);
                    }}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Activity className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                      <span className="font-medium truncate">Evaluate</span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">Lab</span>
                  </Command.Item>

                  <Command.Item
                    value="Go to Ontology TBox Schema Polarity Matrix Unmapped Predicates"
                    onSelect={() => {
                      setActiveTab("ontology");
                      setIsOpen(false);
                    }}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Shapes className="w-3.5 h-3.5 text-violet-400 shrink-0" />
                      <span className="font-medium truncate">Ontology</span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">Lab</span>
                  </Command.Item>

                  <Command.Item
                    value="Go to Settings Models Decision Engine Cypher Console Connections"
                    onSelect={() => {
                      setActiveTab("settings");
                      setIsOpen(false);
                    }}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Cpu className="w-3.5 h-3.5 text-blue-400 shrink-0" />
                      <span className="font-medium truncate">Settings</span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">Lab</span>
                  </Command.Item>

                  <Command.Item
                    value="Go to Cypher Console Neo4j Query Editor"
                    onSelect={() => {
                      setActiveTab("cypher");
                      setIsOpen(false);
                    }}
                    className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Database className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
                      <span className="font-medium truncate">Cypher Console</span>
                    </div>
                    <span className="text-fine text-app-muted shrink-0">Settings</span>
                  </Command.Item>
                </Command.Group>

                {/* Categorical Header: Pipeline Runs */}
                {recentRuns.length > 0 && (
                  <Command.Group
                    heading="Pipeline Runs"
                    className="px-2 py-1.5 mt-2 [&_[cmdk-group-heading]]:text-fine [&_[cmdk-group-heading]]:font-semibold [&_[cmdk-group-heading]]:text-app-muted [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-wider [&_[cmdk-group-heading]]:mb-1.5"
                  >
                    {recentRuns.map((r: RunSummary) => {
                      const docName = getRunDocName(r);
                      const durStr = formatDuration(r.duration_seconds);

                      return (
                        <Command.Item
                          key={r.run_id}
                          value={`${getRunSearchText(r, docName)} run`}
                          onSelect={() => {
                            selectRun(r.run_id);
                            if (activeTab !== "runs" && activeTab !== "graph") {
                              setActiveTab("runs");
                            }
                            setIsOpen(false);
                          }}
                          className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                        >
                          <div className="flex items-center gap-2 min-w-0 flex-1">
                            {getStatusPip(r.status)}
                            <span className="font-mono text-fine text-app-muted shrink-0">
                              #{r.run_id.slice(0, 8)}
                            </span>
                            <span className="font-medium truncate max-w-[200px] text-app-heading">
                              {docName}
                            </span>
                          </div>
                          <div className="flex items-center gap-3 text-fine u-num shrink-0">
                            <span className="text-app-muted">
                              {r.artifact_count.toLocaleString()} art
                            </span>
                            <span className="text-app-muted">
                              {durStr}
                            </span>
                            <span
                              className={`px-1.5 py-0.2 rounded border ${
                                r.status === "completed"
                                  ? "bg-emerald-500/10 text-emerald-500 border-emerald-500/30"
                                  : r.status === "running"
                                  ? "bg-blue-500/10 text-blue-400 border-blue-500/30"
                                  : "bg-app-subtle text-app-muted border-app-border"
                              }`}
                            >
                              {r.status}
                            </span>
                            <ArrowRight className="w-3 h-3 text-app-muted" />
                          </div>
                        </Command.Item>
                      );
                    })}
                    {switcherRuns.length < matchingRuns.length && (
                      <div className="px-3 py-2 text-center">
                        <button
                          type="button"
                          onClick={() =>
                            setSwitcherLimit((prev) =>
                              Math.min(prev + SWITCHER_RUNS_STEP, matchingRuns.length),
                            )
                          }
                          className="text-fine text-app-muted hover:text-app-heading transition-colors cursor-pointer"
                        >
                          Showing {switcherRuns.length} of {matchingRuns.length} runs · Scroll or click to load more
                        </button>
                      </div>
                    )}
                  </Command.Group>
                )}

                {/* Categorical Header: Indexed Corpus Search (GET /api/search) */}
                {debouncedSearch.length > 0 && (serverHits.length > 0 || searchQuery.isFetching) && (
                  <Command.Group
                    heading={`Corpus Search (${serverHits.length})`}
                    className="px-2 py-1.5 mt-2 [&_[cmdk-group-heading]]:text-fine [&_[cmdk-group-heading]]:font-semibold [&_[cmdk-group-heading]]:text-app-muted [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-wider [&_[cmdk-group-heading]]:mb-1.5"
                  >
                    {serverHits.map((hit: SearchHit) => {
                      const badge = formatLayerBadge(hit.layer);
                      const segments = splitSnippetHighlights(hit.snippet);
                      return (
                        <Command.Item
                          key={`search-${hit.layer}-${hit.run_id}-${hit.id}`}
                          value={`${search} ${hit.title} ${hit.id} ${hit.kind} ${badge.shortLabel}`}
                          onSelect={() => {
                            const action = resolveSearchHitAction(hit);
                            if (action.kind === "run") {
                              selectRun(action.runId);
                              setActiveTab("runs");
                            } else if (action.kind === "l1_chunk") {
                              selectRun(action.runId);
                              openDocViewer({
                                runId: action.runId,
                                docId: action.docId,
                                chunkId: action.chunkId,
                              });
                            } else {
                              selectRun(action.runId);
                              const matchedNode = nodes.find((n) => n.id === action.nodeId);
                              if (matchedNode) {
                                onSelectNode(matchedNode);
                              } else {
                                setFocusedNodeId(action.nodeId);
                                setActiveTab("graph");
                              }
                            }
                            setIsOpen(false);
                          }}
                          className="flex flex-col gap-1 px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                        >
                          <div className="flex items-center justify-between gap-2 min-w-0">
                            <div className="flex items-center gap-2 min-w-0">
                              <span
                                className={`px-1.5 py-0.2 rounded border font-mono text-fine shrink-0 ${badge.toneClass}`}
                              >
                                {badge.shortLabel}
                              </span>
                              <span className="font-medium truncate text-app-heading">
                                {hit.title || hit.id}
                              </span>
                              <span className="text-fine font-mono text-app-muted shrink-0">
                                {hit.match_type ?? "bm25"}
                              </span>
                            </div>
                            <span className="text-fine font-mono text-app-muted truncate max-w-[120px] shrink-0">
                              {hit.id}
                            </span>
                          </div>
                          {segments.length > 0 && (
                            <p className="text-fine text-app-muted line-clamp-2 leading-relaxed">
                              {segments.map((seg, idx) =>
                                seg.highlighted ? (
                                  <mark key={idx} className="u-mark">
                                    {seg.text}
                                  </mark>
                                ) : (
                                  <React.Fragment key={idx}>{seg.text}</React.Fragment>
                                ),
                              )}
                            </p>
                          )}
                        </Command.Item>
                      );
                    })}
                  </Command.Group>
                )}

                {/* Categorical Header: Graph Nodes (Layer 3) */}
                {l3Nodes.length > 0 && (
                  <Command.Group
                    heading="TheoryNet & Arguments (L3)"
                    className="px-2 py-1.5 mt-2 [&_[cmdk-group-heading]]:text-fine [&_[cmdk-group-heading]]:font-semibold [&_[cmdk-group-heading]]:text-app-muted [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-wider [&_[cmdk-group-heading]]:mb-1.5"
                  >
                    {l3Nodes.slice(0, 20).map((node) => (
                      <Command.Item
                        key={node.id}
                        value={`${node.label || ""} ${node.id} ${node.type} L3 TheoryNet`}
                        onSelect={() => {
                          onSelectNode(node);
                          setIsOpen(false);
                        }}
                        className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <Circle className="w-2.5 h-2.5 fill-emerald-400 text-emerald-400 shrink-0" />
                          <span className="font-medium truncate">
                            {node.label || node.id}
                          </span>
                          <span className="text-fine font-mono text-app-muted bg-app-bg px-1 py-0.2 rounded border border-app-border shrink-0">
                            {node.type}
                          </span>
                        </div>
                        <div className="flex items-center gap-1 text-fine text-app-muted font-mono shrink-0">
                          <span className="truncate max-w-[120px]">{node.id}</span>
                          <ArrowRight className="w-3 h-3 text-app-muted" />
                        </div>
                      </Command.Item>
                    ))}
                  </Command.Group>
                )}

                {/* Categorical Header: Graph Nodes (Layer 2) */}
                {l2Nodes.length > 0 && (
                  <Command.Group
                    heading="Entities & Concepts (L2)"
                    className="px-2 py-1.5 mt-2 [&_[cmdk-group-heading]]:text-fine [&_[cmdk-group-heading]]:font-semibold [&_[cmdk-group-heading]]:text-app-muted [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-wider [&_[cmdk-group-heading]]:mb-1.5"
                  >
                    {l2Nodes.slice(0, 20).map((node) => (
                      <Command.Item
                        key={node.id}
                        value={`${node.label || ""} ${node.id} ${node.type} L2 Entity`}
                        onSelect={() => {
                          onSelectNode(node);
                          setIsOpen(false);
                        }}
                        className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <Circle className="w-2.5 h-2.5 fill-purple-400 text-purple-400 shrink-0" />
                          <span className="font-medium truncate">
                            {node.label || node.id}
                          </span>
                          <span className="text-fine font-mono text-app-muted bg-app-bg px-1 py-0.2 rounded border border-app-border shrink-0">
                            {node.type}
                          </span>
                        </div>
                        <div className="flex items-center gap-1 text-fine text-app-muted font-mono shrink-0">
                          <span className="truncate max-w-[120px]">{node.id}</span>
                          <ArrowRight className="w-3 h-3 text-app-muted" />
                        </div>
                      </Command.Item>
                    ))}
                  </Command.Group>
                )}

                {/* Categorical Header: Graph Nodes (Layer 1) */}
                {l1Nodes.length > 0 && (
                  <Command.Group
                    heading="Evidence Chunks (L1)"
                    className="px-2 py-1.5 mt-2 [&_[cmdk-group-heading]]:text-fine [&_[cmdk-group-heading]]:font-semibold [&_[cmdk-group-heading]]:text-app-muted [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-wider [&_[cmdk-group-heading]]:mb-1.5"
                  >
                    {l1Nodes.slice(0, 20).map((node) => (
                      <Command.Item
                        key={node.id}
                        value={`${node.label || ""} ${node.id} ${node.type} L1 Chunk`}
                        onSelect={() => {
                          onSelectNode(node);
                          setIsOpen(false);
                        }}
                        className="flex items-center justify-between px-2.5 py-2 rounded-md cursor-pointer text-small text-app-text hover:bg-app-subtle hover:text-app-heading data-[selected=true]:bg-app-hover data-[selected=true]:text-app-heading transition-colors"
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <Circle className="w-2.5 h-2.5 fill-blue-400 text-blue-400 shrink-0" />
                          <span className="font-medium truncate">
                            {node.label || node.id}
                          </span>
                        </div>
                        <div className="flex items-center gap-1 text-fine text-app-muted font-mono shrink-0">
                          <span className="truncate max-w-[120px]">{node.id}</span>
                          <ArrowRight className="w-3 h-3 text-app-muted" />
                        </div>
                      </Command.Item>
                    ))}
                  </Command.Group>
                )}
                  </>
                )}
              </Command.List>

              {/* Palette Footer */}
              <div className="flex shrink-0 items-center justify-between px-3.5 py-2.5 border-t border-app-border bg-app-bg text-fine text-app-muted">
                <span className="flex items-center gap-2">
                  <span>Navigate: ↑ ↓</span>
                  <span>·</span>
                  <span>Select: ↵</span>
                  <span>·</span>
                  <span>Close: Esc</span>
                </span>
                <span className="flex items-center gap-2 u-num">
                  <span>{runs.length} runs</span>
                  <span>·</span>
                  <span>{nodes.length} nodes</span>
                </span>
              </div>
            </Command>
      </Dialog>
    </>
  );
};
