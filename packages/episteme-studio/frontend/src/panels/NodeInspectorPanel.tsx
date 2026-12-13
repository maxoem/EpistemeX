import React, {useEffect, useMemo, useState} from "react";
import {EvidenceTrail, Overlay, StudioEdge, StudioNode} from "../api/types";
import {api} from "../api/client";
import {
    Activity,
    ArrowRight,
    Check,
    ChevronDown,
    ChevronRight,
    Code2,
    Copy,
    Database,
    Network,
    Search,
    Table,
    X,
} from "lucide-react";
import {useEngineSchema} from "../store/engineSettingsStore";
import {useDocViewerStore} from "../store/docViewerStore";
import {CiteChip, QuotedText} from "@/ui/Provenance";
import {Button, IconButton} from "../ui/Button";
import {Input} from "../ui/Field";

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
  const [copiedId, setCopiedId] = useState(false);
  const [copiedStatement, setCopiedStatement] = useState(false);
  const [copiedProps, setCopiedProps] = useState(false);
  const [copiedCypher, setCopiedCypher] = useState(false);
  const [evidence, setEvidence] = useState<EvidenceTrail | null>(null);
  const [isLoadingEvidence, setIsLoadingEvidence] = useState(false);
  const [activeTab, setActiveTab] = useState<"overview" | "evidence" | "props">("overview");

  // Accordion open/close states for relational topology
  const [incomingOpen, setIncomingOpen] = useState(true);
  const [outgoingOpen, setOutgoingOpen] = useState(true);

  // Properties tab view controls
  const [propsSearchQuery, setPropsSearchQuery] = useState("");
  const [propsViewMode, setPropsViewMode] = useState<"table" | "json">("table");

  // Inbound / outbound edge filters
  const [inboundTypeFilter, setInboundTypeFilter] = useState<string>("all");
  const [outboundTypeFilter, setOutboundTypeFilter] = useState<string>("all");

  const nodesMap = useMemo(() => new Map(allNodes.map((n) => [n.id, n])), [allNodes]);

  const nodeTenability = node.tenability || (node.props as any)?.tenability;
  const nodeParameters = node.parameters || (node.props as any)?.parameters;

  const { getPartition, getNodeDefinition } = useEngineSchema();
  const partition = node.partition || (node.props as any)?.partition || getPartition(node.type);
  const nodeDefinition = getNodeDefinition(node.type);

  // Inbound & outbound edges connected to this node
  const inboundEdges = useMemo(() => edges.filter((e) => e.target === node.id), [edges, node.id]);
  const outboundEdges = useMemo(() => edges.filter((e) => e.source === node.id), [edges, node.id]);

  // Unique edge types for filtering
  const inboundEdgeTypes = useMemo(
    () => Array.from(new Set(inboundEdges.map((e) => e.type))),
    [inboundEdges]
  );
  const outboundEdgeTypes = useMemo(
    () => Array.from(new Set(outboundEdges.map((e) => e.type))),
    [outboundEdges]
  );

  const filteredInboundEdges = useMemo(() => {
    if (inboundTypeFilter === "all") return inboundEdges;
    return inboundEdges.filter((e) => e.type === inboundTypeFilter);
  }, [inboundEdges, inboundTypeFilter]);

  const filteredOutboundEdges = useMemo(() => {
    if (outboundTypeFilter === "all") return outboundEdges;
    return outboundEdges.filter((e) => e.type === outboundTypeFilter);
  }, [outboundEdges, outboundTypeFilter]);

  // Extract statement text from various common attributes
  const statementText = useMemo(() => {
    return (
      node.props?.text ||
      node.props?.statement ||
      node.props?.claim_text ||
      node.props?.argument_statement ||
      (node.props?.label !== node.label ? node.props?.label : null) ||
      null
    );
  }, [node]);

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

  const handleCopyId = () => {
    navigator.clipboard.writeText(node.id);
    setCopiedId(true);
    onNotify?.(`Copied Node ID: ${node.id}`);
    setTimeout(() => setCopiedId(false), 1800);
  };

  const handleCopyStatement = () => {
    if (!statementText) return;
    navigator.clipboard.writeText(statementText);
    setCopiedStatement(true);
    onNotify?.("Copied statement text");
    setTimeout(() => setCopiedStatement(false), 1800);
  };

  const handleCopyCypher = () => {
    const query = `MATCH (n) WHERE n.id = '${node.id}' RETURN n;`;
    navigator.clipboard.writeText(query);
    setCopiedCypher(true);
    onNotify?.("Copied Cypher match query to clipboard");
    setTimeout(() => setCopiedCypher(false), 1800);
  };

  const handleCopyPropsJson = () => {
    const payload = {
      id: node.id,
      label: node.label,
      layer: node.layer,
      type: node.type,
      props: node.props,
      parameters: nodeParameters,
      tenability: nodeTenability,
    };
    navigator.clipboard.writeText(JSON.stringify(payload, null, 2));
    setCopiedProps(true);
    onNotify?.("Copied properties JSON to clipboard");
    setTimeout(() => setCopiedProps(false), 1800);
  };

  const getLayerLabel = (layer: number) => {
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
  };

  const getPolarityMarker = (polarity?: number | null) => {
    if (polarity === 1) {
      return (
        <span className="inline-flex items-center gap-1 font-mono text-fine text-app-heading font-medium" title="Support (+1)">
          <span className="w-1.5 h-1.5 rounded-full u-dot-ok shrink-0" />
          <span>+1 sup</span>
        </span>
      );
    }
    if (polarity === -1) {
      return (
        <span className="inline-flex items-center gap-1 font-mono text-fine text-app-heading font-medium" title="Attack (-1)">
          <span className="w-1.5 h-1.5 rounded-full u-dot-danger shrink-0" />
          <span>-1 att</span>
        </span>
      );
    }
    if (polarity === 0) {
      return (
        <span className="inline-flex items-center gap-1 font-mono text-fine text-app-muted" title="Neutral (0)">
          <span className="w-1.5 h-1.5 rounded-full u-dot-muted shrink-0" />
          <span>0 neu</span>
        </span>
      );
    }
    return (
      <span className="font-mono text-fine text-app-muted opacity-50" title="Unspecified">
        ·
      </span>
    );
  };

  const overlayValue = activeOverlay?.node_values?.[node.id];

  // Calculated metrics
  const degreeVal = node.degree ?? (inboundEdges.length + outboundEdges.length);
  const betweennessProp =
    (node.props as any)?.betweenness ??
    (node.props as any)?.betweenness_centrality ??
    (node.props as any)?.node_betweenness;

  // Flattened and categorized properties list
  const propertyEntries = useMemo(() => {
    const rawProps = node.props || {};
    const entries: { key: string; value: any; category: string }[] = [];

    // Core Props
    for (const [k, v] of Object.entries(rawProps)) {
      if (k === "embedding") continue; // Exclude massive vector embeddings
      entries.push({ key: k, value: v, category: "Core Properties" });
    }

    // Parameters if present
    if (nodeParameters) {
      for (const [k, v] of Object.entries(nodeParameters)) {
        entries.push({ key: `param:${k}`, value: v, category: "Parameters (Φ)" });
      }
    }

    // Tenability if present
    if (nodeTenability) {
      for (const [k, v] of Object.entries(nodeTenability)) {
        entries.push({ key: `tenability:${k}`, value: v, category: "Tenability" });
      }
    }

    if (!propsSearchQuery.trim()) return entries;

    const q = propsSearchQuery.toLowerCase();
    return entries.filter(
      (entry) =>
        entry.key.toLowerCase().includes(q) ||
        String(entry.value).toLowerCase().includes(q) ||
        entry.category.toLowerCase().includes(q)
    );
  }, [node.props, nodeParameters, nodeTenability, propsSearchQuery]);

  // Group properties by category for structured scanning
  const categorizedProperties = useMemo(() => {
    const groups: Record<string, typeof propertyEntries> = {};
    for (const entry of propertyEntries) {
      if (!groups[entry.category]) {
        groups[entry.category] = [];
      }
      groups[entry.category].push(entry);
    }
    return groups;
  }, [propertyEntries]);

  // Qualitative attributes from node.props for the overview tab
  const qualitativeAttributes = useMemo(() => {
    const ignoredKeys = new Set([
      "text",
      "statement",
      "claim_text",
      "argument_statement",
      "label",
      "description",
      "embedding",
      "betweenness",
      "betweenness_centrality",
      "node_betweenness",
    ]);

    const result: [string, any][] = [];
    for (const [k, v] of Object.entries(node.props || {})) {
      if (ignoredKeys.has(k)) continue;
      if (typeof v === "object" && v !== null && Object.keys(v).length > 6) continue;
      result.push([k, v]);
    }
    return result;
  }, [node.props]);

  return (
    <div className="w-full h-full flex flex-col bg-app-surface text-small text-app-heading select-none">
      {/* Primary Entity Header */}
      <div className="px-4 py-3 border-b border-app-border bg-app-surface flex items-start justify-between gap-3 shrink-0">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 mb-1 text-fine font-mono text-app-muted flex-wrap">
            <span className="text-app-heading font-medium">{getLayerLabel(node.layer)}</span>
            <span>·</span>
            <span>{node.type}</span>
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
            {partition && (
              <>
                <span>·</span>
                <span title={partition === "A" ? "Theoretical Core (A)" : "Empirical Base (B)"}>
                  part. {partition}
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

          <div className="flex items-center gap-1.5 mt-1 text-fine text-app-muted">
            <span className="font-mono text-fine text-app-muted select-text truncate max-w-[210px]" title={node.id}>
              {node.id}
            </span>
            <IconButton
              aria-label="Copy Node ID"
              size="compact"
              onClick={handleCopyId}
              title="Copy Node ID"
            >
              {copiedId ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
            </IconButton>
          </div>
        </div>

        {/* Action Toolbar */}
        <div className="flex items-center space-x-1 shrink-0 pt-0.5">
          {isNeo4j && onExpand && (
            <IconButton
              aria-label="Expand 1-hop neighborhood"
              onClick={() => onExpand(node.id)}
              title="Expand 1-hop neighborhood from Neo4j"
            >
              <Network className="w-3.5 h-3.5" />
            </IconButton>
          )}

          {onCalculateMetrics && (
            <IconButton
              aria-label="Open Metrics Calculator"
              onClick={() => onCalculateMetrics(node)}
              title="Open Metrics Calculator for this focus node"
            >
              <Activity className="w-3.5 h-3.5" />
            </IconButton>
          )}

          <IconButton aria-label="Close Inspector" onClick={onClose} title="Close Inspector">
            <X className="w-3.5 h-3.5" />
          </IconButton>
        </div>
      </div>

      {/* Tabbed Navigation */}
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
          Overview & Semantics
        </Button>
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
          <span className="font-mono text-fine u-num text-app-muted">({evidence?.chunks?.length || 0})</span>
        </Button>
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
          <span className="font-mono text-fine u-num text-app-muted">({propertyEntries.length})</span>
        </Button>
      </div>

      {/* Panel Body */}
      <div className="flex-1 overflow-y-auto px-4 py-3 space-y-4">
        {activeTab === "overview" && (
          <>
            {/* Quantitative Metrics Row: Tight line-based layout with strict alignment */}
            <div className="space-y-1.5">
              <div className="flex items-center justify-between pb-1 border-b border-app-border">
                <span className="text-small font-semibold text-app-heading">Quantitative Metrics</span>
                {onCalculateMetrics && (
                  <Button
                    variant="ghost"
                    onClick={() => onCalculateMetrics(node)}
                    className="h-5 px-1.5 flex items-center gap-1 text-fine font-mono text-app-muted hover:text-app-heading"
                    title="Compute / recalculate metrics for this focus node"
                  >
                    <Activity className="w-3 h-3" />
                    <span>Compute</span>
                  </Button>
                )}
              </div>

              <div className="flex items-baseline justify-between py-1.5 border-b border-app-border-subtle gap-2">
                <div className="flex flex-col">
                  <span className="text-fine uppercase font-mono tracking-wider text-app-muted">Degree</span>
                  <span className="font-mono text-body font-semibold text-app-heading u-num mt-0.5">
                    {degreeVal}
                  </span>
                  <span className="font-mono text-fine text-app-muted u-num">
                    {inboundEdges.length}↓ / {outboundEdges.length}↑
                  </span>
                </div>

                <div className="flex flex-col">
                  <span className="text-fine uppercase font-mono tracking-wider text-app-muted">Confidence</span>
                  <span className="font-mono text-body font-semibold text-app-heading u-num mt-0.5">
                    {node.confidence !== null && node.confidence !== undefined
                      ? `${(node.confidence * 100).toFixed(0)}%`
                      : "—"}
                  </span>
                </div>

                <div className="flex flex-col">
                  <span className="text-fine uppercase font-mono tracking-wider text-app-muted">Plausibility</span>
                  <span className="font-mono text-body font-semibold text-app-heading u-num mt-0.5">
                    {node.plausibility !== null && node.plausibility !== undefined
                      ? node.plausibility.toFixed(2)
                      : "—"}
                  </span>
                </div>

                <div className="flex flex-col">
                  <span
                    className="text-fine uppercase font-mono tracking-wider text-app-muted truncate max-w-[80px]"
                    title={activeOverlay && overlayValue !== undefined ? activeOverlay.kind : "Betweenness"}
                  >
                    {activeOverlay && overlayValue !== undefined ? activeOverlay.kind : "Betweenness"}
                  </span>
                  <span className="font-mono text-body font-semibold text-app-heading u-num mt-0.5">
                    {activeOverlay && overlayValue !== undefined && overlayValue !== null
                      ? typeof overlayValue === "number"
                        ? overlayValue.toFixed(3)
                        : String(overlayValue)
                      : betweennessProp !== undefined && betweennessProp !== null
                      ? Number(betweennessProp).toFixed(3)
                      : "—"}
                  </span>
                </div>
              </div>
            </div>

            {/* Dual-Process Decision Calibration & QBAF Epistemic Properties */}
            <div className="space-y-2 p-2.5 rounded border border-app-border bg-app-bg/50">
              <div className="pb-1 border-b border-app-border-subtle flex items-center justify-between gap-2">
                <span className="text-small font-semibold text-app-heading flex items-center gap-1.5">
                  <span className="w-1.5 h-1.5 rounded-full u-dot-ok shrink-0" />
                  <span>Epistemic Modal Strength & QBAF</span>
                </span>
                <div className="flex items-center gap-2">
                  {node.decision_tier && (
                    <span className="inline-flex items-center gap-1 text-fine font-mono text-app-muted">
                      <span className="w-1.5 h-1.5 rounded-full u-dot-ok shrink-0" />
                      <span>{node.decision_tier}</span>
                    </span>
                  )}
                  {((node.is_modal_clamped ?? (node.props as any)?.is_modal_clamped ?? (node.props as any)?.clamped)) && (
                    <span className="inline-flex items-center gap-1 text-fine font-mono text-app-muted" title="Clamped by structuralist syntax bounds [M_min, M_max]">
                      <span className="w-1.5 h-1.5 rounded-full u-dot-warn shrink-0" />
                      <span>Clamped</span>
                    </span>
                  )}
                </div>
              </div>

              {/* Structuralist Syntax & Scope Classification (Schurz 2014) */}
              {((node.scope_type || (node.props as any)?.scope_type || node.epistemic_status || (node.props as any)?.epistemic_status)) && (
                <div className="flex flex-wrap items-center gap-3 pt-0.5 pb-1 text-fine font-mono">
                  {(node.scope_type || (node.props as any)?.scope_type) && (
                    <span className="inline-flex items-center gap-1.5 text-app-heading">
                      <span className="w-1.5 h-1.5 rounded-full u-dot-muted shrink-0" />
                      <span className="text-app-muted uppercase">Scope:</span>
                      <span className="font-semibold">{node.scope_type || (node.props as any)?.scope_type}</span>
                    </span>
                  )}
                  {(node.epistemic_status || (node.props as any)?.epistemic_status) && (
                    <span className="inline-flex items-center gap-1.5 text-app-heading">
                      <span className="w-1.5 h-1.5 rounded-full u-dot-ok shrink-0" />
                      <span className="text-app-muted uppercase">Status:</span>
                      <span className="font-semibold">{node.epistemic_status || (node.props as any)?.epistemic_status}</span>
                    </span>
                  )}
                  {(node.modal_resolver || (node.props as any)?.modal_resolver) && (
                    <span className="text-app-muted">
                      {node.modal_resolver || (node.props as any)?.modal_resolver}
                    </span>
                  )}
                </div>
              )}

              <div className="grid grid-cols-2 gap-2 pt-1 font-mono text-fine">
                <div>
                  <span className="text-fine uppercase tracking-wider text-app-muted block">Modal Strength M(φ)</span>
                  <div className="flex items-baseline gap-1.5">
                    <span className="font-semibold text-app-heading u-num text-small">
                      {node.modal_strength !== null && node.modal_strength !== undefined
                        ? node.modal_strength.toFixed(3)
                        : "—"}
                    </span>
                    {(node.raw_modal_score !== null && node.raw_modal_score !== undefined || (node.props as any)?.raw_modal_score !== undefined || (node.props as any)?.raw_engine_score !== undefined) && (
                      <span className="text-fine text-app-muted u-num font-normal" title="Raw unconstrained System 1 score">
                        (raw: {Number(node.raw_modal_score ?? (node.props as any)?.raw_modal_score ?? (node.props as any)?.raw_engine_score).toFixed(2)})
                      </span>
                    )}
                  </div>
                </div>
                <div>
                  <span className="text-fine uppercase tracking-wider text-app-muted block">Base Score (τ_0)</span>
                  <span className="font-semibold text-app-heading u-num text-small">
                    {node.base_score !== null && node.base_score !== undefined
                      ? node.base_score.toFixed(3)
                      : "—"}
                  </span>
                </div>
                <div>
                  <span className="text-fine uppercase tracking-wider text-app-muted block">QBAF Equilibrium (τ*)</span>
                  <span className="font-semibold text-app-heading u-num text-small">
                    {node.qbaf_tau !== null && node.qbaf_tau !== undefined
                      ? node.qbaf_tau.toFixed(3)
                      : "—"}
                  </span>
                </div>
                <div>
                  <span className="text-fine uppercase tracking-wider text-app-muted block">Evidence Total (E)</span>
                  <span className="text-app-heading u-num text-small">
                    {node.total_weight_of_evidence !== null && node.total_weight_of_evidence !== undefined
                      ? node.total_weight_of_evidence.toFixed(2)
                      : "—"}
                  </span>
                </div>
                {node.conformal_set_size !== null && node.conformal_set_size !== undefined && (
                  <div className="col-span-2">
                    <span className="text-fine uppercase tracking-wider text-app-muted block">Conformal Set Size</span>
                    <span className="text-app-heading u-num">|C(x)| = {node.conformal_set_size}</span>
                  </div>
                )}
              </div>
            </div>

            {/* Asserted Statement Section */}
            <div className="space-y-1.5">
              <div className="flex items-center justify-between pb-1 border-b border-app-border">
                <span className="text-small font-semibold text-app-heading">Asserted Statement</span>
                <div className="flex items-center gap-2">
                  {evidence && evidence.chunks && evidence.chunks.length > 0 && (
                    <Button
                      variant="ghost"
                      onClick={() => setActiveTab("evidence")}
                      className="h-5 px-1.5 flex items-center gap-1 text-fine font-mono text-app-muted hover:text-app-heading"
                      title="View source evidence chunks"
                    >
                      <ArrowRight className="w-3 h-3" />
                      <span>{evidence.chunks.length} Evidence</span>
                    </Button>
                  )}
                  {statementText && (
                    <Button
                      variant="ghost"
                      onClick={handleCopyStatement}
                      className="h-5 px-1.5 flex items-center gap-1 text-fine text-app-muted hover:text-app-heading"
                      title="Copy argument statement text"
                    >
                      {copiedStatement ? (
                        <>
                          <Check className="w-3 h-3" />
                          <span className="font-mono text-fine">Copied</span>
                        </>
                      ) : (
                        <>
                          <Copy className="w-3 h-3" />
                          <span className="font-mono text-fine">Copy</span>
                        </>
                      )}
                    </Button>
                  )}
                </div>
              </div>

              {statementText ? (
                <div className="space-y-1 pt-0.5">
                  <blockquote className="text-small leading-relaxed text-app-heading select-text border-l border-app-border pl-3 py-0.5 font-normal">
                    "{statementText}"
                  </blockquote>
                  <div className="flex items-center gap-3 text-fine text-app-muted font-mono u-num pl-3">
                    <span>{statementText.length} chars</span>
                    <span>·</span>
                    <span>{statementText.trim().split(/\s+/).length} words</span>
                  </div>
                </div>
              ) : (
                <div className="text-fine text-app-muted italic py-0.5 select-none font-normal">
                  No distinct asserted statement attached.
                </div>
              )}
            </div>

            {/* Epistemic Description Section */}
            {node.props?.description && (
              <div className="space-y-1.5">
                <div className="pb-1 border-b border-app-border">
                  <span className="text-small font-semibold text-app-heading">Epistemic Description</span>
                </div>
                <p className="text-small leading-relaxed text-app-heading select-text border-l border-app-border pl-3 py-0.5 font-normal">
                  "{node.props.description}"
                </p>
              </div>
            )}

            {/* Active Schema Epistemic Definition */}
            {nodeDefinition && (
              <div className="space-y-1.5">
                <div className="pb-1 border-b border-app-border">
                  <span className="text-small font-semibold text-app-heading">Schema Definition ({node.type})</span>
                </div>
                <div className="p-2.5 rounded bg-app-subtle/50 border border-app-border-subtle text-fine text-app-heading leading-relaxed select-text">
                  {nodeDefinition}
                </div>
              </div>
            )}

            {/* Theoretical Evaluation (Φ) */}
            {(nodeTenability || nodeParameters) && (
              <div className="space-y-2">
                <div className="flex items-center justify-between pb-1 border-b border-app-border">
                  <span className="text-small font-semibold text-app-heading">Theoretical Evaluation (Φ)</span>
                  {nodeTenability && (
                    <span className="inline-flex items-center gap-1.5 font-mono text-fine font-medium text-app-heading">
                      <span
                        className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                          nodeTenability.is_tenable !== false && (nodeTenability.local_tenability_score ?? 1) >= 0.5
                            ? "u-dot-ok"
                            : "u-dot-danger"
                        }`}
                      />
                      <span>
                        {nodeTenability.is_tenable !== false && (nodeTenability.local_tenability_score ?? 1) >= 0.5
                          ? "Tenable (TS)"
                          : "Untenable"}
                      </span>
                    </span>
                  )}
                </div>

                {nodeTenability && (
                  <div className="flex items-baseline gap-8 py-1 font-mono text-small">
                    <div>
                      <span className="text-fine uppercase tracking-wider text-app-muted block">Local Tenability</span>
                      <span className="font-mono text-small font-semibold text-app-heading u-num mt-0.5 block">
                        {typeof nodeTenability.local_tenability_score === "number"
                          ? nodeTenability.local_tenability_score.toFixed(3)
                          : "—"}
                      </span>
                    </div>
                    <div>
                      <span className="text-fine uppercase tracking-wider text-app-muted block">Blur Bound (δ*)</span>
                      <span className="font-mono text-small font-semibold text-app-heading u-num mt-0.5 block">
                        {typeof nodeTenability.delta_star === "number"
                          ? nodeTenability.delta_star.toFixed(3)
                          : "—"}
                      </span>
                    </div>
                  </div>
                )}

                {/* Postulated Parameters */}
                {nodeParameters && Object.keys(nodeParameters).length > 0 && (
                  <div className="space-y-1">
                    <span className="text-fine uppercase font-mono tracking-wider font-semibold text-app-muted block">
                      Postulated Parameters (Φ_spec)
                    </span>
                    <div className="divide-y divide-app-border-subtle font-mono text-fine">
                      {Object.entries(nodeParameters).map(([paramKey, paramVal]) => (
                        <div key={paramKey} className="grid grid-cols-12 gap-2 py-1 text-fine">
                          <span className="col-span-6 text-right text-app-muted truncate" title={paramKey}>
                            {paramKey}
                          </span>
                          <span className="col-span-6 text-left text-app-heading font-semibold u-num">
                            {typeof paramVal === "number" ? Number(paramVal).toFixed(2) : String(paramVal)}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Anomalies Alert */}
                {nodeTenability?.anomalies && nodeTenability.anomalies.length > 0 && (
                  <div className="py-1 space-y-1 text-app-heading">
                    <span className="inline-flex items-center gap-1.5 font-mono text-fine uppercase tracking-wider font-semibold">
                      <span className="w-1.5 h-1.5 rounded-full u-dot-danger shrink-0" />
                      <span>Anomalies ({nodeTenability.anomalies.length})</span>
                    </span>
                    <ul className="space-y-0.5 font-mono text-fine text-app-muted">
                      {nodeTenability.anomalies.map((anom: string, idx: number) => (
                        <li key={idx} className="truncate" title={anom}>
                          · {anom}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}

            {/* Categorized Qualitative Properties Grid */}
            {qualitativeAttributes.length > 0 && (
              <div className="space-y-1.5">
                <div className="flex items-center justify-between pb-1 border-b border-app-border">
                  <span className="text-small font-semibold text-app-heading">Key Attributes</span>
                  <Button
                    variant="ghost"
                    onClick={() => setActiveTab("props")}
                    className="h-5 px-1.5 font-mono text-fine text-app-muted hover:text-app-heading"
                  >
                    All ({propertyEntries.length})
                  </Button>
                </div>

                <div className="divide-y divide-app-border-subtle text-fine">
                  {qualitativeAttributes.slice(0, 8).map(([key, value]) => (
                    <div key={key} className="grid grid-cols-12 gap-2 py-1 items-baseline">
                      <span className="col-span-5 text-right text-app-muted font-mono truncate" title={key}>
                        {key}
                      </span>
                      <div className="col-span-7 text-left text-app-heading font-mono truncate select-text" title={String(value)}>
                        {typeof value === "boolean" ? (
                          <span className="font-semibold text-app-heading">{String(value)}</span>
                        ) : typeof value === "number" ? (
                          <span className="u-num font-semibold">{value}</span>
                        ) : (
                          <span>{String(value)}</span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Relational Topology */}
            <div className="space-y-3 pt-1">
              {/* Incoming Connections */}
              <div className="space-y-1.5">
                <Button
                  variant="ghost"
                  onClick={() => setIncomingOpen(!incomingOpen)}
                  className="w-full h-auto py-1 px-0 flex items-center justify-between text-left border-none rounded-none"
                >
                  <div className="flex items-center gap-1.5">
                    {incomingOpen ? (
                      <ChevronDown className="w-3.5 h-3.5 text-app-muted" />
                    ) : (
                      <ChevronRight className="w-3.5 h-3.5 text-app-muted" />
                    )}
                    <span className="text-small font-semibold text-app-heading">
                      Incoming Relations
                    </span>
                  </div>
                  <span className="font-mono text-fine text-app-muted u-num">
                    ({filteredInboundEdges.length}/{inboundEdges.length})
                  </span>
                </Button>

                {incomingOpen && (
                  <div className="space-y-1">
                    {inboundEdgeTypes.length > 1 && (
                      <div className="flex items-center gap-2 overflow-x-auto py-0.5 text-fine font-mono scrollbar-none">
                        <Button
                          variant="ghost"
                          onClick={() => setInboundTypeFilter("all")}
                          className={`h-5 px-1 border-none ${
                            inboundTypeFilter === "all"
                              ? "text-app-heading font-semibold underline"
                              : "text-app-muted hover:text-app-heading"
                          }`}
                        >
                          ALL
                        </Button>
                        {inboundEdgeTypes.map((t) => (
                          <Button
                            key={t}
                            variant="ghost"
                            onClick={() => setInboundTypeFilter(t)}
                            className={`h-5 px-1 shrink-0 border-none ${
                              inboundTypeFilter === t
                                ? "text-app-heading font-semibold underline"
                                : "text-app-muted hover:text-app-heading"
                            }`}
                          >
                            {t}
                          </Button>
                        ))}
                      </div>
                    )}

                    {filteredInboundEdges.length === 0 ? (
                      <div className="text-fine text-app-muted italic py-1 select-none font-normal">
                        No incoming relations found.
                      </div>
                    ) : (
                      <div className="divide-y divide-app-border-subtle">
                        {filteredInboundEdges.map((edge) => {
                          const srcNode = nodesMap.get(edge.source);
                          return (
                            <div
                              key={edge.id}
                              onClick={() => {
                                onPinEdge?.(edge);
                                onSelectNode(edge.source);
                              }}
                              onMouseEnter={() => onHoverEdge?.(edge)}
                              onMouseLeave={() => onHoverEdge?.(null)}
                              className="py-1.5 hover:bg-app-subtle/50 transition-colors cursor-pointer group px-1 -mx-1 rounded-xs"
                              title={`Pin & select connected source: ${srcNode?.label || edge.source}`}
                            >
                              <div className="flex items-center justify-between gap-2">
                                <span className="text-app-heading text-small font-medium truncate">
                                  {srcNode?.label || edge.source}
                                </span>
                                {edge.weight !== null && edge.weight !== undefined && (
                                  <span className="text-fine font-mono text-app-muted u-num shrink-0">
                                    w: {edge.weight.toFixed(2)}
                                  </span>
                                )}
                              </div>
                              <div className="flex items-center gap-2 mt-0.5 text-fine font-mono text-app-muted">
                                {getPolarityMarker(edge.polarity)}
                                <span className="truncate">{edge.type}</span>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Outgoing Connections */}
              <div className="space-y-1.5 pt-1 border-t border-app-border-subtle">
                <Button
                  variant="ghost"
                  onClick={() => setOutgoingOpen(!outgoingOpen)}
                  className="w-full h-auto py-1 px-0 flex items-center justify-between text-left border-none rounded-none"
                >
                  <div className="flex items-center gap-1.5">
                    {outgoingOpen ? (
                      <ChevronDown className="w-3.5 h-3.5 text-app-muted" />
                    ) : (
                      <ChevronRight className="w-3.5 h-3.5 text-app-muted" />
                    )}
                    <span className="text-small font-semibold text-app-heading">
                      Outgoing Relations
                    </span>
                  </div>
                  <span className="font-mono text-fine text-app-muted u-num">
                    ({filteredOutboundEdges.length}/{outboundEdges.length})
                  </span>
                </Button>

                {outgoingOpen && (
                  <div className="space-y-1">
                    {outboundEdgeTypes.length > 1 && (
                      <div className="flex items-center gap-2 overflow-x-auto py-0.5 text-fine font-mono scrollbar-none">
                        <Button
                          variant="ghost"
                          onClick={() => setOutboundTypeFilter("all")}
                          className={`h-5 px-1 border-none ${
                            outboundTypeFilter === "all"
                              ? "text-app-heading font-semibold underline"
                              : "text-app-muted hover:text-app-heading"
                          }`}
                        >
                          ALL
                        </Button>
                        {outboundEdgeTypes.map((t) => (
                          <Button
                            key={t}
                            variant="ghost"
                            onClick={() => setOutboundTypeFilter(t)}
                            className={`h-5 px-1 shrink-0 border-none ${
                              outboundTypeFilter === t
                                ? "text-app-heading font-semibold underline"
                                : "text-app-muted hover:text-app-heading"
                            }`}
                          >
                            {t}
                          </Button>
                        ))}
                      </div>
                    )}

                    {filteredOutboundEdges.length === 0 ? (
                      <div className="text-fine text-app-muted italic py-1 select-none font-normal">
                        No outgoing relations found.
                      </div>
                    ) : (
                      <div className="divide-y divide-app-border-subtle">
                        {filteredOutboundEdges.map((edge) => {
                          const tgtNode = nodesMap.get(edge.target);
                          return (
                            <div
                              key={edge.id}
                              onClick={() => {
                                onPinEdge?.(edge);
                                onSelectNode(edge.target);
                              }}
                              onMouseEnter={() => onHoverEdge?.(edge)}
                              onMouseLeave={() => onHoverEdge?.(null)}
                              className="py-1.5 hover:bg-app-subtle/50 transition-colors cursor-pointer group px-1 -mx-1 rounded-xs"
                              title={`Pin & select connected target: ${tgtNode?.label || edge.target}`}
                            >
                              <div className="flex items-center justify-between gap-2">
                                <span className="text-app-heading text-small font-medium truncate">
                                  {tgtNode?.label || edge.target}
                                </span>
                                {edge.weight !== null && edge.weight !== undefined && (
                                  <span className="text-fine font-mono text-app-muted u-num shrink-0">
                                    w: {edge.weight.toFixed(2)}
                                  </span>
                                )}
                              </div>
                              <div className="flex items-center gap-2 mt-0.5 text-fine font-mono text-app-muted">
                                {getPolarityMarker(edge.polarity)}
                                <span className="truncate">{edge.type}</span>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>

            {/* Quick Cypher Match Query Helper */}
            <div className="pt-2 border-t border-app-border-subtle flex items-center justify-between">
              <Button
                variant="ghost"
                onClick={handleCopyCypher}
                className="h-6 px-1.5 flex items-center gap-1.5 text-fine font-mono text-app-muted hover:text-app-heading"
              >
                {copiedCypher ? (
                  <Check className="w-3.5 h-3.5" />
                ) : (
                  <Database className="w-3.5 h-3.5 text-app-muted" />
                )}
                <span>Copy Cypher Match Query</span>
              </Button>
            </div>
          </>
        )}

        {/* Provenance / Evidence Trail Tab */}
        {activeTab === "evidence" && (
          <div className="space-y-4">
            {isLoadingEvidence ? (
              <div className="py-4 text-center text-app-muted text-small">Loading evidence trail...</div>
            ) : !evidence || evidence.chunks.length === 0 ? (
              <div className="py-4 text-center text-app-muted text-small italic">
                No source text chunks attached to this node.
              </div>
            ) : (
              <div className="divide-y divide-app-border-subtle space-y-3">
                {evidence.chunks.map((chunk, idx) => {
                  const primarySpan = chunk.spans?.[0];
                  const spanLabel = primarySpan
                    ? primarySpan.mode === "exact"
                      ? `(${primarySpan.start_char}..${primarySpan.end_char})`
                      : primarySpan.mode === "substring"
                      ? "substring"
                      : "full"
                    : undefined;

                  return (
                  <div
                    key={chunk.chunk_id || idx}
                    id={`chunk-${chunk.chunk_id}`}
                    className="u-chunk pt-2 first:pt-0 space-y-1.5"
                  >
                    <div className="flex items-center justify-between gap-2 text-fine text-app-muted font-mono">
                      <div className="flex min-w-0 items-center gap-1.5">
                        <CiteChip
                          index={idx + 1}
                          chunkId={chunk.chunk_id}
                          spanLabel={spanLabel}
                          text={chunk.text}
                          startChar={primarySpan?.mode === "exact" ? primarySpan.start_char : null}
                          endChar={primarySpan?.mode === "exact" ? primarySpan.end_char : null}
                          highlightSubstring={primarySpan?.mode === "substring" ? primarySpan.text : null}
                          onJumpToChunk={(targetChunkId) => {
                            if (runId) {
                              useDocViewerStore.getState().openDocViewer({
                                runId,
                                chunkId: targetChunkId,
                              });
                            }
                            const el = document.getElementById(`chunk-${targetChunkId}`);
                            if (el) {
                              el.scrollIntoView({block: "nearest"});
                              el.classList.remove("u-flash");
                              void el.offsetWidth;
                              el.classList.add("u-flash");
                            }
                          }}
                        />
                        <span className="font-mono text-app-heading font-medium truncate max-w-[180px]" title={chunk.chunk_id}>
                          {chunk.chunk_id}
                        </span>
                      </div>
                      <div className="flex items-center gap-1">
                        {chunk.spans.map((s, sIdx) => (
                          <span
                            key={sIdx}
                            className="font-mono text-fine text-app-muted"
                            title={
                              s.mode === "exact"
                                ? `Exact Character Span (${s.start_char ?? 0}..${s.end_char ?? 0})`
                                : s.mode === "substring"
                                ? "Substring Match in Chunk"
                                : "Whole Chunk Reference"
                            }
                          >
                            {s.mode === "exact"
                              ? `(${s.start_char}..${s.end_char})`
                              : s.mode === "substring"
                              ? "substring"
                              : "full"}
                          </span>
                        ))}
                      </div>
                    </div>

                    <div className="text-app-heading text-small leading-relaxed border-l border-app-border pl-3 py-0.5 select-text">
                      <QuotedText
                        text={chunk.text}
                        startChar={primarySpan?.mode === "exact" ? primarySpan.start_char : null}
                        endChar={primarySpan?.mode === "exact" ? primarySpan.end_char : null}
                        highlightSubstring={primarySpan?.mode === "substring" ? primarySpan.text : null}
                      />
                    </div>
                  </div>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {/* Properties Tab */}
        {activeTab === "props" && (
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-2 pb-1 border-b border-app-border-subtle">
              <div className="relative flex-1">
                <Search className="w-3.5 h-3.5 absolute left-2 top-1/2 -translate-y-1/2 text-app-muted pointer-events-none" />
                <Input
                  type="text"
                  placeholder="Filter properties..."
                  value={propsSearchQuery}
                  onChange={(e) => setPropsSearchQuery(e.target.value)}
                  className="w-full h-7 pl-7 pr-2 text-fine bg-transparent border-app-border-subtle text-app-heading"
                />
              </div>

              <div className="flex items-center gap-1">
                <IconButton
                  aria-label="Table View"
                  size="compact"
                  variant={propsViewMode === "table" ? "secondary" : "ghost"}
                  onClick={() => setPropsViewMode("table")}
                  title="Table View"
                >
                  <Table className="w-3.5 h-3.5" />
                </IconButton>
                <IconButton
                  aria-label="JSON View"
                  size="compact"
                  variant={propsViewMode === "json" ? "secondary" : "ghost"}
                  onClick={() => setPropsViewMode("json")}
                  title="JSON View"
                >
                  <Code2 className="w-3.5 h-3.5" />
                </IconButton>
              </div>

              <Button
                variant="ghost"
                onClick={handleCopyPropsJson}
                className="h-6 px-1.5 flex items-center gap-1 text-fine text-app-muted hover:text-app-heading shrink-0 font-mono"
                title="Copy all properties as JSON"
              >
                {copiedProps ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3 text-app-muted" />}
                <span>JSON</span>
              </Button>
            </div>

            {propsViewMode === "table" ? (
              propertyEntries.length === 0 ? (
                <div className="py-4 text-center text-small text-app-muted italic">
                  No properties match "{propsSearchQuery}".
                </div>
              ) : (
                <div className="space-y-4">
                  {Object.entries(categorizedProperties).map(([category, items]) => (
                    <div key={category} className="space-y-1">
                      <div className="pb-1 border-b border-app-border-subtle flex items-center justify-between">
                        <span className="text-small font-semibold text-app-heading">{category}</span>
                        <span className="font-mono text-fine text-app-muted u-num">({items.length})</span>
                      </div>
                      <div className="divide-y divide-app-border-subtle font-mono text-fine select-text">
                        {items.map((entry) => (
                          <div
                            key={entry.key}
                            className="grid grid-cols-12 gap-3 py-1.5 items-start"
                          >
                            <span
                              className="col-span-5 text-right text-app-muted truncate font-mono text-fine"
                              title={entry.key}
                            >
                              {entry.key}
                            </span>
                            <div className="col-span-7 text-left break-all text-app-heading font-mono select-text text-fine">
                              {typeof entry.value === "object" && entry.value !== null ? (
                                <pre className="p-1 text-fine font-mono overflow-x-auto whitespace-pre-wrap bg-app-subtle/50">
                                  {JSON.stringify(entry.value, null, 2)}
                                </pre>
                              ) : typeof entry.value === "boolean" ? (
                                <span className="font-semibold text-app-heading">{String(entry.value)}</span>
                              ) : typeof entry.value === "number" ? (
                                <span className="u-num font-semibold">{entry.value}</span>
                              ) : (
                                <span>{String(entry.value)}</span>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )
            ) : (
              <pre className="p-2 text-fine font-mono text-app-heading overflow-x-auto whitespace-pre-wrap select-text bg-transparent">
                {JSON.stringify(
                  {
                    id: node.id,
                    label: node.label,
                    layer: node.layer,
                    type: node.type,
                    props: node.props,
                    parameters: nodeParameters,
                    tenability: nodeTenability,
                  },
                  null,
                  2
                )}
              </pre>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
