import React, { useCallback, useEffect, useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2, Link2, RefreshCw, ShieldAlert, Trash2, Unlink } from "lucide-react";
import { api } from "../../../../api/client";
import type {
  EvaluationCurationExport,
  EvaluationNodeOverlay,
  NodeAdjudicationDecision,
  NodeAdjudicationItem,
} from "../../../../api/types";
import {
  buildNodeAdjudicationId,
  canonicalizeEntityPair,
  formatAdjudicationError,
  formatKrippendorffAlpha,
} from "./adjudicationUtils";

export interface NodePairAdjudicationPanelProps {
  evaluationId: string;
  defaultRunId: string;
}

interface CandidateNodePair {
  pairKey: string;
  entityA: string;
  entityB: string;
  labelA: string;
  labelB: string;
  similarityScore: number;
  status: string;
}

export const NodePairAdjudicationPanel: React.FC<NodePairAdjudicationPanelProps> = ({
  evaluationId,
  defaultRunId,
}) => {
  const [persistedItems, setPersistedItems] = useState<NodeAdjudicationItem[]>([]);
  const [overlayNodes, setOverlayNodes] = useState<EvaluationNodeOverlay[]>([]);
  const [stagedItems, setStagedItems] = useState<NodeAdjudicationItem[]>([]);
  const [curationExport, setCurationExport] = useState<EvaluationCurationExport | null>(null);

  const [runId, setRunId] = useState(defaultRunId);
  const [entityA, setEntityA] = useState("");
  const [entityB, setEntityB] = useState("");
  const [decision, setDecision] = useState<NodeAdjudicationDecision>("must_link");
  const [adjudicatedBy, setAdjudicatedBy] = useState("reviewer-1");
  const [rationale, setRationale] = useState("");
  const [customAdjudicationId, setCustomAdjudicationId] = useState("");

  const [isLoading, setIsLoading] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  useEffect(() => {
    if (defaultRunId && !runId) {
      setRunId(defaultRunId);
    }
  }, [defaultRunId, runId]);

  const loadData = useCallback(async () => {
    setIsLoading(true);
    setErrorMessage(null);
    try {
      const [items, overlay] = await Promise.all([
        api.listNodeAdjudications(),
        evaluationId
          ? api.getEvaluationGraphOverlay(evaluationId).catch(() => null)
          : Promise.resolve(null),
      ]);
      setPersistedItems(items);
      setOverlayNodes(overlay?.nodes ?? []);
    } catch (err) {
      setErrorMessage(formatAdjudicationError(err));
    } finally {
      setIsLoading(false);
    }
  }, [evaluationId]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  // Build candidate pairs from borderline / gold-mapped overlay nodes
  const candidatePairs = useMemo<CandidateNodePair[]>(() => {
    const pairs: CandidateNodePair[] = [];
    const seen = new Set<string>();
    for (const node of overlayNodes) {
      if (!node.gold_id || node.id === node.gold_id) continue;
      if (node.alignment_status !== "borderline" && node.similarity_score >= 0.98) continue;
      const [first, second] = canonicalizeEntityPair(node.id, node.gold_id);
      const pairKey = `${first}::${second}`;
      if (seen.has(pairKey)) continue;
      seen.add(pairKey);
      pairs.push({
        pairKey,
        entityA: first,
        entityB: second,
        labelA: node.label || first,
        labelB: second,
        similarityScore: node.similarity_score,
        status: node.alignment_status,
      });
    }
    return pairs;
  }, [overlayNodes]);

  const computedAdjudicationId = useMemo(() => {
    if (customAdjudicationId.trim()) return customAdjudicationId.trim();
    if (!runId.trim() || !entityA.trim() || !entityB.trim() || !adjudicatedBy.trim()) {
      return "";
    }
    return buildNodeAdjudicationId(runId, entityA, entityB, adjudicatedBy);
  }, [customAdjudicationId, runId, entityA, entityB, adjudicatedBy]);

  const stagePair = useCallback(
    (
      pairA: string,
      pairB: string,
      pairDecision: NodeAdjudicationDecision,
      pairRationale = "",
      overrideId?: string
    ) => {
      const trimmedRun = runId.trim();
      const trimmedReviewer = adjudicatedBy.trim();
      const a = pairA.trim();
      const b = pairB.trim();
      if (!trimmedRun || !a || !b || !trimmedReviewer) {
        setErrorMessage("Run ID, both distinct Entity IDs, and Reviewer ID are required.");
        return;
      }
      if (a === b) {
        setErrorMessage("A node adjudication requires two distinct entity IDs.");
        return;
      }
      const canonical = canonicalizeEntityPair(a, b);
      const adjId =
        overrideId?.trim() || buildNodeAdjudicationId(trimmedRun, canonical[0], canonical[1], trimmedReviewer);

      const item: NodeAdjudicationItem = {
        adjudication_id: adjId,
        run_id: trimmedRun,
        entity_ids: canonical,
        decision: pairDecision,
        adjudicated_by: trimmedReviewer,
        rationale: pairRationale.trim(),
      };

      setErrorMessage(null);
      setStagedItems((prev) => {
        const next = prev.filter((existing) => existing.adjudication_id !== adjId);
        return [...next, item];
      });
      setStatusMessage(`Staged ${pairDecision} for (${canonical[0]}, ${canonical[1]}).`);
    },
    [runId, adjudicatedBy]
  );

  const handleStageFromForm = (e: React.FormEvent) => {
    e.preventDefault();
    stagePair(entityA, entityB, decision, rationale, customAdjudicationId);
  };

  const handleCommitBatch = async () => {
    if (stagedItems.length === 0 || isSubmitting) return;
    setIsSubmitting(true);
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      const res = await api.recordNodeAdjudications({ items: stagedItems });
      setPersistedItems(res.stored_items);
      setCurationExport(res.curation_export);
      setStagedItems([]);
      setCustomAdjudicationId("");
      setStatusMessage(
        `Committed ${res.adjudicated_count} node-pair review(s). Ledger ${res.curation_export.curation_ledger_fingerprint.slice(0, 12)}…`
      );
    } catch (err) {
      setErrorMessage(formatAdjudicationError(err));
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleLoadForRetry = (item: NodeAdjudicationItem) => {
    setRunId(item.run_id);
    setEntityA(item.entity_ids[0]);
    setEntityB(item.entity_ids[1]);
    setDecision(item.decision);
    setAdjudicatedBy(item.adjudicated_by);
    setRationale(item.rationale ?? "");
    setCustomAdjudicationId(item.adjudication_id ?? "");
    setStatusMessage(`Loaded '${item.adjudication_id}' for idempotent retry or inspection.`);
  };

  const alphaInfo = formatKrippendorffAlpha(curationExport);

  return (
    <div className="flex-1 flex flex-col h-full overflow-hidden bg-app-bg select-text">
      {/* Status & Revision Bar */}
      <div className="px-4 py-2 border-b border-app-border bg-app-surface flex flex-wrap items-center justify-between gap-2 shrink-0 text-xs">
        <div className="flex items-center gap-3">
          <span className="font-semibold text-app-heading">Entity-Pair Node Adjudication</span>
          <span className="text-[11px] text-app-muted">
            Persisted: <strong className="text-app-text">{persistedItems.length}</strong>
          </span>
          <span
            className={`text-[11px] px-2 py-0.5 rounded border font-mono ${
              alphaInfo.isAvailable
                ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/20"
                : "bg-app-subtle text-app-muted border-app-border"
            }`}
          >
            {alphaInfo.label}
          </span>
          {curationExport?.curation_ledger_fingerprint && (
            <span
              className="text-[11px] px-2 py-0.5 rounded border border-app-border bg-app-subtle font-mono text-app-text"
              title={curationExport.curation_ledger_fingerprint}
            >
              Ledger: {curationExport.curation_ledger_fingerprint.slice(0, 12)}…
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={loadData}
          disabled={isLoading}
          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded text-[11px] font-medium border border-app-border text-app-muted hover:text-app-heading hover:bg-app-subtle transition-colors cursor-pointer"
        >
          <RefreshCw className={`w-3 h-3 ${isLoading ? "animate-spin" : ""}`} />
          <span>Refresh</span>
        </button>
      </div>

      {/* Inline RFC 9457 Error / Status Banner */}
      {errorMessage && (
        <div
          role="alert"
          className="mx-4 mt-3 px-3 py-2 rounded border border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300 text-xs flex items-center justify-between gap-2 shrink-0"
        >
          <div className="flex items-center gap-2">
            <ShieldAlert className="w-4 h-4 shrink-0" />
            <span className="font-mono">{errorMessage}</span>
          </div>
          <button
            type="button"
            onClick={() => setErrorMessage(null)}
            className="text-[11px] underline hover:no-underline cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}
      {statusMessage && !errorMessage && (
        <div className="mx-4 mt-3 px-3 py-2 rounded border border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 text-xs flex items-center gap-2 shrink-0">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{statusMessage}</span>
        </div>
      )}

      {/* Main 2-Column Content */}
      <div className="flex-1 grid grid-cols-1 lg:grid-cols-12 gap-4 p-4 overflow-y-auto">
        {/* Left: Candidate Pairs + Explicit Pair Form + Staged Batch */}
        <div className="lg:col-span-6 space-y-4">
          {/* Candidate Borderline Pairs from Graph Overlay */}
          <section className="rounded-lg border border-app-border bg-app-surface p-3 space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-semibold text-app-heading">
                Candidate & Borderline Node Pairs ({candidatePairs.length})
              </h3>
              <span className="text-[11px] text-app-muted">From GraphAlignment overlay</span>
            </div>
            {candidatePairs.length === 0 ? (
              <p className="text-[11px] text-app-muted py-2">
                No borderline node pairs detected in the active evaluation overlay. Use explicit pair entry below.
              </p>
            ) : (
              <div className="max-h-48 overflow-y-auto divide-y divide-app-border border border-app-border rounded">
                {candidatePairs.map((pair) => (
                  <div
                    key={pair.pairKey}
                    className="p-2 flex items-center justify-between gap-2 text-xs hover:bg-app-subtle/50"
                  >
                    <div className="min-w-0">
                      <div className="font-mono text-[11px] text-app-heading truncate">
                        {pair.entityA} ↔ {pair.entityB}
                      </div>
                      <div className="text-[10px] text-app-muted">
                        status: {pair.status} · sim: {pair.similarityScore.toFixed(3)}
                      </div>
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      <button
                        type="button"
                        onClick={() => stagePair(pair.entityA, pair.entityB, "must_link", rationale)}
                        className="inline-flex items-center gap-1 px-2 py-1 rounded text-[11px] font-medium bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border border-emerald-500/20 hover:bg-emerald-500/20 cursor-pointer"
                      >
                        <Link2 className="w-3 h-3" />
                        Must-Link
                      </button>
                      <button
                        type="button"
                        onClick={() => stagePair(pair.entityA, pair.entityB, "cannot_link", rationale)}
                        className="inline-flex items-center gap-1 px-2 py-1 rounded text-[11px] font-medium bg-rose-500/10 text-rose-700 dark:text-rose-300 border border-rose-500/20 hover:bg-rose-500/20 cursor-pointer"
                      >
                        <Unlink className="w-3 h-3" />
                        Cannot-Link
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Explicit Pair Entry Form */}
          <form
            onSubmit={handleStageFromForm}
            className="rounded-lg border border-app-border bg-app-surface p-3 space-y-3"
          >
            <h3 className="text-xs font-semibold text-app-heading">Stage Entity-Pair Decision</h3>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs">
              <label className="space-y-1">
                <span className="text-[11px] text-app-muted">Run ID</span>
                <input
                  type="text"
                  value={runId}
                  onChange={(e) => setRunId(e.target.value)}
                  placeholder="e.g. run_01"
                  className="w-full px-2.5 py-1.5 rounded border border-app-border bg-app-bg text-app-text font-mono text-xs"
                  required
                />
              </label>
              <label className="space-y-1">
                <span className="text-[11px] text-app-muted">Reviewer ID</span>
                <input
                  type="text"
                  value={adjudicatedBy}
                  onChange={(e) => setAdjudicatedBy(e.target.value)}
                  placeholder="e.g. reviewer-1"
                  className="w-full px-2.5 py-1.5 rounded border border-app-border bg-app-bg text-app-text font-mono text-xs"
                  required
                />
              </label>
              <label className="space-y-1">
                <span className="text-[11px] text-app-muted">Entity A ID</span>
                <input
                  type="text"
                  value={entityA}
                  onChange={(e) => setEntityA(e.target.value)}
                  placeholder="entity_a"
                  className="w-full px-2.5 py-1.5 rounded border border-app-border bg-app-bg text-app-text font-mono text-xs"
                  required
                />
              </label>
              <label className="space-y-1">
                <span className="text-[11px] text-app-muted">Entity B ID</span>
                <input
                  type="text"
                  value={entityB}
                  onChange={(e) => setEntityB(e.target.value)}
                  placeholder="entity_b"
                  className="w-full px-2.5 py-1.5 rounded border border-app-border bg-app-bg text-app-text font-mono text-xs"
                  required
                />
              </label>
              <label className="space-y-1">
                <span className="text-[11px] text-app-muted">Decision</span>
                <select
                  value={decision}
                  onChange={(e) => setDecision(e.target.value as NodeAdjudicationDecision)}
                  className="w-full px-2.5 py-1.5 rounded border border-app-border bg-app-bg text-app-text text-xs"
                >
                  <option value="must_link">must_link</option>
                  <option value="cannot_link">cannot_link</option>
                </select>
              </label>
              <label className="space-y-1">
                <span className="text-[11px] text-app-muted">Adjudication ID (idempotent)</span>
                <input
                  type="text"
                  value={customAdjudicationId}
                  onChange={(e) => setCustomAdjudicationId(e.target.value)}
                  placeholder={computedAdjudicationId || "auto-generated"}
                  className="w-full px-2.5 py-1.5 rounded border border-app-border bg-app-bg text-app-text font-mono text-xs"
                />
              </label>
            </div>
            <label className="block space-y-1 text-xs">
              <span className="text-[11px] text-app-muted">Rationale</span>
              <input
                type="text"
                value={rationale}
                onChange={(e) => setRationale(e.target.value)}
                placeholder="Evidence or explanation for must_link / cannot_link"
                className="w-full px-2.5 py-1.5 rounded border border-app-border bg-app-bg text-app-text text-xs"
              />
            </label>
            <div className="flex items-center justify-between pt-1">
              <span className="text-[11px] text-app-muted font-mono truncate max-w-[260px]">
                ID: {computedAdjudicationId || "—"}
              </span>
              <button
                type="submit"
                className="px-3 py-1.5 rounded text-xs font-medium bg-app-accent text-white hover:opacity-90 transition-opacity cursor-pointer"
              >
                Stage Pair
              </button>
            </div>
          </form>

          {/* Staged Batch */}
          <section className="rounded-lg border border-app-border bg-app-surface p-3 space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-semibold text-app-heading">
                Staged Batch ({stagedItems.length})
              </h3>
              <button
                type="button"
                disabled={stagedItems.length === 0 || isSubmitting}
                onClick={handleCommitBatch}
                className="px-3 py-1.5 rounded text-xs font-medium bg-emerald-600 text-white hover:bg-emerald-500 disabled:opacity-40 cursor-pointer disabled:cursor-not-allowed"
              >
                {isSubmitting ? "Committing…" : `Commit Batch (${stagedItems.length})`}
              </button>
            </div>
            {stagedItems.length === 0 ? (
              <p className="text-[11px] text-app-muted">No node-pair decisions staged.</p>
            ) : (
              <div className="divide-y divide-app-border border border-app-border rounded">
                {stagedItems.map((item) => (
                  <div
                    key={item.adjudication_id}
                    className="p-2 flex items-center justify-between gap-2 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="font-mono text-[11px] text-app-heading truncate">
                        {item.entity_ids[0]} ↔ {item.entity_ids[1]} ({item.decision})
                      </div>
                      <div className="text-[10px] text-app-muted font-mono truncate">
                        {item.adjudication_id} · by {item.adjudicated_by}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() =>
                        setStagedItems((prev) =>
                          prev.filter((x) => x.adjudication_id !== item.adjudication_id)
                        )
                      }
                      className="p-1 text-app-muted hover:text-rose-500 cursor-pointer"
                      title="Remove staged item"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>

        {/* Right: Persisted Node-Pair Reviews */}
        <section className="lg:col-span-6 rounded-lg border border-app-border bg-app-surface p-3 flex flex-col min-h-[300px]">
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-xs font-semibold text-app-heading">
              Persisted Node-Pair Reviews ({persistedItems.length})
            </h3>
            <span className="text-[11px] text-app-muted flex items-center gap-1">
              <AlertTriangle className="w-3 h-3" />
              Retrying with different fields returns 409 conflict
            </span>
          </div>
          {persistedItems.length === 0 ? (
            <div className="flex-1 flex items-center justify-center text-xs text-app-muted">
              No persisted node-pair adjudications yet.
            </div>
          ) : (
            <div className="flex-1 overflow-y-auto divide-y divide-app-border border border-app-border rounded">
              {persistedItems.map((item) => (
                <div key={item.adjudication_id} className="p-2.5 text-xs space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-semibold text-app-heading">
                      {item.entity_ids[0]} ↔ {item.entity_ids[1]}
                    </span>
                    <div className="flex items-center gap-2">
                      <span
                        className={`px-1.5 py-0.5 rounded text-[10px] font-mono border ${
                          item.decision === "must_link"
                            ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/20"
                            : "bg-rose-500/10 text-rose-600 dark:text-rose-400 border-rose-500/20"
                        }`}
                      >
                        {item.decision}
                      </span>
                      <button
                        type="button"
                        onClick={() => handleLoadForRetry(item)}
                        className="text-[11px] text-app-muted hover:text-app-heading underline cursor-pointer"
                      >
                        Load
                      </button>
                    </div>
                  </div>
                  <div className="text-[11px] text-app-muted font-mono">
                    id: {item.adjudication_id} · run: {item.run_id} · by: {item.adjudicated_by}
                  </div>
                  {item.rationale && (
                    <div className="text-[11px] text-app-text">{item.rationale}</div>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
};
