import React from "react";
import {AlertTriangle, CheckCircle2, Layers, ShieldAlert} from "lucide-react";
import type {ReviewSummary} from "../../api/types";
import {Button} from "../../ui/Button";

export interface ReviewOverviewProps {
  summary: ReviewSummary | undefined;
  isLoading: boolean;
  onOpenStagingDrawer: () => void;
}

/**
 * Single-row ReviewOverview header (adapted from Utopia ReviewOverview)
 * displaying open queue counts, T0/volatile bottlenecks, staged ledger deltas,
 * and Krippendorff's α agreement when available.
 */
export const ReviewOverview: React.FC<ReviewOverviewProps> = ({
  summary,
  isLoading,
  onOpenStagingDrawer,
}) => {
  const openCount = summary?.total_open ?? 0;
  const highImpact = summary?.high_impact_count ?? 0;
  const stagedDeltas = summary?.staged_ledger_delta_count ?? 0;
  const preservedCount = summary?.total_preserved ?? 0;
  const alpha = summary?.krippendorff_alpha;

  return (
    <header className="border-b border-app-border bg-app-surface px-5 py-3 flex flex-wrap items-center justify-between gap-4 shrink-0">
      <div className="flex flex-wrap items-center gap-5">
        <div>
          <h1 className="text-body font-semibold text-app-heading">
            Epistemic Review &amp; Curation
          </h1>
          <p className="text-fine text-app-muted">
            {isLoading
              ? "Projecting 6 epistemic queues..."
              : `Run ${summary?.run_id ?? "—"} · Non-destructive staging to EpistemicCurationLedger`}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="rounded-cell border border-app-border bg-app-bg px-3 py-1.5 flex items-center gap-2">
            <Layers className="size-3.5 text-app-muted" />
            <span className="text-fine text-app-muted">Open</span>
            <span className="font-mono text-small font-semibold text-app-heading u-num">
              {openCount}
            </span>
          </div>

          <div className="rounded-cell border border-app-border bg-app-bg px-3 py-1.5 flex items-center gap-2">
            <AlertTriangle className="size-3.5 text-app-warning" />
            <span className="text-fine text-app-muted">T0 / Volatile</span>
            <span className="font-mono text-small font-semibold text-app-heading u-num">
              {highImpact}
            </span>
          </div>

          <div className="rounded-cell border border-app-border bg-app-bg px-3 py-1.5 flex items-center gap-2">
            <ShieldAlert className="size-3.5 text-app-accent" />
            <span className="text-fine text-app-muted">Preserved</span>
            <span className="font-mono text-small font-semibold text-app-heading u-num">
              {preservedCount}
            </span>
          </div>

          <div className="rounded-cell border border-app-border bg-app-bg px-3 py-1.5 flex items-center gap-2">
            <CheckCircle2 className="size-3.5 text-app-success" />
            <span className="text-fine text-app-muted">Krippendorff α</span>
            <span className="font-mono text-small font-semibold text-app-heading u-num">
              {alpha !== null && alpha !== undefined ? alpha.toFixed(3) : "—"}
            </span>
          </div>
        </div>
      </div>

      <div className="flex items-center gap-2">
        <Button
          variant={stagedDeltas > 0 ? "primary" : "secondary"}
          onClick={onOpenStagingDrawer}
        >
          <span>Staging Drawer</span>
          <span className="rounded-cell bg-app-bg/20 px-1.5 py-0.5 font-mono text-fine u-num">
            {stagedDeltas}
          </span>
        </Button>
      </div>
    </header>
  );
};
