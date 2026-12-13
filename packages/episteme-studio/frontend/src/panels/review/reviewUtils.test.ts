import assert from "node:assert/strict";
import test from "node:test";
import type { ReviewQueueItem, ReviewStagingState } from "../../api/types.ts";
import {
  countStagingDeltas,
  formatBduSummary,
  getPrimaryAcceptAction,
  getRejectAction,
  resolveTriageKeyAction,
  REVIEW_QUEUE_ORDER,
} from "./reviewUtils.ts";

const makeItem = (
  id: string,
  queue: ReviewQueueItem["queue"],
): ReviewQueueItem => ({
  item_id: id,
  run_id: "run-1",
  queue,
  status: "open",
  title: `Item ${id}`,
  rationale: "Test rationale",
  impact_score: 0.8,
  is_t0_root: false,
  conformal_set: [],
  node_ids: ["n1", "n2"],
  candidate_actions: [],
  evidence: [],
});

test("REVIEW_QUEUE_ORDER exposes All plus all 6 epistemic queues", () => {
  assert.equal(REVIEW_QUEUE_ORDER.length, 7);
  assert.ok(REVIEW_QUEUE_ORDER.includes("conformal_borderline"));
  assert.ok(REVIEW_QUEUE_ORDER.includes("dialectical_conflict"));
  assert.ok(REVIEW_QUEUE_ORDER.includes("entity_resolution"));
  assert.ok(REVIEW_QUEUE_ORDER.includes("unmapped_predicates"));
  assert.ok(REVIEW_QUEUE_ORDER.includes("argument_harvesting"));
  assert.ok(REVIEW_QUEUE_ORDER.includes("eval_adjudication"));
});

test("CARD_ACTIONS keyboard triage maps A/R/S/Z deterministically", () => {
  const items = [
    makeItem("1", "dialectical_conflict"),
    makeItem("2", "entity_resolution"),
    makeItem("3", "eval_adjudication"),
  ];

  assert.equal(getPrimaryAcceptAction(items[0]), "mark_paradigm_tension");
  assert.equal(getRejectAction(items[0]), "retire_spurious");
  assert.equal(getPrimaryAcceptAction(items[2]), null);

  const acceptStep = resolveTriageKeyAction("a", items, 0);
  assert.equal(acceptStep.action, "mark_paradigm_tension");
  assert.equal(acceptStep.nextIndex, 1);

  const rejectStep = resolveTriageKeyAction("r", items, 1);
  assert.equal(rejectStep.action, "retire_spurious");
  assert.equal(rejectStep.nextIndex, 2);

  const skipStep = resolveTriageKeyAction("s", items, 0);
  assert.equal(skipStep.action, "skip");
  assert.equal(skipStep.nextIndex, 1);

  const undoStep = resolveTriageKeyAction("z", items, 1);
  assert.equal(undoStep.action, "undo");
  assert.equal(undoStep.nextIndex, 1);
});

test("formatBduSummary and countStagingDeltas format neutral projections cleanly", () => {
  const text = formatBduSummary({
    b: 0.35,
    d: 0.45,
    u: 0.2,
    worldview: "grounded",
    controversy_volatility: 0.8,
  });
  assert.equal(text, "B 35% · D 45% · U 20%");

  const staging: ReviewStagingState = {
    run_id: "run-1",
    staged_operations: [
      {
        operation_id: "op-1",
        item_id: "1",
        action: "merge",
        queue: "entity_resolution",
        target_ids: ["n1", "n2"],
        reviewer_id: "studio-reviewer",
        staged_at: "2026-12-13T00:00:00Z",
      },
    ],
    must_link_count: 1,
    cannot_link_count: 0,
    relation_override_count: 0,
    modality_override_count: 0,
    predicate_alias_count: 0,
    preserved_tension_count: 0,
  };
  assert.equal(countStagingDeltas(staging), 1);
});
