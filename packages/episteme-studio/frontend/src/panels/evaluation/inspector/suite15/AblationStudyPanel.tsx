import React from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  GitBranch,
  Layers,
  ShieldAlert,
  TrendingUp,
} from "lucide-react";
import type {
  AblationArtifact,
  AblationRunTelemetry,
  AblationStudyResult,
  EvaluationComparison,
  OracleVsCompoundedResult,
} from "../../../../api/types";
import {
  buildComparisonDeltaRows,
  buildOracleVsCompoundedRows,
  collectTableMetricKeys,
  extractTelemetryDisplay,
  formatMeanStd,
  formatNullableSeconds,
  formatNullableUsd,
  formatSignedDelta,
} from "./ablationUtils";

export interface AblationStudyPanelProps {
  artifact: AblationArtifact;
}

const ComparisonDeltasTable: React.FC<{
  comparison: EvaluationComparison;
}> = ({ comparison }) => {
  const rows = buildComparisonDeltaRows(comparison);

  return (
    <div className="rounded-cell border border-app-border bg-app-bg p-3 space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-app-border-subtle pb-2">
        <div className="flex items-center gap-2 text-fine">
          <span className="font-mono font-semibold text-app-heading">
            {comparison.candidate_run_id}
          </span>
          <span className="text-app-muted">vs.</span>
          <span className="font-mono text-app-text">
            {comparison.baseline_run_id}
          </span>
          <span className="rounded bg-app-subtle px-1.5 py-0.5 font-mono text-[10px] text-app-muted border border-app-border">
            axis: {comparison.axis}
          </span>
        </div>
        {comparison.summary && (
          <span className="text-fine text-app-muted">{comparison.summary}</span>
        )}
      </div>

      {rows.length === 0 ? (
        <p className="text-fine text-app-muted">
          No paired metric deltas recorded for this comparison.
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-fine border-collapse">
            <thead>
              <tr className="border-b border-app-border text-app-muted">
                <th className="py-1.5 pr-3">Metric</th>
                <th className="py-1.5 pr-3 text-right">Baseline</th>
                <th className="py-1.5 pr-3 text-right">Candidate</th>
                <th className="py-1.5 pr-3 text-right">Δ</th>
                <th className="py-1.5 pr-3 text-right">95% CI</th>
                <th className="py-1.5 pr-3 text-right">p-value</th>
                <th className="py-1.5 pr-3 text-right">Adj. p (Holm)</th>
                <th className="py-1.5 pr-3 text-right">Effect (d)</th>
                <th className="py-1.5 text-right">Winner / Power</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row, idx) => (
                <tr
                  key={`${row.metricName}-${row.domain}-${idx}`}
                  className="border-b border-app-border-subtle last:border-b-0"
                >
                  <td className="py-1.5 pr-3">
                    <div className="font-mono text-app-heading">{row.metricName}</div>
                    <div className="font-mono text-[10px] text-app-muted">{row.domain}</div>
                  </td>
                  <td className="py-1.5 pr-3 text-right font-mono u-num">{row.baselineText}</td>
                  <td className="py-1.5 pr-3 text-right font-mono u-num">{row.candidateText}</td>
                  <td
                    className={`py-1.5 pr-3 text-right font-mono font-semibold u-num ${
                      row.deltaRaw === 0
                        ? "text-app-muted"
                        : (row.higherIsBetter ? row.deltaRaw > 0 : row.deltaRaw < 0)
                          ? "text-emerald-600 dark:text-emerald-400"
                          : "text-rose-600 dark:text-rose-400"
                    }`}
                  >
                    {row.deltaText}
                  </td>
                  <td className="py-1.5 pr-3 text-right font-mono text-app-muted u-num">
                    {row.ciText}
                  </td>
                  <td className="py-1.5 pr-3 text-right font-mono u-num">{row.pValueText}</td>
                  <td className="py-1.5 pr-3 text-right font-mono u-num">
                    {row.adjustedPValueText}
                  </td>
                  <td className="py-1.5 pr-3 text-right font-mono u-num">
                    {row.effectSizeText}
                  </td>
                  <td className="py-1.5 text-right">
                    <div className="inline-flex items-center justify-end gap-1.5">
                      <span className="rounded bg-app-surface px-1.5 py-0.5 font-mono text-[10px] border border-app-border text-app-heading">
                        {row.winner}
                      </span>
                      {row.lowPower && (
                        <span
                          className="inline-flex items-center gap-0.5 rounded bg-amber-500/10 border border-amber-500/30 px-1.5 py-0.5 font-mono text-[10px] text-amber-600 dark:text-amber-400"
                          title="Cluster sample size below 20; statistical power is limited"
                        >
                          <AlertTriangle className="size-2.5" />
                          low_power
                        </span>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};

const TelemetrySummaryCard: React.FC<{
  title: string;
  runId: string;
  telemetry: AblationRunTelemetry;
}> = ({ title, runId, telemetry }) => {
  const display = extractTelemetryDisplay(telemetry);

  return (
    <div className="rounded-cell border border-app-border bg-app-bg p-3 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-fine font-semibold text-app-heading">{title}</span>
        <span className="font-mono text-[10px] text-app-muted">{runId}</span>
      </div>
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-fine">
        <div>
          <div className="text-[10px] text-app-muted">Wall Clock</div>
          <div className="font-mono u-num text-app-heading">
            {display.hasTiming ? display.wallClockText : "Missing (null)"}
          </div>
        </div>
        <div>
          <div className="text-[10px] text-app-muted">Billed Cost</div>
          <div className="font-mono u-num text-app-heading">
            {display.hasUsage ? display.billedCostText : "Missing (null)"}
          </div>
        </div>
        <div>
          <div className="text-[10px] text-app-muted">Total Cost</div>
          <div className="font-mono u-num text-app-heading">
            {display.hasUsage ? display.totalCostText : "Missing (null)"}
          </div>
        </div>
        <div>
          <div className="text-[10px] text-app-muted">Tokens (Billed / Cached)</div>
          <div className="font-mono u-num text-app-heading">
            {display.hasUsage
              ? `${display.billedTokensText} / ${display.cachedTokensText}`
              : "Missing (null)"}
          </div>
        </div>
      </div>
    </div>
  );
};

const StageAblationView: React.FC<{ result: AblationStudyResult }> = ({ result }) => {
  const metricKeys = collectTableMetricKeys(result.table);

  return (
    <div className="space-y-4">
      {/* Multi-Seed Aggregated Table */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <h4 className="text-fine font-semibold text-app-heading flex items-center gap-1.5">
            <Layers className="size-3.5 text-app-accent" />
            <span>Multi-Seed Variant Summary ({result.table.length} variants)</span>
          </h4>
          <span className="font-mono text-[10px] text-app-muted">
            Seeds: {result.seeds.join(", ")}
          </span>
        </div>

        <div className="overflow-x-auto rounded-cell border border-app-border bg-app-bg">
          <table className="w-full text-left text-fine border-collapse">
            <thead>
              <tr className="border-b border-app-border text-app-muted">
                <th className="py-2 px-3">Variant</th>
                <th className="py-2 px-2 text-right">Seeds</th>
                {metricKeys.map((key) => (
                  <th key={key} className="py-2 px-2 text-right font-mono">
                    {key} (mean ± std / Δ)
                  </th>
                ))}
                <th className="py-2 px-2 text-right">Billed / Total Cost</th>
                <th className="py-2 px-2 text-right">Δ Cost</th>
                <th className="py-2 px-2 text-right">Wall Clock (Δ)</th>
                <th className="py-2 px-2 text-right">Empty / Parse Fail</th>
              </tr>
            </thead>
            <tbody>
              {result.table.map((row) => (
                <tr
                  key={row.variant_name}
                  className="border-b border-app-border-subtle last:border-b-0"
                >
                  <td className="py-2 px-3">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono font-semibold text-app-heading">
                        {row.variant_name}
                      </span>
                      <span className="rounded bg-app-surface px-1.5 py-0.5 font-mono text-[10px] text-app-muted border border-app-border">
                        {row.axis}
                      </span>
                      {row.is_baseline && (
                        <span className="rounded bg-blue-500/10 border border-blue-500/30 px-1.5 py-0.5 font-mono text-[10px] text-blue-600 dark:text-blue-400">
                          baseline
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="py-2 px-2 text-right font-mono u-num">
                    {row.num_seeds}
                  </td>
                  {metricKeys.map((key) => {
                    const mean = row.mean_metrics?.[key];
                    const std = row.std_metrics?.[key];
                    const delta = row.marginal_deltas_vs_baseline?.[key];
                    return (
                      <td key={key} className="py-2 px-2 text-right font-mono u-num">
                        <div className="text-app-heading">
                          {formatMeanStd(mean, std, 3)}
                        </div>
                        {delta !== undefined && !row.is_baseline && (
                          <div
                            className={`text-[10px] ${
                              delta > 0
                                ? "text-emerald-600 dark:text-emerald-400"
                                : delta < 0
                                  ? "text-rose-600 dark:text-rose-400"
                                  : "text-app-muted"
                            }`}
                          >
                            Δ {formatSignedDelta(delta, 3)}
                          </div>
                        )}
                      </td>
                    );
                  })}
                  <td className="py-2 px-2 text-right font-mono u-num">
                    <div>{formatNullableUsd(row.mean_billed_cost_usd)}</div>
                    <div className="text-[10px] text-app-muted">
                      tot {formatNullableUsd(row.mean_total_cost_usd)}
                    </div>
                  </td>
                  <td className="py-2 px-2 text-right font-mono u-num">
                    {row.is_baseline
                      ? "—"
                      : formatSignedDelta(row.marginal_cost_usd_delta, 4, " USD")}
                  </td>
                  <td className="py-2 px-2 text-right font-mono u-num">
                    <div>{formatNullableSeconds(row.mean_wall_clock_seconds)}</div>
                    {!row.is_baseline && row.marginal_wall_clock_delta !== null && (
                      <div className="text-[10px] text-app-muted">
                        {formatSignedDelta(row.marginal_wall_clock_delta, 2, "s")}
                      </div>
                    )}
                  </td>
                  <td className="py-2 px-2 text-right font-mono u-num">
                    {((row.empty_prediction_rate ?? 0) * 100).toFixed(1)}% /{" "}
                    {((row.schema_parse_failure_rate ?? 0) * 100).toFixed(1)}%
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Per-Seed Lineage & Phase Reuse Audit */}
      <div className="space-y-2">
        <h4 className="text-fine font-semibold text-app-heading flex items-center gap-1.5">
          <Clock className="size-3.5 text-app-accent" />
          <span>Per-Seed Run Lineage &amp; Upstream Reuse Audit ({result.variant_runs.length} runs)</span>
        </h4>
        <div className="overflow-x-auto rounded-cell border border-app-border bg-app-bg">
          <table className="w-full text-left text-fine border-collapse">
            <thead>
              <tr className="border-b border-app-border text-app-muted">
                <th className="py-1.5 px-3">Variant / Seed</th>
                <th className="py-1.5 px-2">Run ID</th>
                <th className="py-1.5 px-2">Parent Run</th>
                <th className="py-1.5 px-2">Reused Phases</th>
                <th className="py-1.5 px-2">Invalidated</th>
                <th className="py-1.5 px-2">Upstream Verified</th>
                <th className="py-1.5 px-2 text-right">Wall Clock</th>
                <th className="py-1.5 px-3 text-right">Billed / Total Cost</th>
              </tr>
            </thead>
            <tbody>
              {result.variant_runs.map((run) => {
                const tel = extractTelemetryDisplay(run.telemetry);
                return (
                  <tr
                    key={`${run.variant_name}-${run.seed}-${run.run_id}`}
                    className="border-b border-app-border-subtle last:border-b-0"
                  >
                    <td className="py-1.5 px-3 font-mono">
                      <span className="font-semibold text-app-heading">
                        {run.variant_name}
                      </span>{" "}
                      <span className="text-app-muted">s={run.seed}</span>
                    </td>
                    <td className="py-1.5 px-2 font-mono text-[11px] text-app-text">
                      {run.run_id}
                    </td>
                    <td className="py-1.5 px-2 font-mono text-[11px] text-app-muted">
                      {run.parent_run_id}
                    </td>
                    <td className="py-1.5 px-2 font-mono text-[11px]">
                      {run.reused_phase_ordinals.length > 0
                        ? run.reused_phase_ordinals.map((o) => `P${o}`).join(", ")
                        : "None"}
                    </td>
                    <td className="py-1.5 px-2 font-mono text-[11px] text-app-muted">
                      {run.invalidated_phase_ordinals.length > 0
                        ? run.invalidated_phase_ordinals.map((o) => `P${o}`).join(", ")
                        : "None"}
                    </td>
                    <td className="py-1.5 px-2">
                      {run.upstream_artifacts_verified ? (
                        <span className="inline-flex items-center gap-1 rounded bg-emerald-500/10 border border-emerald-500/30 px-1.5 py-0.5 font-mono text-[10px] text-emerald-600 dark:text-emerald-400">
                          <CheckCircle2 className="size-2.5" />
                          verified
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded bg-rose-500/10 border border-rose-500/30 px-1.5 py-0.5 font-mono text-[10px] text-rose-600 dark:text-rose-400">
                          <ShieldAlert className="size-2.5" />
                          unverified
                        </span>
                      )}
                    </td>
                    <td className="py-1.5 px-2 text-right font-mono u-num">
                      {tel.hasTiming ? (
                        tel.wallClockText
                      ) : (
                        <span className="text-app-muted" title="Telemetry unavailable (null)">
                          — (null)
                        </span>
                      )}
                    </td>
                    <td className="py-1.5 px-3 text-right font-mono u-num">
                      {tel.hasUsage ? (
                        <span>
                          {tel.billedCostText} / {tel.totalCostText}
                        </span>
                      ) : (
                        <span className="text-app-muted" title="Usage summary unavailable (null)">
                          — (null)
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* Paired Comparisons vs Baseline */}
      {result.comparisons_vs_baseline.length > 0 && (
        <div className="space-y-2">
          <h4 className="text-fine font-semibold text-app-heading flex items-center gap-1.5">
            <TrendingUp className="size-3.5 text-app-accent" />
            <span>Paired Statistical Comparisons vs. Baseline</span>
          </h4>
          <div className="space-y-2">
            {result.comparisons_vs_baseline.map((comp) => (
              <ComparisonDeltasTable key={comp.comparison_id} comparison={comp} />
            ))}
          </div>
        </div>
      )}
    </div>
  );
};

const OracleVsCompoundedView: React.FC<{ result: OracleVsCompoundedResult }> = ({
  result,
}) => {
  const rows = buildOracleVsCompoundedRows(result);

  return (
    <div className="space-y-4">
      {/* Telemetry Side-by-Side */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <TelemetrySummaryCard
          title="Oracle Upstream Telemetry"
          runId={result.oracle_run_id}
          telemetry={result.oracle_telemetry}
        />
        <TelemetrySummaryCard
          title="End-to-End Compounded Telemetry"
          runId={result.compounded_run_id}
          telemetry={result.compounded_telemetry}
        />
      </div>

      {/* Propagation Loss Table */}
      <div className="space-y-2">
        <h4 className="text-fine font-semibold text-app-heading">
          Oracle vs. Compounded Propagation Loss
        </h4>
        <div className="overflow-x-auto rounded-cell border border-app-border bg-app-bg">
          <table className="w-full text-left text-fine border-collapse">
            <thead>
              <tr className="border-b border-app-border text-app-muted">
                <th className="py-1.5 px-3">Metric</th>
                <th className="py-1.5 px-3 text-right">Oracle Upstream</th>
                <th className="py-1.5 px-3 text-right">End-to-End Compounded</th>
                <th className="py-1.5 px-3 text-right">Propagation Loss</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr
                  key={row.metricName}
                  className="border-b border-app-border-subtle last:border-b-0"
                >
                  <td className="py-1.5 px-3 font-mono text-app-heading">
                    {row.metricName}
                  </td>
                  <td className="py-1.5 px-3 text-right font-mono u-num">
                    {row.oracleValueText}
                  </td>
                  <td className="py-1.5 px-3 text-right font-mono u-num">
                    {row.compoundedValueText}
                  </td>
                  <td className="py-1.5 px-3 text-right font-mono font-semibold u-num">
                    {row.propagationLossText}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Paired Comparison */}
      <ComparisonDeltasTable comparison={result.comparison} />
    </div>
  );
};

export const AblationStudyPanel: React.FC<AblationStudyPanelProps> = ({
  artifact,
}) => {
  const { result } = artifact;

  return (
    <div className="rounded-cell border border-app-border bg-app-surface p-3.5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-app-border-subtle pb-2.5">
        <div className="flex items-center gap-2">
          <GitBranch className="size-4 text-app-accent" />
          <span className="font-mono text-small font-semibold text-app-heading">
            {result.study_id}
          </span>
          <span className="rounded bg-app-bg px-2 py-0.5 font-mono text-[10px] border border-app-border text-app-text">
            {result.kind === "stage_ablation"
              ? "Stage Ablation"
              : "Oracle vs. Compounded"}
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-app-muted">
          <span>stage: {result.stage_key}</span>
          <span>•</span>
          <span>dataset: {result.dataset_id}</span>
          <span>•</span>
          <span>schema v{artifact.schema_version}</span>
        </div>
      </div>

      {result.kind === "stage_ablation" ? (
        <StageAblationView result={result} />
      ) : (
        <OracleVsCompoundedView result={result} />
      )}
    </div>
  );
};
