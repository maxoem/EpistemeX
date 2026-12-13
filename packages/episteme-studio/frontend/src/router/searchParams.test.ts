import test from "node:test";
import assert from "node:assert/strict";
import {
  formatChunkHash,
  getShellForTab,
  parseChunkHash,
  parseDocSearch,
  parseEvalSearch,
  parseExecuteDiffSearch,
  parseGraphSearch,
  parseOntologySearch,
  parseReviewSearch,
  parseRunSearchParams,
  parseSearchPageParams,
  parseSettingsSearch,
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

test("parseDocSearch validates chunk and quote parameters", () => {
  assert.deepEqual(parseDocSearch({ chunk: " c_1 ", quote: " hello " }), {
    chunk: "c_1",
    quote: "hello",
  });
  assert.deepEqual(parseDocSearch({ chunk: "  ", quote: 123 }), {});
});

test("parseSearchPageParams and parseRunSearchParams validate query fields", () => {
  assert.deepEqual(
    parseSearchPageParams({ q: "  expectancy ", runId: "run_1", layers: "1,2" }),
    { q: "expectancy", runId: "run_1", layers: "1,2" },
  );
  assert.deepEqual(parseSearchPageParams({ q: "   " }), {});
  assert.deepEqual(parseRunSearchParams({ q: " claim ", layer: "3" }), {
    q: "claim",
    layer: "3",
  });
});

test("parseReviewSearch accepts valid queue and item filters", () => {
  assert.deepEqual(
    parseReviewSearch({ queue: " conformal_borderline ", item: " it_42 " }),
    { queue: "conformal_borderline", item: "it_42" },
  );
  assert.deepEqual(parseReviewSearch({ queue: "unknown_queue" }), {});
  assert.deepEqual(parseReviewSearch({}), {});
});

test("parseExecuteDiffSearch, parseEvalSearch, parseOntologySearch, and parseSettingsSearch validate Lab query params", () => {
  assert.deepEqual(parseExecuteDiffSearch({ a: " r1 ", b: " r2 " }), {
    a: "r1",
    b: "r2",
  });
  assert.deepEqual(
    parseEvalSearch({ mode: "inspector", tab: "calibration" }),
    { mode: "inspector", tab: "calibration" },
  );
  assert.deepEqual(parseEvalSearch({ mode: "invalid", tab: "nope" }), {});
  assert.deepEqual(
    parseOntologySearch({ view: "table", section: "unmapped" }),
    { view: "table", section: "unmapped" },
  );
  assert.deepEqual(parseSettingsSearch({ tab: "workbench" }), { tab: "workbench" });
  assert.deepEqual(parseSettingsSearch({ tab: "graph" }), { tab: "graph" });
  assert.deepEqual(parseSettingsSearch({ tab: "governance" }), { tab: "governance" });
  assert.deepEqual(parseSettingsSearch({ tab: "cypher" }), { tab: "cypher" });
  assert.deepEqual(parseSettingsSearch({ tab: "unknown" }), {});
});

test("chunk hash codec round-trips chunk IDs with special characters", () => {
  const hash = formatChunkHash("doc:1#p2");
  assert.equal(hash, "chunk-doc%3A1%23p2");
  assert.equal(parseChunkHash(`#${hash}`), "doc:1#p2");
  assert.equal(parseChunkHash(hash), "doc:1#p2");
  assert.equal(parseChunkHash("#other-anchor"), null);
  assert.equal(parseChunkHash(""), null);
});

test("tabToPath, pathToTab, and getShellForTab map all Two-Shell Studio routes deterministically", () => {
  assert.equal(tabToPath("runs", { runId: "run 1" }), "/runs/run%201");
  assert.equal(tabToPath("graph", { runId: "r1" }), "/runs/r1/graph");
  assert.equal(tabToPath("docs", { runId: "r1", docId: "d1" }), "/runs/r1/docs/d1");
  assert.equal(tabToPath("review", { runId: "r1" }), "/runs/r1/review");
  assert.equal(tabToPath("search", { runId: "r1" }), "/runs/r1/search");
  assert.equal(tabToPath("search"), "/search");
  assert.equal(tabToPath("ontology"), "/ontology");
  assert.equal(tabToPath("evaluation", { reportId: "rep1" }), "/eval/rep1");
  assert.equal(tabToPath("config"), "/execute");
  assert.equal(tabToPath("settings"), "/settings");

  assert.equal(pathToTab("/"), "runs");
  assert.equal(pathToTab("/runs/r1"), "runs");
  assert.equal(pathToTab("/runs/r1/graph"), "graph");
  assert.equal(pathToTab("/runs/r1/docs"), "docs");
  assert.equal(pathToTab("/runs/r1/docs/d1"), "docs");
  assert.equal(pathToTab("/runs/r1/review"), "review");
  assert.equal(pathToTab("/runs/r1/search"), "search");
  assert.equal(pathToTab("/ontology"), "ontology");
  assert.equal(pathToTab("/search"), "search");
  assert.equal(pathToTab("/eval/rep1/adjudicate"), "evaluation");
  assert.equal(pathToTab("/execute"), "config");
  assert.equal(pathToTab("/execute/diff"), "config");
  assert.equal(pathToTab("/settings"), "settings");

  assert.equal(getShellForTab("runs"), "run");
  assert.equal(getShellForTab("graph"), "run");
  assert.equal(getShellForTab("docs"), "run");
  assert.equal(getShellForTab("review"), "run");
  assert.equal(getShellForTab("search"), "run");
  assert.equal(getShellForTab("config"), "lab");
  assert.equal(getShellForTab("evaluation"), "lab");
  assert.equal(getShellForTab("ontology"), "lab");
  assert.equal(getShellForTab("settings"), "lab");
});
