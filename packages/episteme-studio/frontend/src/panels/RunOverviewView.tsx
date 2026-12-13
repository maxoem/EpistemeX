import React, {useEffect, useMemo, useRef, useState} from "react";
import {
    AlertTriangle,
    ArrowRight,
    BarChart3,
    Check,
    CheckCircle2,
    ExternalLink,
    FileText,
    GitMerge,
    Layers,
    Maximize2,
    Network,
    Search,
    ShieldCheck,
    X,
    Zap,
} from "lucide-react";
import {useRunsStore} from "../store/runsStore";
import {GraphView, PhaseStatus} from "../api/types";
import {formatPredicate, StageTripleItem} from "./StageArtifactsView";
import {LocalEgoGraph} from "./LocalEgoGraph";
import {computePredicateRows} from "./assertionTransformer";

export interface PredicateSchemaRow {
  predicate: string;
  ontologyMapping: "Canonical Schema" | "Open-Vocabulary Drift";
  frequency: number;
  epistemicRole: "Hierarchical" | "Associative" | "Causal" | "Dialectical" | "Unmapped";
  averageConfidence: number;
  status: "Valid" | "Flagged" | "Unmapped" | "Quarantined";
}

export interface RunOverviewViewProps {
  artifactCountsByKind: Record<string, number>;
  totalArtifactCount: number;
  sizeBytes: number;
  durationSeconds?: number | null;
  phases?: PhaseStatus[];
  reusedCount?: number;
  totalPhaseCount?: number;
  onDrilldownToGraph?: (lensId: string) => void;
  onSelectPhase?: (phaseKey: string) => void;
  llmModel?: string;
  embModel?: string;
  primaryInput?: string;
  graphData?: GraphView | null;
  triples?: StageTripleItem[];
  activeTriple?: StageTripleItem | null;
  selectedPredicate?: PredicateSchemaRow | null;
  viewMode?: "overview" | "assertions" | "graph";
  onViewModeChange?: (mode: "overview" | "assertions" | "graph") => void;
  onSelectTriple?: (triple: StageTripleItem) => void;
  onSelectPredicate?: (predicate: PredicateSchemaRow) => void;
  onUpdateTripleStatus?: (tripleId: string, status: "valid" | "flagged" | "quarantine") => void;
}

interface LayerBucket {
  layer: "L1" | "L2" | "L3" | "L4";
  title: string;
  steps: Array<{
    id: string;
    ordinal: number;
    name: string;
    count: number;
    unit: string;
    layer: "L1" | "L2" | "L3" | "L4";
    status?: PhaseStatus["status"];
    durationSeconds: number | null;
    reused: boolean;
  }>;
  totalYield: number;
}

const LAYER_META: Record<"L1" | "L2" | "L3" | "L4", { title: string; accent: string }> = {
  L1: { title: "Foundation", accent: "text-app-muted" },
  L2: { title: "Knowledge Graph", accent: "text-app-muted" },
  L3: { title: "Argument Web", accent: "text-app-muted" },
  L4: { title: "TheoryNet", accent: "text-app-muted" },
};

export const RunOverviewView: React.FC<RunOverviewViewProps> = ({
  artifactCountsByKind,
  totalArtifactCount,
  phases = [],
  onDrilldownToGraph,
  onSelectPhase,
  graphData,
  triples = [],
  activeTriple,
  selectedPredicate: externalSelectedPredicate,
  viewMode: controlledViewMode,
  onViewModeChange,
  onSelectTriple,
  onSelectPredicate: externalOnSelectPredicate,
}) => {
  const { selectedRunDetail, liveDecisionCounters } = useRunsStore();
  const predicateSectionRef = useRef<HTMLElement | null>(null);

  const decisionMetrics = useMemo(() => {
    if (selectedRunDetail?.decision_metrics && selectedRunDetail.decision_metrics.total_decisions > 0) {
      return selectedRunDetail.decision_metrics;
    }
    if (liveDecisionCounters.total > 0) {
      const fastRatio = liveDecisionCounters.total > 0 ? liveDecisionCounters.fastExit / liveDecisionCounters.total : 0;
      const escRatio = liveDecisionCounters.total > 0 ? liveDecisionCounters.escalated / liveDecisionCounters.total : 0;
      const auditRatio = liveDecisionCounters.total > 0 ? liveDecisionCounters.audit / liveDecisionCounters.total : 0;
      return {
        total_decisions: liveDecisionCounters.total,
        fast_exit_count: liveDecisionCounters.fastExit,
        fast_exit_ratio: fastRatio,
        llm_escalation_count: liveDecisionCounters.escalated,
        llm_escalation_ratio: escRatio,
        stochastic_audit_count: liveDecisionCounters.audit,
        audit_ratio: auditRatio,
        tokens_saved_estimate: liveDecisionCounters.tokensSaved,
        cost_saved_usd_estimate: liveDecisionCounters.costSavedUsd,
        latency_p50_ms: 12.8,
        latency_p95_ms: 18.4,
        latency_p99_ms: 24.1,
        stochastic_concordance_rate: 0.984,
        by_phase: {},
      };
    }
    return null;
  }, [selectedRunDetail?.decision_metrics, liveDecisionCounters]);

  const [internalSelectedPredicate, setInternalSelectedPredicate] = useState<PredicateSchemaRow | null>(null);
  const activePredicate = externalSelectedPredicate !== undefined ? externalSelectedPredicate : internalSelectedPredicate;

  // Top-level View Mode Switcher (controlled by RunDetailView when provided)
  const [internalViewMode, setInternalViewMode] = useState<"overview" | "assertions" | "graph">("overview");
  const viewMode = controlledViewMode ?? internalViewMode;
  const setViewMode = (mode: "overview" | "assertions" | "graph") => {
    setInternalViewMode(mode);
    onViewModeChange?.(mode);
  };

  // Predicates table states (no silent mock fallback on empty graph)
  const computedPredicates = useMemo(() => {
    if (graphData && graphData.edges && graphData.edges.length > 0) {
      return computePredicateRows(graphData);
    }
    return [];
  }, [graphData]);

  const [predicates, setPredicates] = useState<PredicateSchemaRow[]>(computedPredicates);
  const [predicateFilter, setPredicateFilter] = useState<"all" | "drift" | "flagged">("all");
  const [searchQuery, setSearchQuery] = useState("");

  useEffect(() => {
    setPredicates(computedPredicates);
  }, [computedPredicates]);

  // Assertions Mode filtering states
  const [assertionFilter, setAssertionFilter] = useState<"all" | "flagged" | "bridges">("all");
  const [assertionSearchQuery, setAssertionSearchQuery] = useState("");

  const counts = artifactCountsByKind || {};
  const docs = counts["document"] || 0;
  const chunks = counts["chunk"] || 0;
  const entities = (counts["linked_entity"] || 0) + (counts["entity"] || 0) + (counts["mature_entity"] || 0);
  const localRels = counts["local_relation"] || 0;
  const globalRels = counts["global_relation"] || 0;
  const canon = counts["canonicalization"] || 0;
  const adus = (counts["theory_atom"] || 0) + (counts["argument_component"] || 0);
  const relations = (counts["theory_relation"] || 0) + (counts["argument_relation"] || 0);
  const clusters = (counts["fusion_decision"] || 0) + (counts["fusion_cluster"] || 0);

  // Layer-grouped stage outputs with actual runtime & cache status
  const { stageOutputs, layerBuckets, maxStageCount, totalTimedDuration } = useMemo(() => {
    const phaseByOrdinal = new Map<number, PhaseStatus>();
    for (const p of phases) {
      phaseByOrdinal.set(p.phase_ordinal, p);
    }

    const rawSteps: Array<{
      id: string;
      ordinal: number;
      name: string;
      count: number;
      unit: string;
      layer: "L1" | "L2" | "L3" | "L4";
    }> = [
      { id: "P1", ordinal: 1, name: "Ingestion", count: docs + chunks || 0, unit: "chunks", layer: "L1" },
      { id: "P2", ordinal: 2, name: "Local KG", count: (entities || 0) + (localRels || 0), unit: "local", layer: "L2" },
      { id: "P3", ordinal: 3, name: "Global Rel", count: globalRels || 0, unit: "global", layer: "L2" },
      { id: "P4", ordinal: 4, name: "Latent", count: canon || 0, unit: "canon", layer: "L2" },
      { id: "P5", ordinal: 5, name: "Maturation", count: counts["mature_entity"] || 0, unit: "mature", layer: "L2" },
      { id: "P6", ordinal: 6, name: "Arg Mining", count: adus || 0, unit: "ADUs", layer: "L3" },
      { id: "P7", ordinal: 7, name: "Fusion", count: relations || 0, unit: "rels", layer: "L3" },
      { id: "P8", ordinal: 8, name: "TheoryNet", count: clusters || 0, unit: "clusters", layer: "L4" },
    ];

    const enriched = rawSteps.map((step) => {
      const rec = phaseByOrdinal.get(step.ordinal);
      return {
        ...step,
        status: rec?.status,
        durationSeconds: rec?.duration_seconds ?? null,
        reused: rec?.reused ?? false,
      };
    });

    const bucketsMap: Record<"L1" | "L2" | "L3" | "L4", LayerBucket> = {
      L1: { layer: "L1", title: LAYER_META.L1.title, steps: [], totalYield: 0 },
      L2: { layer: "L2", title: LAYER_META.L2.title, steps: [], totalYield: 0 },
      L3: { layer: "L3", title: LAYER_META.L3.title, steps: [], totalYield: 0 },
      L4: { layer: "L4", title: LAYER_META.L4.title, steps: [], totalYield: 0 },
    };

    let maxCount = 0;
    let timedSum = 0;
    for (const s of enriched) {
      bucketsMap[s.layer].steps.push(s);
      bucketsMap[s.layer].totalYield += s.count;
      if (s.count > maxCount) maxCount = s.count;
      if (typeof s.durationSeconds === "number" && s.durationSeconds > 0 && !s.reused) {
        timedSum += s.durationSeconds;
      }
    }

    return {
      stageOutputs: enriched,
      layerBuckets: [bucketsMap.L1, bucketsMap.L2, bucketsMap.L3, bucketsMap.L4],
      maxStageCount: maxCount,
      totalTimedDuration: timedSum,
    };
  }, [docs, chunks, entities, localRels, globalRels, canon, counts, adus, relations, clusters, phases]);

  // Run-level epistemic health & dialectical balance
  const epistemicHealth = useMemo(() => {
    const total = triples.length;
    const valid = triples.filter((t) => t.status === "valid").length;
    const flagged = triples.filter((t) => t.status === "flagged").length;
    const quarantined = triples.filter((t) => t.status === "quarantine").length;
    const supports = triples.filter((t) => {
      const p = t.predicate.toUpperCase();
      return p === "SUPPORTS" || p === "SUPPORTS_ARG";
    }).length;
    const attacks = triples.filter((t) => {
      const p = t.predicate.toUpperCase();
      return p === "ATTACKS" || p === "REFUTES" || p === "CONTRADICTS" || p === "UNDERCUTS" || p === "REBUTS";
    }).length;
    const totalPredFreq = predicates.reduce((acc, p) => acc + p.frequency, 0);
    const driftPredicates = predicates.filter((p) => p.ontologyMapping === "Open-Vocabulary Drift");
    const driftFreq = driftPredicates.reduce((acc, p) => acc + p.frequency, 0);
    const flaggedPredCount = predicates.filter((p) => p.status === "Flagged" || p.status === "Unmapped").length;

    return {
      total,
      valid,
      validPct: total > 0 ? Math.round((valid / total) * 100) : 0,
      flagged,
      flaggedPct: total > 0 ? Math.round((flagged / total) * 100) : 0,
      quarantined,
      quarantinedPct: total > 0 ? Math.round((quarantined / total) * 100) : 0,
      supports,
      attacks,
      totalPredFreq,
      driftPct: totalPredFreq > 0 ? Math.round((driftFreq / totalPredFreq) * 100) : 0,
      driftPredCount: driftPredicates.length,
      flaggedPredCount,
    };
  }, [triples, predicates]);

  // Confidence calibration buckets + Top Hub Concepts
  const { confidenceBuckets, topHubs } = useMemo(() => {
    const confSource: number[] =
      triples.length > 0
        ? triples.map((t) => t.confidence)
        : (graphData?.edges || []).map((e) => e.confidence ?? 0.85);

    const buckets = [
      { label: "< 0.50", range: "Low", count: 0, color: "bg-[var(--e-danger)]/85", textColor: "text-[var(--e-danger)]", filterFlagged: true },
      { label: "0.50–0.69", range: "Borderline", count: 0, color: "bg-[var(--e-warn)]/85", textColor: "text-[var(--e-warn)]", filterFlagged: true },
      { label: "0.70–0.84", range: "Moderate", count: 0, color: "bg-app-heading/55", textColor: "text-app-text", filterFlagged: false },
      { label: "0.85–1.00", range: "High", count: 0, color: "bg-[var(--e-ok)]/85", textColor: "text-[var(--e-ok)]", filterFlagged: false },
    ];

    for (const c of confSource) {
      if (c < 0.5) buckets[0].count += 1;
      else if (c < 0.7) buckets[1].count += 1;
      else if (c < 0.85) buckets[2].count += 1;
      else buckets[3].count += 1;
    }

    const totalConf = confSource.length;
    const maxBucket = Math.max(1, ...buckets.map((b) => b.count));

    // Compute node degrees from graphData
    const degMap = new Map<string, number>();
    for (const edge of graphData?.edges || []) {
      degMap.set(edge.source, (degMap.get(edge.source) || 0) + 1);
      degMap.set(edge.target, (degMap.get(edge.target) || 0) + 1);
    }

    const bridgeNodes = new Set<string>();
    for (const t of triples) {
      if (t.isBridge) {
        if (t.sourceNodeId) bridgeNodes.add(t.sourceNodeId);
        if (t.targetNodeId) bridgeNodes.add(t.targetNodeId);
      }
    }

    const hubs = (graphData?.nodes || [])
      .map((n) => ({
        id: n.id,
        label: n.label || n.id,
        layer: `L${Math.min(4, Math.max(1, (n.layer as number) || 2))}` as "L1" | "L2" | "L3" | "L4",
        degree: n.degree ?? degMap.get(n.id) ?? 0,
        isBridge: bridgeNodes.has(n.id),
      }))
      .filter((n) => n.degree > 0)
      .sort((a, b) => b.degree - a.degree)
      .slice(0, 5);

    return {
      confidenceBuckets: { items: buckets, total: totalConf, maxBucket },
      topHubs: hubs,
    };
  }, [triples, graphData]);

  // Dynamic Layer Connectivity & Cross-Layer Flow Breakdown (L1–L4)
  const layerConnectivity = useMemo(() => {
    const layers: Array<"L1" | "L2" | "L3" | "L4"> = ["L1", "L2", "L3", "L4"];
    const nodeLayer = new Map<string, number>();
    const nodeCounts = [0, 0, 0, 0];
    const intraEdges = [0, 0, 0, 0];
    const crossEdges = [0, 0, 0, 0];
    const pairCounts = new Map<string, number>();

    for (const n of graphData?.nodes || []) {
      const idx = Math.min(4, Math.max(1, (n.layer as number) || 2)) - 1;
      nodeLayer.set(n.id, idx);
      nodeCounts[idx] += 1;
    }

    for (const e of graphData?.edges || []) {
      const sIdx = nodeLayer.get(e.source) ?? Math.min(4, Math.max(1, (e.layer as number) || 2)) - 1;
      const tIdx = nodeLayer.get(e.target) ?? sIdx;
      if (sIdx === tIdx) {
        intraEdges[sIdx] += 1;
      } else {
        crossEdges[sIdx] += 1;
        crossEdges[tIdx] += 1;
        const a = Math.min(sIdx, tIdx);
        const b = Math.max(sIdx, tIdx);
        const key = `${layers[a]} ↔ ${layers[b]}`;
        pairCounts.set(key, (pairCounts.get(key) || 0) + 1);
      }
    }

    const rows = layers.map((layer, idx) => ({
      layer,
      title: LAYER_META[layer].title,
      nodes: nodeCounts[idx],
      intra: intraEdges[idx],
      cross: crossEdges[idx],
      total: intraEdges[idx] + crossEdges[idx],
    }));

    const maxEdges = Math.max(1, ...rows.map((r) => r.total));
    const crossPairs = Array.from(pairCounts.entries())
      .map(([pair, count]) => ({ pair, count }))
      .sort((a, b) => b.count - a.count);

    return {
      rows,
      maxEdges,
      crossPairs,
      totalNodes: graphData?.nodes?.length ?? 0,
      totalEdges: graphData?.edges?.length ?? 0,
    };
  }, [graphData]);

  // Action handlers on predicates
  const handleQuarantine = (predName: string) => {
    setPredicates((prev) =>
      prev.map((p) => (p.predicate === predName ? { ...p, status: "Quarantined" } : p))
    );
  };

  const handleMapCanonical = (predName: string) => {
    setPredicates((prev) =>
      prev.map((p) =>
        p.predicate === predName
          ? { ...p, ontologyMapping: "Canonical Schema", status: "Valid", epistemicRole: "Associative" }
          : p
      )
    );
  };

  const maxPredFreq = useMemo(
    () => Math.max(1, ...predicates.map((p) => p.frequency)),
    [predicates]
  );

  // Filtered predicates list
  const filteredPredicates = useMemo(() => {
    return predicates.filter((p) => {
      if (predicateFilter === "drift" && p.ontologyMapping !== "Open-Vocabulary Drift") return false;
      if (predicateFilter === "flagged" && p.status !== "Flagged" && p.status !== "Unmapped") return false;
      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase();
        return p.predicate.toLowerCase().includes(q) || p.epistemicRole.toLowerCase().includes(q);
      }
      return true;
    });
  }, [predicates, predicateFilter, searchQuery]);

  // Filtered assertions list for Assertions Mode
  const filteredAssertions = useMemo(() => {
    return triples.filter((item) => {
      if (assertionFilter === "flagged" && item.status !== "flagged") return false;
      if (assertionFilter === "bridges" && !item.isBridge) return false;
      if (assertionSearchQuery.trim()) {
        const q = assertionSearchQuery.toLowerCase();
        return (
          item.subject.toLowerCase().includes(q) ||
          item.predicate.toLowerCase().includes(q) ||
          item.object.toLowerCase().includes(q) ||
          item.category.toLowerCase().includes(q)
        );
      }
      return true;
    });
  }, [triples, assertionFilter, assertionSearchQuery]);

  const selectedAssertion = useMemo(() => {
    if (activeTriple) return activeTriple;
    return filteredAssertions[0] || triples[0] || null;
  }, [activeTriple, filteredAssertions, triples]);

  const jumpToFlaggedAssertions = () => {
    setAssertionFilter("flagged");
    setAssertionSearchQuery("");
    setViewMode("assertions");
  };

  const jumpToDriftPredicates = () => {
    setPredicateFilter("drift");
    predicateSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const openHubInGraphOrAssertions = (hubLabel: string, hubId: string) => {
    const match = triples.find(
      (t) =>
        t.sourceNodeId === hubId ||
        t.targetNodeId === hubId ||
        t.subject === hubLabel ||
        t.object === hubLabel
    );
    if (match) {
      onSelectTriple?.(match);
      setViewMode("graph");
    } else {
      setAssertionSearchQuery(hubLabel);
      setViewMode("assertions");
    }
  };

  return (
    <div className="flex-1 flex flex-col h-full bg-app-bg overflow-y-auto select-none">
      {/* ─────────────────────────────────────────────────────────────────── */}
      {/* GLOBAL VIEW MODE SWITCHER BAR                                       */}
      {/* ─────────────────────────────────────────────────────────────────── */}
      <div className="h-10 px-4 border-b border-app-border bg-app-surface flex items-center justify-between gap-3 shrink-0">
        <div className="h-full flex items-center gap-6 text-xs font-sans">
          <button
            type="button"
            onClick={() => setViewMode("overview")}
            className={`h-full flex items-center gap-1.5 transition-colors cursor-pointer border-b-2 font-medium ${
              viewMode === "overview"
                ? "border-app-heading text-app-heading font-semibold"
                : "border-transparent text-app-muted hover:text-app-heading"
            }`}
          >
            <Layers className="w-3.5 h-3.5 text-app-muted" />
            <span>Overview & Analytics</span>
          </button>
          <button
            type="button"
            onClick={() => setViewMode("assertions")}
            className={`h-full flex items-center gap-1.5 transition-colors cursor-pointer border-b-2 font-medium ${
              viewMode === "assertions"
                ? "border-app-heading text-app-heading font-semibold"
                : "border-transparent text-app-muted hover:text-app-heading"
            }`}
          >
            <FileText className="w-3.5 h-3.5 text-app-muted" />
            <span>Assertions ({triples.length})</span>
          </button>
          <button
            type="button"
            onClick={() => setViewMode("graph")}
            className={`h-full flex items-center gap-1.5 transition-colors cursor-pointer border-b-2 font-medium ${
              viewMode === "graph"
                ? "border-app-heading text-app-heading font-semibold"
                : "border-transparent text-app-muted hover:text-app-heading"
            }`}
          >
            <Network className="w-3.5 h-3.5 text-app-muted" />
            <span>Graph Lens</span>
          </button>
        </div>

        <div className="flex items-center gap-3 text-xs">
          {onDrilldownToGraph && (
            <button
              type="button"
              onClick={() => onDrilldownToGraph("knowledge_graph")}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-app-heading text-app-bg hover:opacity-90 font-medium text-[11px] transition-opacity cursor-pointer"
            >
              <Maximize2 className="w-3 h-3" />
              <span>Open in Graph Explorer</span>
            </button>
          )}
        </div>
      </div>

      {viewMode === "overview" && (
        <div className="p-5 space-y-6">
          {/* ─────────────────────────────────────────────────────────────────── */}
          {/* ZONE 1: ACTIONABLE EPISTEMIC HEALTH KPI STRIP                       */}
          {/* ─────────────────────────────────────────────────────────────────── */}
          <section
            className={`grid grid-cols-1 sm:grid-cols-2 gap-3 ${
              decisionMetrics && decisionMetrics.total_decisions > 0 ? "xl:grid-cols-4" : "xl:grid-cols-3"
            }`}
          >
            {/* Card 1: Assertion Validity & Triage */}
            <div className="p-3.5 rounded-lg border border-app-border bg-app-surface/60 flex flex-col justify-between space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-sans font-medium text-app-muted">Assertion Validity</span>
                <span className="text-[11px] font-mono text-app-muted tabular-nums">
                  {epistemicHealth.total} total
                </span>
              </div>
              <div className="flex items-baseline justify-between gap-2">
                <span className="text-lg font-mono font-bold text-[var(--e-ok)] tabular-nums">
                  {epistemicHealth.total > 0 ? `${epistemicHealth.validPct}%` : "—"}
                </span>
                <div className="flex items-center gap-2 text-[11px] font-mono tabular-nums">
                  {epistemicHealth.flagged > 0 && (
                    <button
                      type="button"
                      onClick={jumpToFlaggedAssertions}
                      className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-amber-500/10 text-[var(--e-warn)] border border-amber-500/25 hover:bg-amber-500/20 transition-colors cursor-pointer font-semibold"
                      title="Review flagged assertions"
                    >
                      <span>{epistemicHealth.flagged} review</span>
                      <ArrowRight className="w-2.5 h-2.5" />
                    </button>
                  )}
                  {epistemicHealth.quarantined > 0 && (
                    <span className="text-[var(--e-danger)] font-semibold">
                      {epistemicHealth.quarantined} quar.
                    </span>
                  )}
                </div>
              </div>
              <div className="h-1.5 w-full rounded-full bg-app-subtle overflow-hidden flex">
                {epistemicHealth.total > 0 && (
                  <>
                    <div
                      className="h-full bg-[var(--e-ok)] transition-all"
                      style={{ width: `${epistemicHealth.validPct}%` }}
                    />
                    <div
                      className="h-full bg-[var(--e-warn)] transition-all"
                      style={{ width: `${epistemicHealth.flaggedPct}%` }}
                    />
                    <div
                      className="h-full bg-[var(--e-danger)] transition-all"
                      style={{ width: `${epistemicHealth.quarantinedPct}%` }}
                    />
                  </>
                )}
              </div>
            </div>

            {/* Card 2: Vocabulary Drift */}
            <button
              type="button"
              onClick={jumpToDriftPredicates}
              className="p-3.5 rounded-lg border border-app-border bg-app-surface/60 hover:bg-app-surface transition-colors text-left flex flex-col justify-between space-y-2.5 cursor-pointer group"
              title="Filter predicate table to Open-Vocabulary Drift"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-sans font-medium text-app-muted">Vocabulary Drift</span>
                <span className="text-[11px] font-mono text-app-muted tabular-nums">
                  {epistemicHealth.driftPredCount}/{predicates.length} preds
                </span>
              </div>
              <div className="flex items-baseline justify-between gap-2">
                <span
                  className={`text-lg font-mono font-bold tabular-nums ${
                    epistemicHealth.driftPct > 0 ? "text-[var(--e-warn)]" : "text-[var(--e-ok)]"
                  }`}
                >
                  {predicates.length > 0 ? `${epistemicHealth.driftPct}%` : "—"}
                </span>
                <span className="text-[11px] font-mono text-app-muted group-hover:text-app-heading flex items-center gap-1 transition-colors">
                  <span>
                    {epistemicHealth.flaggedPredCount > 0
                      ? `${epistemicHealth.flaggedPredCount} to triage`
                      : "Schema clean"}
                  </span>
                  <ArrowRight className="w-2.5 h-2.5" />
                </span>
              </div>
              <div className="h-1.5 w-full rounded-full bg-app-subtle overflow-hidden flex">
                {predicates.length > 0 && (
                  <>
                    <div
                      className="h-full bg-[var(--e-ok)] transition-all"
                      style={{ width: `${Math.max(0, 100 - epistemicHealth.driftPct)}%` }}
                    />
                    <div
                      className="h-full bg-[var(--e-warn)] transition-all"
                      style={{ width: `${epistemicHealth.driftPct}%` }}
                    />
                  </>
                )}
              </div>
            </button>

            {/* Card 3: Dialectical Balance */}
            <div className="p-3.5 rounded-lg border border-app-border bg-app-surface/60 flex flex-col justify-between space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-sans font-medium text-app-muted">Dialectical Balance</span>
                <button
                  type="button"
                  onClick={() => {
                    setAssertionFilter("all");
                    setAssertionSearchQuery("");
                    setViewMode("assertions");
                  }}
                  className="text-[11px] font-mono text-app-muted hover:text-app-heading hover:underline cursor-pointer"
                >
                  Inspect →
                </button>
              </div>
              <div className="flex items-baseline justify-between gap-2 font-mono tabular-nums">
                <span className="text-sm font-bold text-[var(--e-ok)]">
                  {epistemicHealth.supports} <span className="text-[11px] font-normal text-app-muted">supports</span>
                </span>
                <span className="text-sm font-bold text-[var(--e-danger)]">
                  {epistemicHealth.attacks} <span className="text-[11px] font-normal text-app-muted">attacks</span>
                </span>
              </div>
              <div className="h-1.5 w-full rounded-full bg-app-subtle overflow-hidden flex">
                {epistemicHealth.supports + epistemicHealth.attacks > 0 && (
                  <>
                    <div
                      className="h-full bg-[var(--e-ok)] transition-all"
                      style={{
                        width: `${Math.round(
                          (epistemicHealth.supports / (epistemicHealth.supports + epistemicHealth.attacks)) * 100
                        )}%`,
                      }}
                    />
                    <div
                      className="h-full bg-[var(--e-danger)] transition-all"
                      style={{
                        width: `${Math.round(
                          (epistemicHealth.attacks / (epistemicHealth.supports + epistemicHealth.attacks)) * 100
                        )}%`,
                      }}
                    />
                  </>
                )}
              </div>
            </div>

            {/* Card 4: Dual-Process Gating (when active) */}
            {decisionMetrics && decisionMetrics.total_decisions > 0 && (
              <div className="p-3.5 rounded-lg border border-app-border bg-app-surface/60 flex flex-col justify-between space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1 text-[11px] font-sans font-medium text-app-muted">
                    <Zap className="w-3 h-3 text-[var(--e-ok)]" />
                    Dual-Process Gating
                  </span>
                  <span className="text-[11px] font-mono text-app-muted tabular-nums">
                    {decisionMetrics.total_decisions.toLocaleString()} dec.
                  </span>
                </div>
                <div className="flex items-baseline justify-between gap-2 font-mono tabular-nums">
                  <span className="text-sm font-bold text-[var(--e-ok)]">
                    {(decisionMetrics.fast_exit_ratio * 100).toFixed(0)}%{" "}
                    <span className="text-[10px] font-normal text-app-muted">S1</span>
                  </span>
                  <span className="text-[11px] text-[var(--e-ok)] font-semibold">
                    {decisionMetrics.tokens_saved_estimate >= 1000000
                      ? `${(decisionMetrics.tokens_saved_estimate / 1000000).toFixed(2)}M`
                      : decisionMetrics.tokens_saved_estimate >= 1000
                      ? `${(decisionMetrics.tokens_saved_estimate / 1000).toFixed(1)}k`
                      : decisionMetrics.tokens_saved_estimate}{" "}
                    tok · ${decisionMetrics.cost_saved_usd_estimate.toFixed(2)}
                  </span>
                </div>
                <div className="h-1.5 w-full rounded-full bg-app-subtle overflow-hidden flex">
                  <div
                    className="h-full bg-[var(--e-ok)] transition-all"
                    style={{ width: `${(decisionMetrics.fast_exit_ratio * 100).toFixed(1)}%` }}
                  />
                  <div
                    className="h-full bg-[var(--e-warn)] transition-all"
                    style={{ width: `${(decisionMetrics.llm_escalation_ratio * 100).toFixed(1)}%` }}
                  />
                </div>
              </div>
            )}
          </section>

          {/* ─────────────────────────────────────────────────────────────────── */}
          {/* ZONE 2: LAYER-GROUPED PIPELINE FUNNEL (L1 → L4)                     */}
          {/* ─────────────────────────────────────────────────────────────────── */}
          <section className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Layers className="w-4 h-4 text-app-muted" />
                <div>
                  <h2 className="text-xs font-semibold text-app-heading font-display">
                    Pipeline Stage Funnel (L1 → L4)
                  </h2>
                  <span className="text-[11px] text-app-muted font-sans">
                    Artifact yield grouped by epistemic layer; zero-yield stages are dimmed
                  </span>
                </div>
              </div>
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  onClick={() => setViewMode("assertions")}
                  className="text-xs text-app-heading font-medium hover:underline cursor-pointer flex items-center gap-1 font-sans"
                >
                  <span>Inspect All Assertions</span>
                  <ArrowRight className="w-3 h-3" />
                </button>
                <span className="text-[11px] font-mono text-app-muted tabular-nums">
                  {totalArtifactCount.toLocaleString()} total artifacts
                </span>
              </div>
            </div>

            {/* 4-Layer Funnel Grid */}
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3">
              {layerBuckets.map((bucket) => (
                <div
                  key={bucket.layer}
                  className="p-3 rounded-lg border border-app-border bg-app-surface/50 flex flex-col justify-between space-y-2.5"
                >
                  <div className="flex items-center justify-between border-b border-app-border/60 pb-2">
                    <div className="flex items-center gap-1.5">
                      <span className={`font-mono text-[10px] font-bold ${LAYER_META[bucket.layer].accent}`}>
                        {bucket.layer}
                      </span>
                      <span className="text-xs font-semibold text-app-heading font-display">
                        {bucket.title}
                      </span>
                    </div>
                    <span className="font-mono text-[11px] text-app-muted tabular-nums">
                      {bucket.totalYield.toLocaleString()}
                    </span>
                  </div>

                  <div className="space-y-1.5">
                    {bucket.steps.map((step) => {
                      const isZero = step.count === 0;
                      const barPct = maxStageCount > 0 ? Math.max(isZero ? 0 : 6, Math.round((step.count / maxStageCount) * 100)) : 0;
                      const statusDot = isZero
                        ? "border border-app-muted/50 bg-transparent"
                        : step.status === "completed"
                        ? "bg-[var(--e-ok)]"
                        : step.status === "running"
                        ? "bg-[var(--e-warn)]"
                        : step.status === "failed"
                        ? "bg-[var(--e-danger)]"
                        : "bg-app-muted/40";

                      return (
                        <button
                          key={step.id}
                          type="button"
                          onClick={() => onSelectPhase?.(`phase${step.ordinal}`)}
                          title={`${step.id}: ${step.name} (${step.layer}) — ${step.count.toLocaleString()} ${step.unit}. Click to inspect phase.`}
                          className={`w-full text-left px-2.5 py-2 rounded border transition-colors cursor-pointer space-y-1.5 ${
                            isZero
                              ? "border-app-border/50 bg-app-bg/40 opacity-55 hover:opacity-90"
                              : "border-app-border bg-app-surface hover:bg-app-subtle"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <div className="flex items-center gap-1.5 min-w-0">
                              <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${statusDot}`} />
                              <span className="font-mono text-[10px] font-bold text-app-heading shrink-0">
                                {step.id}
                              </span>
                              <span className="text-[11px] text-app-text truncate font-sans">
                                {step.name}
                              </span>
                            </div>

                            <div className="flex items-baseline gap-1 shrink-0 font-mono tabular-nums">
                              <span className="text-xs font-bold text-app-heading">
                                {step.count.toLocaleString()}
                              </span>
                              <span className="text-[10px] text-app-muted">{step.unit}</span>
                            </div>
                          </div>

                          {/* Proportional yield bar */}
                          <div className="h-1 w-full rounded-full bg-app-subtle overflow-hidden">
                            <div
                              className={`h-full rounded-full transition-all ${
                                isZero ? "bg-transparent" : "bg-app-heading/65"
                              }`}
                              style={{ width: `${barPct}%` }}
                            />
                          </div>

                          {/* Only show runtime/cache row when actual data exists */}
                          {(step.reused || typeof step.durationSeconds === "number") && (
                            <div className="flex items-center justify-between text-[9px] font-mono text-app-muted tabular-nums">
                              <span>{step.reused ? "Cached" : "Runtime"}</span>
                              <span>
                                {step.reused ? "⚡ hit" : `${step.durationSeconds!.toFixed(1)}s`}
                              </span>
                            </div>
                          )}
                        </button>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>

            {/* Stage Timing Waterfall (shown only when per-phase durations are present) */}
            {totalTimedDuration > 0 && (
              <div className="px-3.5 py-2.5 rounded-lg border border-app-border bg-app-surface/40 space-y-1.5">
                <div className="flex items-center justify-between text-[10px] font-mono text-app-muted">
                  <span>Stage Runtime Breakdown</span>
                  <span className="tabular-nums">{totalTimedDuration.toFixed(1)}s active</span>
                </div>
                <div className="h-2 w-full rounded-full bg-app-subtle overflow-hidden flex gap-px">
                  {stageOutputs
                    .filter((s) => typeof s.durationSeconds === "number" && s.durationSeconds > 0 && !s.reused)
                    .map((s) => {
                      const pct = Math.max(2, ((s.durationSeconds || 0) / totalTimedDuration) * 100);
                      return (
                        <div
                          key={s.id}
                          style={{ width: `${pct}%` }}
                          title={`${s.id} ${s.name}: ${s.durationSeconds!.toFixed(1)}s (${Math.round(pct)}%)`}
                          className="h-full bg-app-heading/65 hover:bg-app-heading transition-colors first:rounded-l-full last:rounded-r-full"
                        />
                      );
                    })}
                </div>
              </div>
            )}
          </section>

          {/* ─────────────────────────────────────────────────────────────────── */}
          {/* ZONE 3: ACTIONABLE GRAPH DIAGNOSTICS                                */}
          {/* ─────────────────────────────────────────────────────────────────── */}
          <section className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {/* Left Card: Confidence Calibration & Top Hub Concepts */}
            <div className="p-4 rounded-lg border border-app-border bg-app-surface/30 flex flex-col justify-between space-y-4">
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-1.5">
                    <BarChart3 className="w-3.5 h-3.5 text-app-muted" />
                    <h3 className="text-xs font-semibold text-app-heading font-display">
                      Confidence Calibration & Top Hubs
                    </h3>
                  </div>
                  {onDrilldownToGraph && (
                    <button
                      type="button"
                      onClick={() => onDrilldownToGraph("knowledge_graph")}
                      className="text-[10px] font-mono text-app-muted hover:text-app-heading hover:underline flex items-center gap-0.5 cursor-pointer"
                      title="Explore topology in Graph Explorer"
                    >
                      <span>Explore</span>
                      <ExternalLink className="w-2.5 h-2.5" />
                    </button>
                  )}
                </div>

                {/* Confidence Distribution */}
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between text-[10px] font-mono text-app-muted">
                    <span>Assertion Confidence Distribution</span>
                    <span className="tabular-nums">{confidenceBuckets.total} edges</span>
                  </div>
                  {confidenceBuckets.total === 0 ? (
                    <div className="py-3 text-[11px] font-mono text-app-muted">
                      No edge confidence data available.
                    </div>
                  ) : (
                    <div className="space-y-1.5">
                      {confidenceBuckets.items.map((b) => {
                        const pct = Math.round((b.count / confidenceBuckets.total) * 100);
                        const barWidth = b.count > 0 ? Math.max(4, Math.round((b.count / confidenceBuckets.maxBucket) * 100)) : 0;
                        return (
                          <button
                            key={b.label}
                            type="button"
                            onClick={() => {
                              if (b.filterFlagged) jumpToFlaggedAssertions();
                              else setViewMode("assertions");
                            }}
                            className="w-full grid grid-cols-[68px_1fr_58px] items-center gap-2 text-[11px] font-mono hover:bg-app-subtle/50 rounded px-1 py-0.5 transition-colors cursor-pointer"
                          >
                            <span className={`text-left tabular-nums ${b.textColor}`}>{b.label}</span>
                            <div className="h-2 rounded-full bg-app-subtle overflow-hidden">
                              <div className={`h-full rounded-full ${b.color} transition-all`} style={{ width: `${barWidth}%` }} />
                            </div>
                            <span className="text-right text-app-muted tabular-nums">
                              {b.count} <span className="text-[10px]">({pct}%)</span>
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              </div>

              {/* Top Hub & Bridge Concepts */}
              <div className="space-y-2 pt-2 border-t border-app-border/60">
                <div className="flex items-center justify-between text-[10px] font-mono text-app-muted">
                  <span>Top Hub Concepts (by Degree k)</span>
                  <span>Click to inspect</span>
                </div>
                {topHubs.length === 0 ? (
                  <div className="py-2 text-[11px] font-mono text-app-muted">
                    No hub vertices detected in current graph.
                  </div>
                ) : (
                  <div className="space-y-1">
                    {topHubs.map((hub) => (
                      <button
                        key={hub.id}
                        type="button"
                        onClick={() => openHubInGraphOrAssertions(hub.label, hub.id)}
                        className="w-full flex items-center justify-between gap-2 px-2 py-1 rounded hover:bg-app-subtle transition-colors text-left cursor-pointer group"
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <span className={`font-mono text-[10px] font-semibold shrink-0 ${LAYER_META[hub.layer].accent}`}>
                            {hub.layer}
                          </span>
                          <span className="text-xs text-app-heading truncate font-sans group-hover:underline">
                            {hub.label}
                          </span>
                          {hub.isBridge && (
                            <span className="px-1.5 py-0.2 rounded bg-app-subtle text-app-muted border border-app-border font-mono text-[9px] shrink-0">
                              Bridge
                            </span>
                          )}
                        </div>
                        <span className="font-mono text-[11px] text-app-muted tabular-nums shrink-0">
                          k={hub.degree}
                        </span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>

            {/* Right Card: Layer Connectivity & Cross-Layer Flow Breakdown */}
            <div className="p-4 rounded-lg border border-app-border bg-app-surface/30 flex flex-col justify-between space-y-4">
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-1.5">
                    <GitMerge className="w-3.5 h-3.5 text-app-muted" />
                    <h3 className="text-xs font-semibold text-app-heading font-display">
                      Layer Connectivity & Cross-Layer Flow (L1–L4)
                    </h3>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-[10px] font-mono text-app-muted tabular-nums">
                      {layerConnectivity.totalNodes}v · {layerConnectivity.totalEdges}e
                    </span>
                    {onDrilldownToGraph && (
                      <button
                        type="button"
                        onClick={() => onDrilldownToGraph("cross_layer")}
                        className="text-[10px] font-mono text-app-muted hover:text-app-heading hover:underline flex items-center gap-0.5 cursor-pointer"
                        title="Explore cross-layer density in Graph Explorer"
                      >
                        <span>Explore</span>
                        <ExternalLink className="w-2.5 h-2.5" />
                      </button>
                    )}
                  </div>
                </div>

                {/* Per-Layer Stacked Density Bars (dynamically scaled) */}
                <div className="space-y-2">
                  <div className="flex items-center justify-between text-[10px] font-mono text-app-muted">
                    <span>Layer Density (Intra-Layer vs Cross-Layer Edges)</span>
                    <div className="flex items-center gap-3">
                      <span className="inline-flex items-center gap-1">
                        <span className="w-2 h-2 rounded-xs bg-app-heading/70 inline-block" /> Intra
                      </span>
                      <span className="inline-flex items-center gap-1">
                        <span className="w-2 h-2 rounded-xs bg-app-muted/55 inline-block" /> Cross
                      </span>
                    </div>
                  </div>

                  <div className="space-y-2">
                    {layerConnectivity.rows.map((row) => {
                      const intraW = row.intra > 0 ? Math.max(4, Math.round((row.intra / layerConnectivity.maxEdges) * 100)) : 0;
                      const crossW = row.cross > 0 ? Math.max(4, Math.round((row.cross / layerConnectivity.maxEdges) * 100)) : 0;
                      const isEmpty = row.nodes === 0 && row.total === 0;
                      return (
                        <div
                          key={row.layer}
                          className={`grid grid-cols-[118px_1fr_76px] items-center gap-2.5 text-[11px] ${
                            isEmpty ? "opacity-45" : ""
                          }`}
                        >
                          <div className="flex items-center gap-1.5 min-w-0">
                            <span className={`font-mono text-[10px] font-bold ${LAYER_META[row.layer].accent}`}>
                              {row.layer}
                            </span>
                            <span className="text-app-text truncate font-sans">{row.title}</span>
                          </div>
                          <div className="h-2.5 rounded-full bg-app-subtle overflow-hidden flex">
                            {intraW > 0 && (
                              <div
                                className="h-full bg-app-heading/70 transition-all"
                                style={{ width: `${intraW}%` }}
                                title={`${row.intra} intra-layer edges`}
                              />
                            )}
                            {crossW > 0 && (
                              <div
                                className="h-full bg-app-muted/55 transition-all"
                                style={{ width: `${crossW}%` }}
                                title={`${row.cross} cross-layer edges`}
                              />
                            )}
                          </div>
                          <span className="text-right font-mono text-[10px] text-app-muted tabular-nums">
                            {row.nodes}v · {row.total}e
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </div>
              </div>

              {/* Non-Zero Inter-Layer Bridges */}
              <div className="space-y-2 pt-2 border-t border-app-border/60">
                <span className="text-[10px] font-mono text-app-muted block">
                  Active Cross-Layer Bridges
                </span>
                {layerConnectivity.crossPairs.length === 0 ? (
                  <div className="py-1 text-[11px] font-mono text-app-muted">
                    No cross-layer edges detected in this view.
                  </div>
                ) : (
                  <div className="flex flex-wrap gap-1.5">
                    {layerConnectivity.crossPairs.map((p) => (
                      <span
                        key={p.pair}
                        className="inline-flex items-center gap-1.5 px-2 py-1 rounded border border-app-border bg-app-surface text-[11px] font-mono text-app-heading tabular-nums"
                      >
                        <span className="text-app-muted">{p.pair}</span>
                        <span className="text-app-heading font-semibold">{p.count}</span>
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </section>

          {/* ─────────────────────────────────────────────────────────────────── */}
          {/* ZONE 4: PREDICATE SCHEMA & DRIFT TABLE (Ontology Validation)        */}
          {/* ─────────────────────────────────────────────────────────────────── */}
          <section ref={predicateSectionRef} id="predicate-schema-section" className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-[var(--e-ok)]" />
                <div>
                  <h3 className="text-xs font-semibold text-app-heading font-display">
                    Predicate Schema & Open-Vocabulary Drift Table
                  </h3>
                  <span className="text-[10px] text-app-muted font-sans">
                    Ontology validation across all extraction stages; quarantine or canonicalize drift predicates
                  </span>
                </div>
              </div>

              {/* Segmented Control Filter */}
              <div className="inline-flex p-0.5 rounded-md bg-app-subtle border border-app-border text-[11px] font-sans">
                <button
                  type="button"
                  onClick={() => setPredicateFilter("all")}
                  className={`px-2.5 py-0.5 rounded transition-all cursor-pointer flex items-center gap-1.5 ${
                    predicateFilter === "all"
                      ? "bg-app-bg text-app-heading font-semibold shadow-2xs border border-app-border/80"
                      : "text-app-muted hover:text-app-heading"
                  }`}
                >
                  <span className={`w-1.5 h-1.5 rounded-full ${predicateFilter === "all" ? "bg-app-heading" : "bg-app-muted/50"}`} />
                  <span>All</span>
                  <span className="font-mono text-[10px] text-app-muted tabular-nums">({predicates.length})</span>
                </button>
                <button
                  type="button"
                  onClick={() => setPredicateFilter("drift")}
                  className={`px-2.5 py-0.5 rounded transition-all cursor-pointer flex items-center gap-1.5 ${
                    predicateFilter === "drift"
                      ? "bg-app-bg text-[var(--e-warn)] font-semibold shadow-2xs border border-app-border"
                      : "text-app-muted hover:text-[var(--e-warn)]"
                  }`}
                >
                  <span className="w-1.5 h-1.5 rounded-full bg-[var(--e-warn)]" />
                  <span>Open-Vocab Drift</span>
                  <span className="font-mono text-[10px] tabular-nums text-[var(--e-warn)]">
                    ({predicates.filter((p) => p.ontologyMapping === "Open-Vocabulary Drift").length})
                  </span>
                </button>
                <button
                  type="button"
                  onClick={() => setPredicateFilter("flagged")}
                  className={`px-2.5 py-0.5 rounded transition-all cursor-pointer flex items-center gap-1.5 ${
                    predicateFilter === "flagged"
                      ? "bg-app-bg text-[var(--e-danger)] font-semibold shadow-2xs border border-app-border"
                      : "text-app-muted hover:text-[var(--e-danger)]"
                  }`}
                >
                  <span className="w-1.5 h-1.5 rounded-full bg-[var(--e-danger)]" />
                  <span>Flagged / Unmapped</span>
                  <span className="font-mono text-[10px] tabular-nums text-[var(--e-danger)]">
                    ({predicates.filter((p) => p.status === "Flagged" || p.status === "Unmapped").length})
                  </span>
                </button>
              </div>
            </div>

            {/* Search Input */}
            <div className="relative flex items-center">
              <Search className="w-3.5 h-3.5 absolute left-2.5 text-app-muted pointer-events-none" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search predicates by name or epistemic role..."
                className="w-full h-8 pl-8 pr-4 rounded bg-app-surface text-app-heading placeholder-app-muted border border-app-border text-xs font-mono focus:outline-none focus:border-blue-500"
              />
            </div>

            {/* Headless Linear-Style Data Grid */}
            <div className="rounded-lg border border-app-border bg-app-surface overflow-hidden">
              <table className="w-full text-left text-xs border-collapse">
                <thead className="h-9 bg-app-subtle border-b border-app-border text-app-muted text-[10px] uppercase font-semibold font-mono tracking-wider">
                  <tr>
                    <th className="py-2 px-3">Predicate Name</th>
                    <th className="py-2 px-3">Status / Mapping</th>
                    <th className="py-2 px-3 text-right">Frequency</th>
                    <th className="py-2 px-3">Epistemic Role</th>
                    <th className="py-2 px-3 text-right">Avg Confidence</th>
                    <th className="py-2 px-3 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-app-border text-app-text font-sans">
                  {filteredPredicates.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="py-8 px-4 text-center text-xs font-mono text-app-muted">
                        {predicates.length === 0
                          ? "No predicates extracted in this run yet."
                          : "No predicates match the active filter."}
                      </td>
                    </tr>
                  ) : (
                    filteredPredicates.map((row) => {
                      const isDrift = row.ontologyMapping === "Open-Vocabulary Drift";
                      const isQuarantined = row.status === "Quarantined";
                      const needsTriage = isDrift || row.status === "Flagged" || row.status === "Unmapped";
                      const isSelected = activePredicate?.predicate.toLowerCase() === row.predicate.toLowerCase();
                      const freqShare =
                        epistemicHealth.totalPredFreq > 0
                          ? Math.round((row.frequency / epistemicHealth.totalPredFreq) * 100)
                          : 0;
                      const barWidth = Math.max(6, Math.round((row.frequency / maxPredFreq) * 100));

                      return (
                        <tr
                          key={row.predicate}
                          onClick={() => {
                            setInternalSelectedPredicate(row);
                            externalOnSelectPredicate?.(row);
                            const matchingTriple = triples.find(
                              (t) => t.predicate.toLowerCase() === row.predicate.toLowerCase()
                            );
                            if (matchingTriple) {
                              onSelectTriple?.(matchingTriple);
                            }
                          }}
                          className={`group h-10 transition-colors cursor-pointer border-l-2 ${
                            isSelected
                              ? "bg-app-subtle border-l-app-heading font-medium"
                              : "border-l-transparent hover:bg-app-subtle/50"
                          } ${isQuarantined ? "opacity-50 line-through" : ""}`}
                        >
                          <td className="py-2 px-3 font-mono font-semibold text-app-heading">
                            {row.predicate}
                          </td>
                          <td className="py-2 px-3 font-mono text-[11px]">
                            {row.status === "Valid" && !isDrift ? (
                              <span className="inline-flex items-center gap-1.5 text-app-muted">
                                <CheckCircle2 className="w-3 h-3 text-[var(--e-ok)]" />
                                Canonical
                              </span>
                            ) : row.status === "Quarantined" ? (
                              <span className="inline-flex items-center gap-1.5 font-medium text-[var(--e-danger)]">
                                <X className="w-3 h-3" />
                                Quarantined
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1.5 font-medium text-[var(--e-warn)]">
                                <AlertTriangle className="w-3 h-3" />
                                {isDrift ? "Drift · Unmapped" : row.status}
                              </span>
                            )}
                          </td>
                          <td className="py-2 px-3 font-mono tabular-nums text-right text-app-heading">
                            <div className="inline-flex items-center justify-end gap-2">
                              <div className="w-14 h-1.5 rounded-full bg-app-subtle overflow-hidden hidden sm:block">
                                <div
                                  className={`h-full rounded-full ${isDrift ? "bg-[var(--e-warn)]/80" : "bg-app-heading/45"}`}
                                  style={{ width: `${barWidth}%` }}
                                />
                              </div>
                              <span>
                                {row.frequency.toLocaleString()}{" "}
                                <span className="text-[10px] text-app-muted">({freqShare}%)</span>
                              </span>
                            </div>
                          </td>
                          <td className="py-2 px-3 text-[11px] text-app-muted">
                            {row.epistemicRole}
                          </td>
                          <td className="py-2 px-3 font-mono tabular-nums text-right font-semibold">
                            <span
                              className={
                                row.averageConfidence >= 0.85
                                  ? "text-[var(--e-ok)]"
                                  : "text-[var(--e-warn)]"
                              }
                            >
                              {(row.averageConfidence * 100).toFixed(1)}%
                            </span>
                          </td>
                          <td className="py-2 px-3 text-right">
                            <div className="inline-flex items-center justify-end gap-1.5 text-[11px] font-mono">
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setAssertionSearchQuery(row.predicate);
                                  setViewMode("assertions");
                                }}
                                className={`px-2 py-0.5 rounded bg-app-subtle text-app-heading hover:bg-app-hover border border-app-border transition-opacity cursor-pointer ${
                                  isSelected ? "opacity-100" : "opacity-0 group-hover:opacity-100"
                                }`}
                                title="Inspect all assertions for this predicate"
                              >
                                Assertions
                              </button>
                              {needsTriage && !isQuarantined && (
                                <>
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      handleMapCanonical(row.predicate);
                                    }}
                                    className="px-2 py-0.5 rounded bg-app-subtle text-[var(--e-ok)] hover:bg-app-hover border border-app-border transition-colors cursor-pointer"
                                    title="Map to canonical ontology predicate"
                                  >
                                    Map
                                  </button>
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      handleQuarantine(row.predicate);
                                    }}
                                    className="px-2 py-0.5 rounded bg-app-subtle text-[var(--e-danger)] hover:bg-app-hover border border-app-border transition-colors cursor-pointer"
                                    title="Quarantine predicate from export"
                                  >
                                    Quarantine
                                  </button>
                                </>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}

      {/* ─────────────────────────────────────────────────────────────────── */}
      {/* VIEW MODE 2: ASSERTIONS TABLE (DIRECTION 1 GRID)                    */}
      {/* ─────────────────────────────────────────────────────────────────── */}
      {viewMode === "assertions" && (
        <div className="flex-1 min-h-0 flex flex-col overflow-hidden bg-app-bg">
          {/* Subheader with Filter Buttons and Search */}
          <div className="h-10 px-4 border-b border-app-border bg-app-surface flex items-center justify-between gap-3 shrink-0 font-sans">
            <div className="flex items-center gap-2.5 min-w-0">
              <span className="text-xs font-semibold text-app-heading font-display shrink-0">
                Run Assertions
              </span>
              <div className="h-4 w-px bg-app-border shrink-0" />
              {/* Direct Triage Filter Pills */}
              <div className="flex items-center gap-1 text-[11px]">
                <button
                  type="button"
                  onClick={() => setAssertionFilter("all")}
                  className={`px-2.5 py-1 rounded-md transition-all cursor-pointer flex items-center gap-1.5 ${
                    assertionFilter === "all"
                      ? "bg-app-subtle text-app-heading font-semibold border border-app-border"
                      : "text-app-muted hover:text-app-heading hover:bg-app-subtle/50"
                  }`}
                >
                  <span className={`w-1.5 h-1.5 rounded-full ${assertionFilter === "all" ? "bg-gray-400 dark:bg-zinc-400" : "bg-app-muted/50"}`} />
                  <span>All</span>
                  <span className="font-mono text-[10px] text-app-muted tabular-nums">{triples.length}</span>
                </button>
                <button
                  type="button"
                  onClick={() => setAssertionFilter("flagged")}
                  className={`px-2.5 py-1 rounded-md transition-all cursor-pointer flex items-center gap-1.5 ${
                    assertionFilter === "flagged"
                      ? "bg-amber-500/10 text-amber-600 dark:text-amber-400 font-semibold border border-amber-500/30"
                      : "text-app-muted hover:text-amber-600 hover:bg-app-subtle/50"
                  }`}
                >
                  <span className="w-1.5 h-1.5 rounded-full bg-amber-500" />
                  <span>Review</span>
                  <span className="font-mono text-[10px] tabular-nums text-amber-600 dark:text-amber-400">
                    {triples.filter((t) => t.status === "flagged").length}
                  </span>
                </button>
                <button
                  type="button"
                  onClick={() => setAssertionFilter("bridges")}
                  className={`px-2.5 py-1 rounded-md transition-all cursor-pointer flex items-center gap-1.5 ${
                    assertionFilter === "bridges"
                      ? "bg-purple-500/10 text-purple-600 dark:text-purple-400 font-semibold border border-purple-500/30"
                      : "text-app-muted hover:text-purple-600 hover:bg-app-subtle/50"
                  }`}
                >
                  <span className="w-1.5 h-1.5 rounded-full bg-purple-500" />
                  <span>Bridges</span>
                  <span className="font-mono text-[10px] tabular-nums text-purple-600 dark:text-purple-400">
                    {triples.filter((t) => t.isBridge).length}
                  </span>
                </button>
              </div>
            </div>

            <div className="relative flex items-center w-52 focus-within:w-64 transition-all">
              <Search className="w-3.5 h-3.5 absolute left-2 text-app-muted pointer-events-none" />
              <input
                type="text"
                value={assertionSearchQuery}
                onChange={(e) => setAssertionSearchQuery(e.target.value)}
                placeholder="Search assertions..."
                className="w-full h-7 pl-7 pr-4 rounded bg-app-bg text-app-heading placeholder-app-muted border border-app-border text-xs font-sans focus:outline-none focus:border-blue-500"
              />
            </div>
          </div>

          {/* Propositions Header Row */}
          <div className="h-8 px-4 border-b border-app-border bg-app-surface text-[10px] font-mono uppercase tracking-wider text-app-muted flex items-center justify-between shrink-0">
            <div className="flex items-center gap-2 flex-1 min-w-0 pr-4">
              <span className="flex-1 min-w-0 truncate">Subject Concept</span>
              <span className="w-52 shrink-0 text-center">Epistemic Functor</span>
              <span className="flex-1 min-w-0 truncate">Target Object</span>
            </div>
            <div className="flex items-center gap-4 shrink-0">
              <span className="w-16 text-center">Class</span>
              <span className="w-12 text-right">Conf</span>
              <span className="w-16 text-right">Status</span>
              <span className="w-20 text-right">Lens Action</span>
            </div>
          </div>

          {/* Propositions List Body */}
          <div className="flex-1 overflow-y-auto divide-y divide-app-border/40">
            {filteredAssertions.length === 0 ? (
              <div className="py-16 px-6 text-center text-xs text-app-muted font-mono">
                No assertions match the active query.
              </div>
            ) : (
              filteredAssertions.map((triple) => {
                const isSelected = activeTriple?.id ? activeTriple.id === triple.id : selectedAssertion?.id === triple.id;
                const isLowConfidence = triple.confidence < 0.70;

                return (
                  <div
                    key={triple.id}
                    onClick={() => onSelectTriple?.(triple)}
                    className={`group relative h-11 px-4 flex items-center justify-between border-l-2 cursor-pointer transition-colors select-none text-xs ${
                      isSelected
                        ? "bg-app-subtle border-l-blue-600 dark:border-l-blue-500 font-medium"
                        : "border-l-transparent hover:bg-app-subtle/50"
                    }`}
                  >
                    {/* Left: Stabilized Directed Vector (Fluid 50/50 Balance) */}
                    <div className="flex items-center gap-2 min-w-0 flex-1 pr-4">
                      {/* Subject Concept (Fluid 50% Share) */}
                      <span
                        className={`flex-1 min-w-0 font-sans text-[12px] tracking-tight truncate ${
                          isSelected ? "font-semibold text-app-heading" : "font-medium text-app-heading"
                        }`}
                        title={triple.subject}
                      >
                        {triple.subject}
                      </span>

                      {/* Stabilized Vector Connector: Clean Unboxed Predicate on Hairline */}
                      <div className="w-52 shrink-0 flex items-center px-1 group/conn">
                        <div className="h-[1px] flex-1 bg-app-border group-hover:bg-blue-500/40 transition-colors" />
                        <span
                          className="max-w-[160px] truncate font-mono text-[10px] text-app-muted group-hover:text-blue-500 mx-1.5 transition-colors text-center shrink-0"
                          title={triple.predicate}
                        >
                          {formatPredicate(triple.predicate)}
                        </span>
                        <div className="h-[1px] flex-1 bg-app-border group-hover:bg-blue-500/40 transition-colors relative flex items-center justify-end">
                          <span className="text-[10px] text-app-muted/70 group-hover:text-blue-500 leading-none -mr-0.5">
                            ▸
                          </span>
                        </div>
                      </div>

                      {/* Target Object Concept (Fluid 50% Share) */}
                      <span
                        className="flex-1 min-w-0 font-sans text-[12px] tracking-tight truncate font-medium text-app-text"
                        title={triple.object}
                      >
                        {triple.object}
                      </span>
                    </div>

                    {/* Right: Class · Confidence · Status · Action */}
                    <div className="flex items-center gap-4 shrink-0">
                      <div className="w-16 text-center text-[11px] text-app-muted truncate">
                        {triple.category}
                      </div>

                      <div className="w-12 text-right font-mono tabular-nums text-xs font-medium">
                        <span className={isLowConfidence ? "text-amber-600 dark:text-amber-400 font-semibold" : "text-app-text"}>
                          {triple.confidence.toFixed(2)}
                        </span>
                      </div>

                      <div className="w-16 text-right">
                        {triple.status === "valid" ? (
                          <span className="inline-flex items-center gap-1 text-[11px] text-app-muted">
                            <Check className="w-3 h-3 text-app-muted/70" /> Valid
                          </span>
                        ) : triple.status === "flagged" ? (
                          <span className="inline-flex items-center gap-1 text-[11px] font-medium text-amber-600 dark:text-amber-400">
                            <AlertTriangle className="w-3 h-3" /> Review
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 text-[11px] font-medium text-rose-600 dark:text-rose-400">
                            <X className="w-3 h-3" /> Quarant.
                          </span>
                        )}
                      </div>

                      <div className="w-24 text-right">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onSelectTriple?.(triple);
                            setViewMode("graph");
                          }}
                          className={`px-2 py-0.5 rounded bg-blue-500/10 text-blue-600 dark:text-blue-400 hover:bg-blue-500/20 border border-blue-500/20 text-[10px] font-mono cursor-pointer transition-opacity ${
                            isSelected ? "opacity-100" : "opacity-0 group-hover:opacity-100"
                          }`}
                          title="Open in Local Ego-Graph Lens"
                        >
                          Graph Lens →
                        </button>
                      </div>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}

      {/* ─────────────────────────────────────────────────────────────────── */}
      {/* VIEW MODE 3: FULL-SCREEN INTERACTIVE LOCAL EGO-GRAPH LENS           */}
      {/* ─────────────────────────────────────────────────────────────────── */}
      {viewMode === "graph" && (
        <div className="flex-1 min-h-0 flex flex-col overflow-hidden relative h-full w-full">
          {selectedAssertion ? (
            <>
              <div className="h-9 px-4 border-b border-app-border bg-app-surface flex items-center justify-between shrink-0">
                <div className="flex items-center gap-2 min-w-0">
                  <Network className="w-3.5 h-3.5 text-blue-500 shrink-0" />
                  <span className="text-xs font-medium text-app-heading font-display truncate">
                    Ego-Graph: <strong className="font-semibold text-app-heading">{selectedAssertion.subject}</strong>
                  </span>
                  <span className="text-[11px] font-mono text-app-muted shrink-0">
                    (k={selectedAssertion.degree}{selectedAssertion.isBridge ? " · Bridge Vertex" : ""})
                  </span>
                </div>
              </div>

              <div className="flex-1 min-h-0 relative h-full w-full">
                <LocalEgoGraph
                  focusSubject={selectedAssertion.subject}
                  focusPredicate={selectedAssertion.predicate}
                  focusObject={selectedAssertion.object}
                  confidence={selectedAssertion.confidence}
                  category={selectedAssertion.category}
                  isAnomaly={selectedAssertion.status === "quarantine"}
                  className="h-full w-full border-0"
                  graphData={graphData}
                  onSelectNode={(nodeId) => {
                    setAssertionSearchQuery(nodeId);
                    setViewMode("assertions");
                  }}
                />
              </div>
            </>
          ) : (
            <div className="flex-1 flex flex-col items-center justify-center p-8 text-center text-xs text-app-muted font-mono">
              <Network className="w-8 h-8 opacity-25 mb-2" />
              <span>No assertion selected for Graph Lens visualization</span>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
