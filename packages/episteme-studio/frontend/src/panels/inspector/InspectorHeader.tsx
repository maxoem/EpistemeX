import React, { useState } from "react";
import { Activity, Check, Copy, Database, Network, X } from "lucide-react";
import { StudioNode } from "../../api/types";
import { IconButton } from "../../ui/Button";

interface InspectorHeaderProps {
  node: StudioNode;
  partition?: "A" | "B" | null;
  isNeo4j?: boolean;
  onExpand?: (nodeId: string) => void;
  onCalculateMetrics?: (node: StudioNode) => void;
  onClose: () => void;
  onNotify?: (msg: string) => void;
}

function getLayerLabel(layer: number): string {
  switch (layer) {
    case 1:
      return "L1 Chunk";
    case 2:
      return "L2 Entity";
    case 3:
      return "L3 TheoryNet";
    default:
      return `Layer ${layer}`;
  }
}

export const InspectorHeader: React.FC<InspectorHeaderProps> = ({
  node,
  partition,
  isNeo4j = false,
  onExpand,
  onCalculateMetrics,
  onClose,
  onNotify,
}) => {
  const [copiedId, setCopiedId] = useState(false);
  const [copiedCypher, setCopiedCypher] = useState(false);

  const intensionalMode =
    node.intensional_mode ?? (node.props?.intensional_mode as string | undefined);
  const attributedTo =
    node.attributed_to ?? (node.props?.attributed_to as string | undefined);
  const isMature =
    node.is_mature ?? (node.props?.is_mature as boolean | undefined);

  const handleCopyId = () => {
    navigator.clipboard.writeText(node.id);
    setCopiedId(true);
    onNotify?.(`Copied Node ID: ${node.id}`);
    setTimeout(() => setCopiedId(false), 1800);
  };

  const handleCopyCypher = () => {
    const query = `MATCH (n) WHERE n.id = '${node.id}' RETURN n;`;
    navigator.clipboard.writeText(query);
    setCopiedCypher(true);
    onNotify?.("Copied Cypher match query");
    setTimeout(() => setCopiedCypher(false), 1800);
  };

  return (
    <div className="px-4 py-3 border-b border-app-border bg-app-surface flex items-start justify-between gap-3 shrink-0">
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2 mb-1 text-fine text-app-muted flex-wrap">
          <span className="text-app-heading font-medium">{getLayerLabel(node.layer)}</span>
          <span>·</span>
          <span>{node.type}</span>
          {partition && (
            <>
              <span>·</span>
              <span title={partition === "A" ? "Theoretical Core (A)" : "Empirical Base (B)"}>
                part. {partition}
              </span>
            </>
          )}
          {node.synthetic && (
            <>
              <span>·</span>
              <span>synthetic</span>
            </>
          )}
          {!node.resolved && (
            <>
              <span>·</span>
              <span className="inline-flex items-center gap-1 text-app-heading">
                <span className="w-1.5 h-1.5 rounded-full u-dot-warn shrink-0" />
                <span>unresolved</span>
              </span>
            </>
          )}
          {node.layer === 2 && isMature !== undefined && isMature !== null && (
            <>
              <span>·</span>
              <span className="inline-flex items-center gap-1 text-app-heading">
                <span
                  className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                    isMature ? "u-dot-ok" : "u-dot-muted"
                  }`}
                />
                <span>{isMature ? "mature" : "immature"}</span>
              </span>
            </>
          )}
          {node.layer === 3 && intensionalMode && intensionalMode !== "asserted" && (
            <>
              <span>·</span>
              <span className="inline-flex items-center gap-1 text-app-heading">
                <span
                  className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                    intensionalMode === "suppositional" ? "u-dot-warn" : "u-dot-muted"
                  }`}
                />
                <span>{intensionalMode}</span>
              </span>
            </>
          )}
        </div>

        <h3
          className="text-body font-semibold text-app-heading leading-snug break-words select-text"
          title={node.label || node.id}
        >
          {node.label || node.id}
        </h3>

        {node.layer === 3 && attributedTo && (
          <div className="mt-0.5 text-fine text-app-muted truncate" title={attributedTo}>
            Attributed to: <span className="text-app-heading">{attributedTo}</span>
          </div>
        )}
      </div>

      {/* Compact Action Toolbar */}
      <div className="flex items-center gap-1 shrink-0 pt-0.5">
        <IconButton
          aria-label="Copy Node ID"
          size="compact"
          onClick={handleCopyId}
          title={`Copy ID (${node.id})`}
        >
          {copiedId ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
        </IconButton>

        <IconButton
          aria-label="Copy Cypher Query"
          size="compact"
          onClick={handleCopyCypher}
          title="Copy Cypher match query"
        >
          {copiedCypher ? <Check className="w-3.5 h-3.5" /> : <Database className="w-3.5 h-3.5" />}
        </IconButton>

        {isNeo4j && onExpand && (
          <IconButton
            aria-label="Expand 1-hop neighborhood"
            size="compact"
            onClick={() => onExpand(node.id)}
            title="Expand 1-hop neighborhood from Neo4j"
          >
            <Network className="w-3.5 h-3.5" />
          </IconButton>
        )}

        {onCalculateMetrics && (
          <IconButton
            aria-label="Open Metrics Calculator"
            size="compact"
            onClick={() => onCalculateMetrics(node)}
            title="Open Metrics Calculator for this focus node"
          >
            <Activity className="w-3.5 h-3.5" />
          </IconButton>
        )}

        <IconButton aria-label="Close Inspector" size="compact" onClick={onClose} title="Close">
          <X className="w-3.5 h-3.5" />
        </IconButton>
      </div>
    </div>
  );
};
