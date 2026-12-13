import React, { useEffect, useState } from "react";
import {
  createBrowserHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  redirect,
  useLocation,
  useNavigate,
  useParams,
  useSearch,
} from "@tanstack/react-router";
import { useQueryClient } from "@tanstack/react-query";
import { AppShell } from "../shell/AppShell";
import { AppDiffBottomDock } from "../shell/AppDiffBottomDock";
import { ResizablePanel } from "../panels/ResizablePanel";
import { RunList } from "../panels/RunList";
import { RunDetailView } from "../panels/RunDetailView";
import { ConfigEditor } from "../panels/ConfigEditor";
import { PhaseConfigDiffView } from "../panels/PhaseConfigDiffView";
import { EngineSettingsPage } from "../panels/engine/EngineSettingsPage";
import { DocViewer, DocViewerPage } from "../panels/DocViewer";
import { SearchPage } from "../panels/SearchPage";
import { OntologyPage } from "../panels/OntologyPage";
import { useRunsStore } from "../store/runsStore";
import { useDiffStore } from "../store/diffStore";
import { useEngineSettingsStore } from "../store/engineSettingsStore";
import { useEvaluationStore } from "../store/evaluationStore";
import {
  registerTabNavigator,
  useNavigationStore,
} from "../store/navigationStore";
import { registerDocNavigator } from "../store/docViewerStore";
import {
  useCapabilitiesQuery,
  useContractsManifestQuery,
  useHealthQuery,
  useRunDetailQuery,
  useRunsQuery,
} from "../api/queries";
import { subscribeRunSseInvalidation } from "../api/sseSync";
import {
  formatChunkHash,
  parseChunkHash,
  parseGraphSearch,
  parseReviewSearch,
  parseSearchPageParams,
  pathToTab,
  type ReviewQueueParam,
  serializeGraphSearch,
  type StudioTab,
  tabToPath,
} from "./searchParams";

const CypherConsole = React.lazy(() =>
  import("../console/CypherConsole").then((m) => ({ default: m.CypherConsole })),
);

const GraphCanvas = React.lazy(() =>
  import("../graph/GraphCanvas").then((m) => ({ default: m.GraphCanvas })),
);

const EvaluationWorkspace = React.lazy(() =>
  import("../panels/evaluation/EvaluationWorkspace").then((m) => ({
    default: m.EvaluationWorkspace,
  })),
);

const ReviewWorkspace = React.lazy(() =>
  import("../panels/review/ReviewWorkspace").then((m) => ({
    default: m.ReviewWorkspace,
  })),
);

const StudioRootLayout: React.FC = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const activeTab = pathToTab(location.pathname);

  const {
    selectedRunId,
    selectedRunDetail,
    addEvents,
    setIsStreaming,
  } = useRunsStore();
  const { fetchEngineSettings } = useEngineSettingsStore();
  const { syncActiveTabFromRouter } = useNavigationStore();

  useHealthQuery();
  useContractsManifestQuery();
  const capabilitiesQuery = useCapabilitiesQuery();
  const runsQuery = useRunsQuery();
  const runDetailQuery = useRunDetailQuery(selectedRunId);

  useEffect(() => {
    syncActiveTabFromRouter(activeTab);
  }, [activeTab, syncActiveTabFromRouter]);

  const navigateToTab = React.useCallback(
    (tab: StudioTab) => {
      const currentRunId = useRunsStore.getState().selectedRunId;
      const currentReportId = useEvaluationStore.getState().activeReportId;
      const to = tabToPath(tab, {
        runId: currentRunId,
        reportId: currentReportId,
      });
      void navigate({ to });
    },
    [navigate],
  );

  useEffect(() => {
    registerTabNavigator(navigateToTab);
    registerDocNavigator(({ runId, docId, chunkId }) => {
      const to = docId
        ? `/runs/${encodeURIComponent(runId)}/docs/${encodeURIComponent(docId)}`
        : `/runs/${encodeURIComponent(runId)}/docs`;
      void navigate({
        to,
        hash: chunkId ? formatChunkHash(chunkId) : undefined,
      });
    });
    return () => {
      registerTabNavigator(null);
      registerDocNavigator(null);
    };
  }, [navigate, navigateToTab]);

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

  useEffect(() => {
    fetchEngineSettings();
  }, [fetchEngineSettings]);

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

  const showRunSidebar =
    activeTab === "runs" ||
    activeTab === "docs" ||
    activeTab === "review";

  return (
    <AppShell activeTab={activeTab} setActiveTab={navigateToTab}>
      <div className="flex flex-col w-full h-full overflow-hidden">
        <div className="flex flex-1 w-full h-full overflow-hidden">
          {showRunSidebar && (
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

          <div className="flex-1 h-full overflow-hidden bg-app-bg">
            <Outlet />
          </div>
        </div>

        <AppDiffBottomDock
          activeTab={activeTab}
          onNavigateTab={navigateToTab}
        />
      </div>
      <DocViewer />
    </AppShell>
  );
};

const RunsWorkspaceRouteView: React.FC<{ runId?: string }> = ({ runId }) => {
  const navigate = useNavigate();
  const { selectedRunId, selectRun } = useRunsStore();

  useEffect(() => {
    if (runId && runId !== selectedRunId) {
      void selectRun(runId);
    }
  }, [runId, selectedRunId, selectRun]);

  return (
    <RunDetailView
      onNavigateToConfig={() => void navigate({ to: "/execution" })}
      onNavigateToGraph={() => {
        const targetRun = runId || useRunsStore.getState().selectedRunId;
        void navigate({
          to: targetRun
            ? `/runs/${encodeURIComponent(targetRun)}/graph`
            : "/runs",
        });
      }}
    />
  );
};

const RunsIndexPage: React.FC = () => <RunsWorkspaceRouteView />;

const RunDetailPage: React.FC = () => {
  const { runId } = useParams({ from: "/runs/$runId" });
  return <RunsWorkspaceRouteView runId={runId} />;
};

const GraphRoutePage: React.FC = () => {
  const { runId } = useParams({ from: "/runs/$runId/graph" });
  const search = useSearch({ from: "/runs/$runId/graph" });
  const navigate = useNavigate();
  const { selectedRunId, selectRun, setFocusedNodeId } = useRunsStore();

  useEffect(() => {
    if (runId && runId !== selectedRunId) {
      void selectRun(runId);
    }
  }, [runId, selectedRunId, selectRun]);

  useEffect(() => {
    if (search.node) {
      setFocusedNodeId(search.node);
    }
  }, [search.node, setFocusedNodeId]);

  return (
    <React.Suspense
      fallback={
        <div className="flex items-center justify-center h-full text-xs text-app-muted">
          Loading Graph...
        </div>
      }
    >
      <GraphCanvas onNavigateToCypher={() => void navigate({ to: "/cypher" })} />
    </React.Suspense>
  );
};

const RunDocsIndexPage: React.FC = () => {
  const { runId } = useParams({ from: "/runs/$runId/docs" });
  const location = useLocation();
  const navigate = useNavigate();
  const { selectedRunId, selectRun } = useRunsStore();
  const targetChunkId = parseChunkHash(location.hash);

  useEffect(() => {
    if (runId && runId !== selectedRunId) {
      void selectRun(runId);
    }
  }, [runId, selectedRunId, selectRun]);

  return (
    <DocViewerPage
      runId={runId}
      targetChunkId={targetChunkId}
      onSelectDoc={(docId) =>
        void navigate({
          to: `/runs/${encodeURIComponent(runId)}/docs/${encodeURIComponent(docId)}`,
        })
      }
      onJumpToChunk={(chunkId) =>
        void navigate({
          to: `/runs/${encodeURIComponent(runId)}/docs`,
          hash: formatChunkHash(chunkId),
        })
      }
      onNavigateToGraphNode={(nodeId) =>
        void navigate({
          to: `/runs/${encodeURIComponent(runId)}/graph`,
          search: serializeGraphSearch({ node: nodeId }),
        })
      }
      onBackToRun={() =>
        void navigate({ to: `/runs/${encodeURIComponent(runId)}` })
      }
    />
  );
};

const RunDocDetailPage: React.FC = () => {
  const { runId, docId } = useParams({ from: "/runs/$runId/docs/$docId" });
  const location = useLocation();
  const navigate = useNavigate();
  const { selectedRunId, selectRun } = useRunsStore();
  const targetChunkId = parseChunkHash(location.hash);

  useEffect(() => {
    if (runId && runId !== selectedRunId) {
      void selectRun(runId);
    }
  }, [runId, selectedRunId, selectRun]);

  return (
    <DocViewerPage
      runId={runId}
      docId={docId}
      targetChunkId={targetChunkId}
      onSelectDoc={(nextDocId) =>
        void navigate({
          to: `/runs/${encodeURIComponent(runId)}/docs/${encodeURIComponent(nextDocId)}`,
        })
      }
      onJumpToChunk={(chunkId) =>
        void navigate({
          to: `/runs/${encodeURIComponent(runId)}/docs/${encodeURIComponent(docId)}`,
          hash: formatChunkHash(chunkId),
        })
      }
      onNavigateToGraphNode={(nodeId) =>
        void navigate({
          to: `/runs/${encodeURIComponent(runId)}/graph`,
          search: serializeGraphSearch({ node: nodeId }),
        })
      }
      onBackToRun={() =>
        void navigate({ to: `/runs/${encodeURIComponent(runId)}` })
      }
    />
  );
};

const SearchRoutePage: React.FC = () => {
  const search = useSearch({ from: "/search" });
  const navigate = useNavigate();
  const { selectRun, setFocusedNodeId } = useRunsStore();

  return (
    <SearchPage
      q={search.q}
      runId={search.runId}
      layers={search.layers}
      onUpdateSearch={(next) =>
        void navigate({
          to: "/search",
          search: parseSearchPageParams(next as Record<string, unknown>),
        })
      }
      onOpenHit={(hit) => {
        void selectRun(hit.run_id);
        if (hit.layer === 1) {
          const to = hit.doc_id
            ? `/runs/${encodeURIComponent(hit.run_id)}/docs/${encodeURIComponent(hit.doc_id)}`
            : `/runs/${encodeURIComponent(hit.run_id)}/docs`;
          void navigate({
            to,
            hash: formatChunkHash(hit.chunk_id || hit.id),
          });
          return;
        }
        if (hit.layer === 0) {
          void navigate({ to: `/runs/${encodeURIComponent(hit.run_id)}` });
          return;
        }
        setFocusedNodeId(hit.id);
        void navigate({
          to: `/runs/${encodeURIComponent(hit.run_id)}/graph`,
          search: serializeGraphSearch({ node: hit.id }),
        });
      }}
    />
  );
};

const CypherRoutePage: React.FC = () => {
  const { capabilities } = useRunsStore();
  return (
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
  );
};

const EvaluationRoutePage: React.FC<{ reportId?: string; adjudicate?: boolean }> = ({
  reportId,
  adjudicate = false,
}) => {
  const navigate = useNavigate();
  const { setActiveReportId, setActiveMode, setActiveSubTab } =
    useEvaluationStore();

  useEffect(() => {
    if (reportId) {
      setActiveReportId(reportId);
      setActiveMode("inspector");
      if (adjudicate) {
        setActiveSubTab("adjudication");
      }
    }
  }, [reportId, adjudicate, setActiveReportId, setActiveMode, setActiveSubTab]);

  return (
    <React.Suspense
      fallback={
        <div className="flex items-center justify-center h-full text-xs text-app-muted">
          Loading Evaluation Workbench...
        </div>
      }
    >
      <EvaluationWorkspace
        onOpenRunReview={(targetRunId, queue) => {
          if (targetRunId) {
            void navigate({
              to: "/runs/$runId/review",
              params: { runId: targetRunId },
              search: queue ? { queue } : {},
            });
          } else {
            void navigate({
              to: "/review",
              search: queue ? { queue } : {},
            });
          }
        }}
      />
    </React.Suspense>
  );
};

const EvaluationIndexPage: React.FC = () => <EvaluationRoutePage />;

const EvaluationReportPage: React.FC = () => {
  const { reportId } = useParams({ from: "/evaluation/$reportId" });
  return <EvaluationRoutePage reportId={reportId} />;
};

const EvaluationAdjudicatePage: React.FC = () => {
  const { reportId } = useParams({ from: "/evaluation/$reportId/adjudicate" });
  return <EvaluationRoutePage reportId={reportId} adjudicate={true} />;
};

const ExecutionRoutePage: React.FC = () => {
  const navigate = useNavigate();
  const [stagingOverride, setStagingOverride] = useState(false);
  const { isDiffActive, diffData } = useDiffStore();

  if (isDiffActive && diffData && !stagingOverride) {
    return (
      <PhaseConfigDiffView onSwitchToStaging={() => setStagingOverride(true)} />
    );
  }
  return <ConfigEditor onNavigateToRuns={() => void navigate({ to: "/runs" })} />;
};

const ReviewRouteView: React.FC<{ runId?: string; initialQueue?: ReviewQueueParam }> = ({
  runId,
  initialQueue,
}) => {
  const navigate = useNavigate();
  const { selectedRunId, runs, selectRun, setFocusedNodeId } = useRunsStore();
  const resolvedRunId = runId || selectedRunId || runs[0]?.run_id || "";

  useEffect(() => {
    if (runId && runId !== selectedRunId) {
      void selectRun(runId);
    }
  }, [runId, selectedRunId, selectRun]);

  if (!resolvedRunId) {
    return (
      <div className="flex items-center justify-center h-full text-xs text-app-muted">
        Select or run a pipeline execution to triage its epistemic review queues.
      </div>
    );
  }

  return (
    <React.Suspense
      fallback={
        <div className="flex items-center justify-center h-full text-xs text-app-muted">
          Loading Review Workspace...
        </div>
      }
    >
      <ReviewWorkspace
        runId={resolvedRunId}
        initialQueue={initialQueue}
        onJumpToDocChunk={(targetRunId, docId, chunkId) => {
          const to = docId
            ? `/runs/${encodeURIComponent(targetRunId)}/docs/${encodeURIComponent(docId)}`
            : `/runs/${encodeURIComponent(targetRunId)}/docs`;
          void navigate({
            to,
            hash: formatChunkHash(chunkId),
          });
        }}
        onFocusGraphNode={(targetRunId, nodeId) => {
          setFocusedNodeId(nodeId);
          void navigate({
            to: `/runs/${encodeURIComponent(targetRunId)}/graph`,
            search: serializeGraphSearch({ node: nodeId }),
          });
        }}
        onOpenEvaluationAdjudication={(reportId) => {
          void navigate({
            to: `/evaluation/${encodeURIComponent(reportId)}/adjudicate`,
          });
        }}
      />
    </React.Suspense>
  );
};

const ReviewIndexPage: React.FC = () => {
  const { queue } = reviewRoute.useSearch();
  return <ReviewRouteView initialQueue={queue} />;
};

const RunReviewPage: React.FC = () => {
  const { runId } = useParams({ from: "/runs/$runId/review" });
  const { queue } = runReviewRoute.useSearch();
  return <ReviewRouteView runId={runId} initialQueue={queue} />;
};

const rootRoute = createRootRoute({
  component: StudioRootLayout,
});

const indexRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  beforeLoad: () => {
    throw redirect({ to: "/runs" });
  },
});

const runsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/runs",
  component: RunsIndexPage,
});

const runDetailRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/runs/$runId",
  component: RunDetailPage,
});

const runGraphRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/runs/$runId/graph",
  validateSearch: parseGraphSearch,
  component: GraphRoutePage,
});

const runDocsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/runs/$runId/docs",
  component: RunDocsIndexPage,
});

const runDocDetailRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/runs/$runId/docs/$docId",
  component: RunDocDetailPage,
});

const ontologyRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/ontology",
  component: OntologyPage,
});

const searchRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/search",
  validateSearch: parseSearchPageParams,
  component: SearchRoutePage,
});

const cypherRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/cypher",
  component: CypherRoutePage,
});

const evaluationRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/evaluation",
  component: EvaluationIndexPage,
});

const evaluationReportRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/evaluation/$reportId",
  component: EvaluationReportPage,
});

const evaluationAdjudicateRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/evaluation/$reportId/adjudicate",
  component: EvaluationAdjudicatePage,
});

const executionRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/execution",
  component: ExecutionRoutePage,
});

const engineRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/engine",
  component: EngineSettingsPage,
});

const reviewRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/review",
  validateSearch: parseReviewSearch,
  component: ReviewIndexPage,
});

const runReviewRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/runs/$runId/review",
  validateSearch: parseReviewSearch,
  component: RunReviewPage,
});

const routeTree = rootRoute.addChildren([
  indexRoute,
  runsRoute,
  runDetailRoute,
  runGraphRoute,
  runDocsRoute,
  runDocDetailRoute,
  runReviewRoute,
  reviewRoute,
  ontologyRoute,
  searchRoute,
  cypherRoute,
  evaluationRoute,
  evaluationReportRoute,
  evaluationAdjudicateRoute,
  executionRoute,
  engineRoute,
]);

export const studioRouter = createRouter({
  routeTree,
  history: createBrowserHistory(),
});

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof studioRouter;
  }
}
