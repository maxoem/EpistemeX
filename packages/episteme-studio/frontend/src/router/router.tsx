import React, { useCallback, useEffect } from "react";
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
import { RunList } from "../panels/RunList";
import { RunDetailView } from "../panels/RunDetailView";
import { ConfigEditor } from "../panels/ConfigEditor";
import { PhaseConfigDiffView } from "../panels/PhaseConfigDiffView";
import { SettingsPage } from "../panels/SettingsPage";
import { DocViewer, DocViewerPage } from "../panels/DocViewer";
import { SearchPage } from "../panels/SearchPage";
import { OntologyPage } from "../panels/OntologyPage";
import { useRunsStore } from "../store/runsStore";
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
  type GraphSearchParams,
  parseChunkHash,
  parseDocSearch,
  parseEvalSearch,
  parseExecuteDiffSearch,
  parseGraphSearch,
  parseOntologySearch,
  parseReviewSearch,
  parseRunSearchParams,
  parseSearchPageParams,
  parseSettingsSearch,
  pathToTab,
  type ReviewQueueParam,
  serializeGraphSearch,
  type StudioTab,
  tabToPath,
} from "./searchParams";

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

function extractRunIdFromPath(pathname: string): string | null {
  const match = /^\/runs\/([^/]+)/.exec(pathname);
  return match ? decodeURIComponent(match[1]) : null;
}

const StudioRootLayout: React.FC = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const activeTab = pathToTab(location.pathname);
  const urlRunId = extractRunIdFromPath(location.pathname);

  const {
    selectedRunId,
    selectedRunDetail,
    selectRun,
    addEvents,
    setIsStreaming,
  } = useRunsStore();
  const { fetchEngineSettings } = useEngineSettingsStore();
  const { syncActiveTabFromRouter } = useNavigationStore();

  const activeRunId = urlRunId ?? selectedRunId;

  useHealthQuery();
  useContractsManifestQuery();
  const capabilitiesQuery = useCapabilitiesQuery();
  const runsQuery = useRunsQuery();
  const runDetailQuery = useRunDetailQuery(activeRunId);

  useEffect(() => {
    syncActiveTabFromRouter(activeTab);
  }, [activeTab, syncActiveTabFromRouter]);

  useEffect(() => {
    if (urlRunId && urlRunId !== selectedRunId) {
      void selectRun(urlRunId);
    }
  }, [urlRunId, selectedRunId, selectRun]);

  const navigateToTab = useCallback(
    (tab: StudioTab) => {
      const currentRunId = urlRunId ?? useRunsStore.getState().selectedRunId;
      const currentReportId = useEvaluationStore.getState().activeReportId;
      if (tab === "cypher") {
        void navigate({ to: "/settings", search: { tab: "cypher" } });
        return;
      }
      if (tab === "engine") {
        void navigate({ to: "/settings", search: { tab: "models" } });
        return;
      }
      const to = tabToPath(tab, {
        runId: currentRunId,
        reportId: currentReportId,
      });
      void navigate({ to });
    },
    [navigate, urlRunId],
  );

  const handleSelectRunFromSwitcher = useCallback(
    (nextRunId: string) => {
      void selectRun(nextRunId);
      const subTab = activeTab === "graph" || activeTab === "docs" || activeTab === "review" || activeTab === "search"
        ? activeTab
        : "runs";
      const to = tabToPath(subTab, { runId: nextRunId });
      void navigate({ to });
    },
    [activeTab, navigate, selectRun],
  );

  useEffect(() => {
    registerTabNavigator(navigateToTab);
    registerDocNavigator(({ runId, docId, chunkId }) => {
      const to = docId
        ? `/runs/${encodeURIComponent(runId)}/docs/${encodeURIComponent(docId)}`
        : `/runs/${encodeURIComponent(runId)}/docs`;
      void navigate({
        to,
        search: chunkId ? { chunk: chunkId } : {},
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
    if (runDetailQuery.data && runDetailQuery.data.run_id === activeRunId) {
      useRunsStore.setState({ selectedRunDetail: runDetailQuery.data });
    }
  }, [runDetailQuery.data, activeRunId]);

  useEffect(() => {
    fetchEngineSettings();
  }, [fetchEngineSettings]);

  useEffect(() => {
    if (!activeRunId) return;

    setIsStreaming(true);

    const unsubscribe = subscribeRunSseInvalidation(activeRunId, queryClient, {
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
  }, [activeRunId, selectedRunDetail?.status, queryClient, addEvents, setIsStreaming]);

  return (
    <AppShell
      activeTab={activeTab}
      setActiveTab={navigateToTab}
      onOpenSettingsTab={(tab) =>
        void navigate({ to: "/settings", search: tab ? { tab } : {} })
      }
      activeRunId={activeRunId}
      onSelectRun={handleSelectRunFromSwitcher}
      onOpenRunsCatalog={() => void navigate({ to: "/runs" })}
      onOpenConfigDiff={(a, b) =>
        void navigate({ to: "/execute/diff", search: { a, b } })
      }
    >
      <div className="flex flex-col w-full h-full overflow-hidden">
        <div className="flex flex-1 w-full h-full overflow-hidden bg-app-bg">
          <Outlet />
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

const RunsIndexPage: React.FC = () => {
  const navigate = useNavigate();
  const { runs, selectedRunId, selectRun } = useRunsStore();

  useEffect(() => {
    if (selectedRunId) {
      void navigate({
        to: `/runs/${encodeURIComponent(selectedRunId)}`,
        replace: true,
      });
    } else if (runs.length > 0) {
      const firstId = runs[0].run_id;
      void selectRun(firstId);
      void navigate({
        to: `/runs/${encodeURIComponent(firstId)}`,
        replace: true,
      });
    }
  }, [selectedRunId, runs, navigate, selectRun]);

  return (
    <div className="flex flex-1 h-full w-full overflow-hidden">
      <div className="w-full max-w-2xl mx-auto p-6 overflow-y-auto">
        <RunList />
      </div>
    </div>
  );
};

const RunDetailPage: React.FC = () => {
  const { runId } = useParams({ from: "/runs/$runId" });
  const navigate = useNavigate();

  return (
    <RunDetailView
      onNavigateToConfig={() => void navigate({ to: "/execute" })}
      onNavigateToGraph={() =>
        void navigate({
          to: `/runs/${encodeURIComponent(runId)}/graph`,
        })
      }
    />
  );
};

const GraphRoutePage: React.FC = () => {
  const { runId } = useParams({ from: "/runs/$runId/graph" });
  const search = useSearch({ from: "/runs/$runId/graph" });
  const navigate = useNavigate();

  const handleUrlSync = useCallback(
    (next: GraphSearchParams) => {
      void navigate({
        to: `/runs/${encodeURIComponent(runId)}/graph`,
        search: serializeGraphSearch(next),
        replace: true,
      });
    },
    [navigate, runId],
  );

  return (
    <React.Suspense
      fallback={
        <div className="flex items-center justify-center h-full w-full text-xs text-app-muted">
          Loading Graph...
        </div>
      }
    >
      <GraphCanvas
        initialSearch={search}
        onUrlSync={handleUrlSync}
        onNavigateToCypher={() =>
          void navigate({ to: "/settings", search: { tab: "cypher" } })
        }
      />
    </React.Suspense>
  );
};

const RunDocsIndexPage: React.FC = () => {
  const { runId } = useParams({ from: "/runs/$runId/docs" });
  const search = useSearch({ from: "/runs/$runId/docs" });
  const location = useLocation();
  const navigate = useNavigate();
  const targetChunkId = search.chunk ?? parseChunkHash(location.hash);

  return (
    <DocViewerPage
      runId={runId}
      targetChunkId={targetChunkId}
      quote={search.quote ?? null}
      onSelectDoc={(docId) =>
        void navigate({
          to: `/runs/${encodeURIComponent(runId)}/docs/${encodeURIComponent(docId)}`,
        })
      }
      onJumpToChunk={(chunkId) =>
        void navigate({
          to: `/runs/${encodeURIComponent(runId)}/docs`,
          search: { chunk: chunkId },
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
  const search = useSearch({ from: "/runs/$runId/docs/$docId" });
  const location = useLocation();
  const navigate = useNavigate();
  const targetChunkId = search.chunk ?? parseChunkHash(location.hash);

  return (
    <DocViewerPage
      runId={runId}
      docId={docId}
      targetChunkId={targetChunkId}
      quote={search.quote ?? null}
      onSelectDoc={(nextDocId) =>
        void navigate({
          to: `/runs/${encodeURIComponent(runId)}/docs/${encodeURIComponent(nextDocId)}`,
        })
      }
      onJumpToChunk={(chunkId) =>
        void navigate({
          to: `/runs/${encodeURIComponent(runId)}/docs/${encodeURIComponent(docId)}`,
          search: { chunk: chunkId },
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

const RunSearchRoutePage: React.FC = () => {
  const { runId } = useParams({ from: "/runs/$runId/search" });
  const search = useSearch({ from: "/runs/$runId/search" });
  const navigate = useNavigate();
  const { selectRun, setFocusedNodeId } = useRunsStore();

  return (
    <SearchPage
      q={search.q}
      runId={runId}
      layers={search.layer ?? "0,1,2,3"}
      onUpdateSearch={(next) =>
        void navigate({
          to: `/runs/${encodeURIComponent(runId)}/search`,
          search: parseRunSearchParams({ q: next.q, layer: next.layers }),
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
            search: { chunk: hit.chunk_id || hit.id },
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
            search: { chunk: hit.chunk_id || hit.id },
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

const OntologyRoutePage: React.FC = () => {
  const search = useSearch({ from: "/ontology" });
  const navigate = useNavigate();

  return (
    <OntologyPage
      view={search.view ?? "diagram"}
      section={search.section ?? "classes"}
      onChangeSearch={(next) =>
        void navigate({
          to: "/ontology",
          search: parseOntologySearch(next as Record<string, unknown>),
          replace: true,
        })
      }
    />
  );
};

const SettingsRoutePage: React.FC = () => {
  const search = useSearch({ from: "/settings" });
  const navigate = useNavigate();

  return (
    <SettingsPage
      tab={search.tab ?? "workbench"}
      onChangeTab={(nextTab) =>
        void navigate({
          to: "/settings",
          search: { tab: nextTab },
          replace: true,
        })
      }
    />
  );
};

const EvaluationRoutePage: React.FC<{
  reportId?: string;
  mode?: ReturnType<typeof parseEvalSearch>["mode"];
  tab?: ReturnType<typeof parseEvalSearch>["tab"];
}> = ({ reportId, mode, tab }) => {
  const navigate = useNavigate();

  const handleUrlSync = useCallback(
    (next: {
      reportId?: string | null;
      mode?: ReturnType<typeof parseEvalSearch>["mode"];
      subTab?: ReturnType<typeof parseEvalSearch>["tab"];
    }) => {
      const targetReport = next.reportId ?? reportId;
      if (next.mode && next.mode !== "inspector") {
        void navigate({
          to: "/eval",
          search: { mode: next.mode },
        });
        return;
      }
      if (targetReport) {
        void navigate({
          to: `/eval/${encodeURIComponent(targetReport)}`,
          search: next.subTab ? { tab: next.subTab } : {},
        });
      } else {
        void navigate({
          to: "/eval",
          search: parseEvalSearch({ mode: next.mode, tab: next.subTab }),
        });
      }
    },
    [navigate, reportId],
  );

  return (
    <React.Suspense
      fallback={
        <div className="flex items-center justify-center h-full w-full text-xs text-app-muted">
          Loading Evaluation Workbench...
        </div>
      }
    >
      <EvaluationWorkspace
        reportId={reportId}
        mode={mode}
        subTab={tab}
        onUrlSync={handleUrlSync}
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

const EvalIndexPage: React.FC = () => {
  const search = useSearch({ from: "/eval" });
  return <EvaluationRoutePage mode={search.mode} tab={search.tab} />;
};

const EvalReportPage: React.FC = () => {
  const { reportId } = useParams({ from: "/eval/$reportId" });
  const search = useSearch({ from: "/eval/$reportId" });
  return (
    <EvaluationRoutePage
      reportId={reportId}
      mode={search.mode ?? "inspector"}
      tab={search.tab}
    />
  );
};

const EvalAdjudicatePage: React.FC = () => {
  const { reportId } = useParams({ from: "/eval/$reportId/adjudicate" });
  return (
    <EvaluationRoutePage
      reportId={reportId}
      mode="inspector"
      tab="adjudication"
    />
  );
};

const ExecuteRoutePage: React.FC = () => {
  const navigate = useNavigate();
  return <ConfigEditor onNavigateToRuns={() => void navigate({ to: "/runs" })} />;
};

const ExecuteDiffRoutePage: React.FC = () => {
  const search = useSearch({ from: "/execute/diff" });
  const navigate = useNavigate();

  return (
    <PhaseConfigDiffView
      baseRunId={search.a}
      targetRunId={search.b}
      onChangePair={(a, b) =>
        void navigate({
          to: "/execute/diff",
          search: { a, b },
        })
      }
      onSwitchToStaging={() => void navigate({ to: "/execute" })}
    />
  );
};

const ReviewRouteView: React.FC<{
  runId?: string;
  initialQueue?: ReviewQueueParam;
  initialItemId?: string;
}> = ({ runId, initialQueue, initialItemId }) => {
  const navigate = useNavigate();
  const { selectedRunId, runs, setFocusedNodeId } = useRunsStore();
  const resolvedRunId = runId || selectedRunId || runs[0]?.run_id || "";

  if (!resolvedRunId) {
    return (
      <div className="flex items-center justify-center h-full w-full text-xs text-app-muted">
        Select or run a pipeline execution to triage its epistemic review queues.
      </div>
    );
  }

  return (
    <React.Suspense
      fallback={
        <div className="flex items-center justify-center h-full w-full text-xs text-app-muted">
          Loading Review Workspace...
        </div>
      }
    >
      <ReviewWorkspace
        runId={resolvedRunId}
        initialQueue={initialQueue}
        initialItemId={initialItemId}
        onUrlSync={(next) => {
          void navigate({
            to: `/runs/${encodeURIComponent(resolvedRunId)}/review`,
            search: parseReviewSearch(next as Record<string, unknown>),
            replace: true,
          });
        }}
        onJumpToDocChunk={(targetRunId, docId, chunkId) => {
          const to = docId
            ? `/runs/${encodeURIComponent(targetRunId)}/docs/${encodeURIComponent(docId)}`
            : `/runs/${encodeURIComponent(targetRunId)}/docs`;
          void navigate({
            to,
            search: { chunk: chunkId },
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
            to: `/eval/${encodeURIComponent(reportId)}/adjudicate`,
          });
        }}
      />
    </React.Suspense>
  );
};

const ReviewIndexPage: React.FC = () => {
  const { queue, item } = reviewRoute.useSearch();
  return <ReviewRouteView initialQueue={queue} initialItemId={item} />;
};

const RunReviewPage: React.FC = () => {
  const { runId } = useParams({ from: "/runs/$runId/review" });
  const { queue, item } = runReviewRoute.useSearch();
  return <ReviewRouteView runId={runId} initialQueue={queue} initialItemId={item} />;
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
  validateSearch: parseDocSearch,
  component: RunDocsIndexPage,
});

const runDocDetailRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/runs/$runId/docs/$docId",
  validateSearch: parseDocSearch,
  component: RunDocDetailPage,
});

const runReviewRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/runs/$runId/review",
  validateSearch: parseReviewSearch,
  component: RunReviewPage,
});

const runSearchRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/runs/$runId/search",
  validateSearch: parseRunSearchParams,
  component: RunSearchRoutePage,
});

const reviewRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/review",
  validateSearch: parseReviewSearch,
  component: ReviewIndexPage,
});

const searchRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/search",
  validateSearch: parseSearchPageParams,
  component: SearchRoutePage,
});

const executeRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/execute",
  component: ExecuteRoutePage,
});

const executeDiffRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/execute/diff",
  validateSearch: parseExecuteDiffSearch,
  component: ExecuteDiffRoutePage,
});

const evalRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/eval",
  validateSearch: parseEvalSearch,
  component: EvalIndexPage,
});

const evalReportRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/eval/$reportId",
  validateSearch: parseEvalSearch,
  component: EvalReportPage,
});

const evalAdjudicateRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/eval/$reportId/adjudicate",
  component: EvalAdjudicatePage,
});

const ontologyRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/ontology",
  validateSearch: parseOntologySearch,
  component: OntologyRoutePage,
});

const settingsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/settings",
  validateSearch: parseSettingsSearch,
  component: SettingsRoutePage,
});

// Legacy path redirects
const legacyExecutionRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/execution",
  beforeLoad: () => {
    throw redirect({ to: "/execute" });
  },
});

const legacyEvaluationRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/evaluation",
  beforeLoad: () => {
    throw redirect({ to: "/eval" });
  },
});

const legacyEvaluationReportRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/evaluation/$reportId",
  beforeLoad: ({ params }) => {
    throw redirect({
      to: "/eval/$reportId",
      params: { reportId: params.reportId },
    });
  },
});

const legacyEvaluationAdjudicateRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/evaluation/$reportId/adjudicate",
  beforeLoad: ({ params }) => {
    throw redirect({
      to: "/eval/$reportId/adjudicate",
      params: { reportId: params.reportId },
    });
  },
});

const legacyEngineRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/engine",
  beforeLoad: () => {
    throw redirect({ to: "/settings", search: { tab: "models" } });
  },
});

const legacyCypherRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/cypher",
  beforeLoad: () => {
    throw redirect({ to: "/settings", search: { tab: "cypher" } });
  },
});

const routeTree = rootRoute.addChildren([
  indexRoute,
  runsRoute,
  runDetailRoute,
  runGraphRoute,
  runDocsRoute,
  runDocDetailRoute,
  runReviewRoute,
  runSearchRoute,
  reviewRoute,
  searchRoute,
  executeRoute,
  executeDiffRoute,
  evalRoute,
  evalReportRoute,
  evalAdjudicateRoute,
  ontologyRoute,
  settingsRoute,
  legacyExecutionRoute,
  legacyEvaluationRoute,
  legacyEvaluationReportRoute,
  legacyEvaluationAdjudicateRoute,
  legacyEngineRoute,
  legacyCypherRoute,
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
