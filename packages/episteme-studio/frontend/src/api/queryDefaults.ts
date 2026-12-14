import { QueryClient } from "@tanstack/react-query";

/**
 * 3-tier staleTime policy for Episteme Studio TanStack Query caches.
 * - STALE_STATIC: static contracts, schemas, capabilities, health metadata.
 * - STALE_GRAPH_LIST: run lists, run details, L1 documents, graph projections.
 * - STALE_TELEMETRY: live telemetry, metric execution status, search queries.
 */
export const STALE_STATIC = Infinity;
export const STALE_GRAPH_LIST = 30_000;
export const STALE_TELEMETRY = 0;

export function createStudioQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: STALE_GRAPH_LIST,
        gcTime: 5 * 60_000,
        retry: 1,
        refetchOnWindowFocus: false,
      },
    },
  });
}

export const studioQueryClient = createStudioQueryClient();
