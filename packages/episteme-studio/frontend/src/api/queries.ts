import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "./client.ts";
import {
  STALE_GRAPH_LIST,
  STALE_STATIC,
  STALE_TELEMETRY,
} from "./queryDefaults.ts";

export interface SearchQueryParams {
  q: string;
  runId?: string | null;
  layers?: string | null;
  limit?: number;
}

export const queryKeys = {
  health: ["health"] as const,
  capabilities: ["capabilities"] as const,
  contractsManifest: ["contracts", "manifest"] as const,
  configSchema: (runId?: string | null) =>
    ["config", "schema", { runId: runId ?? null }] as const,
  runs: ["runs"] as const,
  runDetail: (runId: string) => ["runs", runId, "detail"] as const,
  runGraph: (runId: string, budget?: number, useRunSchema = false) =>
    ["runs", runId, "graph", { budget: budget ?? null, useRunSchema }] as const,
  runDocuments: (runId: string) => ["runs", runId, "documents"] as const,
  runDocument: (runId: string, docId: string) =>
    ["runs", runId, "documents", docId] as const,
  metricExecution: (executionId: string) =>
    ["metric-executions", executionId] as const,
  search: (params: SearchQueryParams) =>
    [
      "search",
      {
        q: params.q,
        runId: params.runId ?? null,
        layers: params.layers ?? null,
        limit: params.limit ?? 50,
      },
    ] as const,
};

export function useHealthQuery() {
  return useQuery({
    queryKey: queryKeys.health,
    queryFn: () => api.getHealth(),
    staleTime: STALE_STATIC,
  });
}

export function useCapabilitiesQuery() {
  return useQuery({
    queryKey: queryKeys.capabilities,
    queryFn: () => api.getCapabilities(),
    staleTime: STALE_STATIC,
  });
}

export function useContractsManifestQuery() {
  return useQuery({
    queryKey: queryKeys.contractsManifest,
    queryFn: () => api.getContractsManifest(),
    staleTime: STALE_STATIC,
  });
}

export function useConfigSchemaQuery(runId?: string | null) {
  return useQuery({
    queryKey: queryKeys.configSchema(runId),
    queryFn: () => api.getConfigSchema(runId),
    staleTime: STALE_STATIC,
  });
}

export function useRunsQuery() {
  return useQuery({
    queryKey: queryKeys.runs,
    queryFn: () => api.listRuns(),
    staleTime: STALE_GRAPH_LIST,
  });
}

export function useRunDetailQuery(runId: string | null | undefined) {
  return useQuery({
    queryKey: queryKeys.runDetail(runId ?? ""),
    queryFn: () => api.getRun(runId!),
    enabled: Boolean(runId),
    staleTime: STALE_GRAPH_LIST,
  });
}

export function useRunGraphQuery(
  runId: string | null | undefined,
  budget?: number,
  useRunSchema = false,
) {
  return useQuery({
    queryKey: queryKeys.runGraph(runId ?? "", budget, useRunSchema),
    queryFn: () => api.getRunGraph(runId!, budget, useRunSchema),
    enabled: Boolean(runId),
    staleTime: STALE_GRAPH_LIST,
  });
}

export function useRunDocumentsQuery(runId: string | null | undefined) {
  return useQuery({
    queryKey: queryKeys.runDocuments(runId ?? ""),
    queryFn: () => api.listRunDocuments(runId!),
    enabled: Boolean(runId),
    staleTime: STALE_GRAPH_LIST,
  });
}

export function useRunDocumentQuery(
  runId: string | null | undefined,
  docId: string | null | undefined,
) {
  return useQuery({
    queryKey: queryKeys.runDocument(runId ?? "", docId ?? ""),
    queryFn: () => api.getRunDocument(runId!, docId!),
    enabled: Boolean(runId && docId),
    staleTime: STALE_GRAPH_LIST,
  });
}

export function useSearchQuery(params: SearchQueryParams) {
  const trimmed = params.q.trim();
  return useQuery({
    queryKey: queryKeys.search({ ...params, q: trimmed }),
    queryFn: ({ signal }) =>
      api.searchCatalog({
        q: trimmed,
        run_id: params.runId,
        layers: params.layers,
        limit: params.limit ?? 50,
        signal,
      }),
    enabled: trimmed.length > 0,
    staleTime: STALE_TELEMETRY,
    placeholderData: keepPreviousData,
  });
}
