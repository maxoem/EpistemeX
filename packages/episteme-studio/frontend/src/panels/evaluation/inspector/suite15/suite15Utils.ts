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
  conditioned_matrix: number[][];
  unconditioned_matrix: number[][];
  mcc: number | null;
  cohen_kappa: number | null;
  per_class_precision: Record<string, number>;
  per_class_recall: Record<string, number>;
  per_class_f1: Record<string, number>;
  per_class_support: Record<string, number>;
  top_confusions: Array<[string, string, number]>;
}

export interface GraphQALiftSummary {
  token_budget: number | null;
  delta_mem: number | null;
  delta_rag: number | null;
  delta_l3_l2: number | null;
  delta_extract_loss: number | null;
  s_con: number | null;
  conditions: Array<{ label: string; score: number }>;
}

export interface Suite15SliceView {
  slice_id: string;
  domain: string;
  role_view: string;
  metrics: Suite15MetricCard[];
  confusion_matrices: Suite15ConfusionMatrix[];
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
      const roleView = String(s.role_view ?? s.scope ?? "default");
      const sliceId = String(s.slice_id ?? `${domain}-${roleView}-${idx}`);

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
        const cond = Array.isArray(cm.conditioned_matrix)
          ? (cm.conditioned_matrix as number[][])
          : [];
        const uncond = Array.isArray(cm.unconditioned_matrix)
          ? (cm.unconditioned_matrix as number[][])
          : [];
        const topConf = Array.isArray(cm.top_confusions)
          ? cm.top_confusions
              .filter((row): row is [string, string, number] => Array.isArray(row) && row.length >= 3)
              .map(([a, b, c]) => [String(a), String(b), Number(c)] as [string, string, number])
          : [];

        confusion_matrices.push({
          title: String(cm.task_name ?? cm.label_space ?? `${domain} Confusion`),
          labels,
          conditioned_matrix: cond,
          unconditioned_matrix: uncond,
          mcc: asNumber(cm.mcc),
          cohen_kappa: asNumber(cm.cohen_kappa),
          per_class_precision: (asRecord(cm.per_class_precision) as Record<string, number>) ?? {},
          per_class_recall: (asRecord(cm.per_class_recall) as Record<string, number>) ?? {},
          per_class_f1: (asRecord(cm.per_class_f1) as Record<string, number>) ?? {},
          per_class_support: (asRecord(cm.per_class_support) as Record<string, number>) ?? {},
          top_confusions: topConf,
        });
      }

      return {
        slice_id: sliceId,
        domain,
        role_view: roleView,
        metrics,
        confusion_matrices,
      };
    })
    .filter((x): x is Suite15SliceView => x !== null);
}

/**
 * Extract 5-condition Graph-QA reasoning lift metrics (ISSUE-134) from slices.
 */
export function extractGraphQALift(slices: Suite15SliceView[]): GraphQALiftSummary | null {
  const allMetrics = slices.flatMap((s) => s.metrics);
  const byName = new Map<string, number>();
  for (const m of allMetrics) {
    byName.set(m.name.toLowerCase(), m.value);
  }

  const deltaMem = byName.get("delta_mem") ?? byName.get("graphqa_delta_mem") ?? null;
  const deltaRag = byName.get("delta_rag") ?? byName.get("graphqa_delta_rag") ?? null;
  const deltaL3L2 = byName.get("delta_l3_l2") ?? byName.get("graphqa_delta_l3_l2") ?? null;
  const deltaLoss =
    byName.get("delta_extract_loss") ?? byName.get("graphqa_delta_extract_loss") ?? null;
  const sCon = byName.get("s_con") ?? byName.get("consistency_score") ?? null;
  const tokenBudget = byName.get("b_ctx") ?? byName.get("token_budget") ?? null;

  const conditionKeys: Array<[string, string[]]> = [
    ["1. Closed-Book", ["cond_closed_book", "closed_book_f1", "closed_book"]],
    ["2. Flat RAG", ["cond_flat_rag", "flat_rag_f1", "flat_rag"]],
    ["3. L2-Only KG", ["cond_l2_kg", "l2_kg_f1", "l2_only"]],
    ["4. Full L1–L3 TheoryNet", ["cond_theory_net", "theory_net_f1", "l3_theorynet"]],
    ["5. Oracle Gold Graph", ["cond_oracle_gold", "oracle_gold_f1", "oracle_graph"]],
  ];
  const conditions: Array<{ label: string; score: number }> = [];
  for (const [label, keys] of conditionKeys) {
    for (const k of keys) {
      const v = byName.get(k);
      if (v !== undefined) {
        conditions.push({ label, score: v });
        break;
      }
    }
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
    delta_mem: deltaMem,
    delta_rag: deltaRag,
    delta_l3_l2: deltaL3L2,
    delta_extract_loss: deltaLoss,
    s_con: sCon,
    conditions,
  };
}
