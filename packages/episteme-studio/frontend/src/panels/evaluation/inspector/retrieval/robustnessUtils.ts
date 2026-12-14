/**
 * Pure data-projection utilities for measured `RobustnessArtifact` sweeps and
 * historical `NoiseRobustnessReportDetail` demo fixtures.
 * Kept React- and DOM-free for deterministic `node:test` verification.
 */

export interface NormalizedRobustnessPoint {
  intensity: number;
  run_id: string | null;
  clean_value: number;
  perturbed_value: number;
  rdf: number | null;
  raw_delta: number;
  guard_reason: string | null;
  text_mutated: boolean;
  fingerprint_changed_from_clean: boolean;
  poset_dag_valid: boolean | null;
}

export interface NormalizedRobustnessSweep {
  perturbator_name: string;
  perturbator_fingerprint: string | null;
  truth_preserving: boolean | null;
  seed: number | null;
  clean_run_id: string | null;
  all_perturbed_fingerprints_distinct: boolean | null;
  aupc_by_metric: Record<string, number>;
  points_by_metric: Record<string, NormalizedRobustnessPoint[]>;
}

export interface NormalizedRobustnessView {
  kind: "measured" | "legacy_demo";
  evaluation_id: string;
  available_metrics: string[];
  sweeps: NormalizedRobustnessSweep[];
}

export interface ParsedApiProblem {
  status: number | null;
  type: string | null;
  title: string | null;
  detail: string | null;
  isNotFound: boolean;
  isWorkerUnavailable: boolean;
  message: string;
}

function asRecord(val: unknown): Record<string, unknown> | null {
  return val !== null && typeof val === "object" && !Array.isArray(val)
    ? (val as Record<string, unknown>)
    : null;
}

function asNumber(val: unknown): number | null {
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

/**
 * Parse an RFC 9457 Problem Details payload or generic error into structured UI flags.
 */
export function parseApiProblem(err: unknown): ParsedApiProblem {
  if (err instanceof Error) {
    return {
      status: null,
      type: null,
      title: null,
      detail: err.message,
      isNotFound: false,
      isWorkerUnavailable: false,
      message: err.message,
    };
  }
  const rec = asRecord(err);
  if (!rec) {
    return {
      status: null,
      type: null,
      title: null,
      detail: null,
      isNotFound: false,
      isWorkerUnavailable: false,
      message: String(err ?? "Unknown error"),
    };
  }
  const status = asNumber(rec.status);
  const type = typeof rec.type === "string" ? rec.type : null;
  const title = typeof rec.title === "string" ? rec.title : null;
  const detail = typeof rec.detail === "string" ? rec.detail : null;

  const isWorkerUnavailable =
    status === 501 ||
    type === "worker-extra-required" ||
    (type !== null && type.endsWith("/worker-extra-required"));

  const isNotFound =
    status === 404 ||
    type === "robustness-report-not-found" ||
    (type !== null && type.endsWith("/robustness-report-not-found"));

  const message =
    detail || title || (status !== null ? `HTTP ${status}` : "Request failed");

  return {
    status,
    type,
    title,
    detail,
    isNotFound,
    isWorkerUnavailable,
    message,
  };
}

/**
 * Normalize either a canonical `RobustnessArtifact` (schema_version === 1) or
 * a historical `NoiseRobustnessReportDetail` fixture into a uniform plot model.
 */
export function normalizeRobustnessPayload(
  payload: unknown,
): NormalizedRobustnessView | null {
  const root = asRecord(payload);
  if (!root) return null;

  const evaluationId = String(root.evaluation_id ?? "");

  // 1. Canonical Suite 15 RobustnessArtifact
  if (root.schema_version === 1 && Array.isArray(root.sweeps)) {
    const metricSet = new Set<string>();
    const sweeps: NormalizedRobustnessSweep[] = [];

    for (const rawSweep of root.sweeps) {
      const sw = asRecord(rawSweep);
      if (!sw) continue;

      const aupcByMetric: Record<string, number> = {};
      const rawAupc = asRecord(sw.aupc_by_metric);
      if (rawAupc) {
        for (const [k, v] of Object.entries(rawAupc)) {
          const num = asNumber(v);
          if (num !== null) {
            aupcByMetric[k] = num;
            metricSet.add(k);
          }
        }
      }

      const pointsByMetric: Record<string, NormalizedRobustnessPoint[]> = {};
      const rawRuns = Array.isArray(sw.runs) ? sw.runs : [];
      const cleanRun = rawRuns.find((r) => asNumber(asRecord(r)?.intensity) === 0);
      const cleanRunId =
        typeof sw.clean_run_id === "string" ? sw.clean_run_id : null;

      for (const rawRun of rawRuns) {
        const run = asRecord(rawRun);
        if (!run) continue;
        const intensity = asNumber(run.intensity) ?? 0;
        const runId = typeof run.run_id === "string" ? run.run_id : null;
        const textMutated = Boolean(run.text_mutated);
        const fpChanged = Boolean(run.fingerprint_changed_from_clean);

        const rdfPoints = Array.isArray(run.rdf_points) ? run.rdf_points : [];
        for (const rawPt of rdfPoints) {
          const pt = asRecord(rawPt);
          if (!pt) continue;
          const metricName = typeof pt.metric_name === "string" ? pt.metric_name : null;
          const cleanVal = asNumber(pt.clean_value);
          const perturbedVal = asNumber(pt.perturbed_value);
          const rawDelta = asNumber(pt.raw_delta);
          if (!metricName || cleanVal === null || perturbedVal === null || rawDelta === null) {
            continue;
          }
          metricSet.add(metricName);
          if (!pointsByMetric[metricName]) {
            pointsByMetric[metricName] = [];
          }
          pointsByMetric[metricName].push({
            intensity: asNumber(pt.intensity) ?? intensity,
            run_id: runId,
            clean_value: cleanVal,
            perturbed_value: perturbedVal,
            rdf: asNumber(pt.rdf),
            raw_delta: rawDelta,
            guard_reason: typeof pt.guard_reason === "string" ? pt.guard_reason : null,
            text_mutated: textMutated,
            fingerprint_changed_from_clean: fpChanged,
            poset_dag_valid: null,
          });
        }
      }

      // Anchor 0.0 clean baseline point when the 0.0 run had no rdf_points for a metric
      const cleanRunRec = asRecord(cleanRun);
      const cleanBaselineRunId =
        (cleanRunRec && typeof cleanRunRec.run_id === "string" ? cleanRunRec.run_id : null) ??
        cleanRunId;

      for (const [metricName, pts] of Object.entries(pointsByMetric)) {
        const hasZero = pts.some((p) => p.intensity === 0);
        if (!hasZero && pts.length > 0) {
          pts.push({
            intensity: 0,
            run_id: cleanBaselineRunId,
            clean_value: pts[0].clean_value,
            perturbed_value: pts[0].clean_value,
            rdf: 0,
            raw_delta: 0,
            guard_reason: null,
            text_mutated: false,
            fingerprint_changed_from_clean: false,
            poset_dag_valid: null,
          });
        }
        pts.sort((a, b) => a.intensity - b.intensity);
      }

      sweeps.push({
        perturbator_name: String(sw.perturbator_name ?? "unknown"),
        perturbator_fingerprint:
          typeof sw.perturbator_fingerprint === "string" ? sw.perturbator_fingerprint : null,
        truth_preserving:
          typeof sw.truth_preserving === "boolean" ? sw.truth_preserving : null,
        seed: asNumber(sw.seed),
        clean_run_id: cleanRunId,
        all_perturbed_fingerprints_distinct:
          typeof sw.all_perturbed_fingerprints_distinct === "boolean"
            ? sw.all_perturbed_fingerprints_distinct
            : null,
        aupc_by_metric: aupcByMetric,
        points_by_metric: pointsByMetric,
      });
    }

    return {
      kind: "measured",
      evaluation_id: evaluationId,
      available_metrics: Array.from(metricSet),
      sweeps,
    };
  }

  // 2. Historical bundled demo fixture (NoiseRobustnessReportDetail)
  const breakdown = asRecord(root.breakdown_by_perturbation);
  if (breakdown) {
    const baselineF1 = asNumber(root.baseline_f1) ?? 0;
    const sweeps: NormalizedRobustnessSweep[] = [];
    for (const [pType, rawPts] of Object.entries(breakdown)) {
      if (!Array.isArray(rawPts)) continue;
      const points: NormalizedRobustnessPoint[] = [];
      for (const rawPt of rawPts) {
        const pt = asRecord(rawPt);
        if (!pt) continue;
        const intensity = asNumber(pt.noise_level);
        const f1 = asNumber(pt.f1_score);
        if (intensity === null || f1 === null) continue;
        const rdfDelta = asNumber(pt.rdf_delta) ?? 0;
        points.push({
          intensity,
          run_id: typeof root.run_id === "string" ? root.run_id : null,
          clean_value: baselineF1,
          perturbed_value: f1,
          rdf: rdfDelta,
          raw_delta: f1 - baselineF1,
          guard_reason: null,
          text_mutated: intensity > 0,
          fingerprint_changed_from_clean: intensity > 0,
          poset_dag_valid:
            typeof pt.poset_dag_valid === "boolean" ? pt.poset_dag_valid : null,
        });
      }
      points.sort((a, b) => a.intensity - b.intensity);
      sweeps.push({
        perturbator_name: pType,
        perturbator_fingerprint: null,
        truth_preserving: null,
        seed: null,
        clean_run_id: typeof root.run_id === "string" ? root.run_id : null,
        all_perturbed_fingerprints_distinct: null,
        aupc_by_metric: {},
        points_by_metric: { f1_score: points },
      });
    }
    return {
      kind: "legacy_demo",
      evaluation_id: evaluationId,
      available_metrics: ["f1_score"],
      sweeps,
    };
  }

  return null;
}

/**
 * Parse comma- or newline-separated corpus paths and noise levels cleanly.
 */
export function parseSourcePaths(raw: string): string[] {
  return raw
    .split(/[\n,]+/)
    .map((s) => s.trim())
    .filter((s) => s.length > 0);
}

export function parseNoiseLevels(raw: string): number[] {
  const vals = raw
    .split(/[\s,]+/)
    .map((s) => Number(s.trim()))
    .filter((n) => Number.isFinite(n) && n >= 0 && n <= 1);
  return Array.from(new Set(vals)).sort((a, b) => a - b);
}
