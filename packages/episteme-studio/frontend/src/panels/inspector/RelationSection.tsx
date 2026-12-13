import React, { useMemo, useState } from "react";
import { ChevronDown, ChevronRight, ExternalLink } from "lucide-react";
import { EvidenceTrail, StudioEdge, StudioNode } from "../../api/types";
import { Button } from "../../ui/Button";
import { useDocViewerStore } from "../../store/docViewerStore";

interface RelationSectionProps {
  direction: "in" | "out";
  title: string;
  edges: StudioEdge[];
  nodesMap: Map<string, StudioNode>;
  runId?: string | null;
  evidence?: EvidenceTrail | null;
  onSelectNode: (nodeId: string) => void;
  onHoverEdge?: (edge: StudioEdge | null) => void;
  onPinEdge?: (edge: StudioEdge) => void;
}

function PolarityDot({ polarity }: { polarity?: number | null }) {
  if (polarity === 1) {
    return (
      <span className="inline-flex items-center gap-1 text-fine text-app-heading font-medium" title="Support (+1)">
        <span className="w-1.5 h-1.5 rounded-full u-dot-ok shrink-0" />
        <span className="u-num">+1</span>
      </span>
    );
  }
  if (polarity === -1) {
    return (
      <span className="inline-flex items-center gap-1 text-fine text-app-heading font-medium" title="Attack (-1)">
        <span className="w-1.5 h-1.5 rounded-full u-dot-danger shrink-0" />
        <span className="u-num">-1</span>
      </span>
    );
  }
  if (polarity === 0) {
    return (
      <span className="inline-flex items-center gap-1 text-fine text-app-muted" title="Neutral (0)">
        <span className="w-1.5 h-1.5 rounded-full u-dot-muted shrink-0" />
        <span className="u-num">0</span>
      </span>
    );
  }
  return null;
}

export const RelationSection: React.FC<RelationSectionProps> = ({
  direction,
  title,
  edges,
  nodesMap,
  runId,
  evidence,
  onSelectNode,
  onHoverEdge,
  onPinEdge,
}) => {
  const [open, setOpen] = useState(true);
  const [typeFilter, setTypeFilter] = useState<string>("all");
  const [expandedEdgeId, setExpandedEdgeId] = useState<string | null>(null);

  const edgeTypes = useMemo(() => Array.from(new Set(edges.map((e) => e.type))), [edges]);

  const filteredEdges = useMemo(() => {
    if (typeFilter === "all") return edges;
    return edges.filter((e) => e.type === typeFilter);
  }, [edges, typeFilter]);

  const evidenceChunksById = useMemo(() => {
    const map = new Map<string, string>();
    for (const chunk of evidence?.chunks ?? []) {
      map.set(chunk.chunk_id, chunk.text);
    }
    return map;
  }, [evidence]);

  if (edges.length === 0) return null;

  return (
    <div className="space-y-1.5">
      <Button
        variant="ghost"
        onClick={() => setOpen(!open)}
        className="w-full h-auto py-1 px-0 flex items-center justify-between text-left border-none rounded-none"
      >
        <div className="flex items-center gap-1.5">
          {open ? (
            <ChevronDown className="w-3.5 h-3.5 text-app-muted" />
          ) : (
            <ChevronRight className="w-3.5 h-3.5 text-app-muted" />
          )}
          <span className="text-small font-semibold text-app-heading">{title}</span>
        </div>
        <span className="text-fine text-app-muted u-num">
          {filteredEdges.length === edges.length
            ? edges.length
            : `${filteredEdges.length}/${edges.length}`}
        </span>
      </Button>

      {open && (
        <div className="space-y-1">
          {edgeTypes.length > 1 && (
            <div className="flex items-center gap-2 overflow-x-auto py-0.5 text-fine scrollbar-none">
              <Button
                variant="ghost"
                onClick={() => setTypeFilter("all")}
                className={`h-5 px-1 border-none ${
                  typeFilter === "all"
                    ? "text-app-heading font-semibold underline"
                    : "text-app-muted hover:text-app-heading"
                }`}
              >
                All
              </Button>
              {edgeTypes.map((t) => (
                <Button
                  key={t}
                  variant="ghost"
                  onClick={() => setTypeFilter(t)}
                  className={`h-5 px-1 shrink-0 border-none ${
                    typeFilter === t
                      ? "text-app-heading font-semibold underline"
                      : "text-app-muted hover:text-app-heading"
                  }`}
                >
                  {t}
                </Button>
              ))}
            </div>
          )}

          <div className="divide-y divide-app-border-subtle">
            {filteredEdges.map((edge) => {
              const peerId = direction === "in" ? edge.source : edge.target;
              const peerNode = nodesMap.get(peerId);
              const chunkIds: string[] = [];
              if (edge.props?.source_chunk_id) {
                chunkIds.push(String(edge.props.source_chunk_id));
              }
              if (Array.isArray(edge.props?.supporting_chunk_ids)) {
                for (const cid of edge.props.supporting_chunk_ids) {
                  const s = String(cid);
                  if (!chunkIds.includes(s)) chunkIds.push(s);
                }
              }
              const isExpanded = expandedEdgeId === edge.id;

              return (
                <div key={edge.id} className="py-1.5">
                  <div
                    onClick={() => {
                      onPinEdge?.(edge);
                      onSelectNode(peerId);
                    }}
                    onMouseEnter={() => onHoverEdge?.(edge)}
                    onMouseLeave={() => onHoverEdge?.(null)}
                    className="hover:bg-app-subtle/50 transition-colors cursor-pointer group px-1 -mx-1 rounded-xs"
                    title={`Select connected node: ${peerNode?.label || peerId}`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-app-heading text-small font-medium truncate">
                        {peerNode?.label || peerId}
                      </span>
                      {edge.weight !== null && edge.weight !== undefined && (
                        <span className="text-fine text-app-muted u-num shrink-0">
                          w {edge.weight.toFixed(2)}
                        </span>
                      )}
                    </div>

                    <div className="flex items-center justify-between gap-2 mt-0.5 text-fine text-app-muted">
                      <div className="flex items-center gap-2 min-w-0">
                        <PolarityDot polarity={edge.polarity} />
                        <span className="truncate">{edge.type}</span>
                      </div>
                      {chunkIds.length > 0 && (
                        <button
                          type="button"
                          onClick={(ev) => {
                            ev.stopPropagation();
                            setExpandedEdgeId(isExpanded ? null : edge.id);
                          }}
                          className="text-fine text-app-muted hover:text-app-heading u-num shrink-0"
                        >
                          {isExpanded ? "Hide" : `${chunkIds.length} src`}
                        </button>
                      )}
                    </div>
                  </div>

                  {isExpanded && chunkIds.length > 0 && (
                    <div className="mt-1.5 pl-2.5 border-l border-app-border space-y-1.5">
                      {chunkIds.map((cid) => {
                        const snippet = evidenceChunksById.get(cid);
                        return (
                          <div key={cid} className="text-fine text-app-muted space-y-0.5">
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-mono truncate">{cid}</span>
                              {runId && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    useDocViewerStore.getState().openDocViewer({
                                      runId,
                                      chunkId: cid,
                                    })
                                  }
                                  className="inline-flex items-center gap-1 text-app-muted hover:text-app-heading shrink-0"
                                >
                                  <span>Open</span>
                                  <ExternalLink className="w-3 h-3" />
                                </button>
                              )}
                            </div>
                            {snippet && (
                              <p className="text-app-heading leading-snug line-clamp-3 select-text">
                                "{snippet}"
                              </p>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
};
