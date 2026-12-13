import React, {useMemo, useState} from "react";
import {
    AlertTriangle,
    ArrowRight,
    BarChart3,
    CheckCircle2,
    GitBranch,
    Grid3X3,
    Layers,
    Network,
    ShieldAlert,
} from "lucide-react";
import {useEvaluationStore} from "../../../../store/evaluationStore";
import {Button} from "../../../../ui/Button";
import {Input} from "../../../../ui/Field";
import {api} from "../../../../api/client";
import type {AblationArtifact} from "../../../../api/types";
import {
    EVALUATION_DOMAIN_LABELS,
    extractGraphQALift,
    extractSuite15Slices,
    type Suite15ConfusionMatrix,
} from "./suite15Utils";

export interface Suite15ScorecardViewProps {
  onOpenCanvas?: () => void;
  onOpenLeaderboard?: () => void;
}

export const Suite15ScorecardView: React.FC<Suite15ScorecardViewProps> = ({
  onOpenCanvas,
  onOpenLeaderboard,
}) => {
  const { activeReport } = useEvaluationStore();
  const [selectedDomain, setSelectedDomain] = useState<string>("all");
  const [matrixMode, setMatrixMode] = useState<"unconditioned" | "conditioned">(
    "unconditioned",
  );
  const [ablationStudyId, setAblationStudyId] = useState("");
  const [ablationStudy, setAblationStudy] = useState<AblationArtifact | null>(null);
  const [ablationError, setAblationError] = useState<string | null>(null);
  const [isLoadingAblation, setIsLoadingAblation] = useState(false);

  const slices = useMemo(
    () => extractSuite15Slices(activeReport?.contract_report),
    [activeReport?.contract_report],
  );

  const availableDomains = useMemo(() => {
    const set = new Set<string>(["all"]);
    for (const s of slices) set.add(s.domain);
    return Array.from(set);
  }, [slices]);

  const filteredSlices = useMemo(
    () =>
      selectedDomain === "all"
        ? slices
        : slices.filter((s) => s.domain === selectedDomain),
    [slices, selectedDomain],
  );

  const confusionMatrices = useMemo(
    () => filteredSlices.flatMap((s) => s.confusion_matrices),
    [filteredSlices],
  );

  const graphQaLift = useMemo(() => extractGraphQALift(slices), [slices]);

  const costProfile = useMemo(() => {
    const cr = activeReport?.contract_report as Record<string, unknown> | undefined;
    if (!cr || typeof cr !== "object") return null;
    const cp = cr.cost_latency as Record<string, unknown> | undefined;
    if (!cp || typeof cp !== "object") return null;
    return {
      totalCostUsd: typeof cp.total_cost_usd === "number" ? cp.total_cost_usd : null,
      totalTokens: typeof cp.total_tokens === "number" ? cp.total_tokens : null,
      durationSeconds: typeof cp.duration_seconds === "number" ? cp.duration_seconds : null,
    };
  }, [activeReport?.contract_report]);

  const handleLoadAblation = async () => {
    const id = ablationStudyId.trim();
    if (!id) return;
    setIsLoadingAblation(true);
    setAblationError(null);
    try {
      const detail = await api.getAblationStudy(id);
      setAblationStudy(detail);
    } catch (err) {
      setAblationStudy(null);
      setAblationError(
        err instanceof Error ? err.message : "Failed to load ablation study.",
      );
    } finally {
      setIsLoadingAblation(false);
    }
  };

  if (!activeReport) {
    return null;
  }

  return (
    <div className="flex-1 h-full overflow-y-auto bg-app-bg p-5 space-y-6 select-text font-sans">
      {/* Header & Cost/Usage Strip */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-app-border pb-3">
        <div>
          <h2 className="text-body font-semibold text-app-heading flex items-center gap-2">
            <Layers className="size-4 text-app-accent" />
            <span>Suite 15 Research Scorecard</span>
          </h2>
          <p className="text-fine text-app-muted mt-0.5">
            Role-View metrics, cluster bootstrap CIs (N &lt; 20 guard), (K+2)×(K+2) confusion matrices, and Graph-QA lift.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {costProfile && (
            <div className="flex items-center gap-3 rounded-cell border border-app-border bg-app-surface px-3 py-1.5 text-fine font-mono text-app-text">
              {costProfile.totalCostUsd !== null && (
                <span>${costProfile.totalCostUsd.toFixed(4)}</span>
              )}
              {costProfile.totalTokens !== null && (
                <span>{costProfile.totalTokens.toLocaleString()} tok</span>
              )}
              {costProfile.durationSeconds !== null && (
                <span>{costProfile.durationSeconds.toFixed(2)}s</span>
              )}
            </div>
          )}
          {onOpenLeaderboard && (
            <Button variant="secondary" onClick={onOpenLeaderboard}>
              <BarChart3 className="size-3.5" />
              <span>Pareto Frontier</span>
            </Button>
          )}
          {onOpenCanvas && (
            <Button variant="secondary" onClick={onOpenCanvas}>
              <Network className="size-3.5" />
              <span>Alignment Canvas</span>
            </Button>
          )}
        </div>
      </div>

      {/* Domain Filter Pills */}
      <div className="flex flex-wrap items-center gap-1.5">
        {availableDomains.map((dom) => {
          const active = selectedDomain === dom;
          return (
            <Button
              key={dom}
              variant={active ? "primary" : "ghost"}
              onClick={() => setSelectedDomain(dom)}
            >
              <span>{EVALUATION_DOMAIN_LABELS[dom] ?? dom}</span>
            </Button>
          );
        })}
      </div>

      {/* 1. Domain & Role-View Scorecard with Cluster Bootstrap CIs & N<20 Guard */}
      {filteredSlices.length === 0 ? (
        <div className="rounded-card border border-app-border bg-app-surface p-5 text-small text-app-muted">
          <p className="font-medium text-app-heading mb-1">
            Summary-Only Report (No Canonical Suite 15 Slices)
          </p>
          <p className="text-fine">
            This report predates canonical Suite 15 <code>contract_report.slices</code>. Headline KPIs:
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            {Object.entries(activeReport.key_metrics || {}).map(([k, v]) => (
              <div
                key={k}
                className="rounded-cell border border-app-border bg-app-bg px-3 py-1.5 font-mono text-fine"
              >
                <span className="text-app-muted">{k}: </span>
                <span className="text-app-heading font-semibold">
                  {typeof v === "number" ? v.toFixed(3) : String(v)}
                </span>
              </div>
            ))}
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          {filteredSlices.map((slice) => (
            <section
              key={slice.slice_id}
              className="rounded-card border border-app-border bg-app-surface p-4 space-y-3"
            >
              <div className="flex items-center justify-between gap-2 border-b border-app-border-subtle pb-2">
                <div className="flex items-center gap-2">
                  <span className="rounded-cell border border-app-border bg-app-bg px-2 py-0.5 font-mono text-fine text-app-heading">
                    {EVALUATION_DOMAIN_LABELS[slice.domain] ?? slice.domain}
                  </span>
                  <span className="text-fine text-app-muted font-mono">
                    role: {slice.role_view}
                  </span>
                </div>
                <span className="text-fine text-app-muted">
                  {slice.metrics.length} metric(s)
                </span>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
                {slice.metrics.map((m) => (
                  <div
                    key={`${slice.slice_id}-${m.name}`}
                    className="rounded-cell border border-app-border bg-app-bg p-3 flex flex-col justify-between gap-2"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span className="font-mono text-fine text-app-muted break-all">
                        {m.name}
                      </span>
                      <div className="flex items-center gap-1 shrink-0">
                        {m.low_power && (
                          <span
                            className="inline-flex items-center gap-1 rounded-cell border border-app-warning/40 bg-app-warning/10 px-1.5 py-0.5 text-fine font-medium text-app-warning"
                            title="Sample size N < 20: statistical power warning"
                          >
                            <AlertTriangle className="size-3" />
                            <span>N &lt; 20</span>
                          </span>
                        )}
                        {m.passes_threshold === true && (
                          <CheckCircle2 className="size-3.5 text-app-success" />
                        )}
                        {m.passes_threshold === false && (
                          <ShieldAlert className="size-3.5 text-app-danger" />
                        )}
                      </div>
                    </div>

                    <div className="flex items-baseline gap-2">
                      <span className="text-lg font-mono font-semibold text-app-heading u-num">
                        {m.value.toFixed(3)}
                      </span>
                      <span className="text-fine text-app-muted">{m.unit}</span>
                      {m.sample_size !== null && (
                        <span className="ml-auto font-mono text-fine text-app-muted">
                          N={m.sample_size}
                        </span>
                      )}
                    </div>

                    {m.ci && (
                      <div className="text-fine font-mono text-app-muted border-t border-app-border-subtle pt-1.5 flex items-center justify-between gap-2">
                        <span>
                          {Math.round(m.ci.confidence_level * 100)}% CI [{m.ci.lower.toFixed(3)},{" "}
                          {m.ci.upper.toFixed(3)}]
                        </span>
                        <span className="truncate">{m.ci.method}</span>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </section>
          ))}
        </div>
      )}

      {/* 2. (K+2)x(K+2) & KxK Confusion Matrix Inspector */}
      {confusionMatrices.length > 0 && (
        <section className="rounded-card border border-app-border bg-app-surface p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-app-border-subtle pb-2">
            <div className="flex items-center gap-2">
              <Grid3X3 className="size-4 text-app-accent" />
              <h3 className="text-small font-semibold text-app-heading">
                Confusion Matrix &amp; Error Taxonomy Inspector
              </h3>
            </div>
            <div className="flex items-center gap-1.5">
              <Button
                variant={matrixMode === "unconditioned" ? "primary" : "ghost"}
                onClick={() => setMatrixMode("unconditioned")}
              >
                <span>(K+2)×(K+2) Unconditioned</span>
              </Button>
              <Button
                variant={matrixMode === "conditioned" ? "primary" : "ghost"}
                onClick={() => setMatrixMode("conditioned")}
              >
                <span>K×K Conditioned</span>
              </Button>
            </div>
          </div>

          <div className="space-y-4">
            {confusionMatrices.map((cm, idx) => (
              <ConfusionMatrixCard
                key={`${cm.title}-${idx}`}
                matrix={cm}
                mode={matrixMode}
                onInspectCanvas={onOpenCanvas}
              />
            ))}
          </div>
        </section>
      )}

      {/* 3. 5-Condition Graph-QA Reasoning Lift View (ISSUE-134) */}
      <section className="rounded-card border border-app-border bg-app-surface p-4 space-y-3">
        <div className="flex items-center justify-between gap-2 border-b border-app-border-subtle pb-2">
          <h3 className="text-small font-semibold text-app-heading">
            Graph-QA 5-Condition Reasoning Lift
          </h3>
          {graphQaLift?.token_budget !== null && graphQaLift?.token_budget !== undefined && (
            <span className="font-mono text-fine text-app-muted">
              B_ctx = {graphQaLift.token_budget} tokens
            </span>
          )}
        </div>

        {!graphQaLift ? (
          <p className="text-fine text-app-muted">
            No <code>extrinsic_retrieval</code> Graph-QA 5-condition lift slice is recorded in this report.
          </p>
        ) : (
          <div className="space-y-3">
            <div className="grid grid-cols-2 md:grid-cols-5 gap-2.5">
              {[
                { label: "Δ_mem (RAG − Closed)", value: graphQaLift.delta_mem },
                { label: "Δ_RAG (TheoryNet − RAG)", value: graphQaLift.delta_rag },
                { label: "Δ_L3-L2 (TheoryNet − L2)", value: graphQaLift.delta_l3_l2 },
                { label: "Δ_extract_loss (Oracle − L3)", value: graphQaLift.delta_extract_loss },
                { label: "S_con (Consistency)", value: graphQaLift.s_con },
              ].map((kpi) => (
                <div
                  key={kpi.label}
                  className="rounded-cell border border-app-border bg-app-bg p-2.5"
                >
                  <div className="text-fine text-app-muted">{kpi.label}</div>
                  <div className="mt-1 font-mono text-body font-semibold text-app-heading u-num">
                    {kpi.value !== null ? kpi.value.toFixed(3) : "—"}
                  </div>
                </div>
              ))}
            </div>

            {graphQaLift.conditions.length > 0 && (
              <div className="space-y-1.5 pt-1">
                {graphQaLift.conditions.map((cond) => (
                  <div key={cond.label} className="flex items-center gap-3 text-fine">
                    <span className="w-44 shrink-0 text-app-text">{cond.label}</span>
                    <div className="flex-1 h-2 rounded-full bg-app-bg overflow-hidden border border-app-border-subtle">
                      <div
                        className="h-full bg-app-accent"
                        style={{ width: `${Math.max(0, Math.min(100, cond.score * 100))}%` }}
                      />
                    </div>
                    <span className="w-14 text-right font-mono text-app-heading u-num">
                      {cond.score.toFixed(3)}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </section>

      {/* 4. Comparative Baselines & Stage Ablation Study Loader */}
      <section className="rounded-card border border-app-border bg-app-surface p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-app-border-subtle pb-2">
          <div className="flex items-center gap-2">
            <GitBranch className="size-4 text-app-accent" />
            <h3 className="text-small font-semibold text-app-heading">
              Baselines &amp; Stage Ablation Studies
            </h3>
          </div>
          <div className="flex items-center gap-2">
            <Input
              className="w-56"
              value={ablationStudyId}
              onChange={(e) => setAblationStudyId(e.target.value)}
              placeholder="Ablation study_id..."
            />
            <Button
              variant="secondary"
              disabled={!ablationStudyId.trim() || isLoadingAblation}
              onClick={() => void handleLoadAblation()}
            >
              <span>{isLoadingAblation ? "Loading..." : "Load Study"}</span>
            </Button>
          </div>
        </div>

        {ablationError && (
          <p className="text-fine text-app-danger">{ablationError}</p>
        )}

        {ablationStudy && (
          <div className="rounded-cell border border-app-border bg-app-bg p-3 text-fine space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-mono font-semibold text-app-heading">
                {ablationStudy.result.study_id} ({ablationStudy.result.stage_key})
              </span>
              <span className="text-app-muted">
                {"comparisons_vs_baseline" in ablationStudy.result
                  ? ablationStudy.result.comparisons_vs_baseline.length
                  : 1}{" "}
                comparison(s)
              </span>
            </div>
          </div>
        )}

        {activeReport.comparative_deltas && activeReport.comparative_deltas.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-fine border-collapse">
              <thead>
                <tr className="border-b border-app-border text-app-muted">
                  <th className="py-1.5 pr-3">Metric</th>
                  <th className="py-1.5 pr-3 text-right">Pipeline</th>
                  <th className="py-1.5 pr-3 text-right">Baseline</th>
                  <th className="py-1.5 pr-3 text-right">Δ</th>
                  <th className="py-1.5 text-right">Winner</th>
                </tr>
              </thead>
              <tbody>
                {activeReport.comparative_deltas.map((d, idx) => (
                  <tr key={`${d.metric_name}-${idx}`} className="border-b border-app-border-subtle">
                    <td className="py-1.5 pr-3 font-mono text-app-heading">{d.metric_name}</td>
                    <td className="py-1.5 pr-3 text-right font-mono u-num">{d.value_pipeline.toFixed(3)}</td>
                    <td className="py-1.5 pr-3 text-right font-mono u-num">{d.value_baseline.toFixed(3)}</td>
                    <td className="py-1.5 pr-3 text-right font-mono font-semibold u-num">
                      {d.delta >= 0 ? `+${d.delta.toFixed(3)}` : d.delta.toFixed(3)}
                    </td>
                    <td className="py-1.5 text-right font-mono text-app-muted">{d.winner ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-fine text-app-muted">
            No comparative baseline deltas attached to this report.
          </p>
        )}
      </section>
    </div>
  );
};

const ConfusionMatrixCard: React.FC<{
  matrix: Suite15ConfusionMatrix;
  mode: "unconditioned" | "conditioned";
  onInspectCanvas?: () => void;
}> = ({ matrix, mode, onInspectCanvas }) => {
  const rows =
    mode === "unconditioned" && matrix.unconditioned_matrix.length > 0
      ? matrix.unconditioned_matrix
      : matrix.conditioned_matrix;
  const colLabels =
    mode === "unconditioned" && rows.length === matrix.labels.length + 2
      ? [...matrix.labels, "OMITTED", "SPURIOUS"]
      : matrix.labels;

  const maxCell = Math.max(1, ...rows.flat());

  return (
    <div className="rounded-cell border border-app-border bg-app-bg p-3 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-small font-medium text-app-heading">{matrix.title}</span>
        <div className="flex items-center gap-3 font-mono text-fine text-app-muted">
          {matrix.mcc !== null && <span>MCC: {matrix.mcc.toFixed(3)}</span>}
          {matrix.cohen_kappa !== null && <span>κ: {matrix.cohen_kappa.toFixed(3)}</span>}
          {onInspectCanvas && (
            <Button variant="ghost" onClick={onInspectCanvas}>
              <span>Inspect Alignment</span>
              <ArrowRight className="size-3" />
            </Button>
          )}
        </div>
      </div>

      {rows.length > 0 && colLabels.length > 0 ? (
        <div className="overflow-x-auto">
          <table className="text-fine font-mono border-collapse">
            <thead>
              <tr>
                <th className="p-1.5 text-left text-app-muted">Gold \ Pred</th>
                {colLabels.map((lbl) => (
                  <th key={lbl} className="p-1.5 text-center text-app-muted max-w-24 truncate">
                    {lbl}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, rIdx) => (
                <tr key={colLabels[rIdx] ?? rIdx}>
                  <td className="p-1.5 font-medium text-app-heading whitespace-nowrap">
                    {colLabels[rIdx] ?? `C${rIdx}`}
                  </td>
                  {row.map((val, cIdx) => {
                    const isDiag = rIdx === cIdx;
                    const intensity = val / maxCell;
                    return (
                      <td
                        key={`${rIdx}-${cIdx}`}
                        className="p-1.5 text-center border border-app-border-subtle u-num"
                        style={{
                          backgroundColor: isDiag
                            ? `rgba(16, 185, 129, ${0.08 + intensity * 0.35})`
                            : val > 0
                              ? `rgba(239, 68, 68, ${0.06 + intensity * 0.28})`
                              : undefined,
                        }}
                      >
                        {val}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-fine text-app-muted">Matrix cells not populated.</p>
      )}
    </div>
  );
};
