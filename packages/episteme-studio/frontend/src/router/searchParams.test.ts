import test from "node:test";
import assert from "node:assert/strict";
import {
  formatChunkHash,
  parseChunkHash,
  parseGraphSearch,
  parseReviewSearch,
  parseSearchPageParams,
  pathToTab,
  serializeGraphSearch,
  tabToPath,
} from "./searchParams.ts";

test("parseGraphSearch strips empty values and preserves typed query fields", () => {
  const parsed = parseGraphSearch({
    node: " n_123 ",
    edge: "",
    layer: "2",
    overlay: "b_consistency",
    worldview: "grounded",
    diff: "run_a..run_b",
    t: "4",
    ignored: 42,
  });

  assert.deepEqual(parsed, {
    node: "n_123",
    layer: "2",
    overlay: "b_consistency",
    worldview: "grounded",
    diff: "run_a..run_b",
    t: "4",
  });
});

test("serializeGraphSearch omits undefined and empty string fields", () => {
  const serialized = serializeGraphSearch({
    node: "entity_1",
    edge: undefined,
    overlay: "  ",
    worldview: "preferred",
  });
  assert.deepEqual(serialized, {
    node: "entity_1",
    worldview: "preferred",
  });
});

test("parseSearchPageParams validates q, runId, and layers", () => {
  assert.deepEqual(
    parseSearchPageParams({ q: "  expectancy ", runId: "run_1", layers: "1,2" }),
    { q: "expectancy", runId: "run_1", layers: "1,2" },
  );
  assert.deepEqual(parseSearchPageParams({ q: "   " }), {});
});

test("parseReviewSearch accepts valid review queue filters and ignores unknown values", () => {
  assert.deepEqual(
    parseReviewSearch({ queue: " conformal_borderline " }),
    { queue: "conformal_borderline" },
  );
  assert.deepEqual(parseReviewSearch({ queue: "unknown_queue" }), {});
  assert.deepEqual(parseReviewSearch({}), {});
});

test("chunk hash codec round-trips chunk IDs with special characters", () => {
  const hash = formatChunkHash("doc:1#p2");
  assert.equal(hash, "chunk-doc%3A1%23p2");
  assert.equal(parseChunkHash(`#${hash}`), "doc:1#p2");
  assert.equal(parseChunkHash(hash), "doc:1#p2");
  assert.equal(parseChunkHash("#other-anchor"), null);
  assert.equal(parseChunkHash(""), null);
});

test("tabToPath and pathToTab map all Studio routes deterministically", () => {
  assert.equal(tabToPath("runs", { runId: "run 1" }), "/runs/run%201");
  assert.equal(tabToPath("graph", { runId: "r1" }), "/runs/r1/graph");
  assert.equal(tabToPath("docs", { runId: "r1", docId: "d1" }), "/runs/r1/docs/d1");
  assert.equal(tabToPath("ontology"), "/ontology");
  assert.equal(tabToPath("search"), "/search");
  assert.equal(tabToPath("cypher"), "/cypher");
  assert.equal(tabToPath("evaluation", { reportId: "rep1" }), "/evaluation/rep1");
  assert.equal(tabToPath("config"), "/execution");
  assert.equal(tabToPath("engine"), "/engine");

  assert.equal(pathToTab("/"), "runs");
  assert.equal(pathToTab("/runs/r1"), "runs");
  assert.equal(pathToTab("/runs/r1/graph"), "graph");
  assert.equal(pathToTab("/runs/r1/docs"), "docs");
  assert.equal(pathToTab("/runs/r1/docs/d1"), "docs");
  assert.equal(pathToTab("/ontology"), "ontology");
  assert.equal(pathToTab("/search"), "search");
  assert.equal(pathToTab("/cypher"), "cypher");
  assert.equal(pathToTab("/evaluation/rep1/adjudicate"), "evaluation");
  assert.equal(pathToTab("/execution"), "config");
  assert.equal(pathToTab("/engine"), "engine");
});
