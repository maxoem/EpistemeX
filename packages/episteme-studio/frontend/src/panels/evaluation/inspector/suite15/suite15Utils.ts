/**
 * Pure data-projection utilities for the Suite 15 Evaluation Workbench.
 * Kept React- and DOM-free for deterministic `node:test` verification.
 */

export interface Suite15ConfidenceInterval {
  lower: number;
  upper: number;
  confidence_level: number;
  method: string;
  resamples: number;
  low_power: boolean;
}

export interface Suite15MetricCard {
  name: string;
  domain: string;
  value: number;
  unit: string;
  higher_is_better: boolean;
  sample_size: number | null;
  low_power: boolean;
  ci: Suite15ConfidenceInterval | null;
  passes_threshold: boolean | null;
  threshold: number | null;
}

export interface Suite15ConfusionMatrix {
  title: string;
  labels: string[];
  matrix: number[][];
  conditioned_matrix: number[][];
  unconditioned_labels: string[];
  unconditioned_matrix: number[][];
  aligned_recall_coverage: number | null;
  macro_f1: number | null;
  weighted_f1: number | null;
  accuracy: number | null;
  matthews_corrcoef: number | null;
  cohens_kappa: number | null;
  mcc: number | null;
  cohen_kappa: number | null;
  per_class_precision: Record<string, number>;
  per_class_recall: Record<string, number>;
  per_class_f1: Record<string, number>;
  per_class_support: Record<string, number>;
  top_confusions: Array<[string, string, number]>;
}

export interface Suite15CostProfile {
  wall_clock_seconds: number;
  billed_prompt_tokens: number;
  billed_completion_tokens: number;
  cached_prompt_tokens: number;
  cached_completion_tokens: number;
  prompt_tokens: number;
  completion_tokens: number;
  billed_tokens: number;
  cached_tokens: number;
  total_tokens: number;
  cached_llm_hits: number;
  estimated_billed_cost_usd: number;
  estimated_total_cost_usd: number;
  peak_memory_mb: number | null;
  system1_fast_exit_rate: number | null;
  lean_kernel_seconds: number | null;
}

export interface GraphQAConditionSummary {
  key:
    | "closed_book"
    | "dense_chunk"
    | "knowledge_graph"
    | "theory_graph"
    | "upper_bound";
  label: string;
  accuracy: number;
  score: number;
  exact_match: number | null;
  token_f1: number | null;
  mean_context_tokens: number | null;
  context_supporting_fact_recall: number | null;
  signal_to_token_density: number | null;
  answer_groundedness: number | null;
  nli_entailment_accuracy: number | null;
  grounded_accuracy: number | null;
  unfaithful_shortcut_rate: number | null;
  verdict_mcc: number | null;
}

export interface GraphQALiftSummary {
  token_budget: number | null;
  upper_bound_kind: string | null;
  corpus_regime: string | null;
  num_queries: number | null;
  num_clusters: number | null;
  delta_mem: number | null;
  delta_rag: number | null;
  delta_l3_l2: number | null;
  graph_extraction_loss: number | null;
  oracle_passage_gap: number | null;
  delta_extract_loss: number | null;
  reader_serialization_ceiling: number | null;
  s_con: number | null;
  s_con_coverage: number | null;
  closed_book_memorization_saturated: boolean | null;
  zero_memorization_claim_eligible: boolean | null;
  unmemorized_subset_count: number | null;
  unmemorized_delta_mem: number | null;
  unmemorized_delta_rag: number | null;
  unmemorized_delta_l3_l2: number | null;
  paired_deltas: Record<string, Record<string, unknown>>;
  conditions: GraphQAConditionSummary[];
}

export interface Suite15FaithfulnessMatrix {
  task_name: string;
  correct_and_grounded: number;
  correct_and_ungrounded: number;
  incorrect_and_grounded: number;
  incorrect_and_ungrounded: number;
  unfaithful_shortcut_rate: number;
  grounded_accuracy: number;
}

export interface Suite15ErrorBucket {
  bucket: string;
  count: number;
  description: string | null;
}

export interface Suite15SliceView {
  slice_id: string;
  slice_name: string;
  evaluator_name: string | null;
  evaluator_fingerprint: string | null;
  domain: string;
  role_view: string;
  metrics: Suite15MetricCard[];
  confusion_matrices: Suite15ConfusionMatrix[];
  faithfulness_matrices: Suite15FaithfulnessMatrix[];
  error_buckets: Suite15ErrorBucket[];
  notes: Record<string, string>;
  metadata: Record<string, unknown>;
}

export const EVALUATION_DOMAIN_LABELS: Record<string, string> = {
  all: "All Domains",
  span_grounding: "Span Grounding",
  knowledge_graph: "Knowledge Graph",
  argument_hypergraph: "Argument Graph",
  theory_net: "TheoryNet",
  verification_cascade: "Cascade",
  extrinsic_retrieval: "Retrieval / Graph-QA",
  diachronic_dynamics: "Temporal Trajectory",
  system_performance: "System Performance",
};

/**
 * Determine whether a metric or CI violates the Suite 15 N < 20 sample-size guard.
 */
export function isLowPowerSample(
  sampleSize: number | null | undefined,
  lowPowerFlag?: boolean | null,
): boolean {
  if (lowPowerFlag === true) return true;
  return typeof sampleSize === "number" && sampleSize < 20;
}

function asRecord(val: unknown): Record<string, unknown> | null {
  return val !== null && typeof val === "object" && !Array.isArray(val)
    ? (val as Record<string, unknown>)
    : null;
}

function asNumber(val: unknown): number | null {
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

function asMatrix(val: unknown): number[][] {
  if (!Array.isArray(val)) return [];
  return val
    .filter((row): row is unknown[] => Array.isArray(row))
    .map((row) => row.map((cell) => (typeof cell === "number" && Number.isFinite(cell) ? cell : 0)));
}

function asStringRecord(val: unknown): Record<string, string> {
  const rec = asRecord(val);
  if (!rec) return {};
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(rec)) {
    if (typeof v === "string") {
      out[k] = v;
    } else if (v !== null && v !== undefined) {
      out[k] = String(v);
    }
  }
  return out;
}

/**
 * Extract canonical `CostLatencyProfile` telemetry from `EvaluationReport.cost_profile`.
 */
export function extractCostProfile(contractReport: unknown): Suite15CostProfile | null {
  const root = asRecord(contractReport);
  if (!root) return null;
  const cp = asRecord(root.cost_profile);
  if (!cp) return null;

  const billedPrompt = asNumber(cp.billed_prompt_tokens) ?? 0;
  const billedCompletion = asNumber(cp.billed_completion_tokens) ?? 0;
  const cachedPrompt = asNumber(cp.cached_prompt_tokens) ?? 0;
  const cachedCompletion = asNumber(cp.cached_completion_tokens) ?? 0;
  const promptTokens = asNumber(cp.prompt_tokens) ?? billedPrompt + cachedPrompt;
  const completionTokens = asNumber(cp.completion_tokens) ?? billedCompletion + cachedCompletion;

  return {
    wall_clock_seconds: asNumber(cp.wall_clock_seconds) ?? 0,
    billed_prompt_tokens: billedPrompt,
    billed_completion_tokens: billedCompletion,
    cached_prompt_tokens: cachedPrompt,
    cached_completion_tokens: cachedCompletion,
    prompt_tokens: promptTokens,
    completion_tokens: completionTokens,
    billed_tokens: billedPrompt + billedCompletion,
    cached_tokens: cachedPrompt + cachedCompletion,
    total_tokens: promptTokens + completionTokens,
    cached_llm_hits: asNumber(cp.cached_llm_hits) ?? 0,
    estimated_billed_cost_usd: asNumber(cp.estimated_billed_cost_usd) ?? 0,
    estimated_total_cost_usd: asNumber(cp.estimated_total_cost_usd) ?? 0,
    peak_memory_mb: asNumber(cp.peak_memory_mb),
    system1_fast_exit_rate: asNumber(cp.system1_fast_exit_rate),
    lean_kernel_seconds: asNumber(cp.lean_kernel_seconds),
  };
}

/**
 * Extract typed Suite 15 slices, metrics, and confusion matrices from `contract_report`.
 */
export function extractSuite15Slices(contractReport: unknown): Suite15SliceView[] {
  const root = asRecord(contractReport);
  if (!root) return [];
  const rawSlices = Array.isArray(root.slices) ? root.slices : [];

  return rawSlices
    .map((rawSlice, idx): Suite15SliceView | null => {
      const s = asRecord(rawSlice);
      if (!s) return null;
      const domain = String(s.domain ?? "knowledge_graph");
      const sliceName = String(s.slice_name ?? s.role_view ?? s.scope ?? "overall");
      const evaluatorName =
        typeof s.evaluator_name === "string" && s.evaluator_name.length > 0
          ? s.evaluator_name
          : null;
      const evaluatorFingerprint =
        typeof s.evaluator_fingerprint === "string" && s.evaluator_fingerprint.length > 0
          ? s.evaluator_fingerprint
          : null;
      const sliceId = String(
        s.slice_id ??
          (evaluatorName
            ? `${domain}:${sliceName}:${evaluatorName}:${idx}`
            : `${domain}-${sliceName}-${idx}`),
      );

      const rawMetrics = Array.isArray(s.metrics)
        ? s.metrics
        : s.metrics && typeof s.metrics === "object"
          ? Object.values(s.metrics as Record<string, unknown>)
          : [];

      const metrics: Suite15MetricCard[] = [];
      for (const rm of rawMetrics) {
        const m = asRecord(rm);
        if (!m) continue;
        const val = asNumber(m.value);
        if (val === null) continue;
        const ciRec = asRecord(m.ci);
        const sampleSize = asNumber(m.sample_size);
        const ciLowPower = ciRec ? Boolean(ciRec.low_power) : false;
        const ci: Suite15ConfidenceInterval | null =
          ciRec && asNumber(ciRec.lower) !== null && asNumber(ciRec.upper) !== null
            ? {
                lower: asNumber(ciRec.lower)!,
                upper: asNumber(ciRec.upper)!,
                confidence_level: asNumber(ciRec.confidence_level) ?? 0.95,
                method: String(ciRec.method ?? "cluster_bootstrap"),
                resamples: asNumber(ciRec.resamples) ?? 10000,
                low_power: isLowPowerSample(sampleSize, ciLowPower),
              }
            : null;
        metrics.push({
          name: String(m.name ?? "metric"),
          domain: String(m.domain ?? domain),
          value: val,
          unit: String(m.unit ?? "ratio"),
          higher_is_better: m.higher_is_better !== false,
          sample_size: sampleSize,
          low_power: isLowPowerSample(sampleSize, Boolean(m.low_power) || ciLowPower),
          ci,
          passes_threshold:
            typeof m.passes_threshold === "boolean" ? m.passes_threshold : null,
          threshold: asNumber(m.threshold),
        });
      }

      const rawMatrices = Array.isArray(s.confusion_matrices)
        ? s.confusion_matrices
        : [];
      const confusion_matrices: Suite15ConfusionMatrix[] = [];
      for (const rcm of rawMatrices) {
        const cm = asRecord(rcm);
        if (!cm) continue;
        const labels = Array.isArray(cm.labels) ? cm.labels.map(String) : [];
        const cond = asMatrix(cm.matrix ?? cm.conditioned_matrix);
        const uncondLabels = Array.isArray(cm.unconditioned_labels)
          ? cm.unconditioned_labels.map(String)
          : [];
        const uncond = asMatrix(cm.unconditioned_matrix);
        const topConf = Array.isArray(cm.top_confusions)
          ? cm.top_confusions
              .filter(
                (row): row is [unknown, unknown, unknown] =>
                  Array.isArray(row) && row.length >= 3,
              )
              .map(([a, b, c]) => [String(a), String(b), Number(c)] as [string, string, number])
          : [];

        const mcc = asNumber(cm.matthews_corrcoef) ?? asNumber(cm.mcc);
        const kappa = asNumber(cm.cohens_kappa) ?? asNumber(cm.cohen_kappa);

        confusion_matrices.push({
          title: String(cm.task_name ?? cm.label_space ?? `${domain} Confusion`),
          labels,
          matrix: cond,
          conditioned_matrix: cond,
          unconditioned_labels: uncondLabels,
          unconditioned_matrix: uncond,
          aligned_recall_coverage: asNumber(cm.aligned_recall_coverage),
          macro_f1: asNumber(cm.macro_f1),
          weighted_f1: asNumber(cm.weighted_f1),
          accuracy: asNumber(cm.accuracy),
          matthews_corrcoef: mcc,
          cohens_kappa: kappa,
          mcc,
          cohen_kappa: kappa,
          per_class_precision: (asRecord(cm.per_class_precision) as Record<string, number>) ?? {},
          per_class_recall: (asRecord(cm.per_class_recall) as Record<string, number>) ?? {},
          per_class_f1: (asRecord(cm.per_class_f1) as Record<string, number>) ?? {},
          per_class_support: (asRecord(cm.per_class_support) as Record<string, number>) ?? {},
          top_confusions: topConf,
        });
      }

      const rawFaithfulness = Array.isArray(s.faithfulness_matrices)
        ? s.faithfulness_matrices
        : [];
      const faithfulness_matrices: Suite15FaithfulnessMatrix[] = [];
      for (const rfm of rawFaithfulness) {
        const fm = asRecord(rfm);
        if (!fm) continue;
        faithfulness_matrices.push({
          task_name: String(fm.task_name ?? `${domain} Faithfulness`),
          correct_and_grounded: asNumber(fm.correct_and_grounded) ?? 0,
          correct_and_ungrounded: asNumber(fm.correct_and_ungrounded) ?? 0,
          incorrect_and_grounded: asNumber(fm.incorrect_and_grounded) ?? 0,
          incorrect_and_ungrounded: asNumber(fm.incorrect_and_ungrounded) ?? 0,
          unfaithful_shortcut_rate: asNumber(fm.unfaithful_shortcut_rate) ?? 0,
          grounded_accuracy: asNumber(fm.grounded_accuracy) ?? 0,
        });
      }

      const rawBuckets = Array.isArray(s.error_buckets) ? s.error_buckets : [];
      const error_buckets: Suite15ErrorBucket[] = [];
      for (const reb of rawBuckets) {
        const eb = asRecord(reb);
        if (!eb || typeof eb.bucket !== "string") continue;
        error_buckets.push({
          bucket: eb.bucket,
          count: asNumber(eb.count) ?? 0,
          description: typeof eb.description === "string" ? eb.description : null,
        });
      }

      return {
        slice_id: sliceId,
        slice_name: sliceName,
        evaluator_name: evaluatorName,
        evaluator_fingerprint: evaluatorFingerprint,
        domain,
        role_view: sliceName,
        metrics,
        confusion_matrices,
        faithfulness_matrices,
        error_buckets,
        notes: asStringRecord(s.notes),
        metadata: asRecord(s.metadata) ?? {},
      };
    })
    .filter((x): x is Suite15SliceView => x !== null);
}

/**
 * Extract 5-condition Graph-QA reasoning lift, RAG Triad, and memorization-control
 * telemetry (ISSUE-134 / `GraphQAReasoningEvaluator`) from Suite 15 slices.
 */
export function extractGraphQALift(slices: Suite15SliceView[]): GraphQALiftSummary | null {
  const graphQaSlice =
    slices.find(
      (s) =>
        s.domain === "extrinsic_retrieval" &&
        (s.slice_name === "graph_qa" || s.evaluator_name === "graph_qa_reasoning"),
    ) ?? slices.find((s) => s.domain === "extrinsic_retrieval");

  const targetSlices = graphQaSlice ? [graphQaSlice] : slices;
  const allMetrics = targetSlices.flatMap((s) => s.metrics);
  const byName = new Map<string, number>();
  for (const m of allMetrics) {
    byName.set(m.name.toLowerCase(), m.value);
  }

  const meta = graphQaSlice?.metadata ?? {};
  const notes = graphQaSlice?.notes ?? {};

  const upperBoundKind =
    (typeof meta.upper_bound_kind === "string" ? meta.upper_bound_kind : null) ??
    (typeof notes.upper_bound_kind === "string" ? notes.upper_bound_kind : null);
  const corpusRegime = typeof notes.corpus_regime === "string" ? notes.corpus_regime : null;
  const tokenBudget =
    asNumber(meta.max_tokens) ??
    byName.get("b_ctx") ??
    byName.get("token_budget") ??
    null;
  const numQueries = asNumber(meta.num_queries);
  const numClusters = asNumber(meta.num_clusters);

  const deltaMem = byName.get("delta_mem") ?? byName.get("graphqa_delta_mem") ?? null;
  const deltaRag = byName.get("delta_rag") ?? byName.get("graphqa_delta_rag") ?? null;
  const deltaL3L2 = byName.get("delta_l3_l2") ?? byName.get("graphqa_delta_l3_l2") ?? null;
  const graphExtractionLoss = byName.get("graph_extraction_loss") ?? null;
  const oraclePassageGap = byName.get("oracle_passage_gap") ?? null;
  const deltaLoss =
    graphExtractionLoss ??
    oraclePassageGap ??
    byName.get("delta_extract_loss") ??
    byName.get("graphqa_delta_extract_loss") ??
    null;
  const readerSerializationCeiling = byName.get("reader_serialization_ceiling") ?? null;
  const sCon = byName.get("s_con") ?? byName.get("consistency_score") ?? null;
  const sConCoverage = byName.get("s_con_coverage") ?? null;

  const saturatedMetric = byName.get("closed_book_memorization_saturated");
  const eligibleMetric = byName.get("zero_memorization_claim_eligible");
  const unmemCount = byName.get("unmemorized_subset_count") ?? null;

  const rawPairedDeltas = asRecord(meta.paired_deltas);
  const pairedDeltas: Record<string, Record<string, unknown>> = {};
  if (rawPairedDeltas) {
    for (const [k, v] of Object.entries(rawPairedDeltas)) {
      const rec = asRecord(v);
      if (rec) pairedDeltas[k] = rec;
    }
  }

  const upperBoundLabel =
    upperBoundKind === "gold_graph"
      ? "5. Upper Bound (Gold Graph)"
      : upperBoundKind === "gold_passages"
        ? "5. Upper Bound (Gold Passages)"
        : "5. Upper Bound";

  const conditionSpecs: Array<{
    key: GraphQAConditionSummary["key"];
    label: string;
    accuracyKeys: string[];
  }> = [
    {
      key: "closed_book",
      label: "1. Closed-Book",
      accuracyKeys: ["closed_book_accuracy", "cond_closed_book", "closed_book_f1", "closed_book"],
    },
    {
      key: "dense_chunk",
      label: "2. Dense-Chunk RAG",
      accuracyKeys: ["dense_chunk_accuracy", "cond_flat_rag", "flat_rag_f1", "flat_rag"],
    },
    {
      key: "knowledge_graph",
      label: "3. L2 Knowledge Graph",
      accuracyKeys: ["knowledge_graph_accuracy", "cond_l2_kg", "l2_kg_f1", "l2_only"],
    },
    {
      key: "theory_graph",
      label: "4. Full L1–L3 TheoryNet",
      accuracyKeys: ["theory_graph_accuracy", "cond_theory_net", "theory_net_f1", "l3_theorynet"],
    },
    {
      key: "upper_bound",
      label: upperBoundLabel,
      accuracyKeys: ["upper_bound_accuracy", "cond_oracle_gold", "oracle_gold_f1", "oracle_graph"],
    },
  ];

  const conditions: GraphQAConditionSummary[] = [];
  for (const spec of conditionSpecs) {
    let accuracy: number | undefined;
    for (const k of spec.accuracyKeys) {
      const v = byName.get(k);
      if (v !== undefined) {
        accuracy = v;
        break;
      }
    }
    if (accuracy === undefined) continue;

    const p = spec.key;
    conditions.push({
      key: spec.key,
      label: spec.label,
      accuracy,
      score: accuracy,
      exact_match: byName.get(`${p}_exact_match`) ?? null,
      token_f1: byName.get(`${p}_token_f1`) ?? null,
      mean_context_tokens: byName.get(`${p}_mean_context_tokens`) ?? null,
      context_supporting_fact_recall:
        byName.get(`${p}_context_supporting_fact_recall`) ?? null,
      signal_to_token_density: byName.get(`${p}_signal_to_token_density`) ?? null,
      answer_groundedness: byName.get(`${p}_answer_groundedness`) ?? null,
      nli_entailment_accuracy: byName.get(`${p}_nli_entailment_accuracy`) ?? null,
      grounded_accuracy: byName.get(`${p}_grounded_accuracy`) ?? null,
      unfaithful_shortcut_rate: byName.get(`${p}_unfaithful_shortcut_rate`) ?? null,
      verdict_mcc: byName.get(`${p}_verdict_mcc`) ?? null,
    });
  }

  if (
    deltaMem === null &&
    deltaRag === null &&
    deltaL3L2 === null &&
    deltaLoss === null &&
    sCon === null &&
    conditions.length === 0
  ) {
    return null;
  }

  return {
    token_budget: tokenBudget,
    upper_bound_kind: upperBoundKind,
    corpus_regime: corpusRegime,
    num_queries: numQueries,
    num_clusters: numClusters,
    delta_mem: deltaMem,
    delta_rag: deltaRag,
    delta_l3_l2: deltaL3L2,
    graph_extraction_loss: graphExtractionLoss,
    oracle_passage_gap: oraclePassageGap,
    delta_extract_loss: deltaLoss,
    reader_serialization_ceiling: readerSerializationCeiling,
    s_con: sCon,
    s_con_coverage: sConCoverage,
    closed_book_memorization_saturated:
      saturatedMetric !== undefined ? saturatedMetric >= 0.5 : null,
    zero_memorization_claim_eligible:
      eligibleMetric !== undefined ? eligibleMetric >= 0.5 : null,
    unmemorized_subset_count: unmemCount,
    unmemorized_delta_mem: byName.get("unmemorized_delta_mem") ?? null,
    unmemorized_delta_rag: byName.get("unmemorized_delta_rag") ?? null,
    unmemorized_delta_l3_l2: byName.get("unmemorized_delta_l3_l2") ?? null,
    paired_deltas: pairedDeltas,
    conditions,
  };
}
