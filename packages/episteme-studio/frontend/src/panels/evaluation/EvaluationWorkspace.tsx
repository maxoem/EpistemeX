import React, {useEffect, useMemo, useState} from "react";
import {
    Activity,
    BarChart2,
    BookOpen,
    Play,
    TrendingUp,
} from "lucide-react";
import {useEvaluationStore} from "../../store/evaluationStore";
import {useRunsStore} from "../../store/runsStore";
import {ResizablePanel} from "../ResizablePanel";
import {LocalNavSidebar, NavSectionDef} from "../../shell/navigation";
import {EvaluationContextBar} from "./components/EvaluationContextBar";
import {BenchmarkCatalogPage} from "./catalog/BenchmarkCatalogPage";
import {LeaderboardPage} from "./leaderboard/LeaderboardPage";
import {RunEvaluationInspector} from "./inspector/RunEvaluationInspector";
import {LongitudinalTrajectoryStudio} from "./longitudinal/LongitudinalTrajectoryStudio";
import {ExecuteEvaluationPage} from "./execution/ExecuteEvaluationPage";
import type {EvaluationMode, EvaluationSubTab} from "../../api/types";
import type {ReviewQueueParam} from "../../router/searchParams";

export interface EvaluationWorkspaceProps {
  reportId?: string;
  mode?: EvaluationMode;
  subTab?: EvaluationSubTab;
  onUrlSync?: (next: {
    reportId?: string | null;
    mode?: EvaluationMode;
    subTab?: EvaluationSubTab;
  }) => void;
  onOpenRunReview?: (runId: string, queue?: ReviewQueueParam) => void;
}

export const EvaluationWorkspace: React.FC<EvaluationWorkspaceProps> = ({
  reportId: propReportId,
  mode: propMode,
  subTab: propSubTab,
  onUrlSync,
  onOpenRunReview,
}) => {
  const {
    activeMode,
    setActiveMode,
    activeSubTab,
    setActiveSubTab,
    reports,
    activeReportId,
    setActiveReportId,
    fetchReports,
    fetchBenchmarks,
  } = useEvaluationStore();
  const selectedRunId = useRunsStore((s) => s.selectedRunId);

  // Expanded sidebar by default to present robust L-shaped spatial hierarchy
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState<boolean>(() => {
    try {
      const stored = localStorage.getItem("episteme-eval-nav-sidebar-collapsed");
      if (stored !== null) return stored === "true";
      return false; // Default expanded
    } catch {
      return false;
    }
  });

  const toggleSidebar = () => {
    setIsSidebarCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem("episteme-eval-nav-sidebar-collapsed", String(next));
      } catch {
        // ignore
      }
      return next;
    });
  };

  useEffect(() => {
    fetchReports();
    fetchBenchmarks();
  }, [fetchReports, fetchBenchmarks]);

  useEffect(() => {
    if (propReportId && propReportId !== activeReportId) {
      setActiveReportId(propReportId);
    }
  }, [propReportId, activeReportId, setActiveReportId]);

  useEffect(() => {
    if (propMode && propMode !== activeMode) {
      setActiveMode(propMode);
    }
  }, [propMode, activeMode, setActiveMode]);

  useEffect(() => {
    if (propSubTab && propSubTab !== activeSubTab) {
      setActiveSubTab(propSubTab);
    }
  }, [propSubTab, activeSubTab, setActiveSubTab]);

  // Auto-select the latest report for the active run (or first report) if none active
  useEffect(() => {
    if (!propReportId && !activeReportId && reports.length > 0) {
      const matchingRunReport = selectedRunId
        ? reports.find((r) => r.run_ids.includes(selectedRunId))
        : undefined;
      setActiveReportId((matchingRunReport ?? reports[0]).evaluation_id);
    }
  }, [propReportId, activeReportId, reports, selectedRunId, setActiveReportId]);

  // Declarative 4-item navigation schema for the local navigation sidebar
  const navSections: NavSectionDef[] = useMemo(() => {
    return [
      {
        id: "eval-primary-navigation",
        entries: [
          {
            type: "item",
            item: {
              id: "inspector",
              label: "Run Evaluations",
              icon: Activity,
              badge: reports.length > 0 ? reports.length : undefined,
              active: activeMode === "inspector",
              onClick: () => {
                setActiveMode("inspector");
                onUrlSync?.({
                  reportId: activeReportId,
                  mode: "inspector",
                  subTab: activeSubTab,
                });
              },
            },
          },
          {
            type: "item",
            item: {
              id: "execute",
              label: "Run Evaluation",
              icon: Play,
              active: activeMode === "execute",
              onClick: () => {
                setActiveMode("execute");
                onUrlSync?.({ mode: "execute" });
              },
            },
          },
          {
            type: "item",
            item: {
              id: "catalog",
              label: "Benchmark Catalog",
              icon: BookOpen,
              active: activeMode === "catalog",
              onClick: () => {
                setActiveMode("catalog");
                onUrlSync?.({ mode: "catalog" });
              },
            },
          },
          {
            type: "item",
            item: {
              id: "leaderboard",
              label: "Leaderboard & Trends",
              icon: BarChart2,
              active: activeMode === "leaderboard" || activeMode === "longitudinal",
              onClick: () => {
                const nextMode = activeMode === "longitudinal" ? "longitudinal" : "leaderboard";
                setActiveMode(nextMode);
                onUrlSync?.({ mode: nextMode });
              },
            },
          },
        ],
      },
    ];
  }, [activeMode, activeSubTab, activeReportId, reports.length, setActiveMode, onUrlSync]);

  return (
    <div className="flex flex-1 h-full w-full bg-app-bg text-app-text select-none overflow-hidden font-sans">
      {/* ─────────────────────────────────────────────────────────────────── */}
      {/* 1. Local Navigation (Left Sidebar) - L-Shaped Spatial Hierarchy    */}
      {/* ─────────────────────────────────────────────────────────────────── */}
      <ResizablePanel
        side="left"
        storageKey="episteme-eval-nav-sidebar-width"
        defaultWidth={250}
        minWidth={220}
        maxWidth={360}
        collapsible={true}
        collapseThreshold={110}
        collapsedWidth={48}
        showFooter={false}
        collapsed={isSidebarCollapsed}
        onCollapseChange={setIsSidebarCollapsed}
        collapsedContent={
          <LocalNavSidebar
            title="EVALUATION"
            sections={navSections}
            collapsed={true}
            onToggleCollapse={toggleSidebar}
          />
        }
        className="!bg-app-surface !border-r !border-app-border flex flex-col"
      >
        <LocalNavSidebar
          title="EVALUATION"
          sections={navSections}
          collapsed={false}
          onToggleCollapse={toggleSidebar}
        />
      </ResizablePanel>

      {/* ─────────────────────────────────────────────────────────────────── */}
      {/* 2. Main Data Canvas: Decoupled State Context Bar + Fluid Workspace */}
      {/* ─────────────────────────────────────────────────────────────────── */}
      <div className="flex-1 flex flex-col h-full overflow-hidden bg-app-bg">
        {/* Single Consolidated Context / Utility Bar (Height: 40px) */}
        <EvaluationContextBar
          isSidebarCollapsed={isSidebarCollapsed}
          onExpandSidebar={toggleSidebar}
        />

        {/* Dynamic Fluid Canvas Content */}
        <div className="flex-1 flex flex-col h-full overflow-hidden bg-app-bg">
          {activeMode === "catalog" ? (
            <BenchmarkCatalogPage />
          ) : activeMode === "leaderboard" || activeMode === "longitudinal" ? (
            <div className="flex-1 flex flex-col h-full overflow-hidden">
              <div className="h-9 px-4 border-b border-app-border bg-app-surface flex items-center gap-1 shrink-0 text-xs">
                <button
                  type="button"
                  onClick={() => {
                    setActiveMode("leaderboard");
                    onUrlSync?.({ mode: "leaderboard" });
                  }}
                  className={`flex items-center gap-1.5 px-2.5 py-1 rounded-md font-medium transition-colors cursor-pointer ${
                    activeMode === "leaderboard"
                      ? "bg-blue-600/10 text-blue-600 dark:bg-blue-500/15 dark:text-blue-400"
                      : "text-app-muted hover:text-app-text hover:bg-app-subtle"
                  }`}
                >
                  <BarChart2 className="w-3.5 h-3.5" />
                  <span>Leaderboard</span>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setActiveMode("longitudinal");
                    onUrlSync?.({ mode: "longitudinal" });
                  }}
                  className={`flex items-center gap-1.5 px-2.5 py-1 rounded-md font-medium transition-colors cursor-pointer ${
                    activeMode === "longitudinal"
                      ? "bg-blue-600/10 text-blue-600 dark:bg-blue-500/15 dark:text-blue-400"
                      : "text-app-muted hover:text-app-text hover:bg-app-subtle"
                  }`}
                >
                  <TrendingUp className="w-3.5 h-3.5" />
                  <span>Longitudinal Trajectory</span>
                </button>
              </div>
              <div className="flex-1 overflow-hidden flex flex-col">
                {activeMode === "leaderboard" ? (
                  <LeaderboardPage />
                ) : (
                  <LongitudinalTrajectoryStudio />
                )}
              </div>
            </div>
          ) : activeMode === "execute" ? (
            <ExecuteEvaluationPage
              initialRunId={selectedRunId ?? undefined}
              onNavigateToInspector={(reportId) => {
                setActiveReportId(reportId);
                setActiveMode("inspector");
                setActiveSubTab("suite15");
                onUrlSync?.({ reportId, mode: "inspector", subTab: "suite15" });
              }}
            />
          ) : (
            <RunEvaluationInspector
              onOpenRunReview={onOpenRunReview}
              onSubTabChange={(subTab) =>
                onUrlSync?.({
                  reportId: activeReportId,
                  mode: "inspector",
                  subTab,
                })
              }
            />
          )}
        </div>
      </div>
    </div>
  );
};
