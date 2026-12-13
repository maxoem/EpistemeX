import React, { useMemo, useState } from "react";
import { Check, Code2, Copy, Database, Search, Table, X } from "lucide-react";
import { MetricResult, StudioEdge, StudioNode } from "../api/types";
import { useEngineSchema } from "../store/engineSettingsStore";
import { Button, IconButton } from "../ui/Button";
import { Input } from "../ui/Field";

interface EdgeInspectorPanelProps {
  edge: StudioEdge;
  allNodes: StudioNode[];
  allEdges?: StudioEdge[];
  activeMetricResult?: MetricResult | null;
  onClose: () => void;
  onSelectNode: (nodeId: string) => void;
  onFrameEdge?: () => void;
  onNotify?: (msg: string) => void;
}

export const EdgeInspectorPanel: React.FC<EdgeInspectorPanelProps> = ({
  edge,
  allNodes,
  activeMetricResult,
  onClose,
  onSelectNode,
  onFrameEdge,
  onNotify,
}) => {
  const [copiedId, setCopiedId] = useState(false);
  const [copiedCypher, setCopiedCypher] = useState(false);
  const [copiedStatement, setCopiedStatement] = useState(false);
  const [copiedProps, setCopiedProps] = useState(false);
  const [activeTab, setActiveTab] = useState<"overview" | "props">("overview");

  const { getPolarity, getRelationDefinition } = useEngineSchema();
  const resolvedPolarity = getPolarity(edge.type) ?? edge.polarity ?? (edge.props as any)?.polarity ?? null;
  const relationDefinition = getRelationDefinition(edge.type);

  const [propsSearchQuery, setPropsSearchQuery] = useState("");
  const [propsViewMode, setPropsViewMode] = useState<"table" | "json">("table");

  const sourceNode = allNodes.find((n) => n.id === edge.source);
  const targetNode = allNodes.find((n) => n.id === edge.target);

  const edgeTenability =
    edge.tenability ?? (edge.props as any)?.tenability ?? (edge.props as any)?.tenability_score;

  const affectedMetricDetail = activeMetricResult?.affected_edges.find(
    (ae) =>
      ae.relationship_id === edge.id ||
      (ae.source_node_id === edge.source && ae.target_node_id === edge.target)
  );

  const statementText = useMemo(() => {
    return (
      edge.props?.statement ||
      edge.props?.text ||
      edge.props?.source_sentence ||
      edge.props?.quote ||
      null
    );
  }, [edge]);

  const handleCopyId = () => {
    navigator.clipboard.writeText(edge.id);
    setCopiedId(true);
    onNotify?.(`Copied Edge ID: ${edge.id}`);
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
    const query = `MATCH (s)-[r:${edge.type}]->(t) WHERE s.id = '${edge.source}' AND t.id = '${edge.target}' RETURN s, r, t;`;
    navigator.clipboard.writeText(query);
    setCopiedCypher(true);
    onNotify?.("Copied Cypher match query to clipboard");
    setTimeout(() => setCopiedCypher(false), 1800);
  };

  const handleCopyPropsJson = () => {
    const payload = {
      id: edge.id,
      type: edge.type,
      source: edge.source,
      target: edge.target,
      layer: edge.layer,
      polarity: edge.polarity,
      weight: edge.weight,
      confidence: edge.confidence,
      tenability: edgeTenability,
      props: edge.props,
    };
    navigator.clipboard.writeText(JSON.stringify(payload, null, 2));
    setCopiedProps(true);
    onNotify?.("Copied properties JSON to clipboard");
    setTimeout(() => setCopiedProps(false), 1800);
  };

  const renderPolarityStatus = () => {
    if (resolvedPolarity === 1) {
      return (
        <span className="inline-flex items-center gap-1.5 font-mono text-fine text-app-heading">
          <span className="w-1.5 h-1.5 rounded-full u-dot-ok shrink-0" />
          <span>support (+1)</span>
        </span>
      );
    }
    if (resolvedPolarity === -1) {
      return (
        <span className="inline-flex items-center gap-1.5 font-mono text-fine text-app-heading">
          <span className="w-1.5 h-1.5 rounded-full u-dot-danger shrink-0" />
          <span>attack (-1)</span>
        </span>
      );
    }
    if (resolvedPolarity === 0) {
      return (
        <span className="inline-flex items-center gap-1.5 font-mono text-fine text-app-muted">
          <span className="w-1.5 h-1.5 rounded-full u-dot-muted shrink-0" />
          <span>neutral (0)</span>
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1.5 font-mono text-fine text-app-muted">
        <span className="w-1.5 h-1.5 rounded-full u-dot-warn shrink-0" />
        <span>unmapped</span>
      </span>
    );
  };

  const getLayerLabel = (layer: number) => {
    switch (layer) {
      case 1:
        return "L1 Evidence";
      case 2:
        return "L2 Relation";
      case 3:
        return "L3 TheoryNet";
      default:
        return `Layer ${layer}`;
    }
  };

  const propEntries = useMemo(() => {
    const raw = Object.entries(edge.props || {}).filter(([k]) => k !== "embedding");
    if (!propsSearchQuery.trim()) return raw;
    const q = propsSearchQuery.toLowerCase();
    return raw.filter(
      ([k, v]) => k.toLowerCase().includes(q) || String(v).toLowerCase().includes(q)
    );
  }, [edge.props, propsSearchQuery]);

  const tenabilityStatus =
    edgeTenability !== null && edgeTenability !== undefined
      ? edgeTenability >= 0.8
        ? { label: "Satisfied", dot: "u-dot-ok" }
        : edgeTenability >= 0.5
          ? { label: "Tension", dot: "u-dot-warn" }
          : { label: "Violated", dot: "u-dot-danger" }
      : { label: "Unassessed", dot: "u-dot-muted" };

  return (
    <div className="w-full h-full flex flex-col bg-app-surface text-small text-app-heading select-none">
      {/* Primary Edge Header */}
      <div className="px-4 py-3 border-b border-app-border bg-app-surface flex items-start justify-between gap-3 shrink-0">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 mb-1 text-fine font-mono text-app-muted flex-wrap">
            <span className="text-app-heading font-medium">{getLayerLabel(edge.layer)}</span>
            <span>·</span>
            <span className="text-app-heading font-semibold">{edge.type}</span>
            <span>·</span>
            {renderPolarityStatus()}
          </div>

          <h3
            className="text-body font-semibold text-app-heading leading-snug break-words line-clamp-2 select-text"
            title={`${sourceNode?.label || edge.source} → ${targetNode?.label || edge.target}`}
          >
            {sourceNode?.label || edge.source} → {targetNode?.label || edge.target}
          </h3>

          <div className="flex items-center gap-1.5 mt-1 text-fine text-app-muted">
            <span className="font-mono text-fine text-app-muted select-text truncate max-w-[210px]" title={edge.id}>
              {edge.id}
            </span>
            <IconButton
              aria-label="Copy Edge ID"
              size="compact"
              onClick={handleCopyId}
              title="Copy Edge ID"
            >
              {copiedId ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
            </IconButton>
          </div>
        </div>

        <IconButton
          aria-label="Close Inspector"
          onClick={onClose}
          title="Close Inspector"
        >
          <X className="w-3.5 h-3.5" />
        </IconButton>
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
          Overview & Causal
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
          <span className="font-mono text-fine u-num text-app-muted">
            ({Object.keys(edge.props || {}).length})
          </span>
        </Button>
      </div>

      {/* Panel Body */}
      <div className="flex-1 overflow-y-auto px-4 py-3 space-y-4 text-small select-text">
        {activeTab === "overview" && (
          <>
            {/* Quantitative Metrics Row */}
            <div className="space-y-1.5">
              <div className="pb-1 border-b border-app-border">
                <span className="text-small font-semibold text-app-heading">Quantitative Metrics</span>
              </div>

              <div className="flex items-baseline justify-between py-1.5 border-b border-app-border-subtle gap-2">
                <div className="flex flex-col">
                  <span className="text-fine uppercase font-mono tracking-wider text-app-muted">
                    Weight (φ)
                  </span>
                  <span className="font-mono text-body font-semibold text-app-heading u-num mt-0.5">
                    {edge.weight !== null && edge.weight !== undefined
                      ? Number(edge.weight).toFixed(3)
                      : "—"}
                  </span>
                </div>

                <div className="flex flex-col">
                  <span className="text-fine uppercase font-mono tracking-wider text-app-muted">
                    Confidence
                  </span>
                  <span className="font-mono text-body font-semibold text-app-heading u-num mt-0.5">
                    {edge.confidence !== null && edge.confidence !== undefined
                      ? `${(Number(edge.confidence) * 100).toFixed(0)}%`
                      : "—"}
                  </span>
                </div>

                {edgeTenability !== null && edgeTenability !== undefined && (
                  <div className="flex flex-col">
                    <span className="text-fine uppercase font-mono tracking-wider text-app-muted">
                      Tenability (TS)
                    </span>
                    <span className="font-mono text-body font-semibold text-app-heading u-num mt-0.5">
                      {Number(edgeTenability).toFixed(3)}
                    </span>
                  </div>
                )}

                <div className="flex flex-col">
                  <span className="text-fine uppercase font-mono tracking-wider text-app-muted">
                    Status
                  </span>
                  <span className="inline-flex items-center gap-1.5 font-mono text-fine font-medium text-app-heading mt-0.5">
                    <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${tenabilityStatus.dot}`} />
                    <span>{tenabilityStatus.label}</span>
                  </span>
                </div>
              </div>
            </div>

            {/* Dual-Process Decision Calibration & QBAF Inferential Metrics */}
            <div className="space-y-1.5 p-2.5 rounded border border-app-border bg-app-bg/50">
              <div className="pb-1 border-b border-app-border-subtle flex items-center justify-between">
                <span className="text-small font-semibold text-app-heading flex items-center gap-1.5">
                  <span className="w-1.5 h-1.5 rounded-full u-dot-ok shrink-0" />
                  <span>Decision Calibration & QBAF</span>
                </span>
                {edge.decision_tier && (
                  <span className="text-fine font-mono text-app-muted">
                    {edge.decision_tier}
                  </span>
                )}
              </div>

              <div className="grid grid-cols-2 gap-2 pt-1 font-mono text-fine">
                <div>
                  <span className="text-fine uppercase tracking-wider text-app-muted block">Empirical Acc (P)</span>
                  <span className="font-semibold text-app-heading u-num">
                    {edge.empirical_accuracy !== null && edge.empirical_accuracy !== undefined
                      ? `${(edge.empirical_accuracy * 100).toFixed(1)}%`
                      : "—"}
                  </span>
                </div>
                <div>
                  <span className="text-fine uppercase tracking-wider text-app-muted block">Inferential Force (I)</span>
                  <span className="font-semibold text-app-heading u-num">
                    {edge.inferential_force !== null && edge.inferential_force !== undefined
                      ? edge.inferential_force.toFixed(3)
                      : "—"}
                  </span>
                </div>
                <div>
                  <span className="text-fine uppercase tracking-wider text-app-muted block">Active Weight (W_ji)</span>
                  <span className="text-app-heading u-num">
                    {edge.active_weight !== null && edge.active_weight !== undefined
                      ? edge.active_weight.toFixed(3)
                      : "—"}
                  </span>
                </div>
                <div>
                  <span className="text-fine uppercase tracking-wider text-app-muted block">Admissibility</span>
                  <span className="inline-flex items-center gap-1.5 text-app-heading">
                    <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${edge.is_admissible === false ? "u-dot-warn" : "u-dot-ok"}`} />
                    <span>{edge.is_admissible !== undefined ? (edge.is_admissible ? "Admissible" : "Filtered") : "Admissible"}</span>
                  </span>
                </div>
                {edge.conformal_set_size !== null && edge.conformal_set_size !== undefined && (
                  <div className="col-span-2">
                    <span className="text-fine uppercase tracking-wider text-app-muted block">Conformal Set Size</span>
                    <span className="text-app-heading u-num">|C(x)| = {edge.conformal_set_size}</span>
                  </div>
                )}
              </div>
            </div>

            {/* Relational Endpoints */}
            <div className="space-y-1.5">
              <div className="pb-1 border-b border-app-border flex items-center justify-between">
                <span className="text-small font-semibold text-app-heading">Relationship Endpoints</span>
                {onFrameEdge && (
                  <Button
                    variant="ghost"
                    onClick={onFrameEdge}
                    className="h-5 px-1.5 text-fine font-mono text-app-muted hover:text-app-heading"
                    title="Frame both endpoints on canvas"
                  >
                    Frame endpoints
                  </Button>
                )}
              </div>

              <div className="divide-y divide-app-border-subtle">
                <Button
                  variant="ghost"
                  onClick={() => onSelectNode(edge.source)}
                  className="w-full h-auto py-1.5 px-1 text-left justify-start flex-col items-start rounded-none border-none"
                  title={`Inspect source node: ${edge.source}`}
                >
                  <div className="text-fine text-app-muted font-mono">source</div>
                  <div className="font-medium text-app-heading truncate text-small w-full">
                    {sourceNode?.label || edge.source}
                  </div>
                  <div className="font-mono text-fine text-app-muted truncate w-full">{edge.source}</div>
                </Button>

                <Button
                  variant="ghost"
                  onClick={() => onSelectNode(edge.target)}
                  className="w-full h-auto py-1.5 px-1 text-left justify-start flex-col items-start rounded-none border-none"
                  title={`Inspect target node: ${edge.target}`}
                >
                  <div className="text-fine text-app-muted font-mono">target</div>
                  <div className="font-medium text-app-heading truncate text-small w-full">
                    {targetNode?.label || edge.target}
                  </div>
                  <div className="font-mono text-fine text-app-muted truncate w-full">{edge.target}</div>
                </Button>
              </div>
            </div>

            {/* Active Schema Epistemic Definition */}
            {relationDefinition && (
              <div className="space-y-1.5">
                <div className="pb-1 border-b border-app-border">
                  <span className="text-small font-semibold text-app-heading">Schema Definition</span>
                </div>
                <div className="p-2.5 rounded bg-app-subtle/50 border border-app-border-subtle text-fine text-app-heading leading-relaxed select-text">
                  {relationDefinition}
                </div>
              </div>
            )}

            {/* Active Metric Causal Analysis */}
            {affectedMetricDetail && (
              <div className="space-y-1.5">
                <div className="pb-1 border-b border-app-border">
                  <span className="text-small font-semibold text-app-heading">
                    Causal Pathway: {activeMetricResult?.metric_id}
                  </span>
                </div>
                <div className="flex items-baseline gap-8 py-1 font-mono text-small">
                  <div>
                    <span className="text-fine uppercase tracking-wider text-app-muted block">Role</span>
                    <span className="font-mono text-small font-semibold text-app-heading capitalize mt-0.5 block">
                      {affectedMetricDetail.role}
                    </span>
                  </div>
                  <div>
                    <span className="text-fine uppercase tracking-wider text-app-muted block">Contribution (Δ)</span>
                    <span className="font-mono text-small font-semibold text-app-heading u-num mt-0.5 block">
                      {affectedMetricDetail.contribution !== null &&
                      affectedMetricDetail.contribution !== undefined
                        ? affectedMetricDetail.contribution > 0
                          ? `+${affectedMetricDetail.contribution.toFixed(4)}`
                          : affectedMetricDetail.contribution.toFixed(4)
                        : "—"}
                    </span>
                  </div>
                </div>
              </div>
            )}

            {/* Statement / Citation Evidence */}
            {statementText && (
              <div className="space-y-1.5">
                <div className="flex items-center justify-between pb-1 border-b border-app-border">
                  <span className="text-small font-semibold text-app-heading">
                    Evidence / Statement
                  </span>
                  <Button
                    variant="ghost"
                    onClick={handleCopyStatement}
                    className="h-5 px-1.5 flex items-center gap-1 text-fine text-app-muted hover:text-app-heading"
                    title="Copy statement text"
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
                </div>
                <blockquote className="text-small leading-relaxed text-app-heading select-text border-l border-app-border pl-3 py-0.5 font-normal">
                  "{statementText}"
                </blockquote>
              </div>
            )}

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
                title="Copy edge properties as JSON"
              >
                {copiedProps ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3 text-app-muted" />}
                <span>JSON</span>
              </Button>
            </div>

            {propsViewMode === "table" ? (
              propEntries.length === 0 ? (
                <div className="py-4 text-center text-small text-app-muted italic">
                  No properties match "{propsSearchQuery}".
                </div>
              ) : (
                <div className="divide-y divide-app-border-subtle font-mono text-fine select-text">
                  {propEntries.map(([k, v]) => (
                    <div key={k} className="grid grid-cols-12 gap-3 py-1.5 items-start">
                      <span className="col-span-5 text-right text-app-muted truncate font-mono text-fine" title={k}>
                        {k}
                      </span>
                      <div className="col-span-7 text-left break-all text-app-heading font-mono select-text text-fine">
                        {typeof v === "object" && v !== null ? (
                          <pre className="p-1 text-fine font-mono overflow-x-auto whitespace-pre-wrap bg-app-subtle/50">
                            {JSON.stringify(v, null, 2)}
                          </pre>
                        ) : typeof v === "boolean" ? (
                          <span className="font-semibold text-app-heading">{String(v)}</span>
                        ) : typeof v === "number" ? (
                          <span className="u-num font-semibold">{v}</span>
                        ) : (
                          <span>{String(v)}</span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )
            ) : (
              <pre className="p-2 text-fine font-mono text-app-heading overflow-x-auto whitespace-pre-wrap select-text bg-transparent">
                {JSON.stringify(
                  {
                    id: edge.id,
                    type: edge.type,
                    source: edge.source,
                    target: edge.target,
                    layer: edge.layer,
                    polarity: edge.polarity,
                    weight: edge.weight,
                    confidence: edge.confidence,
                    tenability: edgeTenability,
                    props: edge.props,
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
