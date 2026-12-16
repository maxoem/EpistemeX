import React from "react";
import { CheckCircle2, ShieldAlert, Sparkles } from "lucide-react";
import type { BenchmarkDescriptor } from "../../../api/types";

interface GraphQASpecializationTabProps {
  benchmark: BenchmarkDescriptor;
}

const REGIME_DESCRIPTIONS: Record<string, string> = {
  zero_memorization:
    "Strictly post-cutoff or synthetic corpus with zero pretraining memorization exposure.",
  closed_book_stratified:
    "Stratified by canonical closed-book zero-context baseline to isolate parametric memorization.",
  counterfactual:
    "Counterfactual entity/relation substitutions where parametric memory conflicts with gold context.",
  legacy_uncontrolled:
    "Legacy QA benchmark without explicit parametric memorization stratification.",
};

export const GraphQASpecializationTab: React.FC<GraphQASpecializationTabProps> = ({
  benchmark,
}) => {
  const details = benchmark.graph_qa_details;

  if (!details) {
    return (
      <div className="p-8 text-center text-xs text-app-muted font-sans">
        No Graph-QA reference metadata available for this benchmark.
      </div>
    );
  }

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="max-w-4xl mx-auto w-full py-6 px-4 space-y-6 font-sans">
        <div className="space-y-1.5">
          <h2 className="font-display font-medium text-sm text-app-heading tracking-tight">
            Graph-QA Memorization Regime & Upper-Bound Specification
          </h2>
          <p className="text-xs text-app-muted">
            Suite 15 Tier 2 schema-agnostic 5-condition Graph-QA reference metadata projected from{" "}
            <span className="font-mono text-app-text">GraphQABenchmarkReference</span>.
          </p>
        </div>

        {/* Summary Badges */}
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-medium bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/30">
            <Sparkles className="w-3.5 h-3.5" />
            <span>Regime: {details.corpus_regime}</span>
          </span>

          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-medium bg-app-subtle text-app-heading border border-app-border">
            Upper Bound: {details.upper_bound_kind ?? "unspecified"}
          </span>

          {details.has_canonical_closed_book_mask ? (
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-medium bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/30">
              <CheckCircle2 className="w-3.5 h-3.5" />
              <span>
                ClosedBook Mask ({details.canonical_closed_book_mask_size} items)
              </span>
            </span>
          ) : (
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-medium bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/30">
              <ShieldAlert className="w-3.5 h-3.5" />
              <span>No ClosedBook Mask</span>
            </span>
          )}
        </div>

        {/* Structured Spec Table */}
        <div className="border border-app-border rounded-md overflow-hidden bg-app-surface/30 divide-y divide-app-border text-xs">
          <div className="flex items-center px-4 py-2.5">
            <span className="w-60 text-app-muted font-medium shrink-0">Reference Dataset ID</span>
            <span className="font-mono text-app-heading">{details.dataset_id}</span>
          </div>

          <div className="flex items-start px-4 py-2.5">
            <span className="w-60 text-app-muted font-medium shrink-0">Corpus Regime</span>
            <div className="space-y-0.5">
              <span className="font-mono text-app-heading">{details.corpus_regime}</span>
              <p className="text-[11px] text-app-muted">
                {REGIME_DESCRIPTIONS[details.corpus_regime] || ""}
              </p>
            </div>
          </div>

          <div className="flex items-center px-4 py-2.5">
            <span className="w-60 text-app-muted font-medium shrink-0">
              Condition 5 Upper-Bound Kind
            </span>
            <span className="font-mono text-app-heading">
              {details.upper_bound_kind ?? "—"}
            </span>
          </div>

          <div className="flex items-center px-4 py-2.5">
            <span className="w-60 text-app-muted font-medium shrink-0">Query Count</span>
            <span className="tabular-nums font-medium text-app-heading">
              {details.item_count} queries
            </span>
          </div>

          <div className="flex items-center px-4 py-2.5">
            <span className="w-60 text-app-muted font-medium shrink-0">
              Canonical Closed-Book Mask
            </span>
            <span className="font-mono text-app-text">
              {details.has_canonical_closed_book_mask
                ? `Present (${details.canonical_closed_book_mask_size} entries)`
                : "Absent"}
            </span>
          </div>

          <div className="flex items-center px-4 py-2.5">
            <span className="w-60 text-app-muted font-medium shrink-0">
              Canonical Mask Reader Fingerprint
            </span>
            <span className="font-mono text-[11px] text-app-muted break-all">
              {details.canonical_mask_reader_fingerprint || "—"}
            </span>
          </div>
        </div>
      </div>
    </div>
  );
};
