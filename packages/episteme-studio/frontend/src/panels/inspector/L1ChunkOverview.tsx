import React, { useState } from "react";
import { Check, Copy, ExternalLink } from "lucide-react";
import { EvidenceTrail, StudioEdge, StudioNode } from "../../api/types";
import { Button } from "../../ui/Button";
import { useDocViewerStore } from "../../store/docViewerStore";
import { RelationSection } from "./RelationSection";

interface L1ChunkOverviewProps {
  node: StudioNode;
  runId?: string | null;
  inboundEdges: StudioEdge[];
  outboundEdges: StudioEdge[];
  nodesMap: Map<string, StudioNode>;
  evidence?: EvidenceTrail | null;
  onSelectNode: (nodeId: string) => void;
  onHoverEdge?: (edge: StudioEdge | null) => void;
  onPinEdge?: (edge: StudioEdge) => void;
  onNotify?: (msg: string) => void;
}

export const L1ChunkOverview: React.FC<L1ChunkOverviewProps> = ({
  node,
  runId,
  inboundEdges,
  outboundEdges,
  nodesMap,
  evidence,
  onSelectNode,
  onHoverEdge,
  onPinEdge,
  onNotify,
}) => {
  const [copiedText, setCopiedText] = useState(false);

  const chunkText = (node.props?.text as string | undefined) || "";
  const sourceDocId = node.props?.source_doc_id as string | undefined;
  const chapterId = node.props?.chapter_id as string | undefined;
  const seqIdx = node.props?.sequence_index as number | undefined;
  const tokenCount = node.props?.token_count as number | undefined;
  const textAnchor = node.props?.text_anchor as Record<string, any> | undefined;

  const handleCopy = () => {
    if (!chunkText) return;
    navigator.clipboard.writeText(chunkText);
    setCopiedText(true);
    onNotify?.("Copied chunk text");
    setTimeout(() => setCopiedText(false), 1800);
  };

  return (
    <div className="space-y-4">
      {/* Document & Sequence Metadata */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between pb-1 border-b border-app-border">
          <span className="text-small font-semibold text-app-heading">Source Context</span>
          {runId && (
            <Button
              variant="ghost"
              onClick={() =>
                useDocViewerStore.getState().openDocViewer({
                  runId,
                  chunkId: node.id,
                })
              }
              className="h-5 px-1.5 flex items-center gap-1 text-fine text-app-muted hover:text-app-heading"
            >
              <span>Open in Docs</span>
              <ExternalLink className="w-3 h-3" />
            </Button>
          )}
        </div>

        <div className="divide-y divide-app-border-subtle text-fine">
          {sourceDocId && (
            <div className="grid grid-cols-12 gap-2 py-1 items-baseline">
              <span className="col-span-4 text-app-muted">Document</span>
              <span className="col-span-8 text-app-heading font-mono truncate" title={sourceDocId}>
                {sourceDocId}
              </span>
            </div>
          )}
          {chapterId && (
            <div className="grid grid-cols-12 gap-2 py-1 items-baseline">
              <span className="col-span-4 text-app-muted">Chapter</span>
              <span className="col-span-8 text-app-heading truncate">{chapterId}</span>
            </div>
          )}
          {(seqIdx !== undefined || tokenCount !== undefined) && (
            <div className="grid grid-cols-12 gap-2 py-1 items-baseline">
              <span className="col-span-4 text-app-muted">Position</span>
              <span className="col-span-8 text-app-heading u-num">
                {seqIdx !== undefined ? `seq #${seqIdx}` : "—"}
                {tokenCount !== undefined ? ` · ${tokenCount} tokens` : ""}
              </span>
            </div>
          )}
          {textAnchor?.page !== undefined && textAnchor?.page !== null && (
            <div className="grid grid-cols-12 gap-2 py-1 items-baseline">
              <span className="col-span-4 text-app-muted">Page</span>
              <span className="col-span-8 text-app-heading u-num">p. {textAnchor.page}</span>
            </div>
          )}
        </div>
      </div>

      {/* Chunk / Document Text */}
      {chunkText && (
        <div className="space-y-1.5">
          <div className="flex items-center justify-between pb-1 border-b border-app-border">
            <span className="text-small font-semibold text-app-heading">Chunk Text</span>
            <Button
              variant="ghost"
              onClick={handleCopy}
              className="h-5 px-1.5 flex items-center gap-1 text-fine text-app-muted hover:text-app-heading"
            >
              {copiedText ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
              <span>{copiedText ? "Copied" : "Copy"}</span>
            </Button>
          </div>
          <blockquote className="text-small leading-relaxed text-app-heading select-text border-l border-app-border pl-3 py-0.5">
            {chunkText}
          </blockquote>
        </div>
      )}

      {/* Connected Mentions / Claims */}
      <div className="space-y-3 pt-1">
        <RelationSection
          direction="in"
          title="Extracted & Referencing Nodes"
          edges={inboundEdges}
          nodesMap={nodesMap}
          runId={runId}
          evidence={evidence}
          onSelectNode={onSelectNode}
          onHoverEdge={onHoverEdge}
          onPinEdge={onPinEdge}
        />
        <RelationSection
          direction="out"
          title="Outgoing Links"
          edges={outboundEdges}
          nodesMap={nodesMap}
          runId={runId}
          evidence={evidence}
          onSelectNode={onSelectNode}
          onHoverEdge={onHoverEdge}
          onPinEdge={onPinEdge}
        />
      </div>
    </div>
  );
};
