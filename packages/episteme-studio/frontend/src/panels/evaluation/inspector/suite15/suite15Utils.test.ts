import assert from "node:assert/strict";
import test from "node:test";
import {
  extractCostProfile,
  extractGraphQALift,
  extractSuite15Slices,
  isLowPowerSample,
} from "./suite15Utils.ts";

test("isLowPowerSample enforces N < 20 statistical power guard", () => {
  assert.equal(isLowPowerSample(19), true);
  assert.equal(isLowPowerSample(20), false);
  assert.equal(isLowPowerSample(25, true), true);
  assert.equal(isLowPowerSample(null), false);
});

test("extractCostProfile parses canonical EvaluationReport.cost_profile (CostLatencyProfile)", () => {
  const report = {
    evaluation_id: "eval-001",
    dataset_id: "stnb_v1",
    outcome: "pass",
    cost_profile: {
      wall_clock_seconds: 14.25,
      stage_latencies_seconds: { phase1: 3.1, phase4: 11.15 },
      billed_prompt_tokens: 1200,
      billed_completion_tokens: 300,
      cached_prompt_tokens: 4800,
      cached_completion_tokens: 900,
      prompt_tokens: 6000,
      completion_tokens: 1200,
      cached_llm_hits: 18,
      estimated_billed_cost_usd: 0.0142,
      estimated_total_cost_usd: 0.0685,
      peak_memory_mb: 412.5,
      system1_fast_exit_rate: 0.72,
      lean_kernel_seconds: 1.8,
    },
  };

  const cp = extractCostProfile(report);
  assert.ok(cp);
  assert.equal(cp.wall_clock_seconds, 14.25);
  assert.equal(cp.billed_tokens, 1500);
  assert.equal(cp.cached_tokens, 5700);
  assert.equal(cp.total_tokens, 7200);
  assert.equal(cp.cached_llm_hits, 18);
  assert.equal(cp.estimated_billed_cost_usd, 0.0142);
  assert.equal(cp.estimated_total_cost_usd, 0.0685);
  assert.equal(cp.system1_fast_exit_rate, 0.72);
  assert.equal(cp.peak_memory_mb, 412.5);
  assert.equal(cp.lean_kernel_seconds, 1.8);

  assert.equal(extractCostProfile({}), null);
  assert.equal(extractCostProfile(null), null);
});

test("extractSuite15Slices parses canonical EvaluationSliceResult and ConfusionMatrixResult", () => {
  const contractReport = {
    evaluation_id: "eval-002",
    dataset_id: "corpus_de_en",
    slices: [
      {
        evaluator_name: "argument_hypergraph_evaluator",
        evaluator_fingerprint: "sha256:abc123",
        domain: "argument_hypergraph",
        slice_name: "arc_classification",
        metrics: [
          {
            name: "strict_f1",
            domain: "argument_hypergraph",
            value: 0.84,
            unit: "ratio",
            higher_is_better: true,
            sample_size: 12,
            low_power: true,
            passes_threshold: true,
            threshold: 0.75,
            ci: {
              lower: 0.71,
              upper: 0.93,
              confidence_level: 0.95,
              method: "cluster_bootstrap",
              resamples: 10000,
              low_power: true,
            },
          },
        ],
        confusion_matrices: [
          {
            task_name: "arc",
            labels: ["SUPPORTS", "ATTACKS"],
            matrix: [
              [8, 1],
              [2, 7],
            ],
            unconditioned_labels: ["SUPPORTS", "ATTACKS", "OMITTED", "SPURIOUS"],
            unconditioned_matrix: [
              [8, 1, 1, 0],
              [2, 7, 0, 1],
              [0, 0, 0, 0],
              [0, 0, 0, 0],
            ],
            aligned_recall_coverage: 0.9,
            macro_f1: 0.832,
            weighted_f1: 0.835,
            accuracy: 0.833,
            matthews_corrcoef: 0.67,
            cohens_kappa: 0.66,
            per_class_precision: { SUPPORTS: 0.8, ATTACKS: 0.875 },
            per_class_recall: { SUPPORTS: 0.889, ATTACKS: 0.778 },
            per_class_f1: { SUPPORTS: 0.842, ATTACKS: 0.824 },
            per_class_support: { SUPPORTS: 9, ATTACKS: 9 },
            top_confusions: [
              ["ATTACKS", "SUPPORTS", 2],
              ["SUPPORTS", "ATTACKS", 1],
            ],
          },
        ],
        notes: { alignment_mode: "strict" },
        metadata: { num_clusters: 12 },
      },
    ],
  };

  const slices = extractSuite15Slices(contractReport);
  assert.equal(slices.length, 1);
  const s = slices[0];
  assert.equal(s.slice_name, "arc_classification");
  assert.equal(s.evaluator_name, "argument_hypergraph_evaluator");
  assert.equal(s.evaluator_fingerprint, "sha256:abc123");
  assert.equal(s.metrics[0].low_power, true);
  assert.equal(s.metrics[0].ci?.method, "cluster_bootstrap");

  const cm = s.confusion_matrices[0];
  assert.equal(cm.title, "arc");
  assert.deepEqual(cm.matrix, [
    [8, 1],
    [2, 7],
  ]);
  assert.deepEqual(cm.unconditioned_labels, ["SUPPORTS", "ATTACKS", "OMITTED", "SPURIOUS"]);
  assert.equal(cm.unconditioned_matrix.length, 4);
  assert.equal(cm.aligned_recall_coverage, 0.9);
  assert.equal(cm.macro_f1, 0.832);
  assert.equal(cm.weighted_f1, 0.835);
  assert.equal(cm.accuracy, 0.833);
  assert.equal(cm.matthews_corrcoef, 0.67);
  assert.equal(cm.cohens_kappa, 0.66);
  assert.deepEqual(cm.top_confusions, [
    ["ATTACKS", "SUPPORTS", 2],
    ["SUPPORTS", "ATTACKS", 1],
  ]);
});

test("extractGraphQALift parses canonical GraphQAReasoningEvaluator slice with Triad & memorization control", () => {
  const slices = extractSuite15Slices({
    slices: [
      {
        evaluator_name: "graph_qa_reasoning",
        evaluator_fingerprint: "sha256:gqa123",
        domain: "extrinsic_retrieval",
        slice_name: "graph_qa",
        notes: {
          dataset_id: "musique",
          corpus_regime: "post_cutoff",
          upper_bound_kind: "gold_graph",
        },
        metadata: {
          max_tokens: 4096,
          num_queries: 50,
          num_clusters: 25,
          upper_bound_kind: "gold_graph",
          paired_deltas: {
            delta_rag: {
              metric_name: "delta_rag",
              delta: 0.27,
              winner: "candidate",
            },
          },
        },
        metrics: [
          { name: "closed_book_accuracy", domain: "extrinsic_retrieval", value: 0.22 },
          { name: "closed_book_mean_context_tokens", domain: "extrinsic_retrieval", value: 0 },
          { name: "closed_book_context_supporting_fact_recall", domain: "extrinsic_retrieval", value: 0.0 },
          { name: "closed_book_signal_to_token_density", domain: "extrinsic_retrieval", value: 0.0 },
          { name: "closed_book_answer_groundedness", domain: "extrinsic_retrieval", value: 0.1 },

          { name: "dense_chunk_accuracy", domain: "extrinsic_retrieval", value: 0.51 },
          { name: "dense_chunk_mean_context_tokens", domain: "extrinsic_retrieval", value: 3800 },
          { name: "dense_chunk_context_supporting_fact_recall", domain: "extrinsic_retrieval", value: 0.62 },
          { name: "dense_chunk_signal_to_token_density", domain: "extrinsic_retrieval", value: 1.4 },
          { name: "dense_chunk_answer_groundedness", domain: "extrinsic_retrieval", value: 0.68 },
          { name: "dense_chunk_nli_entailment_accuracy", domain: "extrinsic_retrieval", value: 0.64 },

          { name: "knowledge_graph_accuracy", domain: "extrinsic_retrieval", value: 0.63 },
          { name: "theory_graph_accuracy", domain: "extrinsic_retrieval", value: 0.78 },
          { name: "theory_graph_mean_context_tokens", domain: "extrinsic_retrieval", value: 1950 },
          { name: "theory_graph_context_supporting_fact_recall", domain: "extrinsic_retrieval", value: 0.89 },
          { name: "theory_graph_signal_to_token_density", domain: "extrinsic_retrieval", value: 4.1 },
          { name: "theory_graph_answer_groundedness", domain: "extrinsic_retrieval", value: 0.91 },
          { name: "theory_graph_nli_entailment_accuracy", domain: "extrinsic_retrieval", value: 0.88 },

          { name: "upper_bound_accuracy", domain: "extrinsic_retrieval", value: 0.84 },
          { name: "delta_mem", domain: "extrinsic_retrieval", value: 0.56 },
          { name: "delta_rag", domain: "extrinsic_retrieval", value: 0.27 },
          { name: "delta_l3_l2", domain: "extrinsic_retrieval", value: 0.15 },
          { name: "graph_extraction_loss", domain: "extrinsic_retrieval", value: 0.06 },
          { name: "reader_serialization_ceiling", domain: "extrinsic_retrieval", value: 0.16 },
          { name: "s_con", domain: "extrinsic_retrieval", value: 0.91 },
          { name: "s_con_coverage", domain: "extrinsic_retrieval", value: 0.85 },
          { name: "closed_book_memorization_saturated", domain: "extrinsic_retrieval", value: 0.0 },
          { name: "zero_memorization_claim_eligible", domain: "extrinsic_retrieval", value: 1.0 },
          { name: "unmemorized_subset_count", domain: "extrinsic_retrieval", value: 39 },
          { name: "unmemorized_delta_rag", domain: "extrinsic_retrieval", value: 0.31 },
        ],
      },
    ],
  });

  const lift = extractGraphQALift(slices);
  assert.ok(lift);
  assert.equal(lift.token_budget, 4096);
  assert.equal(lift.corpus_regime, "post_cutoff");
  assert.equal(lift.upper_bound_kind, "gold_graph");
  assert.equal(lift.conditions.length, 5);
  assert.equal(lift.conditions[0].accuracy, 0.22);
  assert.equal(lift.conditions[3].accuracy, 0.78);
  assert.equal(lift.conditions[3].context_supporting_fact_recall, 0.89);
  assert.equal(lift.conditions[3].signal_to_token_density, 4.1);
  assert.equal(lift.conditions[3].answer_groundedness, 0.91);
  assert.equal(lift.conditions[3].nli_entailment_accuracy, 0.88);
  assert.equal(lift.conditions[4].label, "5. Upper Bound (Gold Graph)");
  assert.equal(lift.delta_mem, 0.56);
  assert.equal(lift.delta_rag, 0.27);
  assert.equal(lift.delta_l3_l2, 0.15);
  assert.equal(lift.graph_extraction_loss, 0.06);
  assert.equal(lift.oracle_passage_gap, null);
  assert.equal(lift.delta_extract_loss, 0.06);
  assert.equal(lift.reader_serialization_ceiling, 0.16);
  assert.equal(lift.s_con, 0.91);
  assert.equal(lift.s_con_coverage, 0.85);
  assert.equal(lift.closed_book_memorization_saturated, false);
  assert.equal(lift.zero_memorization_claim_eligible, true);
  assert.equal(lift.unmemorized_subset_count, 39);
  assert.equal(lift.unmemorized_delta_rag, 0.31);
  assert.ok(lift.paired_deltas.delta_rag);
});

test("extractGraphQALift distinguishes oracle_passage_gap when upper_bound_kind is gold_passages", () => {
  const slices = extractSuite15Slices({
    slices: [
      {
        evaluator_name: "graph_qa_reasoning",
        domain: "extrinsic_retrieval",
        slice_name: "graph_qa",
        notes: { corpus_regime: "closed_book_stratified", upper_bound_kind: "gold_passages" },
        metadata: { max_tokens: 2048, upper_bound_kind: "gold_passages" },
        metrics: [
          { name: "closed_book_accuracy", value: 0.65 },
          { name: "dense_chunk_accuracy", value: 0.7 },
          { name: "knowledge_graph_accuracy", value: 0.72 },
          { name: "theory_graph_accuracy", value: 0.79 },
          { name: "upper_bound_accuracy", value: 0.88 },
          { name: "oracle_passage_gap", value: 0.09 },
          { name: "closed_book_memorization_saturated", value: 1.0 },
          { name: "zero_memorization_claim_eligible", value: 0.0 },
        ],
      },
    ],
  });

  const lift = extractGraphQALift(slices);
  assert.ok(lift);
  assert.equal(lift.upper_bound_kind, "gold_passages");
  assert.equal(lift.conditions[4].label, "5. Upper Bound (Gold Passages)");
  assert.equal(lift.graph_extraction_loss, null);
  assert.equal(lift.oracle_passage_gap, 0.09);
  assert.equal(lift.delta_extract_loss, 0.09);
  assert.equal(lift.closed_book_memorization_saturated, true);
  assert.equal(lift.zero_memorization_claim_eligible, false);
});

test("extractSuite15Slices parses ReasoningFaithfulnessMatrix and EvaluationErrorBucket arrays", () => {
  const slices = extractSuite15Slices({
    slices: [
      {
        evaluator_name: "graph_qa_reasoning",
        domain: "extrinsic_retrieval",
        slice_name: "graph_qa",
        metrics: [],
        faithfulness_matrices: [
          {
            task_name: "theory_graph_verdict",
            correct_and_grounded: 14,
            correct_and_ungrounded: 3,
            incorrect_and_grounded: 2,
            incorrect_and_ungrounded: 5,
            unfaithful_shortcut_rate: 3 / 17,
            grounded_accuracy: 14 / 24,
          },
        ],
        error_buckets: [
          {
            bucket: "ungrounded_memorized_guess",
            count: 3,
            description: "Correct label without supporting context grounding",
          },
          {
            bucket: "s_con_override",
            count: 2,
            description: "Consistency penalty overridden by low-evidence answer",
          },
        ],
      },
    ],
  });

  assert.equal(slices.length, 1);
  assert.equal(slices[0].faithfulness_matrices.length, 1);
  const fm = slices[0].faithfulness_matrices[0];
  assert.equal(fm.task_name, "theory_graph_verdict");
  assert.equal(fm.correct_and_grounded, 14);
  assert.equal(fm.correct_and_ungrounded, 3);
  assert.equal(fm.incorrect_and_grounded, 2);
  assert.equal(fm.incorrect_and_ungrounded, 5);
  assert.ok(Math.abs(fm.unfaithful_shortcut_rate - 3 / 17) < 1e-9);
  assert.ok(Math.abs(fm.grounded_accuracy - 14 / 24) < 1e-9);

  assert.equal(slices[0].error_buckets.length, 2);
  assert.equal(slices[0].error_buckets[0].bucket, "ungrounded_memorized_guess");
  assert.equal(slices[0].error_buckets[0].count, 3);
  assert.equal(
    slices[0].error_buckets[0].description,
    "Correct label without supporting context grounding",
  );
});
