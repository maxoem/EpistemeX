import React, {useState} from "react";
import {CheckCircle2, Download, Trash2, X} from "lucide-react";
import type {
  ExportCurationLedgerResponse,
  ReviewStagingState,
  StagedReviewOperation,
} from "../api/types";
import {Button, IconButton} from "../ui/Button";
import {Field, Input} from "../ui/Field";
import {formatActionLabel} from "./review/reviewUtils";

export interface StagingDrawerProps {
  open: boolean;
  runId: string;
  staging: ReviewStagingState | undefined;
  isBusy: boolean;
  lastExport: ExportCurationLedgerResponse | null;
  exportError: string | null;
  onClose: () => void;
  onUnstage: (op: StagedReviewOperation) => void;
  onExportLedger: (reviewerId: string, triggerReplay: boolean) => void;
}

/**
 * Persistent non-destructive StagingDrawer (ISSUE-012 / ISSUE-153) inspecting all
 * pending RelationOverride, must_link_entities, cannot_link_entities, predicate-alias,
 * and harvested-argument deltas before compiling into EpistemicCurationLedger.
 */
export const StagingDrawer: React.FC<StagingDrawerProps> = ({
  open,
  runId,
  staging,
  isBusy,
  lastExport,
  exportError,
  onClose,
  onUnstage,
  onExportLedger,
}) => {
  const [reviewerId, setReviewerId] = useState("studio-reviewer");

  if (!open) return null;

  const ops = staging?.staged_operations ?? [];

  return (
    <aside
      aria-label="Curation Staging Drawer"
      className="fixed inset-y-0 right-0 z-40 w-[440px] max-w-[92vw] border-l border-app-border bg-app-surface shadow-xl flex flex-col"
    >
      {/* Header */}
      <div className="h-12 px-4 border-b border-app-border flex items-center justify-between shrink-0">
        <div>
          <h2 className="text-small font-semibold text-app-heading">
            Non-Destructive Staging Drawer
          </h2>
          <p className="text-fine text-app-muted font-mono">
            {runId} · {ops.length} delta(s)
          </p>
        </div>
        <IconButton
          size="compact"
          aria-label="Close Staging Drawer"
          onClick={onClose}
        >
          <X className="size-4" />
        </IconButton>
      </div>

      {/* Ledger Delta Breakdown */}
      <div className="grid grid-cols-3 gap-2 p-3 border-b border-app-border-subtle bg-app-bg text-fine">
        <div className="rounded-cell border border-app-border bg-app-surface p-2">
          <div className="text-app-muted">must_link</div>
          <div className="font-mono font-semibold text-app-heading u-num">
            {staging?.must_link_count ?? 0}
          </div>
        </div>
        <div className="rounded-cell border border-app-border bg-app-surface p-2">
          <div className="text-app-muted">cannot_link</div>
          <div className="font-mono font-semibold text-app-heading u-num">
            {staging?.cannot_link_count ?? 0}
          </div>
        </div>
        <div className="rounded-cell border border-app-border bg-app-surface p-2">
          <div className="text-app-muted">RelationOverride</div>
          <div className="font-mono font-semibold text-app-heading u-num">
            {staging?.relation_override_count ?? 0}
          </div>
        </div>
        <div className="rounded-cell border border-app-border bg-app-surface p-2">
          <div className="text-app-muted">modality</div>
          <div className="font-mono font-semibold text-app-heading u-num">
            {staging?.modality_override_count ?? 0}
          </div>
        </div>
        <div className="rounded-cell border border-app-border bg-app-surface p-2">
          <div className="text-app-muted">aliases</div>
          <div className="font-mono font-semibold text-app-heading u-num">
            {staging?.predicate_alias_count ?? 0}
          </div>
        </div>
        <div className="rounded-cell border border-app-border bg-app-surface p-2">
          <div className="text-app-muted">preserved</div>
          <div className="font-mono font-semibold text-app-heading u-num">
            {staging?.preserved_tension_count ?? 0}
          </div>
        </div>
      </div>

      {/* Staged Operations List */}
      <div className="flex-1 overflow-y-auto p-3 space-y-2">
        {ops.length === 0 ? (
          <div className="rounded-cell border border-app-border bg-app-bg p-6 text-center text-fine text-app-muted">
            No staged operations yet. Triage items in the queues to stage non-destructive deltas.
          </div>
        ) : (
          ops.map((op) => (
            <div
              key={op.operation_id}
              className="rounded-cell border border-app-border bg-app-bg p-2.5 flex items-start justify-between gap-2"
            >
              <div className="min-w-0 space-y-1">
                <div className="flex items-center gap-1.5">
                  <span className="rounded-cell border border-app-border bg-app-surface px-1.5 py-0.5 font-mono text-fine text-app-heading">
                    {formatActionLabel(op.action)}
                  </span>
                  <span className="font-mono text-fine text-app-muted truncate">
                    {op.queue}
                  </span>
                </div>
                <div className="font-mono text-fine text-app-text truncate">
                  {(op.target_ids ?? []).join(" ↔ ") || op.item_id}
                </div>
                {op.mapped_predicate && (
                  <div className="font-mono text-fine text-app-muted">
                    {op.predicate} → {op.mapped_predicate}
                  </div>
                )}
              </div>
              <IconButton
                size="compact"
                aria-label={`Unstage ${op.item_id}`}
                title="Remove from staging buffer"
                disabled={isBusy}
                onClick={() => onUnstage(op)}
              >
                <Trash2 className="size-3.5" />
              </IconButton>
            </div>
          ))
        )}
      </div>

      {/* Export Footer */}
      <div className="border-t border-app-border p-4 space-y-3 bg-app-surface shrink-0">
        <Field label="Reviewer Provenance">
          {(controlProps) => (
            <Input
              {...controlProps}
              value={reviewerId}
              onChange={(e) => setReviewerId(e.target.value)}
              placeholder="studio-reviewer"
            />
          )}
        </Field>

        {exportError && (
          <div className="rounded-cell border border-app-danger/40 bg-app-danger/10 p-2 text-fine text-app-danger">
            {exportError}
          </div>
        )}

        {lastExport && (
          <div className="rounded-cell border border-app-success/40 bg-app-success/10 p-2.5 text-fine space-y-1">
            <div className="flex items-center gap-1.5 font-medium text-app-heading">
              <CheckCircle2 className="size-3.5 text-app-success" />
              <span>Exported EpistemicCurationLedger</span>
            </div>
            <div className="font-mono text-app-muted break-all">
              sha256: {lastExport.ledger_fingerprint}
            </div>
            <div className="font-mono text-app-muted truncate" title={lastExport.ledger_path}>
              {lastExport.ledger_path}
            </div>
          </div>
        )}

        <div className="flex items-center gap-2">
          <Button
            variant="primary"
            disabled={isBusy || ops.length === 0}
            onClick={() => onExportLedger(reviewerId.trim() || "studio-reviewer", false)}
          >
            <Download className="size-3.5" />
            <span>Export Ledger JSON</span>
          </Button>
          <Button
            variant="secondary"
            disabled={isBusy || ops.length === 0}
            title="Export ledger and trigger optional [worker] replay"
            onClick={() => onExportLedger(reviewerId.trim() || "studio-reviewer", true)}
          >
            <span>Export &amp; Replay</span>
          </Button>
        </div>
      </div>
    </aside>
  );
};
