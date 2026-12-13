import test from "node:test";
import assert from "node:assert/strict";
import type {CompetencyQueryDiagnosticItem, PerturbationSweepPoint,} from "../../../../api/types.ts";
import {
  normalizeRobustnessPayload,
  parseApiProblem,
  parseNoiseLevels,
  parseSourcePaths,
} from "./robustnessUtils.ts";

test("retrieval: MRR and Hits@K metric calculation adheres to Information Retrieval invariants", () => {
  const queries: CompetencyQueryDiagnosticItem[] = [
    {
      query_id: "q1",
      query_text: "What is Kepler's 3rd Law?",
      expected_gold_nodes: ["kepler_law_3"],
      retrieved_candidates: [],
      first_hit_rank: 1,
      reciprocal_rank: 1.0,
      hits_at_1: true,
      hits_at_3: true,
      hits_at_10: true,
    },
    {
      query_id: "q2",
      query_text: "Which axiom proves momentum conservation?",
      expected_gold_nodes: ["axiom_momentum"],
      retrieved_candidates: [],
      first_hit_rank: 2,
      reciprocal_rank: 0.5,
      hits_at_1: false,
      hits_at_3: true,
      hits_at_10: true,
    },
    {
      query_id: "q3",
      query_text: "How does Newton define absolute space?",
      expected_gold_nodes: ["space_absolute"],
      retrieved_candidates: [],
      first_hit_rank: 4,
      reciprocal_rank: 0.25,
      hits_at_1: false,
      hits_at_3: false,
      hits_at_10: true,
    },
    {
      query_id: "q4",
      query_text: "What refutes solipsism?",
      expected_gold_nodes: ["other_minds"],
      retrieved_candidates: [],
      first_hit_rank: 20,
      reciprocal_rank: 0.05,
      hits_at_1: false,
      hits_at_3: false,
      hits_at_10: false,
    },
  ];

  const total = queries.length;
  assert.equal(total, 4);

  // MRR = (1.0 + 0.5 + 0.25 + 0.05) / 4 = 1.80 / 4 = 0.45
  const mrr = queries.reduce((acc, q) => acc + q.reciprocal_rank, 0) / total;
  assert.equal(mrr, 0.45);

  // Hits@1 = 1 / 4 = 25%
  const hits1 = queries.filter((q) => q.hits_at_1).length / total;
  assert.equal(hits1, 0.25);

  // Hits@3 = 2 / 4 = 50%
  const hits3 = queries.filter((q) => q.hits_at_3).length / total;
  assert.equal(hits3, 0.5);

  // Hits@10 = 3 / 4 = 75%
  const hits10 = queries.filter((q) => q.hits_at_10).length / total;
  assert.equal(hits10, 0.75);
});

test("noiseRobustness: Robustness Degradation Factor (RDF) and resilience classification", () => {
  const baselineF1 = 0.92;
  const worstCaseF1 = 0.81;

  // RDF = 1 - (worst_case / baseline)
  const rdf = Math.round((1.0 - worstCaseF1 / baselineF1) * 1000) / 1000;
  // 1 - 0.81 / 0.92 = 1 - 0.88043... = 0.11956... -> 0.120
  assert.ok(Math.abs(rdf - 0.12) < 0.005);

  // Resilience condition: RDF < 0.20 => resilient
  const isResilient = rdf < 0.20;
  assert.equal(isResilient, true);

  // Catastrophic noise degradation scenario
  const vulnerableWorstCase = 0.60;
  const vulnerableRDF = 1.0 - vulnerableWorstCase / baselineF1;
  // 1 - 0.60 / 0.92 = 0.3478
  assert.ok(vulnerableRDF >= 0.20);
});

test("noiseRobustness: Perturbation sweep series monotonically increases degradation", () => {
  const sweep: PerturbationSweepPoint[] = [
    { noise_level: 0.0, f1_score: 0.92, mcc_score: 0.95, poset_dag_valid: true, rdf_delta: 0.0 },
    { noise_level: 0.05, f1_score: 0.88, mcc_score: 0.91, poset_dag_valid: true, rdf_delta: 0.043 },
    { noise_level: 0.10, f1_score: 0.82, mcc_score: 0.84, poset_dag_valid: true, rdf_delta: 0.109 },
    { noise_level: 0.20, f1_score: 0.71, mcc_score: 0.70, poset_dag_valid: false, rdf_delta: 0.228 },
  ];

  // Increasing noise level strictly decreases F1 score
  for (let i = 1; i < sweep.length; i++) {
    assert.ok(sweep[i].f1_score < sweep[i - 1].f1_score);
    assert.ok(sweep[i].rdf_delta > sweep[i - 1].rdf_delta);
  }

  // Extreme noise level breaks poset DAG acyclicity
  assert.equal(sweep[0].poset_dag_valid, true);
  assert.equal(sweep[3].poset_dag_valid, false);
});

test("normalizeRobustnessPayload projects canonical RobustnessArtifact (schema_version=1)", () => {
  const artifact = {
    schema_version: 1,
    evaluation_id: "stress-abc123",
    sweeps: [
      {
        dataset_id: "stnb_cpm_pilot",
        perturbator_name: "typo_insertion",
        perturbator_fingerprint: "sha256:typo",
        truth_preserving: true,
        seed: 42,
        intensities: [0.0, 0.05, 0.1],
        clean_run_id: "stress-abc123-clean",
        clean_source_fingerprint: "sha256:clean",
        all_perturbed_fingerprints_distinct: true,
        aupc_by_metric: {
          strict_f1: 0.855,
          mcc: 0.72,
        },
        runs: [
          {
            intensity: 0.0,
            run_id: "stress-abc123-clean",
            source_fingerprint: "sha256:clean",
            text_mutated: false,
            fingerprint_changed_from_clean: false,
            report: { evaluation_id: "eval-0", dataset_id: "stnb_cpm_pilot", outcome: "pass" },
            rdf_points: [],
          },
          {
            intensity: 0.05,
            run_id: "stress-abc123-0.05",
            source_fingerprint: "sha256:p05",
            text_mutated: true,
            fingerprint_changed_from_clean: true,
            report: { evaluation_id: "eval-1", dataset_id: "stnb_cpm_pilot", outcome: "pass" },
            rdf_points: [
              {
                metric_name: "strict_f1",
                domain: "knowledge_graph",
                intensity: 0.05,
                higher_is_better: true,
                clean_value: 0.9,
                perturbed_value: 0.86,
                rdf: 0.044,
                raw_delta: -0.04,
                guard_reason: null,
              },
              {
                metric_name: "mcc",
                domain: "knowledge_graph",
                intensity: 0.05,
                higher_is_better: true,
                clean_value: 0.01,
                perturbed_value: 0.009,
                rdf: null,
                raw_delta: -0.001,
                guard_reason: "clean_baseline_near_zero",
              },
            ],
          },
          {
            intensity: 0.1,
            run_id: "stress-abc123-0.1",
            source_fingerprint: "sha256:p10",
            text_mutated: true,
            fingerprint_changed_from_clean: true,
            report: { evaluation_id: "eval-2", dataset_id: "stnb_cpm_pilot", outcome: "warning" },
            rdf_points: [
              {
                metric_name: "strict_f1",
                domain: "knowledge_graph",
                intensity: 0.1,
                higher_is_better: true,
                clean_value: 0.9,
                perturbed_value: 0.81,
                rdf: 0.1,
                raw_delta: -0.09,
                guard_reason: null,
              },
            ],
          },
        ],
      },
    ],
  };

  const view = normalizeRobustnessPayload(artifact);
  assert.ok(view);
  assert.equal(view.kind, "measured");
  assert.equal(view.evaluation_id, "stress-abc123");
  assert.deepEqual(view.available_metrics, ["strict_f1", "mcc"]);
  assert.equal(view.sweeps.length, 1);

  const sw = view.sweeps[0];
  assert.equal(sw.perturbator_name, "typo_insertion");
  assert.equal(sw.truth_preserving, true);
  assert.equal(sw.seed, 42);
  assert.equal(sw.all_perturbed_fingerprints_distinct, true);
  assert.equal(sw.aupc_by_metric.strict_f1, 0.855);

  const f1Pts = sw.points_by_metric.strict_f1;
  assert.equal(f1Pts.length, 3);
  assert.equal(f1Pts[0].intensity, 0.0);
  assert.equal(f1Pts[0].perturbed_value, 0.9);
  assert.equal(f1Pts[1].rdf, 0.044);
  assert.equal(f1Pts[2].raw_delta, -0.09);

  const mccPts = sw.points_by_metric.mcc;
  assert.equal(mccPts[1].rdf, null);
  assert.equal(mccPts[1].guard_reason, "clean_baseline_near_zero");
});

test("normalizeRobustnessPayload tags historical NoiseRobustnessReportDetail as legacy_demo", () => {
  const legacy = {
    evaluation_id: "demo-1",
    run_id: "run-demo",
    overall_rdf: 0.12,
    is_resilient: true,
    baseline_f1: 0.9,
    worst_case_f1: 0.79,
    breakdown_by_perturbation: {
      typo_insertion: [
        { noise_level: 0.0, f1_score: 0.9, mcc_score: 0.9, poset_dag_valid: true, rdf_delta: 0.0 },
        { noise_level: 0.1, f1_score: 0.79, mcc_score: 0.8, poset_dag_valid: true, rdf_delta: 0.12 },
      ],
    },
    chart_series: {},
  };

  const view = normalizeRobustnessPayload(legacy);
  assert.ok(view);
  assert.equal(view.kind, "legacy_demo");
  assert.deepEqual(view.available_metrics, ["f1_score"]);
  assert.equal(view.sweeps[0].points_by_metric.f1_score.length, 2);
});

test("parseApiProblem detects 404 not-found and 501 worker-extra-required", () => {
  const p404 = parseApiProblem({
    status: 404,
    type: "robustness-report-not-found",
    detail: "No saved robustness report exists.",
  });
  assert.equal(p404.isNotFound, true);
  assert.equal(p404.isWorkerUnavailable, false);

  const p501 = parseApiProblem({
    status: 501,
    type: "worker-extra-required",
    detail: "Install episteme-studio[worker] to run sweeps.",
  });
  assert.equal(p501.isWorkerUnavailable, true);
  assert.equal(p501.isNotFound, false);

  assert.deepEqual(parseSourcePaths(" /a/b.txt , /c/d.txt \n "), ["/a/b.txt", "/c/d.txt"]);
  assert.deepEqual(parseNoiseLevels("0.2, 0.0, 0.05, 0.1, 0.05"), [0, 0.05, 0.1, 0.2]);
});
