/**
 * Pure domain model for Episteme's contextual progression axes:
 * - Mode A: Pipeline Stage Progression (P1 -> P8)
 * - Mode B: Refinement & D-QBAF Solver Convergence (Iter 0 -> Iter N)
 * - Mode C: A/B Run Diff (handled via useDiffStore)
 *
 * Intentionally excludes any calendar/date axis until canonical bibliographic
 * publication_year contracts exist in episteme-contracts.
 */

import type { GraphView, RunDetail, StudioEdge, StudioNode } from "../api/types.ts";
import { inferPhaseForEdge } from "../panels/assertionTransformer.ts";

export type ScrubberAxis = "stages" | "iterations" | "diff";

export type EpistemicDecisionStatus = "Accepted" | "Rejected" | "Undecided";

export interface StageMeta {
  ordinal: number;
  key: string;
  shortLabel: string;
  label: string;
}

export interface StageSnapshot extends StageMeta {
  /** Sub-step chunk order within a chunk-grounded phase (null for phase-level synthesis steps). */
  chunkOrder?: number | null;
  deltaNodes: number;
  deltaEdges: number;
  cumulativeNodes: number;
  cumulativeEdges: number;
  includedNodeIds: Set<string>;
  includedEdgeIds: Set<string>;
}

export interface IterationSnapshot {
  iteration: number;
  label: string;
  meanStrength: number;
  maxDelta: number;
  acceptedCount: number;
  rejectedCount: number;
  undecidedCount: number;
  strengths: Record<string, number>;
  statuses: Record<string, EpistemicDecisionStatus>;
}

const STAGE_CATALOG: Record<string, StageMeta> = {
  phase1: { ordinal: 1, key: "phase1", shortLabel: "L1·P1", label: "Ingest & Chunks" },
  phase2: { ordinal: 2, key: "phase2", shortLabel: "L2·P2", label: "Entities & Local Rels" },
  phase3: { ordinal: 3, key: "phase3", shortLabel: "L2·P3", label: "Global Relations" },
  phase3b: { ordinal: 4, key: "phase3b", shortLabel: "L2·P3b", label: "Latent Consolidation" },
  phase4_maturation: { ordinal: 5, key: "phase4_maturation", shortLabel: "L2·P4m", label: "Entity Maturation" },
  phase4: { ordinal: 6, key: "phase4", shortLabel: "L3·P4", label: "Argument Mining" },
  phase5: { ordinal: 7, key: "phase5", shortLabel: "L3·P5", label: "Argument Fusion" },
  phase6: { ordinal: 8, key: "phase6", shortLabel: "L4·P6", label: "TheoryNet" },
};

/**
 * Returns true when a run represents a static graph import or single-snapshot
 * artifact with no meaningful multi-stage progression (e.g. Cypher imports
 * where every phase reports 0ms duration).
 */
export function isStaticRun(runDetail: RunDetail | null | undefined): boolean {
  if (!runDetail) return true;
  if (runDetail.duration_seconds === 0) return true;
  const records = runDetail.phase_records || [];
  if (records.length <= 1) return true;

  const hasExplicitDurations = records.some(
    (p) => p.duration_seconds !== null && p.duration_seconds !== undefined,
  );
  if (hasExplicitDurations && records.every((p) => (p.duration_seconds ?? 0) === 0)) {
    return true;
  }

  return false;
}

function resolveStageMetaFromKey(rawPhase: string | null | undefined): StageMeta | null {
  if (!rawPhase) return null;
  const lower = rawPhase.trim().toLowerCase();
  if (STAGE_CATALOG[lower]) return STAGE_CATALOG[lower];
  if (lower.includes("foundation") || lower === "p1" || lower === "1") return STAGE_CATALOG.phase1;
  if (lower.includes("3b") || lower.includes("consolidation")) return STAGE_CATALOG.phase3b;
  if (lower.includes("maturation")) return STAGE_CATALOG.phase4_maturation;
  if (lower.includes("theorynet") || lower === "phase6" || lower === "p8") return STAGE_CATALOG.phase6;
  if (lower.includes("fusion") || lower.includes("inter_document") || lower === "phase5") return STAGE_CATALOG.phase5;
  if (lower.includes("argument") || lower === "phase4") return STAGE_CATALOG.phase4;
  if (lower.includes("global") || lower === "phase3") return STAGE_CATALOG.phase3;
  if (lower.includes("entity") || lower.includes("local") || lower === "phase2") return STAGE_CATALOG.phase2;
  return null;
}

/**
 * Deterministically assigns a StudioNode to its canonical pipeline stage (P1..P8).
 */
export function classifyNodeStage(node: StudioNode): StageMeta {
  const explicit = resolveStageMetaFromKey(
    (node.props?.phase as string) || (node.props?.origin_phase as string) || (node.props?.stage as string),
  );
  if (explicit) return explicit;

  if (node.layer === 1 || node.type === "Document" || node.type === "Chunk") {
    return STAGE_CATALOG.phase1;
  }
  if (node.layer === 2) {
    if (node.synthetic) return STAGE_CATALOG.phase3b;
    if (node.is_mature || (node.conceptions && node.conceptions.length > 0)) {
      return STAGE_CATALOG.phase4_maturation;
    }
    return STAGE_CATALOG.phase2;
  }
  // Layer 3
  const lowerType = node.type.toLowerCase();
  if (lowerType === "theorynet" || lowerType === "theory" || node.tenability?.theory_id) {
    return STAGE_CATALOG.phase6;
  }
  return STAGE_CATALOG.phase4;
}

/**
 * Deterministically assigns a StudioEdge to its canonical pipeline stage (P1..P8).
 */
export function classifyEdgeStage(edge: StudioEdge): StageMeta {
  const explicit = resolveStageMetaFromKey(
    (edge.props?.phase as string) || (edge.props?.origin_phase as string) || (edge.props?.stage as string),
  );
  if (explicit) return explicit;

  if (edge.layer === 1) return STAGE_CATALOG.phase1;

  const inferred = inferPhaseForEdge(edge);
  return STAGE_CATALOG[inferred] ?? STAGE_CATALOG.phase4;
}

const CHUNK_GROUNDED_ORDINALS = new Set([1, 2, 6]);
const MAX_CHUNKS_PER_PHASE = 40;

function extractChunkOrder(
  chunkIdOrIds: unknown,
  chunkOrderById: Map<string, number>,
): number | null {
  if (typeof chunkIdOrIds === "string") {
    return chunkOrderById.get(chunkIdOrIds) ?? null;
  }
  if (Array.isArray(chunkIdOrIds)) {
    let minOrder: number | null = null;
    for (const cid of chunkIdOrIds) {
      if (typeof cid !== "string") continue;
      const ord = chunkOrderById.get(cid);
      if (ord !== undefined && (minOrder === null || ord < minOrder)) {
        minOrder = ord;
      }
    }
    return minOrder;
  }
  return null;
}

/**
 * Builds cumulative pipeline stage snapshots (P1 -> P8) from a GraphView and RunDetail,
 * subdividing chunk-grounded phases (P1, P2, P4 Argument Mining) by document chunk reading order
 * when chunk provenance is available.
 * Returns [] if the run is static or yields <= 1 distinct non-empty snapshot.
 */
export function buildStageSnapshots(
  graphData: GraphView | null | undefined,
  runDetail: RunDetail | null | undefined,
  layerVisibility: { showL1: boolean; showL2: boolean; showL3: boolean } = {
    showL1: true,
    showL2: true,
    showL3: true,
  },
): StageSnapshot[] {
  if (!graphData || isStaticRun(runDetail)) return [];

  const isLayerVisible = (layer: 1 | 2 | 3) => {
    if (layer === 1) return layerVisibility.showL1;
    if (layer === 2) return layerVisibility.showL2;
    return layerVisibility.showL3;
  };

  // Index L1 chunk reading order from all chunks in graphData (even if showL1 is false,
  // so L2/L3 entities and claims still know their source chunk reading order).
  const chunkOrderById = new Map<string, number>();
  let fallbackChunkIdx = 1;
  for (const node of graphData.nodes) {
    if (node.layer === 1 || node.type === "Chunk") {
      const explicitIdx =
        typeof node.props?.chunk_index === "number" ? node.props.chunk_index : fallbackChunkIdx;
      chunkOrderById.set(node.id, explicitIdx);
      fallbackChunkIdx += 1;
    }
  }

  // Bucket key: `${ordinal}:${subStep}` where subStep is chunk batch index or 999999 for non-chunked
  type StepBucket = {
    meta: StageMeta;
    ordinal: number;
    chunkOrder: number | null;
    nodeIds: string[];
    edgeIds: string[];
  };

  const nodePlacement = new Map<string, { ordinal: number; chunkOrder: number | null }>();
  const rawNodesByStep = new Map<string, StepBucket>();

  const getOrCreateBucket = (
    meta: StageMeta,
    ordinal: number,
    chunkOrder: number | null,
  ): StepBucket => {
    const key = `${ordinal}:${chunkOrder ?? "end"}`;
    let bucket = rawNodesByStep.get(key);
    if (!bucket) {
      bucket = { meta, ordinal, chunkOrder, nodeIds: [], edgeIds: [] };
      rawNodesByStep.set(key, bucket);
    }
    return bucket;
  };

  for (const node of graphData.nodes) {
    if (!isLayerVisible(node.layer)) continue;
    const meta = classifyNodeStage(node);
    let chunkOrder: number | null = null;
    if (CHUNK_GROUNDED_ORDINALS.has(meta.ordinal)) {
      if (meta.ordinal === 1) {
        chunkOrder = chunkOrderById.get(node.id) ?? null;
      } else {
        chunkOrder =
          extractChunkOrder(node.props?.source_chunk_ids, chunkOrderById) ??
          extractChunkOrder(node.props?.source_chunk_id, chunkOrderById);
      }
    }
    nodePlacement.set(node.id, { ordinal: meta.ordinal, chunkOrder });
    getOrCreateBucket(meta, meta.ordinal, chunkOrder).nodeIds.push(node.id);
  }

  for (const edge of graphData.edges) {
    const srcPos = nodePlacement.get(edge.source);
    const tgtPos = nodePlacement.get(edge.target);
    if (!srcPos || !tgtPos) continue;

    const meta = classifyEdgeStage(edge);
    const effectiveOrdinal = Math.max(meta.ordinal, srcPos.ordinal, tgtPos.ordinal);
    const effectiveMeta =
      effectiveOrdinal === meta.ordinal
        ? meta
        : Object.values(STAGE_CATALOG).find((s) => s.ordinal === effectiveOrdinal) ?? meta;

    let effectiveChunkOrder: number | null = null;
    if (CHUNK_GROUNDED_ORDINALS.has(effectiveOrdinal)) {
      const edgeOwnChunk =
        extractChunkOrder(edge.props?.source_chunk_id, chunkOrderById) ??
        extractChunkOrder(edge.props?.supporting_chunk_ids, chunkOrderById);

      // Edge cannot appear before its endpoints in the same phase
      const candidates: number[] = [];
      if (edgeOwnChunk !== null) candidates.push(edgeOwnChunk);
      if (srcPos.ordinal === effectiveOrdinal) {
        if (srcPos.chunkOrder === null) candidates.push(Number.MAX_SAFE_INTEGER);
        else candidates.push(srcPos.chunkOrder);
      }
      if (tgtPos.ordinal === effectiveOrdinal) {
        if (tgtPos.chunkOrder === null) candidates.push(Number.MAX_SAFE_INTEGER);
        else candidates.push(tgtPos.chunkOrder);
      }
      if (candidates.length > 0) {
        const maxC = Math.max(...candidates);
        effectiveChunkOrder = maxC === Number.MAX_SAFE_INTEGER ? null : maxC;
      }
    }

    getOrCreateBucket(effectiveMeta, effectiveOrdinal, effectiveChunkOrder).edgeIds.push(edge.id);
  }

  // Group buckets by ordinal and optionally coalesce if > MAX_CHUNKS_PER_PHASE
  const bucketsByOrdinal = new Map<number, StepBucket[]>();
  for (const bucket of rawNodesByStep.values()) {
    if (bucket.nodeIds.length === 0 && bucket.edgeIds.length === 0) continue;
    const list = bucketsByOrdinal.get(bucket.ordinal);
    if (list) list.push(bucket);
    else bucketsByOrdinal.set(bucket.ordinal, [bucket]);
  }

  const orderedOrdinals = Array.from(bucketsByOrdinal.keys()).sort((a, b) => a - b);
  const finalBuckets: StepBucket[] = [];

  for (const ord of orderedOrdinals) {
    const list = bucketsByOrdinal.get(ord)!;
    list.sort((a, b) => {
      if (a.chunkOrder === null && b.chunkOrder === null) return 0;
      if (a.chunkOrder === null) return 1;
      if (b.chunkOrder === null) return -1;
      return a.chunkOrder - b.chunkOrder;
    });

    if (list.length <= MAX_CHUNKS_PER_PHASE) {
      finalBuckets.push(...list);
    } else {
      const batchSize = Math.ceil(list.length / MAX_CHUNKS_PER_PHASE);
      for (let i = 0; i < list.length; i += batchSize) {
        const slice = list.slice(i, i + batchSize);
        const merged: StepBucket = {
          meta: slice[0].meta,
          ordinal: ord,
          chunkOrder: slice[slice.length - 1].chunkOrder,
          nodeIds: slice.flatMap((b) => b.nodeIds),
          edgeIds: slice.flatMap((b) => b.edgeIds),
        };
        finalBuckets.push(merged);
      }
    }
  }

  if (finalBuckets.length <= 1) return [];

  const cumulativeNodeIds = new Set<string>();
  const cumulativeEdgeIds = new Set<string>();
  const snapshots: StageSnapshot[] = [];

  for (const bucket of finalBuckets) {
    const ordCount = bucketsByOrdinal.get(bucket.ordinal)?.length ?? 1;
    const hasSubSteps = ordCount > 1 && bucket.chunkOrder !== null;

    for (const nid of bucket.nodeIds) cumulativeNodeIds.add(nid);
    for (const eid of bucket.edgeIds) cumulativeEdgeIds.add(eid);

    snapshots.push({
      ...bucket.meta,
      key: hasSubSteps ? `${bucket.meta.key}__c${bucket.chunkOrder}` : bucket.meta.key,
      shortLabel: hasSubSteps
        ? `${bucket.meta.shortLabel}·c${bucket.chunkOrder}`
        : bucket.meta.shortLabel,
      label: hasSubSteps
        ? `${bucket.meta.label} · Chunk ${bucket.chunkOrder}`
        : bucket.meta.label,
      chunkOrder: bucket.chunkOrder,
      deltaNodes: bucket.nodeIds.length,
      deltaEdges: bucket.edgeIds.length,
      cumulativeNodes: cumulativeNodeIds.size,
      cumulativeEdges: cumulativeEdgeIds.size,
      includedNodeIds: new Set(cumulativeNodeIds),
      includedEdgeIds: new Set(cumulativeEdgeIds),
    });
  }

  return snapshots.length > 1 ? snapshots : [];
}

/**
 * Classifies a gradual strength score into discrete epistemic status.
 */
export function classifyEpistemicStatus(strength: number): EpistemicDecisionStatus {
  if (strength >= 0.65) return "Accepted";
  if (strength <= 0.35) return "Rejected";
  return "Undecided";
}

function summarizeIteration(
  iteration: number,
  strengths: Record<string, number>,
  maxDelta: number,
): IterationSnapshot {
  const statuses: Record<string, EpistemicDecisionStatus> = {};
  let sum = 0;
  let count = 0;
  let acceptedCount = 0;
  let rejectedCount = 0;
  let undecidedCount = 0;

  for (const [nid, val] of Object.entries(strengths)) {
    const status = classifyEpistemicStatus(val);
    statuses[nid] = status;
    sum += val;
    count += 1;
    if (status === "Accepted") acceptedCount += 1;
    else if (status === "Rejected") rejectedCount += 1;
    else undecidedCount += 1;
  }

  return {
    iteration,
    label: `Iter ${iteration}`,
    meanStrength: count > 0 ? Math.round((sum / count) * 1000) / 1000 : 0.5,
    maxDelta: Math.round(maxDelta * 10000) / 10000,
    acceptedCount,
    rejectedCount,
    undecidedCount,
    strengths: { ...strengths },
    statuses,
  };
}

/**
 * Builds Refinement / D-QBAF solver convergence snapshots (Iter 0 -> Iter N).
 * Uses explicit node trajectories (`props.qbaf_trajectory` / `props.refinement_history`)
 * when present, or computes the deterministic D-QBAF gradual strength trajectory
 * on L3 argument nodes with `qbaf_tau` and support/attack edges.
 */
export function buildIterationSnapshots(
  graphData: GraphView | null | undefined,
  runDetail: RunDetail | null | undefined,
  options?: { forceCompute?: boolean; maxIterations?: number; tolerance?: number },
): IterationSnapshot[] {
  if (!graphData) return [];
  if (isStaticRun(runDetail) && !options?.forceCompute) return [];

  const maxIterations = options?.maxIterations ?? 12;
  const tolerance = options?.tolerance ?? 1e-4;

  // 1. Check for explicit recorded trajectories on node props
  const explicitTrajNodes = graphData.nodes.filter((n) => {
    const traj = n.props?.qbaf_trajectory ?? n.props?.refinement_history ?? n.props?.strength_history;
    return Array.isArray(traj) && traj.length > 1;
  });

  if (explicitTrajNodes.length > 0) {
    const maxLen = Math.max(
      ...explicitTrajNodes.map((n) => {
        const traj = (n.props?.qbaf_trajectory ?? n.props?.refinement_history ?? n.props?.strength_history) as unknown[];
        return traj.length;
      }),
    );
    const snapshots: IterationSnapshot[] = [];
    let prevStrengths: Record<string, number> = {};

    for (let i = 0; i < maxLen; i++) {
      const strengths: Record<string, number> = {};
      let maxDelta = 0;
      for (const n of explicitTrajNodes) {
        const traj = (n.props?.qbaf_trajectory ?? n.props?.refinement_history ?? n.props?.strength_history) as any[];
        const raw = traj[Math.min(i, traj.length - 1)];
        const val = typeof raw === "number" ? raw : typeof raw?.strength === "number" ? raw.strength : n.qbaf_tau ?? 0.5;
        const clamped = Math.max(0, Math.min(1, val));
        strengths[n.id] = clamped;
        if (i > 0) {
          maxDelta = Math.max(maxDelta, Math.abs(clamped - (prevStrengths[n.id] ?? clamped)));
        }
      }
      snapshots.push(summarizeIteration(i, strengths, maxDelta));
      prevStrengths = strengths;
    }
    return snapshots.length > 1 ? snapshots : [];
  }

  // 2. Deterministic D-QBAF gradual strength trajectory on L3 argument graph
  const argNodes = graphData.nodes.filter(
    (n) => n.layer === 3 && (n.qbaf_tau !== null && n.qbaf_tau !== undefined || options?.forceCompute),
  );
  if (argNodes.length === 0) return [];

  const argNodeIds = new Set(argNodes.map((n) => n.id));
  const incomingEdges = new Map<string, StudioEdge[]>();
  let hasPolarizedEdge = false;

  for (const edge of graphData.edges) {
    if (!argNodeIds.has(edge.source) || !argNodeIds.has(edge.target)) continue;
    const pol = edge.polarity ?? (edge.props?.polarity as number | undefined) ?? (edge.type.toUpperCase().includes("ATTACK") ? -1 : edge.type.toUpperCase().includes("SUPPORT") ? 1 : 0);
    if (pol === 0) continue;
    hasPolarizedEdge = true;
    const list = incomingEdges.get(edge.target);
    if (list) list.push(edge);
    else incomingEdges.set(edge.target, [edge]);
  }

  if (!hasPolarizedEdge) return [];

  const baseTau: Record<string, number> = {};
  let rho: Record<string, number> = {};
  for (const n of argNodes) {
    const tau = Math.max(0, Math.min(1, n.qbaf_tau ?? n.base_score ?? n.confidence ?? 0.5));
    baseTau[n.id] = tau;
    rho[n.id] = tau;
  }

  const snapshots: IterationSnapshot[] = [summarizeIteration(0, rho, 0)];

  for (let it = 1; it <= maxIterations; it++) {
    let maxDelta = 0;
    const rhoNext: Record<string, number> = {};

    for (const n of argNodes) {
      const tau = baseTau[n.id];
      let alpha = 0;
      for (const edge of incomingEdges.get(n.id) ?? []) {
        const phi = edge.active_weight ?? edge.inferential_force ?? edge.weight ?? 1.0;
        const pol =
          edge.polarity ??
          (edge.props?.polarity as number | undefined) ??
          (edge.type.toUpperCase().includes("ATTACK") ? -1 : 1);
        const srcScore = rho[edge.source] ?? 0.5;
        if (pol > 0) alpha += srcScore * phi;
        else if (pol < 0) alpha -= srcScore * phi;
      }

      const score = alpha >= 0 ? tau + (1 - tau) * (alpha / (1 + alpha)) : tau / (1 + Math.abs(alpha));
      const clamped = Math.max(0, Math.min(1, score));
      maxDelta = Math.max(maxDelta, Math.abs(clamped - rho[n.id]));
      rhoNext[n.id] = clamped;
    }

    rho = rhoNext;
    snapshots.push(summarizeIteration(it, rho, maxDelta));
    if (maxDelta < tolerance) break;
  }

  return snapshots.length > 1 ? snapshots : [];
}
