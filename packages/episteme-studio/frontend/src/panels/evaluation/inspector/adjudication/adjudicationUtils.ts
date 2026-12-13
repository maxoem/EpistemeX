import type { EvaluationCurationExport } from "../../../../api/types";

export interface ProblemDetailsError {
  type?: string;
  title?: string;
  status?: number;
  detail?: string;
  instance?: string;
  message?: string;
}

/**
 * Format an RFC 9457 Problem Details payload or generic error into an inline message.
 */
export function formatAdjudicationError(err: unknown): string {
  if (!err) return "Unknown adjudication error";
  if (typeof err === "string") return err;

  const problem = err as ProblemDetailsError;
  const status = typeof problem.status === "number" ? problem.status : null;
  const type = problem.type ? String(problem.type) : null;
  const title = problem.title ? String(problem.title) : null;
  const detail = problem.detail
    ? String(problem.detail)
    : problem.message
      ? String(problem.message)
      : null;

  const prefixParts: string[] = [];
  if (status !== null) prefixParts.push(String(status));
  if (type) prefixParts.push(type);
  const prefix = prefixParts.length > 0 ? `[${prefixParts.join(" ")}] ` : "";

  if (title && detail && title !== detail) {
    return `${prefix}${title}: ${detail}`;
  }
  return `${prefix}${detail || title || "Request failed"}`;
}

/**
 * Canonicalize an unordered pair of entity IDs to match backend lexicographic ordering.
 */
export function canonicalizeEntityPair(entityA: string, entityB: string): [string, string] {
  const a = entityA.trim();
  const b = entityB.trim();
  return a <= b ? [a, b] : [b, a];
}

/**
 * Build a deterministic idempotent adjudication_id for a node-pair review.
 */
export function buildNodeAdjudicationId(
  runId: string,
  entityA: string,
  entityB: string,
  adjudicatedBy: string
): string {
  const [first, second] = canonicalizeEntityPair(entityA, entityB);
  const sanitize = (v: string) => v.trim().replace(/\s+/g, "_");
  return `node:${sanitize(runId)}:${sanitize(first)}:${sanitize(second)}:${sanitize(adjudicatedBy)}`;
}

/**
 * Build a deterministic idempotent adjudication_id for a rubric rating.
 */
export function buildRubricAdjudicationId(
  rubricId: string,
  criterion: string,
  runId: string,
  artifactRef: string,
  reviewerId: string
): string {
  const sanitize = (v: string) => v.trim().replace(/\s+/g, "_");
  return `rubric:${sanitize(rubricId)}:${sanitize(criterion)}:${sanitize(runId)}:${sanitize(artifactRef)}:${sanitize(reviewerId)}`;
}

/**
 * Format Krippendorff's alpha or return an explicit null-state label.
 */
export function formatKrippendorffAlpha(
  curationExport?: Pick<EvaluationCurationExport, "krippendorff_alpha"> | null
): { label: string; isAvailable: boolean } {
  const alpha = curationExport?.krippendorff_alpha;
  if (typeof alpha === "number" && Number.isFinite(alpha)) {
    return { label: `α = ${alpha.toFixed(3)}`, isAvailable: true };
  }
  return {
    label: "α = n/a (requires [worker] & overlapping reviewers)",
    isAvailable: false,
  };
}
