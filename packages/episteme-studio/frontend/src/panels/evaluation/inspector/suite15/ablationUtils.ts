/**
 * Pure data-projection, formatting, and request-validation utilities for the
 * Suite 15 Stage Ablation & Error Propagation Workbench.
 * Kept React- and DOM-free for deterministic `node:test` verification.
 */

import type {
  AblationRunTelemetry,
  AblationTableRow,
  EvaluationComparison,
  OracleVsCompoundedResult,
  PairedMetricDelta,
  StageAblationRequest,
  StageAblationStageKey,
} from "../../../../api/types";

export const STAGE_ABLATION_STAGE_OPTIONS: ReadonlyArray<{
  key: StageAblationStageKey;
  label: string;
  phaseHint: string;
}> = [
  {
    key: "global_relations",
    label: "Global Relations (Phase 3)",
    phaseHint: "Reuses P1–P2; ablates global relation CSLS hubness normalization.",
  },
  {
    key: "entity_consolidation",
    label: "Entity Consolidation (Phase 3b)",
    phaseHint: "Reuses P1–P3; ablates cross-document entity consolidation CSLS.",
  },
  {
    key: "argument_mining",
    label: "Argument Mining (Phase 4)",
    phaseHint: "Reuses P1–P3b; ablates arc-level CSLS (unavailable for SciERC).",
  },
];

const SAFE_VARIANT_NAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;

export interface ParsedSeedsResult {
  seeds: number[];
  error: string | null;
}

export function parseAblationSeeds(raw: string): ParsedSeedsResult {
  const tokens = raw
    .split(/[\s,]+/)
    .map((t) => t.trim())
    .filter((t) => t.length > 0);

  if (tokens.length === 0) {
    return { seeds: [], error: "Specify at least one integer seed (e.g. 42)." };
  }

  const seeds: number[] = [];
  const seen = new Set<number>();
  for (const token of tokens) {
    if (!/^-?\d+$/.test(token)) {
      return { seeds: [], error: `Invalid seed '${token}': seeds must be integers.` };
    }
    const parsed = Number(token);
    if (!Number.isSafeInteger(parsed)) {
      return { seeds: [], error: `Seed '${token}' is outside safe integer range.` };
    }
    if (seen.has(parsed)) {
      return { seeds: [], error: `Duplicate seed '${parsed}': ablation seeds must be distinct.` };
    }
    seen.add(parsed);
    seeds.push(parsed);
  }

  return { seeds, error: null };
}

export interface StageAblationFormInput {
  benchmarkId: string;
  benchmarkTaskType?: string | null;
  sourcePaths: string[];
  stageKey: StageAblationStageKey;
  baselineName: string;
  baselineUseCsls: boolean;
  candidateName: string;
  candidateUseCsls: boolean;
  seedsRaw: string;
}

export interface StageAblationValidationResult {
  payload: StageAblationRequest | null;
  error: string | null;
}

export function validateStageAblationForm(
  input: StageAblationFormInput,
): StageAblationValidationResult {
  const benchmarkId = input.benchmarkId.trim();
  if (!benchmarkId) {
    return { payload: null, error: "Select or enter a valid Benchmark ID." };
  }
  if (
    input.benchmarkTaskType?.toLowerCase() === "scierc" &&
    input.stageKey === "argument_mining"
  ) {
    return {
      payload: null,
      error: "The SciERC KG pipeline ends before argument mining.",
    };
  }
  if (input.sourcePaths.length === 0) {
    return {
      payload: null,
      error: "Stage ablation requires at least one server-local corpus path (source_paths).",
    };
  }

  const baselineName = input.baselineName.trim();
  const candidateName = input.candidateName.trim();
  if (!SAFE_VARIANT_NAME_RE.test(baselineName) || !SAFE_VARIANT_NAME_RE.test(candidateName)) {
    return {
      payload: null,
      error: "Variant names must be 1–64 safe identifier characters (alphanumeric, '.', '_', '-').",
    };
  }
  if (
    baselineName.toLowerCase() === "base" ||
    candidateName.toLowerCase() === "base"
  ) {
    return {
      payload: null,
      error: "Variant names must exclude 'base' (reserved for shared upstream run).",
    };
  }
  if (baselineName.toLowerCase() === candidateName.toLowerCase()) {
    return {
      payload: null,
      error: "Baseline and candidate variant names must be distinct.",
    };
  }
  if (input.baselineUseCsls === input.candidateUseCsls) {
    return {
      payload: null,
      error: "Provide one variant with CSLS on and one with CSLS off.",
    };
  }

  const parsedSeeds = parseAblationSeeds(input.seedsRaw);
  if (parsedSeeds.error) {
    return { payload: null, error: parsedSeeds.error };
  }

  return {
    payload: {
      benchmark_id: benchmarkId,
      source_paths: input.sourcePaths,
      stage_key: input.stageKey,
      variants: [
        { name: baselineName, use_csls: input.baselineUseCsls },
        { name: candidateName, use_csls: input.candidateUseCsls },
      ],
      seeds: parsedSeeds.seeds,
    },
    error: null,
  };
}

export function formatNullableMetric(
  value: number | null | undefined,
  digits = 3,
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "—";
  }
  return value.toFixed(digits);
}

export function formatNullableUsd(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "—";
  }
  return `$${value.toFixed(4)}`;
}

export function formatNullableSeconds(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "—";
  }
  return `${value.toFixed(2)}s`;
}

export function formatSignedDelta(
  value: number | null | undefined,
  digits = 3,
  suffix = "",
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "—";
  }
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toFixed(digits)}${suffix}`;
}

export function formatMeanStd(
  mean: number | null | undefined,
  std: number | null | undefined,
  digits = 3,
): string {
  if (mean === null || mean === undefined || !Number.isFinite(mean)) {
    return "—";
  }
  if (std === null || std === undefined || !Number.isFinite(std)) {
    return mean.toFixed(digits);
  }
  return `${mean.toFixed(digits)} ± ${std.toFixed(digits)}`;
}

export function collectTableMetricKeys(rows: readonly AblationTableRow[]): string[] {
  const keys: string[] = [];
  const seen = new Set<string>();
  for (const row of rows) {
    for (const map of [row.mean_metrics, row.std_metrics, row.marginal_deltas_vs_baseline]) {
      if (!map) continue;
      for (const k of Object.keys(map)) {
        if (!seen.has(k)) {
          seen.add(k);
          keys.push(k);
        }
      }
    }
  }
  return keys;
}

export interface TelemetryDisplaySummary {
  hasUsage: boolean;
  hasTiming: boolean;
  wallClockText: string;
  billedCostText: string;
  totalCostText: string;
  billedTokensText: string;
  cachedTokensText: string;
}

export function extractTelemetryDisplay(
  telemetry: AblationRunTelemetry | null | undefined,
): TelemetryDisplaySummary {
  if (!telemetry) {
    return {
      hasUsage: false,
      hasTiming: false,
      wallClockText: "—",
      billedCostText: "—",
      totalCostText: "—",
      billedTokensText: "—",
      cachedTokensText: "—",
    };
  }

  const usage = telemetry.usage_summary ?? null;
  const hasTiming =
    telemetry.wall_clock_seconds !== null &&
    telemetry.wall_clock_seconds !== undefined &&
    Number.isFinite(telemetry.wall_clock_seconds);

  if (!usage) {
    return {
      hasUsage: false,
      hasTiming,
      wallClockText: formatNullableSeconds(telemetry.wall_clock_seconds),
      billedCostText: "—",
      totalCostText: "—",
      billedTokensText: "—",
      cachedTokensText: "—",
    };
  }

  const billedTokens =
    (usage.billed_prompt_tokens ?? 0) + (usage.billed_completion_tokens ?? 0);
  const cachedTokens =
    (usage.cached_prompt_tokens ?? 0) + (usage.cached_completion_tokens ?? 0);

  return {
    hasUsage: true,
    hasTiming,
    wallClockText: formatNullableSeconds(telemetry.wall_clock_seconds),
    billedCostText: formatNullableUsd(usage.estimated_billed_cost_usd),
    totalCostText: formatNullableUsd(usage.estimated_total_cost_usd),
    billedTokensText: billedTokens.toLocaleString("en-US"),
    cachedTokensText: cachedTokens.toLocaleString("en-US"),
  };
}

export interface ComparisonDeltaRow {
  metricName: string;
  domain: string;
  baselineText: string;
  candidateText: string;
  deltaText: string;
  deltaRaw: number;
  ciText: string;
  pValueText: string;
  adjustedPValueText: string;
  effectSizeText: string;
  lowPower: boolean;
  winner: PairedMetricDelta["winner"];
  higherIsBetter: boolean;
}

export function buildComparisonDeltaRows(
  comparison: EvaluationComparison,
): ComparisonDeltaRow[] {
  return (comparison.deltas ?? []).map((d) => ({
    metricName: d.metric_name,
    domain: d.domain,
    baselineText: d.baseline_value.toFixed(3),
    candidateText: d.candidate_value.toFixed(3),
    deltaText: formatSignedDelta(d.delta, 3),
    deltaRaw: d.delta,
    ciText: d.ci ? `[${d.ci.lower.toFixed(3)}, ${d.ci.upper.toFixed(3)}]` : "—",
    pValueText:
      d.p_value !== null && d.p_value !== undefined
        ? d.p_value < 0.001
          ? "<0.001"
          : d.p_value.toFixed(4)
        : "—",
    adjustedPValueText:
      d.adjusted_p_value !== null && d.adjusted_p_value !== undefined
        ? d.adjusted_p_value < 0.001
          ? "<0.001"
          : d.adjusted_p_value.toFixed(4)
        : "—",
    effectSizeText: formatNullableMetric(d.effect_size, 2),
    lowPower: Boolean(d.low_power || d.ci?.low_power),
    winner: d.winner ?? "tie",
    higherIsBetter: d.higher_is_better ?? true,
  }));
}

export interface OracleVsCompoundedMetricRow {
  metricName: string;
  oracleValueText: string;
  compoundedValueText: string;
  propagationLossText: string;
  propagationLossRaw: number | null;
}

export function buildOracleVsCompoundedRows(
  result: OracleVsCompoundedResult,
): OracleVsCompoundedMetricRow[] {
  const oracleByMetric = new Map<string, number>();
  const compoundedByMetric = new Map<string, number>();

  for (const slice of result.oracle_report.slices ?? []) {
    for (const m of slice.metrics ?? []) {
      oracleByMetric.set(m.name, m.value);
    }
  }
  for (const slice of result.compounded_report.slices ?? []) {
    for (const m of slice.metrics ?? []) {
      compoundedByMetric.set(m.name, m.value);
    }
  }

  const metricNames: string[] = [];
  const seen = new Set<string>();
  for (const name of [
    ...Object.keys(result.propagation_loss_by_metric ?? {}),
    ...oracleByMetric.keys(),
    ...compoundedByMetric.keys(),
  ]) {
    if (!seen.has(name)) {
      seen.add(name);
      metricNames.push(name);
    }
  }

  return metricNames.map((metricName) => {
    const loss = result.propagation_loss_by_metric?.[metricName] ?? null;
    return {
      metricName,
      oracleValueText: formatNullableMetric(oracleByMetric.get(metricName), 3),
      compoundedValueText: formatNullableMetric(compoundedByMetric.get(metricName), 3),
      propagationLossText: formatSignedDelta(loss, 3),
      propagationLossRaw: loss,
    };
  });
}
