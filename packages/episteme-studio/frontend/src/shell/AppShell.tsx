import React, { useCallback, useEffect, useRef, useState } from "react";
import { useRunsStore } from "../store/runsStore";
import { useProjectSettingsStore } from "../store/projectSettingsStore";
import { AppLogo } from "./AppLogo";
import { StudioSettingsModal } from "./StudioSettingsModal";
import { ProjectSettingsModal } from "./ProjectSettingsModal";
import { RunCredentialsModal } from "../panels/RunCredentialsModal";
import { RunCompareModal } from "../panels/RunCompareModal";
import { GlobalCommandOmnibar } from "./GlobalCommandOmnibar";
import { ConnectionProvenancePill } from "./ConnectionProvenancePill";
import { RunSwitcher } from "./RunSwitcher";
import {
  Activity,
  ArrowLeft,
  CheckSquare,
  FileText,
  FlaskConical,
  Layers,
  Network,
  Search,
  Settings,
  Shapes,
  Sliders,
} from "lucide-react";
import { getShellForTab, type StudioTab } from "../router/searchParams";

interface AppShellProps {
  children: React.ReactNode;
  activeTab: StudioTab;
  setActiveTab: (tab: StudioTab) => void;
  activeRunId: string | null;
  onSelectRun: (runId: string) => void;
  onOpenRunsCatalog: () => void;
  onOpenConfigDiff: (baseRunId: string, targetRunId: string) => void;
  contextSelector?: React.ReactNode;
}

const RUN_WORKBENCH_TABS = [
  {
    id: "runs" as const,
    label: "Overview",
    title: "Run Overview: Artifact Provenance, Execution Manifest & Phase Timeline",
    icon: Layers,
  },
  {
    id: "graph" as const,
    label: "Graph",
    title: "Graph Explorer: Topological Structure & Visual Inspection",
    icon: Network,
  },
  {
    id: "docs" as const,
    label: "Docs",
    title: "Document Viewer: L1 Source Chunks & Provenance Backlinks",
    icon: FileText,
  },
  {
    id: "review" as const,
    label: "Review",
    title: "Unified HITL Review: 6 Epistemic Queues, Conflicts ⟨B,D,U⟩ & Ledger Staging",
    icon: CheckSquare,
  },
  {
    id: "search" as const,
    label: "Search",
    title: "Run Search: Full-Text & Neuro-Symbolic Lookup",
    icon: Search,
  },
];

const LAB_SHELL_TABS = [
  {
    id: "config" as const,
    label: "Execute",
    title: "Execution Workbench: Pipeline Phase Configuration & A/B Config Diff",
    icon: Sliders,
  },
  {
    id: "evaluation" as const,
    label: "Evaluate",
    title: "Evaluation Workbench: Benchmark Verification, Calibration & Alignment",
    icon: Activity,
  },
  {
    id: "ontology" as const,
    label: "Ontology",
    title: "TBox Ontology & Unmapped Predicates",
    icon: Shapes,
  },
  {
    id: "settings" as const,
    label: "Settings",
    title: "Settings: Models, Decision Engine, Cypher Console & Connections",
    icon: Settings,
  },
];

export const AppShell: React.FC<AppShellProps> = ({
  children,
  activeTab,
  setActiveTab,
  activeRunId,
  onSelectRun,
  onOpenRunsCatalog,
  onOpenConfigDiff,
  contextSelector,
}) => {
  const { capabilities, selectedRunDetail, searchableNodes, setFocusedNodeId } =
    useRunsStore();
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);
  const settingsReturnFocus = useRef<HTMLElement | null>(null);
  const [isCredsModalOpen, setIsCredsModalOpen] = useState(false);
  const { fetchLangfuseStatus } = useProjectSettingsStore();

  const shell = getShellForTab(activeTab);
  const navTabs = shell === "run" ? RUN_WORKBENCH_TABS : LAB_SHELL_TABS;

  useEffect(() => {
    fetchLangfuseStatus();
  }, [fetchLangfuseStatus]);

  const openSettings = useCallback((opener: HTMLElement | null) => {
    settingsReturnFocus.current = opener;
    setIsSettingsOpen(true);
  }, []);

  // Keyboard shortcut for settings (Cmd+, or Ctrl+,)
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.defaultPrevented || !(e.metaKey || e.ctrlKey) || e.key !== ",") return;

      if (isSettingsOpen) {
        e.preventDefault();
        setIsSettingsOpen(false);
      } else {
        const focused = document.activeElement;
        if (focused?.closest('[aria-modal="true"]')) return;
        e.preventDefault();
        openSettings(focused instanceof HTMLElement ? focused : null);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isSettingsOpen, openSettings]);

  return (
    <div className="flex flex-col h-screen w-screen bg-app-bg text-app-text">
      {/* Global Header: Fixed 48px height, 1px bottom border coordinate axis */}
      <header className="h-12 px-4 border-b border-app-border bg-app-surface select-none flex items-center justify-between shrink-0 z-30 whitespace-nowrap relative shadow-none font-sans text-body">
        {/* Left Zone: Origin, Shell Context & Navigation Path */}
        <div className="flex items-center h-full shrink-0 min-w-0 gap-3">
          <AppLogo />

          {shell === "run" ? (
            <RunSwitcher
              activeRunId={activeRunId}
              onSelectRun={onSelectRun}
              onOpenRunsCatalog={onOpenRunsCatalog}
              onOpenConfigDiff={onOpenConfigDiff}
            />
          ) : (
            <div className="flex items-center gap-2 shrink-0">
              <span className="px-2 py-0.5 rounded-control bg-app-subtle border border-app-border text-fine font-semibold uppercase tracking-wider text-app-heading inline-flex items-center gap-1">
                <FlaskConical className="w-3 h-3" />
                Lab
              </span>
              <button
                type="button"
                onClick={() => setActiveTab("runs")}
                className="app-control h-7 px-2 inline-flex items-center gap-1 rounded-control border border-app-border bg-transparent hover:bg-app-subtle text-fine font-medium text-app-muted hover:text-app-heading transition-colors cursor-pointer"
                title="Return to Run Workbench"
              >
                <ArrowLeft className="w-3 h-3" />
                <span>Run Workbench</span>
              </button>
            </div>
          )}

          {/* Primary Navigation: Borderless Naked Text Labels */}
          <nav
            className="flex items-center gap-4 ml-2"
            aria-label={shell === "run" ? "Run Workbench Navigation" : "Lab Navigation"}
          >
            {navTabs.map((tab) => {
              const active = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setActiveTab(tab.id)}
                  className={`py-1 text-small transition-colors cursor-pointer inline-flex items-center gap-1.5 border-0 bg-transparent outline-none ${
                    active
                      ? "font-[600] text-app-heading"
                      : "text-app-muted hover:text-app-heading font-[400]"
                  }`}
                  title={tab.title}
                  aria-current={active ? "page" : undefined}
                >
                  <span>{tab.label}</span>
                  {tab.id === "config" && capabilities && !capabilities.execution && (
                    <span
                      className="w-1.5 h-1.5 rounded-full bg-app-muted shrink-0"
                      title="Read-only inspection ([worker] unavailable)"
                    />
                  )}
                </button>
              );
            })}
          </nav>
        </div>

        {/* Center: The Central Command Vector (>_ Prompt) */}
        <div className="flex items-center justify-center pointer-events-auto mx-2">
          <GlobalCommandOmnibar
            nodes={searchableNodes}
            onSelectNode={(node) => {
              setFocusedNodeId(node.id);
              if (activeTab !== "graph") {
                setActiveTab("graph");
              }
            }}
            activeTab={activeTab}
            setActiveTab={setActiveTab}
            onOpenSettings={openSettings}
            onOpenCreds={() => setIsCredsModalOpen(true)}
          />
        </div>

        {/* Right: Shell Switcher, Context & Connection Provenance */}
        <div className="flex items-center justify-end shrink-0 gap-2.5">
          {shell === "run" && (
            <button
              type="button"
              onClick={() => setActiveTab("config")}
              className="app-control h-7 px-2.5 inline-flex items-center gap-1.5 rounded-control border border-app-border bg-transparent hover:bg-app-subtle text-fine font-medium text-app-muted hover:text-app-heading transition-colors cursor-pointer"
              title="Open Lab (Execute, Evaluate, Ontology, Settings)"
            >
              <FlaskConical className="w-3.5 h-3.5 shrink-0" />
              <span className="hidden md:inline">Lab</span>
            </button>
          )}
          {contextSelector && (
            <div className="flex items-center">{contextSelector}</div>
          )}
          <ConnectionProvenancePill
            onOpenCreds={() => setIsCredsModalOpen(true)}
            onOpenSettings={openSettings}
          />
        </div>
      </header>

      {/* Main Container */}
      <main className="flex-1 overflow-hidden flex">{children}</main>

      {/* Preferences Modal */}
      <StudioSettingsModal
        isOpen={isSettingsOpen}
        onOpenChange={setIsSettingsOpen}
        returnFocusRef={settingsReturnFocus}
      />

      {/* Project Infrastructure & Telemetry Settings Modal */}
      <ProjectSettingsModal />

      {/* Neo4j Connection & Credentials Modal */}
      {isCredsModalOpen && (
        <RunCredentialsModal
          isOpen={isCredsModalOpen}
          onClose={() => setIsCredsModalOpen(false)}
          runId={selectedRunDetail?.run_id}
        />
      )}

      {/* Global A/B Run Compare Modal */}
      <RunCompareModal onNavigateToGraph={() => setActiveTab("graph")} />
    </div>
  );
};
