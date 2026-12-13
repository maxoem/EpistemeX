import React from "react";
import { EvidenceTrail } from "../../api/types";
import { CiteChip, QuotedText } from "../../ui/Provenance";
import { useDocViewerStore } from "../../store/docViewerStore";

interface ProvenanceTabProps {
  evidence: EvidenceTrail | null;
  isLoading: boolean;
  runId?: string | null;
}

export const ProvenanceTab: React.FC<ProvenanceTabProps> = ({
  evidence,
  isLoading,
  runId,
}) => {
  if (isLoading) {
    return (
      <div className="py-4 text-center text-app-muted text-small">
        Loading evidence trail...
      </div>
    );
  }

  if (!evidence || evidence.chunks.length === 0) {
    return (
      <div className="py-4 text-center text-app-muted text-small">
        No source text chunks attached to this node.
      </div>
    );
  }

  return (
    <div className="divide-y divide-app-border-subtle space-y-3">
      {evidence.chunks.map((chunk, idx) => {
        const primarySpan = chunk.spans?.[0];
        const spanLabel = primarySpan
          ? primarySpan.mode === "exact"
            ? `(${primarySpan.start_char}..${primarySpan.end_char})`
            : primarySpan.mode === "substring"
            ? "substring"
            : primarySpan.mode
          : undefined;

        return (
          <div
            key={chunk.chunk_id || idx}
            id={`chunk-${chunk.chunk_id}`}
            className="u-chunk pt-2 first:pt-0 space-y-1.5"
          >
            <div className="flex items-center justify-between gap-2 text-fine text-app-muted">
              <div className="flex min-w-0 items-center gap-1.5">
                <CiteChip
                  index={idx + 1}
                  chunkId={chunk.chunk_id}
                  spanLabel={spanLabel}
                  text={chunk.text}
                  startChar={primarySpan?.mode === "exact" ? primarySpan.start_char : null}
                  endChar={primarySpan?.mode === "exact" ? primarySpan.end_char : null}
                  highlightSubstring={
                    primarySpan?.mode === "substring" ? primarySpan.text : null
                  }
                  onJumpToChunk={(targetChunkId) => {
                    if (runId) {
                      useDocViewerStore.getState().openDocViewer({
                        runId,
                        chunkId: targetChunkId,
                      });
                    }
                    const el = document.getElementById(`chunk-${targetChunkId}`);
                    if (el) {
                      el.scrollIntoView({ block: "nearest" });
                      el.classList.remove("u-flash");
                      void el.offsetWidth;
                      el.classList.add("u-flash");
                    }
                  }}
                />
                <span
                  className="font-mono text-app-heading font-medium truncate max-w-[165px]"
                  title={chunk.chunk_id}
                >
                  {chunk.chunk_id}
                </span>
              </div>

              <div className="flex items-center gap-1.5 flex-wrap justify-end u-num">
                {chunk.spans.map((s, sIdx) => (
                  <React.Fragment key={sIdx}>
                    {s.page !== null && s.page !== undefined && (
                      <span title="Page number">p.{s.page}</span>
                    )}
                    {s.table_id && <span title="Table anchor">Table {s.table_id}</span>}
                    {s.figure_id && <span title="Figure anchor">Fig. {s.figure_id}</span>}
                    {s.formula_id && <span title="Formula anchor">Eq. {s.formula_id}</span>}
                    <span
                      className="font-mono"
                      title={
                        s.mode === "exact"
                          ? `Exact Character Span (${s.start_char ?? 0}..${s.end_char ?? 0})`
                          : s.mode === "substring"
                          ? "Substring Match in Chunk"
                          : `Anchor mode: ${s.mode}`
                      }
                    >
                      {s.mode === "exact"
                        ? `(${s.start_char}..${s.end_char})`
                        : s.mode === "substring"
                        ? "substring"
                        : s.mode === "whole_chunk"
                        ? "full"
                        : s.mode}
                    </span>
                  </React.Fragment>
                ))}
              </div>
            </div>

            <div className="text-app-heading text-small leading-relaxed border-l border-app-border pl-3 py-0.5 select-text">
              <QuotedText
                text={chunk.text}
                startChar={primarySpan?.mode === "exact" ? primarySpan.start_char : null}
                endChar={primarySpan?.mode === "exact" ? primarySpan.end_char : null}
                highlightSubstring={
                  primarySpan?.mode === "substring" ? primarySpan.text : null
                }
              />
            </div>
          </div>
        );
      })}
    </div>
  );
};
