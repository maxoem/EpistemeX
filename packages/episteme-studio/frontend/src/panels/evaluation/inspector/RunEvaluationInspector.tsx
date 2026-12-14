import React from "react";
import {
  Activity,
  BookOpen,
  Filter,
  Layers,
  Network,
  Play,
  Sliders,
  Sparkles,
} from "lucide-react";
import {useEvaluationStore} from "../../../store/evaluationStore";
import {useRunsStore} from "../../../store/runsStore";
import {TopologicalCanvasView} from "./canvas/TopologicalCanvasView";
import {EpistemicTheoryNetView} from "./epistemics/EpistemicTheoryNetView";
import {AdjudicationDeskView} from "./adjudication/AdjudicationDeskView";
import {CalibrationLabView} from "./calibration/CalibrationLabView";
import {DocumentGroundingView} from "./grounding/DocumentGroundingView";
import {RetrievalStressView} from "./retrieval/RetrievalStressView";
import {Suite15ScorecardView} from "./suite15/Suite15ScorecardView";
import type {EvaluationSubTab} from "../../../api/types";
import type {ReviewQueueParam} from "../../../router/searchParams";

const INSPECTOR_TABS: Array<{ id: EvaluationSubTab; label: string; icon: React.ElementType }> = [
  { id: "suite15", label: "Suite 15 Scorecard", icon: Layers },
  { id: "canvas", label: "Topological Canvas", icon: Network },
  { id: "epistemics", label: "Epistemic TheoryNet", icon: Layers },
  { id: "adjudication", label: "Adjudication Workspace", icon: Sliders },
  { id: "calibration", label: "Calibration Lab", icon: Sparkles },
  { id: "grounding", label: "Document Grounding", icon: BookOpen },
  { id: "retrieval", label: "Retrieval & Stress", icon: Filter },
];

export interface RunEvaluationInspectorProps {
  onOpenConfigEditor?: () => void;
  onOpenRunReview?: (runId: string, queue?: ReviewQueueParam) => void;
  onSubTabChange?: (subTab: EvaluationSubTab) => void;
}

export const RunEvaluationInspector: React.FC<RunEvaluationInspectorProps> = ({
  onOpenConfigEditor,
  onOpenRunReview,
  onSubTabChange,
}) => {
  const {
    activeReport,
    activeAblationStudyId,
    activeSubTab,
    setActiveSubTab,
    setActiveMode,
    setTargetRunId,
    stagedAdjudications,
  } = useEvaluationStore();
  const selectedRunId = useRunsStore((s) => s.selectedRunId);
  const stagedCount = stagedAdjudications.size;

  const handleSelectSubTab = (tab: EvaluationSubTab) => {
    setActiveSubTab(tab);
    onSubTabChange?.(tab);
  };

  if (!activeReport && !(activeSubTab === "suite15" && activeAblationStudyId)) {
    return (
      <div className="flex flex-col items-center justify-center h-full p-8 text-center text-app-muted select-none">
        <Activity className="w-10 h-10 text-app-muted/40 mb-3" />
        <h3 className="text-sm font-semibold text-app-heading mb-1">
          {selectedRunId
            ? `No Evaluation Report Selected for ${selectedRunId}`
            : "No Evaluation Report Selected"}
        </h3>
        <p className="text-xs max-w-md text-app-muted leading-relaxed mb-4">
          Run a benchmark or structuralist evaluation on the active run to inspect its Suite 15
          scorecard, topological error canvas, and epistemic invariants.
        </p>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => {
              if (selectedRunId) setTargetRunId(selectedRunId);
              setActiveMode("execute");
            }}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium bg-blue-600 text-white hover:bg-blue-700 transition-colors cursor-pointer"
          >
            <Play className="w-3.5 h-3.5" />
            <span>Run Evaluation</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveMode("catalog")}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium border border-app-border bg-app-surface text-app-text hover:bg-app-subtle transition-colors cursor-pointer"
          >
            <BookOpen className="w-3.5 h-3.5" />
            <span>Browse Benchmark Catalog</span>
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex-1 flex flex-col h-full overflow-hidden bg-app-bg select-none">
      {/* Horizontal Inspector Sub-Nav (Statistics / Scorecard First) */}
      <div className="h-9 px-3 border-b border-app-border bg-app-surface flex items-center gap-1 shrink-0 overflow-x-auto text-xs">
        {INSPECTOR_TABS.map((tab) => {
          const Icon = tab.icon;
          const isActive = activeSubTab === tab.id;
          const badge =
            tab.id === "adjudication" && stagedCount > 0 ? stagedCount : null;

          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => handleSelectSubTab(tab.id)}
              className={`flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-medium transition-colors whitespace-nowrap cursor-pointer ${
                isActive
                  ? "bg-blue-600/10 text-blue-600 dark:bg-blue-500/15 dark:text-blue-400"
                  : "text-app-muted hover:text-app-text hover:bg-app-subtle"
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              <span>{tab.label}</span>
              {badge !== null && (
                <span className="px-1.5 py-0.2 rounded-full text-[10px] tabular-nums font-medium bg-amber-500/20 text-amber-600 dark:text-amber-400">
                  {badge}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* Sub-View Content Body */}
      <div className="flex-1 overflow-hidden relative">
        {activeSubTab === "suite15" ? (
          <Suite15ScorecardView
            onOpenCanvas={() => handleSelectSubTab("canvas")}
            onOpenLeaderboard={() => setActiveMode("leaderboard")}
          />
        ) : activeSubTab === "canvas" ? (
          /* Sub-View 3.1: Topological Alignment Canvas (Phase 2) */
          <TopologicalCanvasView />
        ) : activeSubTab === "epistemics" ? (
          /* Sub-View 3.2: Formal Epistemic Invariants & Dialectical Verification (Phase 3) */
          <EpistemicTheoryNetView />
        ) : activeSubTab === "adjudication" ? (
          /* Sub-View 3.3: HITL Benchmark Alignment Adjudication Desk (Phase 4) */
          <AdjudicationDeskView onOpenRunReview={onOpenRunReview} />
        ) : activeSubTab === "calibration" ? (
          /* Sub-View 3.4: Confidence Calibration & Reliability Lab (Phase 4) */
          <CalibrationLabView onOpenConfigEditor={onOpenConfigEditor} />
        ) : activeSubTab === "grounding" ? (
          /* Sub-View 3.5: Multimodal Document Grounding & Reader (Phase 5) */
          <DocumentGroundingView />
        ) : activeSubTab === "retrieval" ? (
          /* Sub-View 3.6: Downstream Competency Retrieval & Noise Diagnostics (Phase 5) */
          <RetrievalStressView />
        ) : null}
      </div>
    </div>
  );
};
