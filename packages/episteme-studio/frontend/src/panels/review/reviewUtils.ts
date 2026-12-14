/**
 * Pure state, queue-filter, and keyboard-triage helpers for the unified /review workspace.
 * Kept React- and DOM-free so `node:test` can verify queue filtering, staging diffs,
 * and CARD_ACTIONS keyboard triage directly.
 */

import type {
  BDUProjection,
  ReviewActionKind,
  ReviewQueueItem,
  ReviewQueueKind,
  ReviewStagingState,
} from "../../api/types";

export type ReviewQueueFilter = "all" | ReviewQueueKind;

export const REVIEW_QUEUE_META: Record<
  ReviewQueueFilter,
  { label: string; shortLabel: string; description: string }
> = {
  all: {
    label: "All Queues",
    shortLabel: "All",
    description: "All epistemic review items ranked by impact score.",
  },
  conformal_borderline: {
    label: "Borderline",
    shortLabel: "Borderline",
    description: "System-1/System-2 conformal prediction sets with |C(X)| > 1.",
  },
  dialectical_conflict: {
    label: "Conflicts ⟨B,D,U⟩",
    shortLabel: "Conflicts",
    description: "Dialectical tensions & attacks projected with neutral ⟨B, D, U⟩ state.",
  },
  entity_resolution: {
    label: "Entity Merge/Split",
    shortLabel: "Entities",
    description: "Uncertain L2 merge/split pairs and lexical polysemy collisions.",
  },
  unmapped_predicates: {
    label: "Predicates",
    shortLabel: "Predicates",
    description: "High-frequency open-vocabulary predicates lacking canonical polarity.",
  },
  argument_harvesting: {
    label: "Critical Questions",
    shortLabel: "CQs",
    description: "Unanswered initiative-shifting Critical Questions & warrant gaps.",
  },
  eval_adjudication: {
    label: "Eval Links",
    shortLabel: "Eval",
    description: "Benchmark alignment adjudication queues linked to this run.",
  },
};

export const REVIEW_QUEUE_ORDER: ReviewQueueFilter[] = [
  "all",
  "conformal_borderline",
  "dialectical_conflict",
  "entity_resolution",
  "unmapped_predicates",
  "argument_harvesting",
  "eval_adjudication",
];

/**
 * Resolve the primary constructive 1-click action for keyboard shortcut `A`.
 */
export function getPrimaryAcceptAction(item: ReviewQueueItem): ReviewActionKind | null {
  switch (item.queue) {
    case "dialectical_conflict":
      return "mark_paradigm_tension";
    case "entity_resolution":
      return "merge";
    case "unmapped_predicates":
      return "map_predicate";
    case "conformal_borderline":
      return "conformal_resolve";
    case "argument_harvesting":
      return "harvest_warrant";
    case "eval_adjudication":
      return null;
  }
}

/**
 * Resolve the destructive action for keyboard shortcut `R`.
 */
export function getRejectAction(item: ReviewQueueItem): ReviewActionKind | null {
  if (item.queue === "eval_adjudication") return null;
  return "retire_spurious";
}

/**
 * Human-readable label for a `ReviewActionKind`.
 */
export function formatActionLabel(action: ReviewActionKind): string {
  switch (action) {
    case "mark_paradigm_tension":
      return "Preserve Tension";
    case "merge":
      return "Merge Entities";
    case "split":
      return "Keep Separate";
    case "invert_polarity":
      return "Invert Polarity";
    case "map_predicate":
      return "Quick Map";
    case "conformal_resolve":
      return "Resolve Set";
    case "harvest_warrant":
      return "Harvest Warrant";
    case "retire_spurious":
      return "Retire";
    case "unstage":
      return "Unstage";
    default:
      return String(action);
  }
}

/**
 * Format neutral 3-state ⟨B, D, U⟩ percentages for display.
 */
export function formatBduSummary(bdu: BDUProjection): string {
  const bPct = Math.round(bdu.b * 100);
  const dPct = Math.round(bdu.d * 100);
  const uPct = Math.round(bdu.u * 100);
  return `B ${bPct}% · D ${dPct}% · U ${uPct}%`;
}

/**
 * Compute total ledger delta count from a `ReviewStagingState`.
 */
export function countStagingDeltas(staging: ReviewStagingState | null | undefined): number {
  if (!staging) return 0;
  return (staging.staged_operations ?? []).length;
}

/**
 * Pure keyboard triage step: returns next selected index and optional action to stage.
 */
export function resolveTriageKeyAction(
  key: string,
  items: ReviewQueueItem[],
  selectedIndex: number,
): { action: ReviewActionKind | "skip" | "undo" | null; nextIndex: number } {
  if (items.length === 0) {
    return { action: null, nextIndex: 0 };
  }
  const clamped = Math.max(0, Math.min(selectedIndex, items.length - 1));
  const current = items[clamped];
  const lower = key.toLowerCase();

  if (lower === "a") {
    return {
      action: getPrimaryAcceptAction(current),
      nextIndex: Math.min(items.length - 1, clamped + 1),
    };
  }
  if (lower === "r") {
    return {
      action: getRejectAction(current),
      nextIndex: Math.min(items.length - 1, clamped + 1),
    };
  }
  if (lower === "s" || key === "ArrowDown" || lower === "j") {
    return {
      action: "skip",
      nextIndex: Math.min(items.length - 1, clamped + 1),
    };
  }
  if (key === "ArrowUp" || lower === "k") {
    return {
      action: "skip",
      nextIndex: Math.max(0, clamped - 1),
    };
  }
  if (lower === "z") {
    return { action: "undo", nextIndex: clamped };
  }
  return { action: null, nextIndex: clamped };
}
