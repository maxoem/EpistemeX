import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  buildComparisonDeltaRows,
  buildOracleVsCompoundedRows,
  collectTableMetricKeys,
  extractTelemetryDisplay,
  formatMeanStd,
  formatNullableMetric,
  formatNullableSeconds,
  formatNullableUsd,
  formatSignedDelta,
  parseAblationSeeds,
  validateStageAblationForm,
} from "./ablationUtils.ts";
import type {
  AblationRunTelemetry,
  AblationTableRow,
  EvaluationComparison,
  OracleVsCompoundedResult,
} from "../../../../api/types";

describe("parseAblationSeeds", () => {
  it("parses comma and whitespace separated distinct integers", () => {
    const res = parseAblationSeeds("42, 7 13");
    assert.deepEqual(res, { seeds: [42, 7, 13], error: null });
  });

  it("rejects empty, non-integer, and duplicate seeds", () => {
    assert.ok(parseAblationSeeds("   ").error);
    assert.ok(parseAblationSeeds("42, abc").error);
    assert.ok(parseAblationSeeds("42, 7, 42").error);
  });
});

describe("validateStageAblationForm", () => {
  const baseInput = {
    benchmarkId: "stnb_cpm_pilot",
    benchmarkTaskType: "theory_graph",
    sourcePaths: ["/data/corpus.txt"],
    stageKey: "global_relations" as const,
    baselineName: "csls_off",
    baselineUseCsls: false,
    candidateName: "csls_on",
    candidateUseCsls: true,
    seedsRaw: "42, 43",
  };

  it("builds a valid StageAblationRequest when guardrails pass", () => {
    const res = validateStageAblationForm(baseInput);
    assert.equal(res.error, null);
    assert.deepEqual(res.payload, {
      benchmark_id: "stnb_cpm_pilot",
      source_paths: ["/data/corpus.txt"],
      stage_key: "global_relations",
      variants: [
        { name: "csls_off", use_csls: false },
        { name: "csls_on", use_csls: true },
      ],
      seeds: [42, 43],
    });
  });

  it("disallows argument_mining for scierc benchmarks", () => {
    const res = validateStageAblationForm({
      ...baseInput,
      benchmarkTaskType: "scierc",
      stageKey: "argument_mining",
    });
    assert.equal(res.payload, null);
    assert.match(res.error ?? "", /SciERC/i);
  });

  it("rejects reserved 'base', colliding names, and identical CSLS flags", () => {
    assert.ok(
      validateStageAblationForm({ ...baseInput, baselineName: "Base" }).error,
    );
    assert.ok(
      validateStageAblationForm({
        ...baseInput,
        baselineName: "csls",
        candidateName: "CSLS",
      }).error,
    );
    assert.ok(
      validateStageAblationForm({
        ...baseInput,
        baselineUseCsls: true,
        candidateUseCsls: true,
      }).error,
    );
  });
});

describe("nullable telemetry and metric formatting", () => {
  it("distinguishes null telemetry from numeric 0.0", () => {
    const missing: AblationRunTelemetry = {
      usage_summary: null,
      wall_clock_seconds: null,
    };
    const missingView = extractTelemetryDisplay(missing);
    assert.equal(missingView.hasUsage, false);
    assert.equal(missingView.hasTiming, false);
    assert.equal(missingView.wallClockText, "—");
    assert.equal(missingView.billedCostText, "—");
    assert.equal(missingView.totalCostText, "—");

    const zero: AblationRunTelemetry = {
      wall_clock_seconds: 0,
      usage_summary: {
        billed_prompt_tokens: 0,
        billed_completion_tokens: 0,
        cached_prompt_tokens: 0,
        cached_completion_tokens: 0,
        prompt_tokens: 0,
        completion_tokens: 0,
        estimated_billed_cost_usd: 0,
        estimated_total_cost_usd: 0,
        cached_llm_hits: 0,
      },
    };
    const zeroView = extractTelemetryDisplay(zero);
    assert.equal(zeroView.hasUsage, true);
    assert.equal(zeroView.hasTiming, true);
    assert.equal(zeroView.wallClockText, "0.00s");
    assert.equal(zeroView.billedCostText, "$0.0000");
    assert.equal(zeroView.totalCostText, "$0.0000");
    assert.equal(zeroView.billedTokensText, "0");
  });

  it("formats nullable scalars, deltas, and mean±std cleanly", () => {
    assert.equal(formatNullableMetric(null), "—");
    assert.equal(formatNullableMetric(0), "0.000");
    assert.equal(formatNullableUsd(null), "—");
    assert.equal(formatNullableSeconds(null), "—");
    assert.equal(formatSignedDelta(0.1234, 3), "+0.123");
    assert.equal(formatSignedDelta(-0.05, 3), "-0.050");
    assert.equal(formatMeanStd(0.75, 0.012, 3), "0.750 ± 0.012");
    assert.equal(formatMeanStd(undefined, 0.012, 3), "—");
  });
});

describe("table & comparison projections", () => {
  it("collects metric keys across rows in stable order", () => {
    const rows = [
      {
        variant_name: "csls_off",
        axis: "csls",
        is_baseline: true,
        num_seeds: 2,
        mean_metrics: { macro_f1: 0.71, recall: 0.68 },
        std_metrics: { macro_f1: 0.02 },
        marginal_deltas_vs_baseline: {},
      },
      {
        variant_name: "csls_on",
        axis: "csls",
        is_baseline: false,
        num_seeds: 2,
        mean_metrics: { macro_f1: 0.76, precision: 0.8 },
        std_metrics: {},
        marginal_deltas_vs_baseline: { macro_f1: 0.05 },
      },
    ] as unknown as AblationTableRow[];

    assert.deepEqual(collectTableMetricKeys(rows), [
      "macro_f1",
      "recall",
      "precision",
    ]);
  });

  it("projects EvaluationComparison deltas with CIs, adjusted p-values, and low_power", () => {
    const comp = {
      comparison_id: "cmp-1",
      baseline_run_id: "run-a",
      candidate_run_id: "run-b",
      dataset_id: "ds-1",
      axis: "csls",
      deltas: [
        {
          metric_name: "macro_f1",
          domain: "intrinsic_l2",
          baseline_value: 0.7,
          candidate_value: 0.78,
          delta: 0.08,
          higher_is_better: true,
          ci: {
            lower: 0.02,
            upper: 0.14,
            confidence_level: 0.95,
            method: "cluster_bootstrap",
            resamples: 1000,
            low_power: true,
          },
          p_value: 0.0004,
          adjusted_p_value: 0.0012,
          effect_size: 0.65,
          commensurable_domain: true,
          low_power: true,
          winner: "candidate",
        },
      ],
      summary: "candidate improves macro_f1",
      created_at: "2026-12-14T00:00:00Z",
    } as unknown as EvaluationComparison;

    const rows = buildComparisonDeltaRows(comp);
    assert.equal(rows.length, 1);
    assert.equal(rows[0].deltaText, "+0.080");
    assert.equal(rows[0].ciText, "[0.020, 0.140]");
    assert.equal(rows[0].pValueText, "<0.001");
    assert.equal(rows[0].adjustedPValueText, "0.0012");
    assert.equal(rows[0].lowPower, true);
    assert.equal(rows[0].winner, "candidate");
  });

  it("projects OracleVsCompoundedResult metrics and propagation loss", () => {
    const oracleResult = {
      kind: "oracle_vs_compounded",
      study_id: "ovc-1",
      stage_key: "argument_mining",
      dataset_id: "stnb",
      oracle_run_id: "run-oracle",
      compounded_run_id: "run-compounded",
      oracle_report: {
        slices: [{ metrics: [{ name: "macro_f1", value: 0.85 }] }],
      },
      compounded_report: {
        slices: [{ metrics: [{ name: "macro_f1", value: 0.72 }] }],
      },
      oracle_telemetry: { usage_summary: null, wall_clock_seconds: 12.4 },
      compounded_telemetry: { usage_summary: null, wall_clock_seconds: 18.9 },
      comparison: { deltas: [] },
      propagation_loss_by_metric: { macro_f1: -0.13 },
    } as unknown as OracleVsCompoundedResult;

    const rows = buildOracleVsCompoundedRows(oracleResult);
    assert.deepEqual(rows, [
      {
        metricName: "macro_f1",
        oracleValueText: "0.850",
        compoundedValueText: "0.720",
        propagationLossText: "-0.130",
        propagationLossRaw: -0.13,
      },
    ]);
  });
});
