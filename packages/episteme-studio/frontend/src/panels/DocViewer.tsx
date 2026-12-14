import React, { useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, FileText, Layers, Link2, Sparkles } from "lucide-react";
import { Dialog } from "@/ui/Dialog";
import { Button } from "@/ui/Button";
import { QuotedText } from "@/ui/Provenance";
import { useRunDocumentQuery, useRunDocumentsQuery } from "../api/queries";
import { useDocViewerStore } from "../store/docViewerStore";
import { useRunsStore } from "../store/runsStore";
import { useNavigationStore } from "../store/navigationStore";
import type { DocumentBacklink, DocumentChunk } from "../api/types";
import {
  formatChunkOffsetLabel,
  groupBacklinksByLayer,
  sortDocumentChunks,
} from "./docViewerUtils";

export interface DocViewerContentProps {
  runId: string | null;
  docId?: string | null;
  targetChunkId?: string | null;
  enabled?: boolean;
  onSelectDoc: (docId: string) => void;
  onJumpToChunk: (chunkId: string) => void;
  onBacklinkNavigate: (link: DocumentBacklink) => void;
}

const DocViewerContent: React.FC<DocViewerContentProps> = ({
  runId,
  docId = null,
  targetChunkId = null,
  enabled = true,
  onSelectDoc,
  onJumpToChunk,
  onBacklinkNavigate,
}) => {
  const [activeBacklink, setActiveBacklink] = useState<DocumentBacklink | null>(
    null,
  );

  const documentsQuery = useRunDocumentsQuery(enabled ? runId : null);
  const documents = documentsQuery.data ?? [];

  const resolvedDocId = useMemo(() => {
    if (docId) return docId;
    return documents[0]?.doc_id ?? null;
  }, [docId, documents]);

  const documentDetailQuery = useRunDocumentQuery(
    enabled ? runId : null,
    enabled ? resolvedDocId : null,
  );
  const docDetail = documentDetailQuery.data;

  const orderedChunks = useMemo(
    () => sortDocumentChunks(docDetail?.chunks),
    [docDetail?.chunks],
  );

  useEffect(() => {
    if (!enabled || !targetChunkId || orderedChunks.length === 0) return;
    const el = document.getElementById(`chunk-${targetChunkId}`);
    if (el) {
      el.scrollIntoView({ block: "center" });
      el.classList.remove("u-flash");
      void el.offsetWidth;
      el.classList.add("u-flash");
    }
  }, [enabled, targetChunkId, orderedChunks]);

  return (
    <div className="flex flex-1 min-h-0 overflow-hidden">
      {/* Left Rail: Document Index */}
      <aside className="w-64 shrink-0 border-r border-app-border bg-app-bg overflow-y-auto p-2 space-y-1">
        <div className="px-2 py-1 text-fine font-semibold uppercase tracking-wider text-app-muted">
          Source Documents ({documents.length})
        </div>
        {documentsQuery.isLoading && (
          <div className="px-2 py-3 text-small text-app-muted">
            Loading documents…
          </div>
        )}
        {!documentsQuery.isLoading && documents.length === 0 && (
          <div className="px-2 py-3 text-small text-app-muted">
            No L1 documents indexed for this run.
          </div>
        )}
        {documents.map((doc) => {
          const isSelected = doc.doc_id === resolvedDocId;
          return (
            <button
              key={doc.doc_id}
              type="button"
              onClick={() => {
                setActiveBacklink(null);
                onSelectDoc(doc.doc_id);
              }}
              className={`app-control w-full text-left rounded-cell px-2.5 py-2 border transition-colors ${
                isSelected
                  ? "bg-app-surface border-app-border text-app-heading"
                  : "bg-transparent border-transparent text-app-text hover:bg-app-subtle"
              }`}
            >
              <div className="flex items-center gap-1.5 min-w-0">
                <FileText className="w-3.5 h-3.5 shrink-0 text-app-muted" />
                <span className="truncate text-small font-medium">
                  {doc.title || doc.doc_id}
                </span>
              </div>
              <div className="mt-1 flex items-center gap-2 text-fine font-mono text-app-muted u-num">
                <span>{doc.chunk_count ?? 0} chunks</span>
                <span>·</span>
                <span>L2:{doc.l2_count ?? 0}</span>
                <span>L3:{doc.l3_count ?? 0}</span>
              </div>
            </button>
          );
        })}
      </aside>

      {/* Main Pane: Ordered L1 Chunks & L2/L3 Span Backlinks */}
      <div className="flex-1 min-w-0 overflow-y-auto p-4 space-y-3 bg-app-surface">
        {documentDetailQuery.isLoading && (
          <div className="text-small text-app-muted py-6 text-center">
            Loading L1 chunks and backlinks…
          </div>
        )}

        {!documentDetailQuery.isLoading && orderedChunks.length === 0 && (
          <div className="text-small text-app-muted py-6 text-center">
            Select a document to inspect its L1 chunks and L2/L3 span anchors.
          </div>
        )}

        {orderedChunks.map((chunk: DocumentChunk) => {
          const isTarget = targetChunkId === chunk.chunk_id;
          const { l2, l3 } = groupBacklinksByLayer(chunk.backlinks);
          const highlightLink =
            activeBacklink &&
            chunk.backlinks?.some((b) => b.target_id === activeBacklink.target_id)
              ? activeBacklink
              : null;

          return (
            <section
              key={chunk.chunk_id}
              id={`chunk-${chunk.chunk_id}`}
              className={`u-chunk rounded-cell border p-3 space-y-2 transition-colors ${
                isTarget
                  ? "border-app-heading bg-app-subtle/60"
                  : "border-app-border bg-app-bg"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-app-border-subtle pb-1.5">
                <div className="flex items-center gap-2 font-mono text-fine text-app-muted">
                  <span className="px-1.5 py-0.5 rounded-cell bg-app-subtle border border-app-border text-app-heading font-semibold u-num">
                    #{chunk.chunk_index}
                  </span>
                  <span className="truncate max-w-[16rem]" title={chunk.chunk_id}>
                    {chunk.chunk_id}
                  </span>
                </div>
                <div className="flex items-center gap-2 font-mono text-fine text-app-muted u-num">
                  <span>{formatChunkOffsetLabel(chunk)}</span>
                  {!isTarget && (
                    <Button
                      variant="ghost"
                      className="px-1.5 py-0.5 text-fine"
                      onClick={() => onJumpToChunk(chunk.chunk_id)}
                    >
                      Focus
                    </Button>
                  )}
                </div>
              </div>

              <div className="text-small leading-relaxed text-app-text">
                <QuotedText
                  text={chunk.text}
                  startChar={highlightLink?.start_char ?? null}
                  endChar={highlightLink?.end_char ?? null}
                />
              </div>

              {(l2.length > 0 || l3.length > 0) && (
                <div className="pt-1.5 border-t border-app-border-subtle flex flex-wrap items-center gap-1.5">
                  <span className="inline-flex items-center gap-1 text-fine font-mono text-app-muted mr-1">
                    <Link2 className="w-3 h-3" />
                    Backlinks:
                  </span>
                  {l2.map((link) => (
                    <button
                      key={`l2-${link.target_id}-${link.start_char ?? "none"}`}
                      type="button"
                      onMouseEnter={() => setActiveBacklink(link)}
                      onMouseLeave={() => setActiveBacklink(null)}
                      onClick={() => onBacklinkNavigate(link)}
                      className="app-control inline-flex items-center gap-1 rounded-cell border border-app-border bg-app-subtle px-1.5 py-0.5 text-fine text-app-heading hover:bg-app-hover"
                      title={`Jump to L2 ${link.target_type}: ${link.label}`}
                    >
                      <Layers className="w-2.5 h-2.5 text-app-muted" />
                      <span className="font-mono">L2</span>
                      <span className="truncate max-w-[12rem]">{link.label}</span>
                    </button>
                  ))}
                  {l3.map((link) => (
                    <button
                      key={`l3-${link.target_id}-${link.start_char ?? "none"}`}
                      type="button"
                      onMouseEnter={() => setActiveBacklink(link)}
                      onMouseLeave={() => setActiveBacklink(null)}
                      onClick={() => onBacklinkNavigate(link)}
                      className="app-control inline-flex items-center gap-1 rounded-cell border border-app-border bg-app-subtle px-1.5 py-0.5 text-fine text-app-heading hover:bg-app-hover"
                      title={`Jump to L3 ${link.target_type}: ${link.label}`}
                    >
                      <Sparkles className="w-2.5 h-2.5 text-app-muted" />
                      <span className="font-mono">L3</span>
                      <span className="truncate max-w-[12rem]">{link.label}</span>
                    </button>
                  ))}
                </div>
              )}
            </section>
          );
        })}
      </div>
    </div>
  );
};

export interface DocViewerPageProps {
  runId: string;
  docId?: string | null;
  targetChunkId?: string | null;
  quote?: string | null;
  onSelectDoc: (docId: string) => void;
  onJumpToChunk: (chunkId: string) => void;
  onNavigateToGraphNode: (nodeId: string) => void;
  onBackToRun: () => void;
}

/**
 * Full-pane routed L1 Source Document & Chunk Viewer (`/runs/$runId/docs/$docId?chunk=&quote=`).
 */
export const DocViewerPage: React.FC<DocViewerPageProps> = ({
  runId,
  docId = null,
  targetChunkId = null,
  quote = null,
  onSelectDoc,
  onJumpToChunk,
  onNavigateToGraphNode,
  onBackToRun,
}) => {
  const { selectRun, setFocusedNodeId } = useRunsStore();
  const documentDetailQuery = useRunDocumentQuery(runId, docId ?? null);
  const docDetail = documentDetailQuery.data;

  return (
    <div className="flex flex-col h-full w-full overflow-hidden bg-app-bg">
      <header className="flex items-center justify-between gap-3 px-4 py-2.5 border-b border-app-border bg-app-surface shrink-0">
        <div className="flex items-center gap-2.5 min-w-0">
          <Button
            variant="ghost"
            className="px-2 py-1 text-fine"
            onClick={onBackToRun}
            title="Back to Run Detail"
          >
            <ArrowLeft className="w-3.5 h-3.5 mr-1" />
            Run
          </Button>
          <span className="text-app-border">/</span>
          <div className="min-w-0">
            <h1 className="text-small font-semibold text-app-heading truncate">
              {docDetail?.title || docId || "L1 Source Documents"}
            </h1>
            <p className="text-fine font-mono text-app-muted truncate">
              Run {runId}
              {targetChunkId ? ` · chunk=${targetChunkId}` : ""}
              {quote ? ` · "${quote}"` : ""}
            </p>
          </div>
        </div>
      </header>

      <DocViewerContent
        runId={runId}
        docId={docId}
        targetChunkId={targetChunkId}
        enabled={true}
        onSelectDoc={onSelectDoc}
        onJumpToChunk={onJumpToChunk}
        onBacklinkNavigate={(link) => {
          selectRun(runId);
          setFocusedNodeId(link.target_id);
          onNavigateToGraphNode(link.target_id);
        }}
      />
    </div>
  );
};

/**
 * Fallback modal L1 Source Document & Chunk Viewer when invoked outside router context.
 */
export const DocViewer: React.FC = () => {
  const {
    isOpen,
    runId,
    docId,
    targetChunkId,
    closeDocViewer,
    selectDoc,
    jumpToChunk,
  } = useDocViewerStore();
  const { selectRun, setFocusedNodeId } = useRunsStore();
  const { setActiveTab } = useNavigationStore();
  const returnFocusRef = useRef<HTMLElement | null>(null);
  const documentDetailQuery = useRunDocumentQuery(
    isOpen ? runId : null,
    isOpen ? docId : null,
  );
  const docDetail = documentDetailQuery.data;

  return (
    <Dialog
      variant="standard"
      open={isOpen}
      returnFocusRef={returnFocusRef}
      onOpenChange={(open) => {
        if (!open) {
          closeDocViewer();
        }
      }}
      title={docDetail?.title || "L1 Source Document Viewer"}
      description={
        runId
          ? `Run ${runId} · Ordered L1 chunks, character offsets, and L2/L3 span backlinks`
          : "Ordered L1 chunks and L2/L3 span backlinks"
      }
    >
      <div className="flex h-[75vh] min-h-0 overflow-hidden border-t border-app-border">
        <DocViewerContent
          runId={runId}
          docId={docId}
          targetChunkId={targetChunkId}
          enabled={isOpen}
          onSelectDoc={selectDoc}
          onJumpToChunk={jumpToChunk}
          onBacklinkNavigate={(link) => {
            if (runId) {
              selectRun(runId);
            }
            setFocusedNodeId(link.target_id);
            setActiveTab("graph");
            closeDocViewer();
          }}
        />
      </div>
    </Dialog>
  );
};
