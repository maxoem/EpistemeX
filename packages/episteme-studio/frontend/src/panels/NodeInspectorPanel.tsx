import React, { useEffect, useMemo, useState } from "react";
import { EvidenceTrail, Overlay, StudioEdge, StudioNode } from "../api/types";
import { api } from "../api/client";
import { useEngineSchema } from "../store/engineSettingsStore";
import { Button } from "../ui/Button";
import { InspectorHeader } from "./inspector/InspectorHeader";
import { L1ChunkOverview } from "./inspector/L1ChunkOverview";
import { L2EntityOverview } from "./inspector/L2EntityOverview";
import { L3AtomOverview } from "./inspector/L3AtomOverview";
import { ProvenanceTab } from "./inspector/ProvenanceTab";
import { PropertiesTab, buildPropertyEntries } from "./inspector/PropertiesTab";

interface NodeInspectorPanelProps {
  node: StudioNode;
  runId?: string | null;
  allNodes: StudioNode[];
  edges: StudioEdge[];
  activeOverlay?: Overlay | null;
  isNeo4j?: boolean;
  onExpand?: (nodeId: string) => void;
  onCalculateMetrics?: (node: StudioNode) => void;
  onClose: () => void;
  onSelectNode: (nodeId: string) => void;
  onHoverEdge?: (edge: StudioEdge | null) => void;
  onPinEdge?: (edge: StudioEdge) => void;
  onNotify?: (msg: string) => void;
}

export const NodeInspectorPanel: React.FC<NodeInspectorPanelProps> = ({
  node,
  runId,
  allNodes,
  edges,
  activeOverlay,
  isNeo4j = false,
  onExpand,
  onCalculateMetrics,
  onClose,
  onSelectNode,
  onHoverEdge,
  onPinEdge,
  onNotify,
}) => {
  const [evidence, setEvidence] = useState<EvidenceTrail | null>(null);
  const [isLoadingEvidence, setIsLoadingEvidence] = useState(false);
  const [activeTab, setActiveTab] = useState<"overview" | "evidence" | "props">("overview");

  const nodesMap = useMemo(() => new Map(allNodes.map((n) => [n.id, n])), [allNodes]);
  const inboundEdges = useMemo(() => edges.filter((e) => e.target === node.id), [edges, node.id]);
  const outboundEdges = useMemo(() => edges.filter((e) => e.source === node.id), [edges, node.id]);

  const { getPartition, getNodeDefinition } = useEngineSchema();
  const partition = node.partition || (node.props as any)?.partition || getPartition(node.type);
  const nodeDefinition = getNodeDefinition(node.type);

  const propertyEntries = useMemo(() => buildPropertyEntries(node), [node]);

  const showProvenanceTab =
    node.layer !== 1 || (evidence?.chunks?.length ?? 0) > 0;

  useEffect(() => {
    if (activeTab === "evidence" && !showProvenanceTab) {
      setActiveTab("overview");
    }
  }, [activeTab, showProvenanceTab]);

  useEffect(() => {
    if (!runId) {
      setEvidence(null);
      setIsLoadingEvidence(false);
      return;
    }
    let isMounted = true;
    setIsLoadingEvidence(true);
    setEvidence(null);

    api
      .getEvidence(runId, node.id)
      .then((data: EvidenceTrail) => {
        if (isMounted) {
          setEvidence(data);
          setIsLoadingEvidence(false);
        }
      })
      .catch((err) => {
        console.warn("Could not load evidence for node:", node.id, err);
        if (isMounted) {
          setIsLoadingEvidence(false);
        }
      });

    return () => {
      isMounted = false;
    };
  }, [runId, node.id]);

  return (
    <div className="w-full h-full flex flex-col bg-app-surface text-small text-app-heading select-none">
      <InspectorHeader
        node={node}
        partition={partition}
        isNeo4j={isNeo4j}
        onExpand={onExpand}
        onCalculateMetrics={onCalculateMetrics}
        onClose={onClose}
        onNotify={onNotify}
      />

      {/* Layer-adaptive Tab Bar */}
      <div className="flex border-b border-app-border bg-app-surface px-4 text-small gap-6 shrink-0">
        <Button
          variant="ghost"
          onClick={() => setActiveTab("overview")}
          className={`py-2 px-0 h-auto rounded-none border-none text-small relative ${
            activeTab === "overview"
              ? "text-app-heading font-medium after:absolute after:bottom-0 after:left-0 after:right-0 after:h-0.5 after:bg-app-heading"
              : "text-app-muted hover:text-app-heading"
          }`}
        >
          {node.layer === 3 ? "Overview & Semantics" : "Overview"}
        </Button>

        {showProvenanceTab && (
          <Button
            variant="ghost"
            onClick={() => setActiveTab("evidence")}
            className={`py-2 px-0 h-auto rounded-none border-none text-small flex items-center gap-1.5 relative ${
              activeTab === "evidence"
                ? "text-app-heading font-medium after:absolute after:bottom-0 after:left-0 after:right-0 after:h-0.5 after:bg-app-heading"
                : "text-app-muted hover:text-app-heading"
            }`}
          >
            <span>Provenance</span>
            <span className="text-fine u-num text-app-muted">
              {evidence?.chunks?.length || 0}
            </span>
          </Button>
        )}

        <Button
          variant="ghost"
          onClick={() => setActiveTab("props")}
          className={`py-2 px-0 h-auto rounded-none border-none text-small flex items-center gap-1.5 relative ${
            activeTab === "props"
              ? "text-app-heading font-medium after:absolute after:bottom-0 after:left-0 after:right-0 after:h-0.5 after:bg-app-heading"
              : "text-app-muted hover:text-app-heading"
          }`}
        >
          <span>Properties</span>
          <span className="text-fine u-num text-app-muted">{propertyEntries.length}</span>
        </Button>
      </div>

      {/* Panel Body */}
      <div className="flex-1 overflow-y-auto px-4 py-3">
        {activeTab === "overview" && (
          <>
            {node.layer === 1 && (
              <L1ChunkOverview
                node={node}
                runId={runId}
                inboundEdges={inboundEdges}
                outboundEdges={outboundEdges}
                nodesMap={nodesMap}
                evidence={evidence}
                onSelectNode={onSelectNode}
                onHoverEdge={onHoverEdge}
                onPinEdge={onPinEdge}
                onNotify={onNotify}
              />
            )}
            {node.layer === 2 && (
              <L2EntityOverview
                node={node}
                runId={runId}
                inboundEdges={inboundEdges}
                outboundEdges={outboundEdges}
                nodesMap={nodesMap}
                evidence={evidence}
                nodeDefinition={nodeDefinition}
                onSelectNode={onSelectNode}
                onHoverEdge={onHoverEdge}
                onPinEdge={onPinEdge}
              />
            )}
            {node.layer === 3 && (
              <L3AtomOverview
                node={node}
                runId={runId}
                inboundEdges={inboundEdges}
                outboundEdges={outboundEdges}
                nodesMap={nodesMap}
                evidence={evidence}
                activeOverlay={activeOverlay}
                nodeDefinition={nodeDefinition}
                onCalculateMetrics={onCalculateMetrics}
                onSelectNode={onSelectNode}
                onHoverEdge={onHoverEdge}
                onPinEdge={onPinEdge}
                onJumpToEvidence={() => setActiveTab("evidence")}
                onNotify={onNotify}
              />
            )}
          </>
        )}

        {activeTab === "evidence" && (
          <ProvenanceTab
            evidence={evidence}
            isLoading={isLoadingEvidence}
            runId={runId}
          />
        )}

        {activeTab === "props" && (
          <PropertiesTab
            node={node}
            entries={propertyEntries}
            onNotify={onNotify}
          />
        )}
      </div>
    </div>
  );
};
