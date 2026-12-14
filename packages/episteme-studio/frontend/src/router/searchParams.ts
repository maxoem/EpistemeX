/**
 * Pure URL search-param codecs and route path mappers for @tanstack/react-router.
 * Kept DOM- and React-free so `node:test` can exercise every codec directly.
 */

export type StudioTab =
  | "runs"
  | "graph"
  | "docs"
  | "review"
  | "search"
  | "config"
  | "evaluation"
  | "ontology"
  | "settings"
  | "cypher"
  | "engine";

export type StudioShell = "run" | "lab";

export interface GraphSearchParams {
  node?: string;
  edge?: string;
  layer?: string;
  overlay?: string;
  worldview?: string;
  diff?: string;
  t?: string;
}

export interface DocSearchParams {
  chunk?: string;
  quote?: string;
}

export interface SearchPageParams {
  q?: string;
  runId?: string;
  layers?: string;
}

export interface RunSearchParams {
  q?: string;
  layer?: string;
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
  item?: string;
}

export interface ExecuteDiffSearchParams {
  a?: string;
  b?: string;
}

export type EvalModeParam =
  | "catalog"
  | "leaderboard"
  | "inspector"
  | "longitudinal"
  | "execute";

export type EvalTabParam =
  | "suite15"
  | "canvas"
  | "epistemics"
  | "adjudication"
  | "calibration"
  | "grounding"
  | "retrieval";

const VALID_EVAL_MODES = new Set<EvalModeParam>([
  "catalog",
  "leaderboard",
  "inspector",
  "longitudinal",
  "execute",
]);

const VALID_EVAL_TABS = new Set<EvalTabParam>([
  "suite15",
  "canvas",
  "epistemics",
  "adjudication",
  "calibration",
  "grounding",
  "retrieval",
]);

export interface EvalSearchParams {
  mode?: EvalModeParam;
  tab?: EvalTabParam;
}

export type OntologyViewParam = "diagram" | "table";
export type OntologySectionParam = "classes" | "relations" | "unmapped";

const VALID_ONTOLOGY_VIEWS = new Set<OntologyViewParam>(["diagram", "table"]);
const VALID_ONTOLOGY_SECTIONS = new Set<OntologySectionParam>([
  "classes",
  "relations",
  "unmapped",
]);

export interface OntologySearchParams {
  view?: OntologyViewParam;
  section?: OntologySectionParam;
}

export type SettingsTabParam =
  | "workbench"
  | "graph"
  | "connections"
  | "governance"
  | "models"
  | "decision"
  | "cypher";

const VALID_SETTINGS_TABS = new Set<SettingsTabParam>([
  "workbench",
  "graph",
  "connections",
  "governance",
  "models",
  "decision",
  "cypher",
]);

export interface SettingsSearchParams {
  tab?: SettingsTabParam;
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
 * Parse and validate `/runs/$runId/docs` and `/runs/$runId/docs/$docId` search parameters.
 */
export function parseDocSearch(raw: Record<string, unknown>): DocSearchParams {
  const out: DocSearchParams = {};
  const chunk = cleanString(raw.chunk);
  const quote = cleanString(raw.quote);
  if (chunk) out.chunk = chunk;
  if (quote) out.quote = quote;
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
 * Parse and validate `/runs/$runId/search` query parameters.
 */
export function parseRunSearchParams(
  raw: Record<string, unknown>,
): RunSearchParams {
  const out: RunSearchParams = {};
  const q = cleanString(raw.q);
  const layer = cleanString(raw.layer);
  if (q) out.q = q;
  if (layer) out.layer = layer;
  return out;
}

/**
 * Parse and validate `/runs/$runId/review` and `/review` query parameters.
 */
export function parseReviewSearch(
  raw: Record<string, unknown>,
): ReviewSearchParams {
  const out: ReviewSearchParams = {};
  const queue = cleanString(raw.queue);
  const item = cleanString(raw.item);
  if (queue && VALID_REVIEW_QUEUES.has(queue as ReviewQueueParam)) {
    out.queue = queue as ReviewQueueParam;
  }
  if (item) {
    out.item = item;
  }
  return out;
}

/**
 * Parse and validate `/execute/diff` query parameters (`?a=&b=`).
 */
export function parseExecuteDiffSearch(
  raw: Record<string, unknown>,
): ExecuteDiffSearchParams {
  const out: ExecuteDiffSearchParams = {};
  const a = cleanString(raw.a);
  const b = cleanString(raw.b);
  if (a) out.a = a;
  if (b) out.b = b;
  return out;
}

/**
 * Parse and validate `/eval` and `/eval/$reportId` query parameters.
 */
export function parseEvalSearch(
  raw: Record<string, unknown>,
): EvalSearchParams {
  const out: EvalSearchParams = {};
  const mode = cleanString(raw.mode);
  const tab = cleanString(raw.tab);
  if (mode && VALID_EVAL_MODES.has(mode as EvalModeParam)) {
    out.mode = mode as EvalModeParam;
  }
  if (tab && VALID_EVAL_TABS.has(tab as EvalTabParam)) {
    out.tab = tab as EvalTabParam;
  }
  return out;
}

/**
 * Parse and validate `/ontology` query parameters.
 */
export function parseOntologySearch(
  raw: Record<string, unknown>,
): OntologySearchParams {
  const out: OntologySearchParams = {};
  const view = cleanString(raw.view);
  const section = cleanString(raw.section);
  if (view && VALID_ONTOLOGY_VIEWS.has(view as OntologyViewParam)) {
    out.view = view as OntologyViewParam;
  }
  if (section && VALID_ONTOLOGY_SECTIONS.has(section as OntologySectionParam)) {
    out.section = section as OntologySectionParam;
  }
  return out;
}

/**
 * Parse and validate `/settings` query parameters.
 */
export function parseSettingsSearch(
  raw: Record<string, unknown>,
): SettingsSearchParams {
  const out: SettingsSearchParams = {};
  const tab = cleanString(raw.tab);
  if (tab && VALID_SETTINGS_TABS.has(tab as SettingsTabParam)) {
    out.tab = tab as SettingsTabParam;
  }
  return out;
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
 * Determine which shell (`run` or `lab`) owns a given `StudioTab`.
 */
export function getShellForTab(tab: StudioTab): StudioShell {
  switch (tab) {
    case "runs":
    case "graph":
    case "docs":
    case "review":
    case "search":
      return "run";
    case "config":
    case "evaluation":
    case "ontology":
    case "settings":
    case "cypher":
    case "engine":
      return "lab";
  }
}

/**
 * Map a `StudioTab` identifier to its canonical URL pathname.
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
    case "review":
      return runId ? `/runs/${encodeURIComponent(runId)}/review` : "/review";
    case "search":
      return runId ? `/runs/${encodeURIComponent(runId)}/search` : "/search";
    case "ontology":
      return "/ontology";
    case "evaluation":
      return reportId ? `/eval/${encodeURIComponent(reportId)}` : "/eval";
    case "config":
      return "/execute";
    case "settings":
    case "cypher":
    case "engine":
      return "/settings";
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
  if (/^\/runs\/[^/]+\/search$/.test(normalized) || normalized === "/search") {
    return "search";
  }
  if (normalized.startsWith("/runs/")) return "runs";
  if (normalized === "/ontology") return "ontology";
  if (normalized.startsWith("/eval") || normalized.startsWith("/evaluation")) {
    return "evaluation";
  }
  if (normalized.startsWith("/execute") || normalized === "/execution") {
    return "config";
  }
  if (
    normalized === "/settings" ||
    normalized === "/engine" ||
    normalized === "/cypher"
  ) {
    return "settings";
  }
  return "runs";
}
