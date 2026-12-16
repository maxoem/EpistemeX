import React, {useCallback, useEffect, useMemo, useState} from "react";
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
import {AblationStudyPanel} from "./AblationStudyPanel";
import {
    EVALUATION_DOMAIN_LABELS,
    extractCostProfile,
    extractGraphQALift,
    extractSuite15Slices,
    type Suite15ConfusionMatrix,
    type Suite15FaithfulnessMatrix,
} from "./suite15Utils";

export interface Suite15ScorecardViewProps {
  onOpenCanvas?: () => void;
  onOpenLeaderboard?: () => void;
}

export const Suite15ScorecardView: React.FC<Suite15ScorecardViewProps> = ({
  onOpenCanvas,
  onOpenLeaderboard,
}) => {
  const { activeReport, activeAblationStudyId, setActiveAblationStudyId } =
    useEvaluationStore();
  const [selectedDomain, setSelectedDomain] = useState<string>("all");
  const [matrixMode, setMatrixMode] = useState<"unconditioned" | "conditioned">(
    "unconditioned",
  );
  const [ablationStudyId, setAblationStudyId] = useState(activeAblationStudyId ?? "");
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

  const faithfulnessMatrices = useMemo(
    () => filteredSlices.flatMap((s) => s.faithfulness_matrices),
    [filteredSlices],
  );

  const graphQaLift = useMemo(() => extractGraphQALift(slices), [slices]);

  const costProfile = useMemo(
    () => extractCostProfile(activeReport?.contract_report),
    [activeReport?.contract_report],
  );

  const loadAblationById = useCallback(
    async (rawId: string) => {
      const id = rawId.trim();
      if (!id) return;
      setIsLoadingAblation(true);
      setAblationError(null);
      try {
        const detail = await api.getAblationStudy(id);
        setAblationStudy(detail);
        setActiveAblationStudyId(id);
      } catch (err) {
        setAblationStudy(null);
        setAblationError(
          err instanceof Error ? err.message : "Failed to load ablation study.",
        );
      } finally {
        setIsLoadingAblation(false);
      }
    },
    [setActiveAblationStudyId],
  );

  useEffect(() => {
    if (
      activeAblationStudyId &&
      ablationStudy?.result.study_id !== activeAblationStudyId
    ) {
      setAblationStudyId(activeAblationStudyId);
      void loadAblationById(activeAblationStudyId);
    }
  }, [activeAblationStudyId, ablationStudy?.result.study_id, loadAblationById]);

  const handleLoadAblation = async () => {
    await loadAblationById(ablationStudyId);
  };

  if (!activeReport && !activeAblationStudyId && !ablationStudy) {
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
            <div className="flex flex-wrap items-center gap-3 rounded-cell border border-app-border bg-app-surface px-3 py-1.5 text-fine font-mono text-app-text">
              <span title="Billed vs. total logical USD cost">
                ${costProfile.estimated_billed_cost_usd.toFixed(4)} billed / $
                {costProfile.estimated_total_cost_usd.toFixed(4)} total
              </span>
              <span title="Billed vs. cached tokens">
                {costProfile.billed_tokens.toLocaleString()} billed /{" "}
                {costProfile.cached_tokens.toLocaleString()} cached tok
              </span>
              <span>{costProfile.cached_llm_hits.toLocaleString()} cache hits</span>
              <span>{costProfile.wall_clock_seconds.toFixed(2)}s</span>
              {costProfile.system1_fast_exit_rate !== null && (
                <span>
                  S1 fast-exit {(costProfile.system1_fast_exit_rate * 100).toFixed(1)}%
                </span>
              )}
              {costProfile.peak_memory_mb !== null && (
                <span>{costProfile.peak_memory_mb.toFixed(1)} MiB</span>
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
      {!activeReport ? null : filteredSlices.length === 0 ? (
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
                    slice: {slice.slice_name}
                  </span>
                  {slice.evaluator_name && (
                    <span className="text-fine text-app-muted font-mono">
                      ({slice.evaluator_name})
                    </span>
                  )}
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

              {slice.error_buckets.length > 0 && (
                <div className="border-t border-app-border-subtle pt-2.5 space-y-1.5">
                  <div className="text-fine font-medium text-app-muted">
                    Error Buckets ({slice.error_buckets.length})
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {slice.error_buckets.map((eb) => (
                      <div
                        key={`${slice.slice_id}-bucket-${eb.bucket}`}
                        className="rounded-cell border border-app-border bg-app-bg px-2.5 py-1 text-fine flex items-center gap-2"
                        title={eb.description ?? undefined}
                      >
                        <span className="font-mono text-app-heading">{eb.bucket}</span>
                        <span className="rounded-cell bg-app-surface border border-app-border-subtle px-1.5 py-0.5 font-mono font-semibold text-app-text u-num">
                          {eb.count}
                        </span>
                        {eb.description && (
                          <span className="text-app-muted max-w-xs truncate">
                            {eb.description}
                          </span>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}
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

      {/* 2b. 2x2 Reasoning Faithfulness Matrices */}
      {faithfulnessMatrices.length > 0 && (
        <section className="rounded-card border border-app-border bg-app-surface p-4 space-y-3">
          <div className="flex items-center justify-between gap-2 border-b border-app-border-subtle pb-2">
            <div className="flex items-center gap-2">
              <ShieldAlert className="size-4 text-app-accent" />
              <h3 className="text-small font-semibold text-app-heading">
                Reasoning Faithfulness (2×2 Correctness × Grounding)
              </h3>
            </div>
            <span className="text-fine text-app-muted">
              Exposes unfaithful shortcuts (correct label with ungrounded evidence)
            </span>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {faithfulnessMatrices.map((fm, idx) => (
              <FaithfulnessMatrixCard key={`${fm.task_name}-${idx}`} matrix={fm} />
            ))}
          </div>
        </section>
      )}

      {/* 3. 5-Condition Graph-QA Reasoning Lift View (ISSUE-134) */}
      <section className="rounded-card border border-app-border bg-app-surface p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-app-border-subtle pb-2">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-small font-semibold text-app-heading">
              Graph-QA 5-Condition Reasoning Lift
            </h3>
            {graphQaLift?.corpus_regime && (
              <span className="rounded-cell border border-app-border bg-app-bg px-2 py-0.5 font-mono text-fine text-app-muted">
                regime: {graphQaLift.corpus_regime}
              </span>
            )}
            {graphQaLift?.upper_bound_kind && (
              <span className="rounded-cell border border-app-border bg-app-bg px-2 py-0.5 font-mono text-fine text-app-muted">
                upper bound: {graphQaLift.upper_bound_kind}
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {graphQaLift?.closed_book_memorization_saturated !== null &&
              graphQaLift?.closed_book_memorization_saturated !== undefined && (
                <span
                  className={
                    graphQaLift.closed_book_memorization_saturated
                      ? "rounded-cell border border-app-warning/40 bg-app-warning/10 px-2 py-0.5 font-mono text-fine text-app-warning"
                      : "rounded-cell border border-app-success/40 bg-app-success/10 px-2 py-0.5 font-mono text-fine text-app-success"
                  }
                >
                  {graphQaLift.closed_book_memorization_saturated
                    ? "Closed-Book Saturated"
                    : "Closed-Book Not Saturated"}
                </span>
              )}
            {graphQaLift?.zero_memorization_claim_eligible !== null &&
              graphQaLift?.zero_memorization_claim_eligible !== undefined && (
                <span
                  className={
                    graphQaLift.zero_memorization_claim_eligible
                      ? "rounded-cell border border-app-success/40 bg-app-success/10 px-2 py-0.5 font-mono text-fine text-app-success"
                      : "rounded-cell border border-app-border bg-app-bg px-2 py-0.5 font-mono text-fine text-app-muted"
                  }
                >
                  {graphQaLift.zero_memorization_claim_eligible
                    ? "Zero-Mem Eligible"
                    : "Zero-Mem Ineligible"}
                </span>
              )}
            {graphQaLift?.unmemorized_subset_count !== null &&
              graphQaLift?.unmemorized_subset_count !== undefined && (
                <span className="rounded-cell border border-app-border bg-app-bg px-2 py-0.5 font-mono text-fine text-app-text">
                  Unmemorized N={graphQaLift.unmemorized_subset_count}
                  {graphQaLift.unmemorized_delta_rag !== null
                    ? ` (Δ_RAG ${graphQaLift.unmemorized_delta_rag >= 0 ? "+" : ""}${graphQaLift.unmemorized_delta_rag.toFixed(3)})`
                    : ""}
                </span>
              )}
            {graphQaLift?.token_budget !== null && graphQaLift?.token_budget !== undefined && (
              <span className="font-mono text-fine text-app-muted">
                B_ctx = {graphQaLift.token_budget} tokens
              </span>
            )}
          </div>
        </div>

        {!graphQaLift ? (
          <p className="text-fine text-app-muted">
            No <code>extrinsic_retrieval</code> Graph-QA 5-condition lift slice is recorded in this report.
          </p>
        ) : (
          <div className="space-y-4">
            <div className="grid grid-cols-2 md:grid-cols-5 gap-2.5">
              {[
                { label: "Δ_mem (TheoryNet − Closed)", value: graphQaLift.delta_mem, sub: null as string | null },
                { label: "Δ_RAG (TheoryNet − Dense)", value: graphQaLift.delta_rag, sub: null as string | null },
                { label: "Δ_L3-L2 (TheoryNet − L2)", value: graphQaLift.delta_l3_l2, sub: null as string | null },
                {
                  label:
                    graphQaLift.graph_extraction_loss !== null ||
                    graphQaLift.upper_bound_kind === "gold_graph"
                      ? "Graph Extraction Loss"
                      : graphQaLift.oracle_passage_gap !== null ||
                          graphQaLift.upper_bound_kind === "gold_passages"
                        ? "Oracle Passage Gap"
                        : "Δ_extract_loss",
                  value: graphQaLift.delta_extract_loss,
                  sub:
                    graphQaLift.reader_serialization_ceiling !== null
                      ? `ceiling ${graphQaLift.reader_serialization_ceiling.toFixed(3)}`
                      : null,
                },
                {
                  label: "S_con (Consistency)",
                  value: graphQaLift.s_con,
                  sub:
                    graphQaLift.s_con_coverage !== null
                      ? `cov ${(graphQaLift.s_con_coverage * 100).toFixed(0)}%`
                      : null,
                },
              ].map((kpi) => (
                <div
                  key={kpi.label}
                  className="rounded-cell border border-app-border bg-app-bg p-2.5"
                >
                  <div className="text-fine text-app-muted">{kpi.label}</div>
                  <div className="mt-1 font-mono text-body font-semibold text-app-heading u-num">
                    {kpi.value !== null ? kpi.value.toFixed(3) : "—"}
                  </div>
                  {kpi.sub && (
                    <div className="mt-0.5 font-mono text-fine text-app-muted">{kpi.sub}</div>
                  )}
                </div>
              ))}
            </div>

            {graphQaLift.conditions.length > 0 && (
              <div className="space-y-1.5 pt-1">
                {graphQaLift.conditions.map((cond) => (
                  <div key={cond.key} className="flex items-center gap-3 text-fine">
                    <span className="w-52 shrink-0 text-app-text">{cond.label}</span>
                    <div className="flex-1 h-2 rounded-full bg-app-bg overflow-hidden border border-app-border-subtle">
                      <div
                        className="h-full bg-app-accent"
                        style={{ width: `${Math.max(0, Math.min(100, cond.accuracy * 100))}%` }}
                      />
                    </div>
                    <span className="w-14 text-right font-mono text-app-heading u-num">
                      {cond.accuracy.toFixed(3)}
                    </span>
                  </div>
                ))}
              </div>
            )}

            {graphQaLift.conditions.some(
              (c) =>
                c.context_supporting_fact_recall !== null ||
                c.signal_to_token_density !== null ||
                c.answer_groundedness !== null ||
                c.nli_entailment_accuracy !== null,
            ) && (
              <div className="overflow-x-auto border-t border-app-border-subtle pt-3">
                <table className="w-full text-left text-fine border-collapse">
                  <thead>
                    <tr className="border-b border-app-border text-app-muted">
                      <th className="py-1.5 pr-3">Condition</th>
                      <th className="py-1.5 pr-3 text-right">Ctx Recall</th>
                      <th className="py-1.5 pr-3 text-right">Sig / 1k Tok</th>
                      <th className="py-1.5 pr-3 text-right">Groundedness</th>
                      <th className="py-1.5 pr-3 text-right">NLI Entail</th>
                      <th className="py-1.5 text-right">Mean Tok</th>
                    </tr>
                  </thead>
                  <tbody>
                    {graphQaLift.conditions.map((c) => (
                      <tr key={`${c.key}-triad`} className="border-b border-app-border-subtle">
                        <td className="py-1.5 pr-3 text-app-heading">{c.label}</td>
                        <td className="py-1.5 pr-3 text-right font-mono u-num">
                          {c.context_supporting_fact_recall !== null
                            ? c.context_supporting_fact_recall.toFixed(3)
                            : "—"}
                        </td>
                        <td className="py-1.5 pr-3 text-right font-mono u-num">
                          {c.signal_to_token_density !== null
                            ? c.signal_to_token_density.toFixed(2)
                            : "—"}
                        </td>
                        <td className="py-1.5 pr-3 text-right font-mono u-num">
                          {c.answer_groundedness !== null ? c.answer_groundedness.toFixed(3) : "—"}
                        </td>
                        <td className="py-1.5 pr-3 text-right font-mono u-num">
                          {c.nli_entailment_accuracy !== null
                            ? c.nli_entailment_accuracy.toFixed(3)
                            : "—"}
                        </td>
                        <td className="py-1.5 text-right font-mono u-num">
                          {c.mean_context_tokens !== null ? c.mean_context_tokens.toFixed(0) : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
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

        {ablationStudy && <AblationStudyPanel artifact={ablationStudy} />}

        {activeReport?.comparative_deltas && activeReport.comparative_deltas.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-fine border-collapse">
              <thead>
                <tr className="border-b border-app-border text-app-muted">
                  <th className="py-1.5 pr-3">Metric</th>
                  <th className="py-1.5 pr-3 text-right">Pipeline</th>
                  <th className="py-1.5 pr-3 text-right">Baseline</th>
                  <th className="py-1.5 pr-3 text-right">Δ</th>
                  <th className="py-1.5 pr-3 text-right">95% CI</th>
                  <th className="py-1.5 pr-3 text-right">p_adj / p</th>
                  <th className="py-1.5 pr-3 text-right">Effect d</th>
                  <th className="py-1.5 text-right">Winner / Guard</th>
                </tr>
              </thead>
              <tbody>
                {activeReport.comparative_deltas.map((d, idx) => {
                  const isLowPower = Boolean(d.low_power || d.ci?.low_power);
                  const isInconclusive =
                    typeof d.winner === "string" && d.winner.startsWith("inconclusive");
                  const pDisplay = d.adjusted_p_value ?? d.p_value;
                  return (
                    <tr key={`${d.metric_name}-${idx}`} className="border-b border-app-border-subtle">
                      <td className="py-1.5 pr-3 font-mono text-app-heading">
                        <span>{d.metric_name}</span>
                        {d.domain && (
                          <span className="ml-1.5 text-[10px] text-app-muted">
                            ({d.domain})
                          </span>
                        )}
                      </td>
                      <td className="py-1.5 pr-3 text-right font-mono u-num">{d.value_pipeline.toFixed(3)}</td>
                      <td className="py-1.5 pr-3 text-right font-mono u-num">{d.value_baseline.toFixed(3)}</td>
                      <td className="py-1.5 pr-3 text-right font-mono font-semibold u-num">
                        {d.delta >= 0 ? `+${d.delta.toFixed(3)}` : d.delta.toFixed(3)}
                      </td>
                      <td className="py-1.5 pr-3 text-right font-mono text-app-muted u-num">
                        {d.ci
                          ? `[${d.ci.lower.toFixed(3)}, ${d.ci.upper.toFixed(3)}]`
                          : "—"}
                      </td>
                      <td className="py-1.5 pr-3 text-right font-mono text-app-muted u-num">
                        {pDisplay !== null && pDisplay !== undefined
                          ? `${d.adjusted_p_value !== null && d.adjusted_p_value !== undefined ? "adj " : ""}${pDisplay.toFixed(4)}`
                          : "—"}
                      </td>
                      <td className="py-1.5 pr-3 text-right font-mono text-app-muted u-num">
                        {d.effect_size !== null && d.effect_size !== undefined
                          ? d.effect_size.toFixed(3)
                          : "—"}
                      </td>
                      <td className="py-1.5 text-right font-mono">
                        <div className="inline-flex items-center justify-end gap-1.5">
                          {isLowPower && (
                            <span
                              className="inline-flex items-center gap-1 rounded-cell border border-app-warning/40 bg-app-warning/10 px-1.5 py-0.5 text-[10px] font-medium text-app-warning"
                              title="Sample size N < 20: low statistical power"
                            >
                              <AlertTriangle className="size-2.5" />
                              <span>N &lt; 20</span>
                            </span>
                          )}
                          <span
                            className={
                              isInconclusive
                                ? "rounded-cell border border-app-warning/40 bg-app-warning/10 px-1.5 py-0.5 text-app-warning"
                                : "text-app-muted"
                            }
                          >
                            {d.winner ?? "—"}
                          </span>
                        </div>
                      </td>
                    </tr>
                  );
                })}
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
      : matrix.matrix;
  const colLabels =
    mode === "unconditioned"
      ? matrix.unconditioned_labels.length > 0
        ? matrix.unconditioned_labels
        : rows.length === matrix.labels.length + 2
          ? [...matrix.labels, "OMITTED", "SPURIOUS"]
          : matrix.labels
      : matrix.labels;

  const maxCell = Math.max(1, ...rows.flat());

  return (
    <div className="rounded-cell border border-app-border bg-app-bg p-3 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-small font-medium text-app-heading">{matrix.title}</span>
        <div className="flex flex-wrap items-center gap-2 font-mono text-fine text-app-muted">
          {matrix.matthews_corrcoef !== null && (
            <span className="rounded-cell border border-app-border bg-app-surface px-2 py-0.5">
              MCC: {matrix.matthews_corrcoef.toFixed(3)}
            </span>
          )}
          {matrix.cohens_kappa !== null && (
            <span className="rounded-cell border border-app-border bg-app-surface px-2 py-0.5">
              κ: {matrix.cohens_kappa.toFixed(3)}
            </span>
          )}
          {matrix.aligned_recall_coverage !== null && (
            <span className="rounded-cell border border-app-border bg-app-surface px-2 py-0.5">
              Aligned Cov: {(matrix.aligned_recall_coverage * 100).toFixed(1)}%
            </span>
          )}
          {matrix.macro_f1 !== null && (
            <span className="rounded-cell border border-app-border bg-app-surface px-2 py-0.5">
              Macro F1: {matrix.macro_f1.toFixed(3)}
            </span>
          )}
          {matrix.weighted_f1 !== null && (
            <span className="rounded-cell border border-app-border bg-app-surface px-2 py-0.5">
              Weighted F1: {matrix.weighted_f1.toFixed(3)}
            </span>
          )}
          {matrix.accuracy !== null && (
            <span className="rounded-cell border border-app-border bg-app-surface px-2 py-0.5">
              Acc: {matrix.accuracy.toFixed(3)}
            </span>
          )}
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

      {matrix.top_confusions.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 border-t border-app-border-subtle pt-2 text-fine font-mono">
          <span className="text-app-muted mr-1">Top confusions:</span>
          {matrix.top_confusions.map(([gold, pred, count], idx) => (
            <span
              key={`${gold}-${pred}-${idx}`}
              className="rounded-cell border border-app-border bg-app-surface px-2 py-0.5 text-app-text"
            >
              {gold} → {pred} ({count})
            </span>
          ))}
        </div>
      )}
    </div>
  );
};

const FaithfulnessMatrixCard: React.FC<{
  matrix: Suite15FaithfulnessMatrix;
}> = ({ matrix }) => {
  const hasShortcut = matrix.correct_and_ungrounded > 0 || matrix.unfaithful_shortcut_rate > 0;
  return (
    <div className="rounded-cell border border-app-border bg-app-bg p-3 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-small font-medium text-app-heading font-mono">
          {matrix.task_name}
        </span>
        <div className="flex flex-wrap items-center gap-2 font-mono text-fine">
          <span className="rounded-cell border border-app-border bg-app-surface px-2 py-0.5 text-app-heading">
            Grounded Acc: {(matrix.grounded_accuracy * 100).toFixed(1)}%
          </span>
          <span
            className={
              hasShortcut
                ? "rounded-cell border border-app-warning/40 bg-app-warning/10 px-2 py-0.5 text-app-warning"
                : "rounded-cell border border-app-border bg-app-surface px-2 py-0.5 text-app-muted"
            }
          >
            Shortcut Rate: {(matrix.unfaithful_shortcut_rate * 100).toFixed(1)}%
          </span>
        </div>
      </div>

      <table className="w-full text-fine font-mono border-collapse">
        <thead>
          <tr>
            <th className="p-1.5 text-left text-app-muted">Label \ Evidence</th>
            <th className="p-1.5 text-center text-app-muted">Grounded</th>
            <th className="p-1.5 text-center text-app-muted">Ungrounded</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td className="p-1.5 font-medium text-app-heading">Correct</td>
            <td className="p-1.5 text-center border border-app-border-subtle bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 font-semibold u-num">
              {matrix.correct_and_grounded}
            </td>
            <td
              className={`p-1.5 text-center border border-app-border-subtle u-num ${
                matrix.correct_and_ungrounded > 0
                  ? "bg-amber-500/15 text-amber-700 dark:text-amber-300 font-semibold"
                  : "text-app-muted"
              }`}
              title="Unfaithful shortcut: correct label with ungrounded evidence"
            >
              {matrix.correct_and_ungrounded}
              {matrix.correct_and_ungrounded > 0 && (
                <span className="ml-1 text-[10px] uppercase">shortcut</span>
              )}
            </td>
          </tr>
          <tr>
            <td className="p-1.5 font-medium text-app-heading">Incorrect</td>
            <td className="p-1.5 text-center border border-app-border-subtle text-app-text u-num">
              {matrix.incorrect_and_grounded}
            </td>
            <td className="p-1.5 text-center border border-app-border-subtle bg-rose-500/10 text-rose-700 dark:text-rose-300 u-num">
              {matrix.incorrect_and_ungrounded}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  );
};
