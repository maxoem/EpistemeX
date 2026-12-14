import test from "node:test";
import assert from "node:assert/strict";
import {
  formatLayerBadge,
  resolveSearchHitAction,
  SEARCH_DEBOUNCE_MS,
  splitSnippetHighlights,
} from "./omnibarSearch.ts";
import {
  findChunkById,
  formatChunkOffsetLabel,
  groupBacklinksByLayer,
  sortDocumentChunks,
} from "../panels/docViewerUtils.ts";
import type { DocumentDetail, SearchHit } from "../api/types.ts";

test("omnibarSearch formats layer badges and parses <mark> snippets safely", () => {
  assert.equal(SEARCH_DEBOUNCE_MS, 200);
  assert.equal(formatLayerBadge(3).shortLabel, "L3");
  assert.equal(formatLayerBadge(2).shortLabel, "L2");
  assert.equal(formatLayerBadge(1).shortLabel, "L1");
  assert.equal(formatLayerBadge(0).shortLabel, "RUN");

  const segments = splitSnippetHighlights(
    "Popper argues <mark>falsifiability</mark> separates <mark>science</mark>.",
  );
  assert.deepEqual(segments, [
    { text: "Popper argues ", highlighted: false },
    { text: "falsifiability", highlighted: true },
    { text: " separates ", highlighted: false },
    { text: "science", highlighted: true },
    { text: ".", highlighted: false },
  ]);
});

test("omnibarSearch maps L1, L2/L3, and Run SearchHits to the right target", () => {
  const l1Hit: SearchHit = {
    id: "chunk-9",
    run_id: "run-abc",
    layer: 1,
    kind: "chunk",
    title: "Logic of Scientific Discovery",
    snippet: "<mark>falsifiability</mark>",
    score: 0.92,
    doc_id: "doc-1",
    chunk_id: "chunk-9",
    match_type: "bm25",
  };
  assert.deepEqual(resolveSearchHitAction(l1Hit), {
    kind: "l1_chunk",
    runId: "run-abc",
    docId: "doc-1",
    chunkId: "chunk-9",
  });

  const l3Hit: SearchHit = {
    id: "atom-4",
    run_id: "run-abc",
    layer: 3,
    kind: "theory_atom",
    title: "Demarcation Criterion",
    snippet: "Demarcation Criterion",
    score: 1.0,
    match_type: "exact",
  };
  assert.deepEqual(resolveSearchHitAction(l3Hit), {
    kind: "node",
    runId: "run-abc",
    nodeId: "atom-4",
    layer: 3,
  });
});

test("docViewerUtils sorts chunks, formats offsets, and groups L2/L3 backlinks", () => {
  const doc: DocumentDetail = {
    doc_id: "doc-1",
    title: "Paper",
    format: "markdown",
    chunk_count: 2,
    l2_count: 1,
    l3_count: 1,
    chunks: [
      {
        chunk_id: "c2",
        chunk_index: 2,
        text: "Second chunk",
        start_char: 100,
        end_char: 200,
        page: 4,
        backlinks: [
          {
            target_id: "ent-1",
            layer: 2,
            target_type: "Concept",
            label: "Falsification",
            start_char: 0,
            end_char: 6,
            decision_tier: "system_1",
          },
          {
            target_id: "atom-1",
            layer: 3,
            target_type: "Claim",
            label: "Universal statements cannot be verified",
            decision_tier: "system_2",
          },
        ],
      },
      {
        chunk_id: "c1",
        chunk_index: 0,
        text: "First chunk",
        start_char: 0,
        end_char: 99,
      },
    ],
  };

  const sorted = sortDocumentChunks(doc.chunks);
  assert.deepEqual(
    sorted.map((c) => c.chunk_id),
    ["c1", "c2"],
  );
  assert.equal(formatChunkOffsetLabel(sorted[1]), "p. 4 · 100..200");

  const grouped = groupBacklinksByLayer(sorted[1].backlinks);
  assert.equal(grouped.l2.length, 1);
  assert.equal(grouped.l3.length, 1);
  assert.equal(grouped.l2[0].target_id, "ent-1");
  assert.equal(grouped.l3[0].target_id, "atom-1");
  assert.equal(findChunkById(doc, "c2")?.chunk_index, 2);
});
