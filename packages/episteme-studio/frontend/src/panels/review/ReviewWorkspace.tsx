import React, {useCallback, useEffect, useMemo, useState} from "react";
import {useQueryClient} from "@tanstack/react-query";
import {ArrowUpRight, CheckCircle2, Network, Undo2} from "lucide-react";
import {api} from "../../api/client";
import {
  queryKeys,
  useReviewItemsQuery,
  useReviewStagingQuery,
  useReviewSummaryQuery,
} from "../../api/queries";
import type {
  ExportCurationLedgerResponse,
  ReviewActionKind,
  ReviewQueueItem,
  ReviewQueueKind,
  StagedReviewOperation,
  StagedReviewOperationInput,
} from "../../api/types";
import {Button} from "../../ui/Button";
import {CardActionsFooter, type CardActionItem} from "../../ui/CardActions";
import {Input} from "../../ui/Field";
import {CiteChip} from "../../ui/Provenance";
import {StagingDrawer} from "../StagingDrawer";
import {ReviewOverview} from "./ReviewOverview";
import {
  formatActionLabel,
  formatBduSummary,
  resolveTriageKeyAction,
  REVIEW_QUEUE_META,
  REVIEW_QUEUE_ORDER,
  type ReviewQueueFilter,
} from "./reviewUtils";

export interface ReviewWorkspaceProps {
  runId: string;
  initialQueue?: ReviewQueueFilter;
  initialItemId?: string;
  onUrlSync?: (next: { queue?: ReviewQueueFilter; item?: string }) => void;
  onJumpToDocChunk: (runId: string, docId: string | null | undefined, chunkId: string) => void;
  onFocusGraphNode: (runId: string, nodeId: string) => void;
  onOpenEvaluationAdjudication: (reportId: string) => void;
}

/**
 * Unified HITL /review triage workspace (ISSUE-153):
 * ReviewOverview + 6 epistemic queues + CARD_ACTIONS geometry + CiteChip L1 verification + StagingDrawer.
 */
export const ReviewWorkspace: React.FC<ReviewWorkspaceProps> = ({
  runId,
  initialQueue,
  initialItemId,
  onUrlSync,
  onJumpToDocChunk,
  onFocusGraphNode,
  onOpenEvaluationAdjudication,
}) => {
  const queryClient = useQueryClient();
  const [activeQueue, setActiveQueue] = useState<ReviewQueueFilter>(initialQueue ?? "all");
  const [selectedIndex, setSelectedIndex] = useState(0);

  useEffect(() => {
    if (initialQueue) {
      setActiveQueue(initialQueue);
      setSelectedIndex(0);
    }
  }, [initialQueue]);
  const [isDrawerOpen, setIsDrawerOpen] = useState(false);
  const [isBusy, setIsBusy] = useState(false);
  const [quickMapInputs, setQuickMapInputs] = useState<Record<string, string>>({});
  const [undoToast, setUndoToast] = useState<{
    item: ReviewQueueItem;
    message: string;
  } | null>(null);
  const [lastExport, setLastExport] = useState<ExportCurationLedgerResponse | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);

  const summaryQuery = useReviewSummaryQuery(runId);
  const queueParam: ReviewQueueKind | null = activeQueue === "all" ? null : activeQueue;
  const itemsQuery = useReviewItemsQuery(runId, queueParam, null);
  const stagingQuery = useReviewStagingQuery(runId);

  const items = itemsQuery.data?.items ?? [];

  useEffect(() => {
    if (initialItemId && items.length > 0) {
      const idx = items.findIndex((it) => it.item_id === initialItemId);
      if (idx >= 0) {
        setSelectedIndex(idx);
        return;
      }
    }
    setSelectedIndex((prev) =>
      items.length === 0 ? 0 : Math.min(prev, items.length - 1),
    );
  }, [initialItemId, items]);

  const invalidateReview = useCallback(async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.reviewSummary(runId) }),
      queryClient.invalidateQueries({ queryKey: ["runs", runId, "review", "items"] }),
      queryClient.invalidateQueries({ queryKey: queryKeys.reviewStaging(runId) }),
    ]);
  }, [queryClient, runId]);

  const stageSingle = useCallback(
    async (
      item: ReviewQueueItem,
      action: ReviewActionKind,
      extras?: { mappedPredicate?: string },
    ) => {
      setIsBusy(true);
      try {
        const nodeIds = item.node_ids ?? [];
        const op: StagedReviewOperationInput = {
          item_id: item.item_id,
          action,
          queue: item.queue,
          target_ids: nodeIds,
          source_id: nodeIds[0] ?? null,
          target_id: nodeIds[1] ?? null,
          predicate: item.predicate ?? null,
          mapped_predicate: extras?.mappedPredicate ?? null,
          reviewer_id: "studio-reviewer",
        };
        await api.stageReviewOperations(runId, [op]);
        await invalidateReview();
        if (action !== "unstage") {
          setUndoToast({
            item,
            message: `${formatActionLabel(action)} staged for ${item.title}`,
          });
        } else {
          setUndoToast(null);
        }
      } finally {
        setIsBusy(false);
      }
    },
    [invalidateReview, runId],
  );

  const handleQuickMap = useCallback(
    (item: ReviewQueueItem) => {
      const target =
        quickMapInputs[item.item_id]?.trim() ||
        item.predicate ||
        "RELATED_TO";
      void stageSingle(item, "map_predicate", { mappedPredicate: target });
    },
    [quickMapInputs, stageSingle],
  );

  const handleUnstage = useCallback(
    (op: StagedReviewOperation) => {
      setIsBusy(true);
      void api
        .stageReviewOperations(runId, [
          {
            item_id: op.item_id,
            action: "unstage",
            queue: op.queue,
            reviewer_id: "studio-reviewer",
          },
        ])
        .then(() => invalidateReview())
        .finally(() => setIsBusy(false));
    },
    [invalidateReview, runId],
  );

  const handleExportLedger = useCallback(
    async (reviewerId: string, triggerReplay: boolean) => {
      setIsBusy(true);
      setExportError(null);
      try {
        const res = await api.exportReviewLedger(runId, {
          reviewer_id: reviewerId,
          trigger_replay: triggerReplay,
        });
        setLastExport(res);
      } catch (err) {
        setExportError(
          err instanceof Error ? err.message : "Failed to export EpistemicCurationLedger.",
        );
      } finally {
        setIsBusy(false);
      }
    },
    [runId],
  );

  // Keyboard triage shortcuts: A accept, R reject, S skip, Z undo
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.isContentEditable)
      ) {
        return;
      }
      const step = resolveTriageKeyAction(e.key, items, selectedIndex);
      if (!step.action) return;
      e.preventDefault();
      if (step.action === "undo") {
        if (undoToast) {
          void stageSingle(undoToast.item, "unstage");
        }
        return;
      }
      const activeItem = items[selectedIndex];
      setSelectedIndex(step.nextIndex);
      if (step.action !== "skip" && activeItem) {
        if (step.action === "map_predicate") {
          handleQuickMap(activeItem);
        } else {
          void stageSingle(activeItem, step.action);
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [handleQuickMap, items, selectedIndex, stageSingle, undoToast]);

  const queueCounts = useMemo(() => {
    const map = new Map<string, number>();
    let total = 0;
    for (const q of summaryQuery.data?.queues ?? []) {
      map.set(q.queue, q.open_count);
      total += q.open_count;
    }
    map.set("all", total);
    return map;
  }, [summaryQuery.data?.queues]);

  return (
    <div className="flex flex-col h-full w-full bg-app-bg text-app-text overflow-hidden font-sans">
      <ReviewOverview
        summary={summaryQuery.data}
        isLoading={summaryQuery.isLoading}
        onOpenStagingDrawer={() => setIsDrawerOpen(true)}
      />

      {/* Queue Switcher Bar */}
      <div className="border-b border-app-border bg-app-surface px-5 py-2 flex flex-wrap items-center justify-between gap-2 shrink-0">
        <div className="flex flex-wrap items-center gap-1.5">
          {REVIEW_QUEUE_ORDER.map((q) => {
            const meta = REVIEW_QUEUE_META[q];
            const count = queueCounts.get(q) ?? 0;
            const active = activeQueue === q;
            return (
              <Button
                key={q}
                variant={active ? "primary" : "ghost"}
                title={meta.description}
                onClick={() => {
                  setActiveQueue(q);
                  setSelectedIndex(0);
                  onUrlSync?.({ queue: q === "all" ? undefined : q, item: undefined });
                }}
              >
                <span>{meta.shortLabel}</span>
                <span className="font-mono text-fine opacity-80 u-num">{count}</span>
              </Button>
            );
          })}
        </div>

        <div className="text-fine font-mono text-app-muted hidden md:block">
          Keys: A accept · R reject · S skip · Z undo
        </div>
      </div>

      {/* Main Queue Cards Feed */}
      <div className="flex-1 overflow-y-auto p-5 space-y-3">
        {itemsQuery.isLoading ? (
          <div className="rounded-card border border-app-border bg-app-surface p-6 text-small text-app-muted">
            Loading review queues...
          </div>
        ) : items.length === 0 ? (
          <div className="rounded-card border border-app-border bg-app-surface p-8 text-center space-y-1">
            <CheckCircle2 className="size-8 text-app-success mx-auto mb-2" />
            <div className="text-body font-medium text-app-heading">
              Queue Clear
            </div>
            <p className="text-fine text-app-muted">
              No items in {REVIEW_QUEUE_META[activeQueue].label} for run {runId}.
            </p>
          </div>
        ) : (
          items.map((item, idx) => {
            const isSelected = idx === selectedIndex;
            const constructive: CardActionItem[] = [];
            let destructive: CardActionItem | undefined;

            if (item.queue === "eval_adjudication" && item.evaluation_report_id) {
              constructive.push({
                id: "open-eval-adj",
                label: "Open Evaluation Adjudication",
                variant: "primary",
                icon: <ArrowUpRight className="size-3.5" />,
                onClick: () => onOpenEvaluationAdjudication(item.evaluation_report_id!),
              });
            } else {
              for (const act of item.candidate_actions ?? []) {
                if (act === "retire_spurious") {
                  destructive = {
                    id: act,
                    label: formatActionLabel(act),
                    disabled: isBusy,
                    onClick: () => void stageSingle(item, act),
                  };
                } else if (act === "map_predicate") {
                  constructive.push({
                    id: act,
                    label: formatActionLabel(act),
                    active: item.staged_operation?.action === act,
                    disabled: isBusy,
                    onClick: () => handleQuickMap(item),
                  });
                } else {
                  constructive.push({
                    id: act,
                    label: formatActionLabel(act),
                    active: item.staged_operation?.action === act,
                    disabled: isBusy,
                    onClick: () => void stageSingle(item, act),
                  });
                }
              }
            }

            if (item.staged_operation) {
              constructive.push({
                id: "unstage",
                label: "Unstage",
                variant: "ghost",
                disabled: isBusy,
                onClick: () => void stageSingle(item, "unstage"),
              });
            }

            return (
              <article
                key={item.item_id}
                onClick={() => {
                  setSelectedIndex(idx);
                  onUrlSync?.({
                    queue: activeQueue === "all" ? undefined : activeQueue,
                    item: item.item_id,
                  });
                }}
                className={`rounded-card border bg-app-surface p-4 transition-colors ${
                  isSelected
                    ? "border-app-accent"
                    : "border-app-border hover:border-app-border-strong"
                }`}
              >
                {/* Epistemic Header & Impact Signals (ABOVE Evidence) */}
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="space-y-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded-cell border border-app-border bg-app-bg px-1.5 py-0.5 font-mono text-fine text-app-muted">
                        {REVIEW_QUEUE_META[item.queue].shortLabel}
                      </span>
                      {item.is_t0_root && (
                        <span className="rounded-cell border border-app-warning/40 bg-app-warning/10 px-1.5 py-0.5 font-mono text-fine text-app-warning">
                          T0 Root
                        </span>
                      )}
                      {item.status !== "open" && (
                        <span className="rounded-cell border border-app-accent/40 bg-app-accent/10 px-1.5 py-0.5 font-mono text-fine text-app-accent">
                          {item.status}
                        </span>
                      )}
                      <h3 className="text-small font-semibold text-app-heading truncate">
                        {item.title}
                      </h3>
                    </div>

                    <p className="text-small text-app-text leading-relaxed">
                      {item.rationale}
                    </p>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    <span className="font-mono text-fine text-app-muted u-num">
                      impact {(item.impact_score * 100).toFixed(0)}
                    </span>
                    {(item.node_ids ?? []).length > 0 && (
                      <Button
                        variant="ghost"
                        title="Pin & highlight affected subgraph on WebGL canvas"
                        onClick={(e) => {
                          e.stopPropagation();
                          onFocusGraphNode(runId, (item.node_ids ?? [])[0]);
                        }}
                      >
                        <Network className="size-3.5" />
                        <span>Graph</span>
                      </Button>
                    )}
                  </div>
                </div>

                {/* Neutral <B, D, U> Bar for Dialectical Conflicts */}
                {item.bdu && (
                  <div className="mt-2.5 flex items-center gap-3 text-fine font-mono text-app-muted">
                    <span>{formatBduSummary(item.bdu)}</span>
                    <div className="flex-1 max-w-xs h-1.5 rounded-full overflow-hidden flex bg-app-bg border border-app-border-subtle">
                      <div
                        className="bg-app-success"
                        style={{ width: `${item.bdu.b * 100}%` }}
                      />
                      <div
                        className="bg-app-danger"
                        style={{ width: `${item.bdu.d * 100}%` }}
                      />
                      <div
                        className="bg-app-muted"
                        style={{ width: `${item.bdu.u * 100}%` }}
                      />
                    </div>
                  </div>
                )}

                {/* 1-Click Quick Map Input for Unmapped Predicates */}
                {item.queue === "unmapped_predicates" && (
                  <div className="mt-2.5 max-w-xs">
                    <Input
                      value={quickMapInputs[item.item_id] ?? ""}
                      onChange={(e) =>
                        setQuickMapInputs((prev) => ({
                          ...prev,
                          [item.item_id]: e.target.value,
                        }))
                      }
                      placeholder={`Map '${item.predicate ?? ""}' to canonical predicate...`}
                    />
                  </div>
                )}

                {/* Inline CiteChip L1 Evidence Verification */}
                {(item.evidence ?? []).length > 0 && (
                  <div className="mt-2.5 flex flex-wrap items-center gap-2 text-fine text-app-muted">
                    <span>L1 Evidence:</span>
                    {(item.evidence ?? []).map((ev, eIdx) => (
                      <CiteChip
                        key={`${item.item_id}-${ev.chunk_id}-${eIdx}`}
                        index={eIdx + 1}
                        chunkId={ev.chunk_id}
                        spanLabel={ev.doc_title ?? undefined}
                        text={ev.text}
                        startChar={ev.start_char}
                        endChar={ev.end_char}
                        highlightSubstring={ev.highlight_substring}
                        onJumpToChunk={(cid) =>
                          onJumpToDocChunk(runId, ev.doc_id, cid)
                        }
                      />
                    ))}
                  </div>
                )}

                {/* CARD_ACTIONS Footer: Constructive left, Destructive rightmost */}
                <CardActionsFooter
                  constructiveActions={constructive}
                  destructiveAction={destructive}
                />
              </article>
            );
          })
        )}
      </div>

      {/* Undo Toast */}
      {undoToast && (
        <div className="fixed bottom-4 left-1/2 -translate-x-1/2 z-30 rounded-overlay border border-app-border bg-app-surface px-3.5 py-2 shadow-lg flex items-center gap-3 text-fine">
          <span className="text-app-heading">{undoToast.message}</span>
          <Button
            variant="ghost"
            onClick={() => void stageSingle(undoToast.item, "unstage")}
          >
            <Undo2 className="size-3.5" />
            <span>Undo</span>
          </Button>
        </div>
      )}

      <StagingDrawer
        open={isDrawerOpen}
        runId={runId}
        staging={stagingQuery.data}
        isBusy={isBusy}
        lastExport={lastExport}
        exportError={exportError}
        onClose={() => setIsDrawerOpen(false)}
        onUnstage={handleUnstage}
        onExportLedger={(reviewerId, triggerReplay) =>
          void handleExportLedger(reviewerId, triggerReplay)
        }
      />
    </div>
  );
};
