import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { BenchmarkDescriptor } from "../../../../api/types";
import {
  filterBenchmarks,
  getAvailabilityDiagnostics,
  getCompanionRequirement,
  getTierLabel,
} from "../benchmarkTaxonomy.ts";

const SAMPLE_BENCHMARKS: BenchmarkDescriptor[] = [
  {
    id: "stnb_cpm_pilot",
    name: "STNB Classical Particle Mechanics",
    description: "Structuralist physics benchmark",
    task_type: "structuralist",
    tier: "tier3_stnb",
    gold_standard_path: "datasets/stnb_cpm_pilot.jsonld",
    available: true,
    domain: "Classical Mechanics",
  },
  {
    id: "sample_graphqa",
    name: "Sample GraphQA",
    description: "Tier 2 counterfactual Graph-QA",
    task_type: "graph_qa",
    dataset_type: "graph_qa",
    tier: "tier2_graph_qa",
    gold_standard_path: "datasets/sample.graphqa.json",
    available: true,
    graph_qa_details: {
      dataset_id: "sample",
      corpus_regime: "counterfactual",
      upper_bound_kind: "gold_passages",
      has_canonical_closed_book_mask: true,
      canonical_closed_book_mask_size: 12,
      canonical_mask_reader_fingerprint: "reader-fp",
      item_count: 12,
    },
  },
  {
    id: "scifact_missing_corpus",
    name: "SciFact Claim Verification",
    description: "Paired claim verification",
    task_type: "claim_verification",
    dataset_type: "scifact",
    tier: "tier1_external",
    gold_standard_path: "datasets/scifact/claims.jsonl",
    available: false,
    splits: {
      gold: {
        name: "gold",
        path: "datasets/scifact/claims.jsonl",
        format: "jsonl",
        size_bytes: 1024,
      },
    },
  },
];

describe("benchmarkTaxonomy", () => {
  it("maps Suite 15 tiers and companion requirements", () => {
    assert.equal(getTierLabel("tier1_external"), "Tier 1 · External");
    assert.equal(getTierLabel("tier2_graph_qa"), "Tier 2 · Graph-QA");
    assert.equal(getTierLabel("tier3_stnb"), "Tier 3 · STNB");
    assert.equal(getTierLabel(null), "Unassigned");

    assert.equal(getCompanionRequirement("scifact")?.splitName, "corpus");
    assert.equal(getCompanionRequirement("redocred")?.splitName, "rel_info");
    assert.equal(getCompanionRequirement("text2kgbench")?.splitName, "ontology");
    assert.equal(getCompanionRequirement("abstrct")?.splitName, "text");
    assert.equal(getCompanionRequirement("arg_microtexts"), null);
  });

  it("reports missing companion diagnostics accurately", () => {
    const ok = getAvailabilityDiagnostics(SAMPLE_BENCHMARKS[0]);
    assert.equal(ok.available, true);
    assert.equal(ok.label, "Available");

    const missing = getAvailabilityDiagnostics(SAMPLE_BENCHMARKS[2]);
    assert.equal(missing.available, false);
    assert.equal(missing.label, "Missing Resource");
    assert.equal(missing.missingHint, "Missing corpus");
  });

  it("filters benchmarks by Suite 15 tier and Graph-QA regime search", () => {
    const tier2 = filterBenchmarks(SAMPLE_BENCHMARKS, {
      tierFilter: "tier2_graph_qa",
      taskFilter: "all",
      searchQuery: "",
    });
    assert.deepEqual(
      tier2.map((b) => b.id),
      ["sample_graphqa"]
    );

    const byRegime = filterBenchmarks(SAMPLE_BENCHMARKS, {
      tierFilter: "all",
      taskFilter: "all",
      searchQuery: "counterfactual",
    });
    assert.deepEqual(
      byRegime.map((b) => b.id),
      ["sample_graphqa"]
    );
  });
});
