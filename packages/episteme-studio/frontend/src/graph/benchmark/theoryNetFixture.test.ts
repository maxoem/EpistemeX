import test from "node:test";
import assert from "node:assert/strict";
import {generateTheoryNetBenchmarkFixture} from "./theoryNetFixture.ts";

test("generateTheoryNetBenchmarkFixture produces deterministic 2500-node / 6000-edge TheoryNet graph", () => {
  const a = generateTheoryNetBenchmarkFixture(20261213);
  const b = generateTheoryNetBenchmarkFixture(20261213);

  assert.equal(a.stats.nodeCount, 2500);
  assert.equal(a.stats.edgeCount, 6000);
  assert.equal(a.graphView.nodes.length, 2500);
  assert.equal(a.graphView.edges.length, 6000);

  assert.equal(a.stats.layerCounts[1], 500);
  assert.equal(a.stats.layerCounts[2], 1350);
  assert.equal(a.stats.layerCounts[3], 650);
  assert.equal(a.stats.reifiedUndercutCount, 120);
  assert.equal(a.stats.clusterCount, 20);
  assert.ok(a.stats.dashedEdgeCount > 500, "Expected substantial dashed edges for attack/unmapped/diff semantics");
  assert.ok(a.stats.parallelEdgeCount >= 400, "Expected parallel/reciprocal multigraph edges");

  assert.deepEqual(a.stats, b.stats);
  assert.equal(a.graphView.nodes[0].id, b.graphView.nodes[0].id);
  assert.equal(a.graphView.edges[5999].id, b.graphView.edges[5999].id);
});
