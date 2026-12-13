import React, { useState } from "react";
import { Activity, ArrowRight, Check, Copy } from "lucide-react";
import { EvidenceTrail, Overlay, StudioEdge, StudioNode } from "../../api/types";
import { Button } from "../../ui/Button";
import { RelationSection } from "./RelationSection";

interface L3AtomOverviewProps {
  node: StudioNode;
  runId?: string | null;
  inboundEdges: StudioEdge[];
  outboundEdges: StudioEdge[];
  nodesMap: Map<string, StudioNode>;
  evidence?: EvidenceTrail | null;
  activeOverlay?: Overlay | null;
  nodeDefinition?: string | null;
  onCalculateMetrics?: (node: StudioNode) => void;
  onSelectNode: (nodeId: string) => void;
  onHoverEdge?: (edge: StudioEdge | null) => void;
  onPinEdge?: (edge: StudioEdge) => void;
  onJumpToEvidence: () => void;
  onNotify?: (msg: string) => void;
}

function formatTier(tier?: string | null): string | null {
  if (!tier || tier === "legacy") return null;
  if (tier === "system_1" || tier === "system1" || tier === "fast_exit") return "system_1";
  if (tier === "system_2" || tier === "system2") return "system_2";
  return tier;
}

export const L3AtomOverview: React.FC<L3AtomOverviewProps> = ({
  node,
  runId,
  inboundEdges,
  outboundEdges,
  nodesMap,
  evidence,
  activeOverlay,
  nodeDefinition,
  onCalculateMetrics,
  onSelectNode,
  onHoverEdge,
  onPinEdge,
  onJumpToEvidence,
  onNotify,
}) => {
  const [copiedStatement, setCopiedStatement] = useState(false);

  const statementText =
    (node.props?.text as string | undefined) ||
    (node.props?.statement as string | undefined) ||
    (node.props?.claim_text as string | undefined) ||
    (node.props?.argument_statement as string | undefined) ||
    (node.props?.label !== node.label ? (node.props?.label as string | undefined) : undefined) ||
    null;

  const nodeTenability = node.tenability || (node.props as any)?.tenability;
  const nodeParameters = node.parameters || (node.props as any)?.parameters;
  const measurements = Array.isArray(node.props?.measurements)
    ? (node.props.measurements as Array<Record<string, any>>)
    : [];

  const scopeType = node.scope_type || (node.props as any)?.scope_type;
  const epistemicStatus = node.epistemic_status || (node.props as any)?.epistemic_status;
  const isClamped =
    node.is_modal_clamped ??
    (node.props as any)?.is_modal_clamped ??
    (node.props as any)?.clamped;
  const rawModalScore =
    node.raw_modal_score ??
    (node.props as any)?.raw_modal_score ??
    (node.props as any)?.raw_engine_score;
  const syntaxBounds =
    node.syntax_bounds ??
    (Array.isArray(node.props?.syntax_bounds) && node.props.syntax_bounds.length === 2
      ? (node.props.syntax_bounds as [number, number])
      : null);

  const tierLabel = formatTier(node.decision_tier);
  const overlayValue = activeOverlay?.node_values?.[node.id];
  const deltaTau =
    node.qbaf_tau !== null &&
    node.qbaf_tau !== undefined &&
    node.base_score !== null &&
    node.base_score !== undefined
      ? node.qbaf_tau - node.base_score
      : null;

  const handleCopyStatement = () => {
    if (!statementText) return;
    navigator.clipboard.writeText(statementText);
    setCopiedStatement(true);
    onNotify?.("Copied proposition text");
    setTimeout(() => setCopiedStatement(false), 1800);
  };

  return (
    <div className="space-y-4">
      {/* Asserted / Extracted Proposition */}
      {statementText && (
        <div className="space-y-1.5">
          <div className="flex items-center justify-between pb-1 border-b border-app-border">
            <span className="text-small font-semibold text-app-heading">Proposition</span>
            <div className="flex items-center gap-2">
              {evidence && evidence.chunks && evidence.chunks.length > 0 && (
                <Button
                  variant="ghost"
                  onClick={onJumpToEvidence}
                  className="h-5 px-1.5 flex items-center gap-1 text-fine text-app-muted hover:text-app-heading"
                >
                  <ArrowRight className="w-3 h-3" />
                  <span className="u-num">{evidence.chunks.length} Evidence</span>
                </Button>
              )}
              <Button
                variant="ghost"
                onClick={handleCopyStatement}
                className="h-5 px-1.5 flex items-center gap-1 text-fine text-app-muted hover:text-app-heading"
              >
                {copiedStatement ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
                <span>{copiedStatement ? "Copied" : "Copy"}</span>
              </Button>
            </div>
          </div>

          <blockquote className="text-small leading-relaxed text-app-heading select-text border-l border-app-border pl-3 py-0.5">
            "{statementText}"
          </blockquote>
        </div>
      )}

      {/* Epistemic State (D-QBAF, Modality & Conformal Calibration) */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between pb-1 border-b border-app-border">
          <span className="text-small font-semibold text-app-heading">
            Epistemic State
          </span>
          {onCalculateMetrics && (
            <Button
              variant="ghost"
              onClick={() => onCalculateMetrics(node)}
              className="h-5 px-1.5 flex items-center gap-1 text-fine text-app-muted hover:text-app-heading"
              title="Compute / recalculate metrics"
            >
              <Activity className="w-3 h-3" />
              <span>Compute</span>
            </Button>
          )}
        </div>

        <div className="divide-y divide-app-border-subtle text-fine">
          <div className="grid grid-cols-12 gap-2 py-1 items-baseline">
            <span className="col-span-5 text-app-muted">Modal Prior τ₀</span>
            <div className="col-span-7 text-app-heading u-num">
              <span className="font-semibold">
                {node.modal_strength !== null && node.modal_strength !== undefined
                  ? node.modal_strength.toFixed(3)
                  : node.base_score !== null && node.base_score !== undefined
                  ? node.base_score.toFixed(3)
                  : "—"}
              </span>
              {rawModalScore !== null && rawModalScore !== undefined && (
                <span className="text-app-muted ml-1.5">
                  (raw {Number(rawModalScore).toFixed(2)}
                  {isClamped && syntaxBounds
                    ? `, [${syntaxBounds[0].toFixed(2)}, ${syntaxBounds[1].toFixed(2)}]`
                    : isClamped
                    ? ", clamped"
                    : ""}
                  )
                </span>
              )}
            </div>
          </div>

          <div className="grid grid-cols-12 gap-2 py-1 items-baseline">
            <span className="col-span-5 text-app-muted">Equilibrium τ*</span>
            <div className="col-span-7 text-app-heading u-num">
              <span className="font-semibold">
                {node.qbaf_tau !== null && node.qbaf_tau !== undefined
                  ? node.qbaf_tau.toFixed(3)
                  : "—"}
              </span>
              {deltaTau !== null && Math.abs(deltaTau) >= 0.001 && (
                <span className="text-app-muted ml-1.5">
                  ({deltaTau >= 0 ? "+" : ""}
                  {deltaTau.toFixed(3)})
                </span>
              )}
            </div>
          </div>

          {node.volatility_index !== null && node.volatility_index !== undefined && (
            <div className="grid grid-cols-12 gap-2 py-1 items-baseline">
              <span className="col-span-5 text-app-muted">Volatility V(a)</span>
              <span className="col-span-7 inline-flex items-center gap-1.5 text-app-heading u-num">
                {node.volatility_index >= 0.5 && (
                  <span className="w-1.5 h-1.5 rounded-full u-dot-warn shrink-0" />
                )}
                <span className="font-semibold">{node.volatility_index.toFixed(3)}</span>
              </span>
            </div>
          )}

          {node.total_weight_of_evidence !== null &&
            node.total_weight_of_evidence !== undefined && (
              <div className="grid grid-cols-12 gap-2 py-1 items-baseline">
                <span className="col-span-5 text-app-muted">Evidence Total (E)</span>
                <span className="col-span-7 text-app-heading u-num">
                  {node.total_weight_of_evidence.toFixed(2)}
                </span>
              </div>
            )}

          {scopeType && (
            <div className="grid grid-cols-12 gap-2 py-1 items-baseline">
              <span className="col-span-5 text-app-muted">Scope</span>
              <span className="col-span-7 text-app-heading">{scopeType}</span>
            </div>
          )}

          {epistemicStatus && (
            <div className="grid grid-cols-12 gap-2 py-1 items-baseline">
              <span className="col-span-5 text-app-muted">Status</span>
              <span className="col-span-7 text-app-heading">{epistemicStatus}</span>
            </div>
          )}

          {(tierLabel ||
            node.conformal_set_size !== null && node.conformal_set_size !== undefined ||
            node.empirical_accuracy !== null && node.empirical_accuracy !== undefined) && (
            <div className="grid grid-cols-12 gap-2 py-1 items-baseline">
              <span className="col-span-5 text-app-muted">Calibration</span>
              <span className="col-span-7 text-app-heading u-num">
                {[
                  tierLabel,
                  node.conformal_set_size !== null && node.conformal_set_size !== undefined
                    ? `|C(x)|=${node.conformal_set_size}`
                    : null,
                  node.empirical_accuracy !== null && node.empirical_accuracy !== undefined
                    ? `acc ${(node.empirical_accuracy * 100).toFixed(0)}%`
                    : null,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </span>
            </div>
          )}

          {activeOverlay && overlayValue !== undefined && overlayValue !== null && (
            <div className="grid grid-cols-12 gap-2 py-1 items-baseline">
              <span className="col-span-5 text-app-muted truncate" title={activeOverlay.kind}>
                {activeOverlay.kind}
              </span>
              <span className="col-span-7 text-app-heading font-semibold u-num">
                {typeof overlayValue === "number" ? overlayValue.toFixed(3) : String(overlayValue)}
              </span>
            </div>
          )}
        </div>
      </div>

      {/* Theoretical Evaluation (Φ) — only when present */}
      {(nodeTenability || (nodeParameters && Object.keys(nodeParameters).length > 0)) && (
        <div className="space-y-1.5">
          <div className="flex items-center justify-between pb-1 border-b border-app-border">
            <span className="text-small font-semibold text-app-heading">
              Theoretical Evaluation (Φ)
            </span>
            {nodeTenability && (
              <span className="inline-flex items-center gap-1.5 text-fine font-medium text-app-heading">
                <span
                  className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                    nodeTenability.is_tenable !== false &&
                    (nodeTenability.local_tenability_score ?? 1) >= 0.5
                      ? "u-dot-ok"
                      : "u-dot-danger"
                  }`}
                />
                <span>
                  {nodeTenability.is_tenable !== false &&
                  (nodeTenability.local_tenability_score ?? 1) >= 0.5
                    ? "Tenable"
                    : "Untenable"}
                </span>
              </span>
            )}
          </div>

          <div className="divide-y divide-app-border-subtle text-fine">
            {nodeTenability && (
              <>
                <div className="grid grid-cols-12 gap-2 py-1 items-baseline">
                  <span className="col-span-5 text-app-muted">Local Tenability</span>
                  <span className="col-span-7 text-app-heading font-semibold u-num">
                    {typeof nodeTenability.local_tenability_score === "number"
                      ? nodeTenability.local_tenability_score.toFixed(3)
                      : "—"}
                  </span>
                </div>
                <div className="grid grid-cols-12 gap-2 py-1 items-baseline">
                  <span className="col-span-5 text-app-muted">Blur Bound (δ*)</span>
                  <span className="col-span-7 text-app-heading font-semibold u-num">
                    {typeof nodeTenability.delta_star === "number"
                      ? nodeTenability.delta_star.toFixed(3)
                      : "—"}
                  </span>
                </div>
              </>
            )}

            {nodeParameters &&
              Object.entries(nodeParameters).map(([paramKey, paramVal]) => (
                <div key={paramKey} className="grid grid-cols-12 gap-2 py-1 items-baseline">
                  <span className="col-span-5 text-app-muted font-mono truncate" title={paramKey}>
                    {paramKey}
                  </span>
                  <span className="col-span-7 text-app-heading font-semibold u-num">
                    {typeof paramVal === "number" ? Number(paramVal).toFixed(2) : String(paramVal)}
                  </span>
                </div>
              ))}
          </div>

          {nodeTenability?.anomalies && nodeTenability.anomalies.length > 0 && (
            <div className="pt-1 space-y-1">
              <span className="inline-flex items-center gap-1.5 text-fine font-semibold text-app-heading">
                <span className="w-1.5 h-1.5 rounded-full u-dot-danger shrink-0" />
                <span className="u-num">Anomalies ({nodeTenability.anomalies.length})</span>
              </span>
              <ul className="space-y-0.5 text-fine text-app-muted">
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

      {/* Empirical Measurements — only when present */}
      {measurements.length > 0 && (
        <div className="space-y-1.5">
          <div className="pb-1 border-b border-app-border">
            <span className="text-small font-semibold text-app-heading">
              Empirical Measurements
            </span>
          </div>
          <div className="divide-y divide-app-border-subtle text-fine">
            {measurements.map((m, idx) => (
              <div key={idx} className="grid grid-cols-12 gap-2 py-1 items-baseline">
                <span className="col-span-5 text-app-muted truncate">
                  {m.dimension || m.name || `m_${idx + 1}`}
                </span>
                <span className="col-span-7 text-app-heading u-num">
                  {m.value ?? "—"}
                  {m.unit ? ` ${m.unit}` : ""}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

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

      {/* Dialectical Relations */}
      <div className="space-y-3 pt-1">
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
      </div>
    </div>
  );
};
