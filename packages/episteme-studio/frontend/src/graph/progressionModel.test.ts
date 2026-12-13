import test from "node:test";
import assert from "node:assert/strict";
import type { GraphView, RunDetail, StudioEdge, StudioNode } from "../api/types.ts";
import {
  buildIterationSnapshots,
  buildStageSnapshots,
  classifyEpistemicStatus,
  isStaticRun,
} from "./progressionModel.ts";

function makeNode(overrides: Partial<StudioNode> & { id: string; layer: 1 | 2 | 3 }): StudioNode {
  return {
    type: overrides.layer === 1 ? "Chunk" : overrides.layer === 2 ? "Concept" : "Claim",
    label: overrides.id,
    resolved: true,
    synthetic: false,
    props: {},
    ...overrides,
  };
}

function makeEdge(
  overrides: Partial<StudioEdge> & { id: string; source: string; target: string; layer: 1 | 2 | 3 },
): StudioEdge {
  return {
    target_kind: "node",
    type: overrides.layer === 1 ? "CONTAINS" : overrides.layer === 2 ? "RELATES_TO" : "SUPPORTS",
    props: {},
    ...overrides,
  };
}

function makeRunDetail(overrides: Partial<RunDetail> = {}): RunDetail {
  return {
    run_id: "run-test-1",
    status: "completed",
    created_at: "2026-09-01T10:00:00Z",
    duration_seconds: 120,
    pipeline_version: "0.1.0",
    input_sources: ["paper.pdf"],
    models: { llm_model: "test" },
    artifact_count: 20,
    size_bytes: 1024,
    tags: [],
    phase_records: [
      { phase_name: "Phase 1: Data Foundation", phase_ordinal: 1, status: "completed", artifact_count: 4, duration_seconds: 5 },
      { phase_name: "Phase 2: Entity Discovery", phase_ordinal: 2, status: "completed", artifact_count: 6, duration_seconds: 25 },
      { phase_name: "Phase 4: Argument Mining", phase_ordinal: 6, status: "completed", artifact_count: 10, duration_seconds: 45 },
    ],
    artifact_counts_by_kind: {},
    graph_schema: {},
    config_snapshot: {},
    fingerprints: {},
    unresolved_count: 0,
    ...overrides,
  };
}

function makeGraph(nodes: StudioNode[], edges: StudioEdge[] = []): GraphView {
  return {
    source: "artifacts",
    graph_version: "v1",
    schema_version: "v1",
    truncated: false,
    dropped_count: 0,
    unmapped_predicates: {},
    unresolved_count: 0,
    layer_counts: {},
    nodes,
    edges,
  };
}

test("isStaticRun detects null, single-phase, and 0ms Cypher imports", () => {
  assert.equal(isStaticRun(null), true);
  assert.equal(isStaticRun(makeRunDetail({ duration_seconds: 0 })), true);
  assert.equal(
    isStaticRun(
      makeRunDetail({
        phase_records: [
          { phase_name: "Import", phase_ordinal: 1, status: "completed", artifact_count: 10, duration_seconds: 0 },
        ],
      }),
    ),
    true,
  );
  assert.equal(
    isStaticRun(
      makeRunDetail({
        phase_records: [
          { phase_name: "Phase 1", phase_ordinal: 1, status: "completed", artifact_count: 5, duration_seconds: 0 },
          { phase_name: "Phase 2", phase_ordinal: 2, status: "completed", artifact_count: 5, duration_seconds: 0 },
        ],
      }),
    ),
    true,
  );
  assert.equal(isStaticRun(makeRunDetail()), false);
});

test("buildStageSnapshots builds cumulative P1 -> P8 snapshots and hides on static runs", () => {
  const graph = makeGraph(
    [
      makeNode({ id: "c1", layer: 1, type: "Chunk" }),
      makeNode({ id: "e1", layer: 2, type: "Concept" }),
      makeNode({ id: "e2", layer: 2, type: "Concept", synthetic: true }),
      makeNode({ id: "a1", layer: 3, type: "Claim", qbaf_tau: 0.7 }),
      makeNode({ id: "t1", layer: 3, type: "TheoryNet" }),
    ],
    [
      makeEdge({ id: "ed1", source: "e1", target: "e2", layer: 2, type: "RELATES_TO" }),
      makeEdge({ id: "ed2", source: "a1", target: "t1", layer: 3, type: "REDUCES_TO" }),
    ],
  );

  // Static run -> empty
  assert.deepEqual(buildStageSnapshots(graph, makeRunDetail({ duration_seconds: 0 })), []);

  // Multi-phase run -> cumulative progression
  const stages = buildStageSnapshots(graph, makeRunDetail());
  assert.ok(stages.length >= 4);
  assert.equal(stages[0].shortLabel, "L1·P1");
  assert.equal(stages[0].cumulativeNodes, 1);
  assert.equal(stages[0].cumulativeEdges, 0);

  const last = stages[stages.length - 1];
  assert.equal(last.cumulativeNodes, 5);
  assert.equal(last.cumulativeEdges, 2);
  assert.equal(last.includedNodeIds.size, 5);
  assert.equal(last.includedEdgeIds.size, 2);

  // Respects layerVisibility (e.g. showL1: false omits L1·P1)
  const noL1Stages = buildStageSnapshots(graph, makeRunDetail(), {
    showL1: false,
    showL2: true,
    showL3: true,
  });
  assert.equal(noL1Stages.some((s) => s.ordinal === 1), false);
});

test("buildStageSnapshots subdivides chunk-grounded phases by chunk_index reading order", () => {
  const graph = makeGraph(
    [
      makeNode({ id: "c1", layer: 1, type: "Chunk", props: { chunk_index: 1 } }),
      makeNode({ id: "c2", layer: 1, type: "Chunk", props: { chunk_index: 2 } }),
      makeNode({ id: "e1", layer: 2, type: "Concept", props: { source_chunk_ids: ["c1"] } }),
      makeNode({ id: "e2", layer: 2, type: "Concept", props: { source_chunk_ids: ["c2"] } }),
      makeNode({ id: "a1", layer: 3, type: "Claim", props: { source_chunk_id: "c1" } }),
      makeNode({ id: "a2", layer: 3, type: "Claim", props: { source_chunk_id: "c2" } }),
    ],
    [
      makeEdge({ id: "r1", source: "e1", target: "e2", layer: 2, type: "RELATES_TO", props: { source_chunk_id: "c2" } }),
    ],
  );

  const stages = buildStageSnapshots(graph, makeRunDetail(), {
    showL1: false,
    showL2: true,
    showL3: true,
  });

  // P2 should be split into c1 and c2, and P4 should be split into c1 and c2
  assert.deepEqual(
    stages.map((s) => s.shortLabel),
    ["L2·P2·c1", "L2·P2·c2", "L3·P4·c1", "L3·P4·c2"],
  );
  assert.equal(stages[0].cumulativeNodes, 1);
  assert.equal(stages[1].cumulativeNodes, 2);
  assert.equal(stages[1].cumulativeEdges, 1);
  assert.equal(stages[3].cumulativeNodes, 4);
});

test("buildIterationSnapshots computes D-QBAF convergence and status transitions", () => {
  const graph = makeGraph(
    [
      makeNode({ id: "a1", layer: 3, type: "Claim", qbaf_tau: 0.55 }),
      makeNode({ id: "a2", layer: 3, type: "Claim", qbaf_tau: 0.85 }),
      makeNode({ id: "a3", layer: 3, type: "Claim", qbaf_tau: 0.5 }),
    ],
    [
      makeEdge({ id: "sup1", source: "a2", target: "a1", layer: 3, type: "SUPPORTS", polarity: 1, weight: 0.9 }),
      makeEdge({ id: "att1", source: "a2", target: "a3", layer: 3, type: "ATTACKS", polarity: -1, weight: 0.9 }),
    ],
  );

  const iters = buildIterationSnapshots(graph, makeRunDetail());
  assert.ok(iters.length >= 2);
  assert.equal(iters[0].iteration, 0);
  assert.equal(iters[0].statuses.a1, "Undecided");
  assert.equal(iters[0].statuses.a3, "Undecided");

  const finalIter = iters[iters.length - 1];
  assert.ok(finalIter.strengths.a1 > 0.65);
  assert.equal(finalIter.statuses.a1, "Accepted");
  assert.ok(finalIter.strengths.a3 < 0.35);
  assert.equal(finalIter.statuses.a3, "Rejected");
  assert.equal(classifyEpistemicStatus(0.7), "Accepted");
  assert.equal(classifyEpistemicStatus(0.2), "Rejected");
  assert.equal(classifyEpistemicStatus(0.5), "Undecided");
});

test("buildIterationSnapshots reads explicit recorded qbaf_trajectory when present", () => {
  const graph = makeGraph([
    makeNode({
      id: "n1",
      layer: 3,
      type: "Claim",
      props: { qbaf_trajectory: [0.4, 0.58, 0.72] },
    }),
    makeNode({
      id: "n2",
      layer: 3,
      type: "Claim",
      props: { qbaf_trajectory: [0.5, 0.32, 0.25] },
    }),
  ]);

  const iters = buildIterationSnapshots(graph, makeRunDetail());
  assert.equal(iters.length, 3);
  assert.equal(iters[0].statuses.n1, "Undecided");
  assert.equal(iters[2].statuses.n1, "Accepted");
  assert.equal(iters[2].statuses.n2, "Rejected");
});
