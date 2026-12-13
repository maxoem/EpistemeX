/**
 * Pure URL search-param codecs and route path mappers for @tanstack/react-router.
 * Kept DOM- and React-free so `node:test` can exercise every codec directly.
 */

export type StudioTab =
  | "runs"
  | "graph"
  | "cypher"
  | "config"
  | "engine"
  | "evaluation"
  | "ontology"
  | "search"
  | "docs"
  | "review";

export interface GraphSearchParams {
  node?: string;
  edge?: string;
  layer?: string;
  overlay?: string;
  worldview?: string;
  diff?: string;
  t?: string;
}

export interface SearchPageParams {
  q?: string;
  runId?: string;
  layers?: string;
}

export type ReviewQueueParam =
  | "all"
  | "conformal_borderline"
  | "dialectical_conflict"
  | "entity_resolution"
  | "unmapped_predicates"
  | "argument_harvesting"
  | "eval_adjudication";

const VALID_REVIEW_QUEUES = new Set<ReviewQueueParam>([
  "all",
  "conformal_borderline",
  "dialectical_conflict",
  "entity_resolution",
  "unmapped_predicates",
  "argument_harvesting",
  "eval_adjudication",
]);

export interface ReviewSearchParams {
  queue?: ReviewQueueParam;
}

function cleanString(value: unknown): string | undefined {
  if (typeof value !== "string") return undefined;
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : undefined;
}

/**
 * Parse and validate `/runs/$runId/graph` search parameters.
 */
export function parseGraphSearch(
  raw: Record<string, unknown>,
): GraphSearchParams {
  const out: GraphSearchParams = {};
  const node = cleanString(raw.node);
  const edge = cleanString(raw.edge);
  const layer = cleanString(raw.layer);
  const overlay = cleanString(raw.overlay);
  const worldview = cleanString(raw.worldview);
  const diff = cleanString(raw.diff);
  const t = cleanString(raw.t);

  if (node) out.node = node;
  if (edge) out.edge = edge;
  if (layer) out.layer = layer;
  if (overlay) out.overlay = overlay;
  if (worldview) out.worldview = worldview;
  if (diff) out.diff = diff;
  if (t) out.t = t;

  return out;
}

/**
 * Serialize `GraphSearchParams` into a compact query record, omitting empty fields.
 */
export function serializeGraphSearch(
  params: GraphSearchParams,
): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(params)) {
    if (typeof v === "string" && v.trim().length > 0) {
      out[k] = v.trim();
    }
  }
  return out;
}

/**
 * Parse and validate `/search` query parameters.
 */
export function parseSearchPageParams(
  raw: Record<string, unknown>,
): SearchPageParams {
  const out: SearchPageParams = {};
  const q = cleanString(raw.q);
  const runId = cleanString(raw.runId);
  const layers = cleanString(raw.layers);

  if (q) out.q = q;
  if (runId) out.runId = runId;
  if (layers) out.layers = layers;
  return out;
}

/**
 * Parse and validate `/review` and `/runs/$runId/review` query parameters.
 */
export function parseReviewSearch(
  raw: Record<string, unknown>,
): ReviewSearchParams {
  const queue = cleanString(raw.queue);
  if (queue && VALID_REVIEW_QUEUES.has(queue as ReviewQueueParam)) {
    return { queue: queue as ReviewQueueParam };
  }
  return {};
}

const CHUNK_HASH_PREFIX = "chunk-";

/**
 * Extract a chunk identifier from a URL hash (`#chunk-<id>` or `chunk-<id>`).
 */
export function parseChunkHash(hash: string | null | undefined): string | null {
  if (!hash) return null;
  const normalized = hash.startsWith("#") ? hash.slice(1) : hash;
  if (!normalized.startsWith(CHUNK_HASH_PREFIX)) return null;
  const chunkId = normalized.slice(CHUNK_HASH_PREFIX.length).trim();
  return chunkId.length > 0 ? decodeURIComponent(chunkId) : null;
}

/**
 * Format a chunk identifier into a URL hash fragment (`chunk-<id>`).
 */
export function formatChunkHash(chunkId: string): string {
  return `${CHUNK_HASH_PREFIX}${encodeURIComponent(chunkId)}`;
}

/**
 * Map a legacy `StudioTab` identifier to its canonical URL pathname.
 */
export function tabToPath(
  tab: StudioTab,
  ctx?: { runId?: string | null; docId?: string | null; reportId?: string | null },
): string {
  const runId = ctx?.runId?.trim();
  const docId = ctx?.docId?.trim();
  const reportId = ctx?.reportId?.trim();

  switch (tab) {
    case "runs":
      return runId ? `/runs/${encodeURIComponent(runId)}` : "/runs";
    case "graph":
      return runId
        ? `/runs/${encodeURIComponent(runId)}/graph`
        : "/runs";
    case "docs":
      if (runId && docId) {
        return `/runs/${encodeURIComponent(runId)}/docs/${encodeURIComponent(docId)}`;
      }
      return runId ? `/runs/${encodeURIComponent(runId)}/docs` : "/runs";
    case "ontology":
      return "/ontology";
    case "search":
      return "/search";
    case "cypher":
      return "/cypher";
    case "evaluation":
      return reportId ? `/evaluation/${encodeURIComponent(reportId)}` : "/evaluation";
    case "config":
      return "/execution";
    case "engine":
      return "/engine";
    case "review":
      return runId ? `/runs/${encodeURIComponent(runId)}/review` : "/review";
  }
}

/**
 * Derive the active `StudioTab` from a URL pathname.
 */
export function pathToTab(pathname: string): StudioTab {
  const normalized = pathname.replace(/\/+$/, "") || "/";
  if (normalized === "/" || normalized === "/runs") return "runs";
  if (/^\/runs\/[^/]+\/graph$/.test(normalized)) return "graph";
  if (/^\/runs\/[^/]+\/docs(\/[^/]+)?$/.test(normalized)) return "docs";
  if (/^\/runs\/[^/]+\/review$/.test(normalized) || normalized === "/review") {
    return "review";
  }
  if (normalized.startsWith("/runs/")) return "runs";
  if (normalized === "/ontology") return "ontology";
  if (normalized === "/search") return "search";
  if (normalized === "/cypher") return "cypher";
  if (normalized.startsWith("/evaluation")) return "evaluation";
  if (normalized === "/execution") return "config";
  if (normalized === "/engine") return "engine";
  return "runs";
}
