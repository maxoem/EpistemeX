import assert from "node:assert/strict";
import test from "node:test";
import {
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

test("extractSuite15Slices parses Role-View metrics, cluster bootstrap CIs, and (K+2)x(K+2) matrices", () => {
  const contractReport = {
    slices: [
      {
        slice_id: "kg-strict",
        domain: "knowledge_graph",
        role_view: "strict_relations",
        metrics: [
          {
            name: "strict_f1",
            domain: "knowledge_graph",
            value: 0.84,
            unit: "ratio",
            sample_size: 12,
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
            task_name: "Relation Classification",
            labels: ["SUPPORTS", "ATTACKS"],
            conditioned_matrix: [
              [8, 1],
              [2, 7],
            ],
            unconditioned_matrix: [
              [8, 1, 1, 0],
              [2, 7, 0, 1],
              [0, 0, 0, 0],
              [0, 0, 0, 0],
            ],
            mcc: 0.67,
            cohen_kappa: 0.66,
          },
        ],
      },
    ],
  };

  const slices = extractSuite15Slices(contractReport);
  assert.equal(slices.length, 1);
  assert.equal(slices[0].metrics[0].low_power, true);
  assert.equal(slices[0].metrics[0].ci?.method, "cluster_bootstrap");
  assert.equal(slices[0].confusion_matrices[0].unconditioned_matrix.length, 4);
  assert.equal(slices[0].confusion_matrices[0].mcc, 0.67);
});

test("extractGraphQALift computes 5-condition reasoning lift summary", () => {
  const slices = extractSuite15Slices({
    slices: [
      {
        domain: "extrinsic_retrieval",
        role_view: "graph_qa",
        metrics: [
          { name: "b_ctx", value: 4096 },
          { name: "cond_closed_book", value: 0.32 },
          { name: "cond_flat_rag", value: 0.51 },
          { name: "cond_l2_kg", value: 0.63 },
          { name: "cond_theory_net", value: 0.78 },
          { name: "cond_oracle_gold", value: 0.84 },
          { name: "delta_mem", value: 0.19 },
          { name: "delta_rag", value: 0.27 },
          { name: "delta_l3_l2", value: 0.15 },
          { name: "delta_extract_loss", value: 0.06 },
          { name: "s_con", value: 0.91 },
        ],
      },
    ],
  });

  const lift = extractGraphQALift(slices);
  assert.ok(lift);
  assert.equal(lift.token_budget, 4096);
  assert.equal(lift.conditions.length, 5);
  assert.equal(lift.delta_rag, 0.27);
  assert.equal(lift.s_con, 0.91);
});
