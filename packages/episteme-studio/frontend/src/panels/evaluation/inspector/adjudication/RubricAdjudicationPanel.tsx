import React, { useCallback, useEffect, useMemo, useState } from "react";
import { CheckCircle2, ClipboardCheck, RefreshCw, ShieldAlert, Trash2 } from "lucide-react";
import { api } from "../../../../api/client";
import type {
  EvaluationCurationExport,
  EvaluationRubric,
  RubricAdjudicationItem,
  RubricRatingSubmission,
} from "../../../../api/types";
import {
  buildRubricAdjudicationId,
  formatAdjudicationError,
  formatKrippendorffAlpha,
} from "./adjudicationUtils";

export interface RubricAdjudicationPanelProps {
  defaultRunId: string;
}

export const RubricAdjudicationPanel: React.FC<RubricAdjudicationPanelProps> = ({
  defaultRunId,
}) => {
  const [definitions, setDefinitions] = useState<EvaluationRubric[]>([]);
  const [persistedItems, setPersistedItems] = useState<RubricAdjudicationItem[]>([]);
  const [stagedItems, setStagedItems] = useState<RubricRatingSubmission[]>([]);
  const [curationExport, setCurationExport] = useState<EvaluationCurationExport | null>(null);

  const [selectedRubricId, setSelectedRubricId] = useState("");
  const [selectedCriterionName, setSelectedCriterionName] = useState("");
  const [runId, setRunId] = useState(defaultRunId);
  const [artifactRef, setArtifactRef] = useState("");
  const [reviewerId, setReviewerId] = useState("reviewer-1");
  const [selectedLevel, setSelectedLevel] = useState("");
  const [notes, setNotes] = useState("");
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
      const [defs, items] = await Promise.all([
        api.listRubricDefinitions(),
        api.listRubricAdjudications(),
      ]);
      setDefinitions(defs);
      setPersistedItems(items);
      if (defs.length > 0 && !defs.some((d) => d.rubric_id === selectedRubricId)) {
        setSelectedRubricId(defs[0].rubric_id);
      }
    } catch (err) {
      setErrorMessage(formatAdjudicationError(err));
    } finally {
      setIsLoading(false);
    }
  }, [selectedRubricId]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const activeRubric = useMemo(
    () => definitions.find((d) => d.rubric_id === selectedRubricId) ?? null,
    [definitions, selectedRubricId]
  );

  useEffect(() => {
    if (!activeRubric || activeRubric.criteria.length === 0) {
      setSelectedCriterionName("");
      return;
    }
    if (!activeRubric.criteria.some((c) => c.name === selectedCriterionName)) {
      setSelectedCriterionName(activeRubric.criteria[0].name);
    }
  }, [activeRubric, selectedCriterionName]);

  const activeCriterion = useMemo(
    () => activeRubric?.criteria.find((c) => c.name === selectedCriterionName) ?? null,
    [activeRubric, selectedCriterionName]
  );

  useEffect(() => {
    if (!activeCriterion || activeCriterion.levels.length === 0) {
      setSelectedLevel("");
      return;
    }
    if (!activeCriterion.levels.some((l) => l.level === selectedLevel)) {
      setSelectedLevel(activeCriterion.levels[0].level);
    }
  }, [activeCriterion, selectedLevel]);

  const computedAdjudicationId = useMemo(() => {
    if (customAdjudicationId.trim()) return customAdjudicationId.trim();
    if (
      !selectedRubricId ||
      !selectedCriterionName ||
      !runId.trim() ||
      !artifactRef.trim() ||
      !reviewerId.trim()
    ) {
      return "";
    }
    return buildRubricAdjudicationId(
      selectedRubricId,
      selectedCriterionName,
      runId,
      artifactRef,
      reviewerId
    );
  }, [
    customAdjudicationId,
    selectedRubricId,
    selectedCriterionName,
    runId,
    artifactRef,
    reviewerId,
  ]);

  const handleStageJudgment = (e: React.FormEvent) => {
    e.preventDefault();
    if (
      !selectedRubricId ||
      !selectedCriterionName ||
      !runId.trim() ||
      !artifactRef.trim() ||
      !reviewerId.trim() ||
      !selectedLevel
    ) {
      setErrorMessage("Rubric, criterion, run ID, artifact ref, reviewer ID, and level are required.");
      return;
    }
    const adjId = computedAdjudicationId;
    const item: RubricRatingSubmission = {
      adjudication_id: adjId,
      artifact_ref: artifactRef.trim(),
      reviewer_id: reviewerId.trim(),
      level: selectedLevel,
      notes: notes.trim(),
    };
    setErrorMessage(null);
    setStagedItems((prev) => [...prev.filter((x) => x.adjudication_id !== adjId), item]);
    setStatusMessage(`Staged level '${selectedLevel}' for ${artifactRef.trim()}.`);
  };

  const handleSubmitBatch = async () => {
    if (!selectedRubricId || !selectedCriterionName || !runId.trim() || stagedItems.length === 0 || isSubmitting) {
      return;
    }
    setIsSubmitting(true);
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      const res = await api.recordRubricAdjudications({
        rubric_id: selectedRubricId,
        criterion: selectedCriterionName,
        run_id: runId.trim(),
        items: stagedItems,
      });
      const allItems = await api.listRubricAdjudications();
      setPersistedItems(allItems);
      setCurationExport(res.curation_export);
      setStagedItems([]);
      setCustomAdjudicationId("");
      setStatusMessage(
        `Submitted ${res.adjudicated_count} rubric judgment(s). Ledger ${res.curation_export.curation_ledger_fingerprint.slice(0, 12)}…`
      );
    } catch (err) {
      setErrorMessage(formatAdjudicationError(err));
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleLoadForRetry = (record: RubricAdjudicationItem) => {
    const j = record.judgment;
    setSelectedRubricId(j.rubric_id);
    setSelectedCriterionName(j.criterion);
    setRunId(j.run_id);
    setArtifactRef(j.artifact_ref);
    setReviewerId(j.reviewer_id);
    setSelectedLevel(j.level);
    setNotes(j.notes);
    setCustomAdjudicationId(record.adjudication_id);
    setStatusMessage(`Loaded '${record.adjudication_id}' for idempotent retry or inspection.`);
  };

  const alphaInfo = formatKrippendorffAlpha(curationExport);

  return (
    <div className="flex-1 flex flex-col h-full overflow-hidden bg-app-bg select-text">
      {/* Status & Revision Bar */}
      <div className="px-4 py-2 border-b border-app-border bg-app-surface flex flex-wrap items-center justify-between gap-2 shrink-0 text-xs">
        <div className="flex items-center gap-3">
          <span className="font-semibold text-app-heading">Rubric Rating Adjudication</span>
          <span className="text-[11px] text-app-muted">
            Rubrics: <strong className="text-app-text">{definitions.length}</strong> · Judgments:{" "}
            <strong className="text-app-text">{persistedItems.length}</strong>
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
        {/* Left: Rubric Selector + Judgment Form + Staged Batch */}
        <div className="lg:col-span-6 space-y-4">
          {definitions.length === 0 ? (
            <div className="rounded-lg border border-app-border bg-app-surface p-6 text-center text-xs text-app-muted space-y-1.5">
              <ClipboardCheck className="w-7 h-7 mx-auto opacity-30" />
              <div className="font-medium text-app-text">No Provisioned Rubrics Found</div>
              <div>
                Add validated <code className="font-mono">EvaluationRubric</code> JSON files under{" "}
                <code className="font-mono">adjudications/rubrics/*.json</code> and click Refresh.
              </div>
            </div>
          ) : (
            <form
              onSubmit={handleStageJudgment}
              className="rounded-lg border border-app-border bg-app-surface p-3 space-y-3"
            >
              <h3 className="text-xs font-semibold text-app-heading">Rate Against Provisioned Rubric</h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs">
                <label className="space-y-1">
                  <span className="text-[11px] text-app-muted">Rubric</span>
                  <select
                    value={selectedRubricId}
                    onChange={(e) => setSelectedRubricId(e.target.value)}
                    className="w-full px-2.5 py-1.5 rounded border border-app-border bg-app-bg text-app-text text-xs"
                  >
                    {definitions.map((def) => (
                      <option key={def.rubric_id} value={def.rubric_id}>
                        {def.name} ({def.rubric_id})
                      </option>
                    ))}
                  </select>
                </label>
                <label className="space-y-1">
                  <span className="text-[11px] text-app-muted">Criterion</span>
                  <select
                    value={selectedCriterionName}
                    onChange={(e) => setSelectedCriterionName(e.target.value)}
                    className="w-full px-2.5 py-1.5 rounded border border-app-border bg-app-bg text-app-text text-xs"
                  >
                    {(activeRubric?.criteria ?? []).map((c) => (
                      <option key={c.name} value={c.name}>
                        {c.name}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              {activeCriterion?.description && (
                <p className="text-[11px] text-app-muted bg-app-subtle/60 px-2.5 py-1.5 rounded border border-app-border">
                  {activeCriterion.description}
                </p>
              )}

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
                    value={reviewerId}
                    onChange={(e) => setReviewerId(e.target.value)}
                    placeholder="e.g. reviewer-1"
                    className="w-full px-2.5 py-1.5 rounded border border-app-border bg-app-bg text-app-text font-mono text-xs"
                    required
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[11px] text-app-muted">Artifact Ref</span>
                  <input
                    type="text"
                    value={artifactRef}
                    onChange={(e) => setArtifactRef(e.target.value)}
                    placeholder="e.g. artifact:claim_42"
                    className="w-full px-2.5 py-1.5 rounded border border-app-border bg-app-bg text-app-text font-mono text-xs"
                    required
                  />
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

              {/* Rating Levels */}
              <div className="space-y-1.5">
                <span className="text-[11px] text-app-muted">Rating Level</span>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  {(activeCriterion?.levels ?? []).map((lvl) => {
                    const isSelected = selectedLevel === lvl.level;
                    return (
                      <button
                        key={lvl.level}
                        type="button"
                        onClick={() => setSelectedLevel(lvl.level)}
                        className={`text-left p-2 rounded border text-xs transition-colors cursor-pointer ${
                          isSelected
                            ? "border-app-accent bg-app-accent/10 text-app-heading"
                            : "border-app-border bg-app-bg text-app-text hover:bg-app-subtle"
                        }`}
                      >
                        <div className="flex items-center justify-between font-medium">
                          <span>{lvl.label || lvl.level}</span>
                          <span className="font-mono text-[11px] text-app-muted">
                            {lvl.level} · {lvl.score}
                          </span>
                        </div>
                        {lvl.description && (
                          <div className="text-[11px] text-app-muted mt-0.5">{lvl.description}</div>
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>

              <label className="block space-y-1 text-xs">
                <span className="text-[11px] text-app-muted">Notes</span>
                <input
                  type="text"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  placeholder="Optional justification or source reference"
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
                  Stage Judgment
                </button>
              </div>
            </form>
          )}

          {/* Staged Batch */}
          <section className="rounded-lg border border-app-border bg-app-surface p-3 space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-semibold text-app-heading">
                Staged Judgments ({stagedItems.length})
              </h3>
              <button
                type="button"
                disabled={stagedItems.length === 0 || isSubmitting}
                onClick={handleSubmitBatch}
                className="px-3 py-1.5 rounded text-xs font-medium bg-emerald-600 text-white hover:bg-emerald-500 disabled:opacity-40 cursor-pointer disabled:cursor-not-allowed"
              >
                {isSubmitting ? "Submitting…" : `Submit Batch (${stagedItems.length})`}
              </button>
            </div>
            {stagedItems.length === 0 ? (
              <p className="text-[11px] text-app-muted">No rubric judgments staged.</p>
            ) : (
              <div className="divide-y divide-app-border border border-app-border rounded">
                {stagedItems.map((item) => (
                  <div
                    key={item.adjudication_id}
                    className="p-2 flex items-center justify-between gap-2 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="font-mono text-[11px] text-app-heading truncate">
                        {item.artifact_ref} → {item.level}
                      </div>
                      <div className="text-[10px] text-app-muted font-mono truncate">
                        {item.adjudication_id} · reviewer: {item.reviewer_id}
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
                      title="Remove staged judgment"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>

        {/* Right: Persisted Rubric Judgments */}
        <section className="lg:col-span-6 rounded-lg border border-app-border bg-app-surface p-3 flex flex-col min-h-[300px]">
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-xs font-semibold text-app-heading">
              Persisted Rubric Judgments ({persistedItems.length})
            </h3>
            <span className="text-[11px] text-app-muted">
              Immutable provenance & rubric fingerprint
            </span>
          </div>
          {persistedItems.length === 0 ? (
            <div className="flex-1 flex items-center justify-center text-xs text-app-muted">
              No persisted rubric judgments yet.
            </div>
          ) : (
            <div className="flex-1 overflow-y-auto divide-y divide-app-border border border-app-border rounded">
              {persistedItems.map((record) => {
                const j = record.judgment;
                return (
                  <div key={record.adjudication_id} className="p-2.5 text-xs space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono font-semibold text-app-heading truncate">
                        {j.rubric_id} / {j.criterion} → {j.level} ({j.score})
                      </span>
                      <button
                        type="button"
                        onClick={() => handleLoadForRetry(record)}
                        className="text-[11px] text-app-muted hover:text-app-heading underline cursor-pointer shrink-0"
                      >
                        Load
                      </button>
                    </div>
                    <div className="text-[11px] text-app-muted font-mono truncate">
                      artifact: {j.artifact_ref} · reviewer: {j.reviewer_id} · run: {j.run_id}
                    </div>
                    <div className="text-[10px] text-app-muted font-mono truncate">
                      id: {record.adjudication_id} · fp: {record.rubric_fingerprint.slice(0, 12)}…
                    </div>
                    {j.notes && <div className="text-[11px] text-app-text">{j.notes}</div>}
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </div>
  );
};
