import test from "node:test";
import assert from "node:assert/strict";
import type { SchemaConfig } from "../../api/types.ts";
import {
  computeSchemaSummary,
  countAliasesByCanonical,
  deriveQuickMapTargets,
} from "./ontologyHelpers.ts";

const SAMPLE_SCHEMA: SchemaConfig = {
  version: "v2.1",
  node_types: ["Concept", "Method"],
  relation_types: ["USES", "RELATED_TO"],
  node_definitions: { Concept: "Abstract idea" },
  relation_definitions: { USES: "Applies method" },
  component_types: ["Claim", "Evidence"],
  argument_relation_types: ["JUSTIFIES", "REFUTES"],
  component_definitions: { Claim: "", Evidence: "Empirical observation" },
  argument_relation_definitions: { JUSTIFIES: "Supports claim", REFUTES: "" },
  relation_polarities: {
    JUSTIFIES: 1,
    RELATED_TO: 0,
    REFUTES: -1,
  },
  component_partitions: { Claim: "A", Evidence: "B" },
  symmetric_relations: ["RELATED_TO"],
  functional_relations: ["USES"],
  inverse_relations: {},
};

test("deriveQuickMapTargets extracts +1, 0, -1 targets from SchemaConfig", () => {
  const targets = deriveQuickMapTargets(SAMPLE_SCHEMA);
  assert.deepEqual(targets, [
    { canonical: "JUSTIFIES", polarity: 1, label: "+1 JUSTIFIES" },
    { canonical: "RELATED_TO", polarity: 0, label: "0 RELATED_TO" },
    { canonical: "REFUTES", polarity: -1, label: "-1 REFUTES" },
  ]);
});

test("countAliasesByCanonical counts aliases per canonical relation", () => {
  const counts = countAliasesByCanonical({
    bolsters: { polarity: 1, canonical: "JUSTIFIES" },
    corroborates: { polarity: 1, canonical: "JUSTIFIES" },
    contradicts: { polarity: -1, canonical: "REFUTES" },
    orphan_num: 1,
  });
  assert.deepEqual(counts, {
    JUSTIFIES: 2,
    REFUTES: 1,
  });
});

test("computeSchemaSummary computes accurate counts and missing definitions", () => {
  const summary = computeSchemaSummary(
    SAMPLE_SCHEMA,
    { bolsters: { polarity: 1, canonical: "JUSTIFIES" } },
    3,
  );
  assert.deepEqual(summary, {
    nodeCount: 2,
    componentCount: 2,
    relationCount: 2,
    argRelationCount: 2,
    missingDefinitionsCount: 4, // Method, RELATED_TO, Claim, REFUTES
    mappedAliasesCount: 1,
    pendingUnmappedCount: 3,
    version: "v2.1",
  });
});
