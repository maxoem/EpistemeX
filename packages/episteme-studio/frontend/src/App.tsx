import React, {useEffect, useState} from "react";
import {AppShell} from "./shell/AppShell";
import {RunList} from "./panels/RunList";
import {RunDetailView} from "./panels/RunDetailView";
import {ConfigEditor} from "./panels/ConfigEditor";
import {PhaseConfigDiffView} from "./panels/PhaseConfigDiffView";
import {ResizablePanel} from "./panels/ResizablePanel";
import {AppDiffBottomDock} from "./shell/AppDiffBottomDock";
import {useRunsStore} from "./store/runsStore";
import {useDiffStore} from "./store/diffStore";
import {useEngineSettingsStore} from "./store/engineSettingsStore";
import {useNavigationStore} from "./store/navigationStore";
import {useQueryClient} from "@tanstack/react-query";
import {EngineSettingsPage} from "./panels/engine/EngineSettingsPage";
import {DocViewer} from "./panels/DocViewer";
import {
  useCapabilitiesQuery,
  useContractsManifestQuery,
  useHealthQuery,
  useRunDetailQuery,
  useRunsQuery,
} from "./api/queries";
import {subscribeRunSseInvalidation} from "./api/sseSync";

const CypherConsole = React.lazy(() =>
  import("./console/CypherConsole").then((m) => ({ default: m.CypherConsole }))
);

const GraphCanvas = React.lazy(() =>
  import("./graph/GraphCanvas").then((m) => ({ default: m.GraphCanvas }))
);

const EvaluationWorkspace = React.lazy(() =>
  import("./panels/evaluation/EvaluationWorkspace").then((m) => ({
    default: m.EvaluationWorkspace,
  }))
);

export const App: React.FC = () => {
  const { activeTab, setActiveTab } = useNavigationStore();
  const [stagingOverride, setStagingOverride] = useState(false);
  const { isDiffActive, diffData } = useDiffStore();
  const queryClient = useQueryClient();
  const {
    capabilities,
    selectedRunId,
    selectedRunDetail,
    addEvents,
    setIsStreaming,
  } = useRunsStore();

  const { fetchEngineSettings } = useEngineSettingsStore();

  useHealthQuery();
  useContractsManifestQuery();
  const capabilitiesQuery = useCapabilitiesQuery();
  const runsQuery = useRunsQuery();
  const runDetailQuery = useRunDetailQuery(selectedRunId);

  useEffect(() => {
    if (capabilitiesQuery.data) {
      useRunsStore.setState({ capabilities: capabilitiesQuery.data });
    }
  }, [capabilitiesQuery.data]);

  useEffect(() => {
    if (runsQuery.data) {
      useRunsStore.setState({ runs: runsQuery.data });
    }
  }, [runsQuery.data]);

  useEffect(() => {
    if (runDetailQuery.data && runDetailQuery.data.run_id === selectedRunId) {
      useRunsStore.setState({ selectedRunDetail: runDetailQuery.data });
    }
  }, [runDetailQuery.data, selectedRunId]);

  // Initial engine settings load
  useEffect(() => {
    fetchEngineSettings();
  }, [fetchEngineSettings]);

  // Live coalescing SSE invalidation + event stream when a run is selected
  useEffect(() => {
    if (!selectedRunId) return;

    setIsStreaming(true);

    const unsubscribe = subscribeRunSseInvalidation(selectedRunId, queryClient, {
      onEvents: (events) => {
        addEvents(events);
      },
      onOpen: () => {
        setIsStreaming(true);
      },
      onError: () => {
        setIsStreaming(false);
      },
    });

    return () => {
      unsubscribe();
      setIsStreaming(false);
    };
  }, [selectedRunId, selectedRunDetail?.status, queryClient, addEvents, setIsStreaming]);

  return (
    <AppShell activeTab={activeTab} setActiveTab={setActiveTab}>
      <div className="flex flex-col w-full h-full overflow-hidden">
        <div className="flex flex-1 w-full h-full overflow-hidden">
          {/* Left: Run Browser List (Shown for runs and graph views) */}
          {activeTab !== "cypher" &&
            activeTab !== "config" &&
            activeTab !== "engine" &&
            activeTab !== "evaluation" && (
              <ResizablePanel
                side="left"
                storageKey="episteme.left-sidebar-width"
                defaultWidth={280}
                minWidth={280}
                maxWidth={500}
                collapsible={true}
                collapseThreshold={120}
                showFooter={false}
                className="bg-app-rail! border-r! border-app-border!"
              >
                <RunList />
              </ResizablePanel>
            )}

          {/* Right: Main Workbench View, Graph View, Cypher Console, Engine Settings, Evaluation, or Config Editor */}
          <div className="flex-1 h-full overflow-hidden bg-app-bg">
            {activeTab === "runs" ? (
              <RunDetailView
                onNavigateToConfig={() => setActiveTab("config")}
                onNavigateToGraph={() => setActiveTab("graph")}
              />
            ) : activeTab === "graph" ? (
              <React.Suspense
                fallback={
                  <div className="flex items-center justify-center h-full text-xs text-app-muted">
                    Loading Graph...
                  </div>
                }
              >
                <GraphCanvas onNavigateToCypher={() => setActiveTab("cypher")} />
              </React.Suspense>
            ) : activeTab === "evaluation" ? (
              <React.Suspense
                fallback={
                  <div className="flex items-center justify-center h-full text-xs text-app-muted">
                    Loading Evaluation Workbench...
                  </div>
                }
              >
                <EvaluationWorkspace />
              </React.Suspense>
            ) : activeTab === "cypher" ? (
              <div className="p-3 h-full">
                <React.Suspense
                  fallback={
                    <div className="flex items-center justify-center h-full text-xs text-app-muted">
                      Loading Cypher Console...
                    </div>
                  }
                >
                  <CypherConsole neo4jAvailable={capabilities?.neo4j || false} />
                </React.Suspense>
              </div>
            ) : activeTab === "engine" ? (
              <EngineSettingsPage />
            ) : isDiffActive && diffData && !stagingOverride ? (
              <PhaseConfigDiffView onSwitchToStaging={() => setStagingOverride(true)} />
            ) : (
              <ConfigEditor onNavigateToRuns={() => setActiveTab("runs")} />
            )}
          </div>
        </div>

        {/* Global Bottom Comparison Dock Bar */}
        <AppDiffBottomDock
          activeTab={activeTab}
          onNavigateTab={(tab) => {
            setStagingOverride(false);
            setActiveTab(tab);
          }}
        />
      </div>
      <DocViewer />
    </AppShell>
  );
};

export default App;
