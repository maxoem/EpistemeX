import React, { useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { EvidenceTrail, StudioConception, StudioEdge, StudioNode } from "../../api/types";
import { RelationSection } from "./RelationSection";

interface L2EntityOverviewProps {
  node: StudioNode;
  runId?: string | null;
  inboundEdges: StudioEdge[];
  outboundEdges: StudioEdge[];
  nodesMap: Map<string, StudioNode>;
  evidence?: EvidenceTrail | null;
  nodeDefinition?: string | null;
  onSelectNode: (nodeId: string) => void;
  onHoverEdge?: (edge: StudioEdge | null) => void;
  onPinEdge?: (edge: StudioEdge) => void;
}

const ConceptionRow: React.FC<{ conception: StudioConception }> = ({ conception }) => {
  const [openEnvelopes, setOpenEnvelopes] = useState(false);
  const envelopes = conception.representative_envelopes ?? [];

  return (
    <div className="py-2 space-y-1">
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-small font-medium text-app-heading truncate">
          {conception.perspective}
        </span>
        <div className="flex items-center gap-2 text-fine text-app-muted u-num shrink-0">
          {conception.confidence !== null && conception.confidence !== undefined && (
            <span>conf {(conception.confidence * 100).toFixed(0)}%</span>
          )}
          {conception.centroid_dispersion !== null &&
            conception.centroid_dispersion !== undefined && (
              <span title="Intra-cluster spherical dispersion">
                disp {conception.centroid_dispersion.toFixed(2)}
              </span>
            )}
        </div>
      </div>

      <p className="text-small text-app-heading leading-relaxed select-text border-l border-app-border pl-2.5">
        {conception.description}
      </p>

      {envelopes.length > 0 && (
        <div>
          <button
            type="button"
            onClick={() => setOpenEnvelopes(!openEnvelopes)}
            className="inline-flex items-center gap-1 text-fine text-app-muted hover:text-app-heading"
          >
            {openEnvelopes ? (
              <ChevronDown className="w-3 h-3" />
            ) : (
              <ChevronRight className="w-3 h-3" />
            )}
            <span className="u-num">
              {envelopes.length} representative envelope{envelopes.length === 1 ? "" : "s"}
            </span>
          </button>
          {openEnvelopes && (
            <ul className="mt-1 pl-3 space-y-1 text-fine text-app-muted select-text">
              {envelopes.map((env, i) => (
                <li key={i} className="leading-snug border-l border-app-border-subtle pl-2">
                  "{env}"
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
};

export const L2EntityOverview: React.FC<L2EntityOverviewProps> = ({
  node,
  runId,
  inboundEdges,
  outboundEdges,
  nodesMap,
  evidence,
  nodeDefinition,
  onSelectNode,
  onHoverEdge,
  onPinEdge,
}) => {
  const conceptions = (
    node.conceptions && node.conceptions.length > 0
      ? node.conceptions
      : Array.isArray(node.props?.conceptions)
      ? (node.props.conceptions as StudioConception[])
      : []
  );
  const polysemyVariance =
    node.polysemy_variance ?? (node.props?.polysemy_variance as number | undefined);
  const sourceChunkIds = (node.props?.source_chunk_ids as string[] | undefined) ?? [];
  const description = node.props?.description as string | undefined;
  const textualEnvelope = node.props?.textual_envelope as string | undefined;

  return (
    <div className="space-y-4">
      {/* Compact Entity Summary */}
      <div className="divide-y divide-app-border-subtle text-fine">
        <div className="grid grid-cols-12 gap-2 py-1 items-baseline">
          <span className="col-span-5 text-app-muted">Degree</span>
          <span className="col-span-7 text-app-heading u-num">
            {node.degree ?? inboundEdges.length + outboundEdges.length} (
            {inboundEdges.length}↓ / {outboundEdges.length}↑)
          </span>
        </div>
        {sourceChunkIds.length > 0 && (
          <div className="grid grid-cols-12 gap-2 py-1 items-baseline">
            <span className="col-span-5 text-app-muted">Grounding</span>
            <span className="col-span-7 text-app-heading u-num">
              {sourceChunkIds.length} chunk{sourceChunkIds.length === 1 ? "" : "s"}
            </span>
          </div>
        )}
        {polysemyVariance !== null && polysemyVariance !== undefined && (
          <div className="grid grid-cols-12 gap-2 py-1 items-baseline">
            <span className="col-span-5 text-app-muted">Polysemy Variance</span>
            <span className="col-span-7 text-app-heading u-num">
              {polysemyVariance.toFixed(3)}
            </span>
          </div>
        )}
        {node.confidence !== null && node.confidence !== undefined && (
          <div className="grid grid-cols-12 gap-2 py-1 items-baseline">
            <span className="col-span-5 text-app-muted">Confidence</span>
            <span className="col-span-7 text-app-heading u-num">
              {(node.confidence * 100).toFixed(0)}%
            </span>
          </div>
        )}
      </div>

      {/* Stratified Conceptions (if polysemous >= 2) or Canonical Description */}
      {conceptions.length >= 2 ? (
        <div className="space-y-1">
          <div className="flex items-center justify-between pb-1 border-b border-app-border">
            <span className="text-small font-semibold text-app-heading">
              Stratified Conceptions
            </span>
            <span className="text-fine text-app-muted u-num">{conceptions.length}</span>
          </div>
          <div className="divide-y divide-app-border-subtle">
            {conceptions.map((c) => (
              <ConceptionRow key={c.id || c.perspective} conception={c} />
            ))}
          </div>
        </div>
      ) : description ? (
        <div className="space-y-1.5">
          <div className="pb-1 border-b border-app-border">
            <span className="text-small font-semibold text-app-heading">Description</span>
          </div>
          <p className="text-small leading-relaxed text-app-heading select-text border-l border-app-border pl-3 py-0.5">
            {description}
          </p>
        </div>
      ) : textualEnvelope ? (
        <div className="space-y-1.5">
          <div className="pb-1 border-b border-app-border">
            <span className="text-small font-semibold text-app-heading">
              Discovery Context
            </span>
          </div>
          <p className="text-small leading-relaxed text-app-heading select-text border-l border-app-border pl-3 py-0.5">
            "{textualEnvelope}"
          </p>
        </div>
      ) : null}

      {/* Schema Definition */}
      {nodeDefinition && (
        <div className="space-y-1">
          <div className="pb-1 border-b border-app-border">
            <span className="text-small font-semibold text-app-heading">
              Schema ({node.type})
            </span>
          </div>
          <p className="text-fine text-app-muted leading-relaxed select-text">
            {nodeDefinition}
          </p>
        </div>
      )}

      {/* Relations */}
      <div className="space-y-3 pt-1">
        <RelationSection
          direction="out"
          title="Outgoing Relations"
          edges={outboundEdges}
          nodesMap={nodesMap}
          runId={runId}
          evidence={evidence}
          onSelectNode={onSelectNode}
          onHoverEdge={onHoverEdge}
          onPinEdge={onPinEdge}
        />
        <RelationSection
          direction="in"
          title="Incoming Relations"
          edges={inboundEdges}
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
