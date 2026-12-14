import type {GraphView, StudioEdge, StudioNode} from "../../api/types.ts";

export interface TheoryNetBenchmarkFixture {
  graphView: GraphView;
  clusters: Record<string, string[]>;
  diffEdgeStatus: Record<string, "polarity_inverted" | "gained" | "lost">;
  stats: {
    nodeCount: number;
    edgeCount: number;
    layerCounts: Record<1 | 2 | 3, number>;
    reifiedUndercutCount: number;
    dashedEdgeCount: number;
    parallelEdgeCount: number;
    clusterCount: number;
  };
}

function mulberry32(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const L1_TYPES = ["Document", "Chunk", "EvidenceSpan"] as const;
const L2_TYPES = ["Concept", "Mechanism", "EmpiricalClaim", "Variable", "Hypothesis", "Process"] as const;
const L3_TYPES = ["ADUClaim", "Warrant", "Rebuttal"] as const;
const L2_PREDICATES = [
  { type: "CAUSES", polarity: 1 },
  { type: "SUPPORTS", polarity: 1 },
  { type: "PART_OF", polarity: 0 },
  { type: "CORRELATES_WITH", polarity: 0 },
  { type: "CONTRADICTS", polarity: -1 },
  { type: "INHIBITS", polarity: -1 },
  { type: "OPEN_VOCAB_MODULATES", polarity: null },
  { type: "OPEN_VOCAB_FRAMES", polarity: null },
] as const;

const DECISION_TIERS = ["fast_exit", "system1", "system2", "adjudicated"] as const;

/**
 * Generates a deterministic synthetic 2,500-node / 6,000-edge TheoryNet GraphView fixture
 * for WebGL engine benchmarking and Gate-S parity verification.
 */
export function generateTheoryNetBenchmarkFixture(seed = 20261213): TheoryNetBenchmarkFixture {
  const rand = mulberry32(seed);
  const NODE_TARGET = 2500;
  const EDGE_TARGET = 6000;
  const CLUSTER_COUNT = 20;

  const nodes: StudioNode[] = [];
  const edges: StudioEdge[] = [];
  const clusters: Record<string, string[]> = {};
  const diffEdgeStatus: Record<string, "polarity_inverted" | "gained" | "lost"> = {};
  const unmappedPredicates: Record<string, number> = {};

  for (let c = 0; c < CLUSTER_COUNT; c++) {
    clusters[`cluster-${c}`] = [];
  }

  // 1. Create 2,500 nodes: 500 L1, 1,350 L2, 530 L3 ADUs + 120 reify_inferences UNDERCUTS nodes
  const l1Count = 500;
  const l2Count = 1350;
  const l3BaseCount = 530;
  const undercutNodeCount = NODE_TARGET - l1Count - l2Count - l3BaseCount; // 120

  for (let i = 0; i < NODE_TARGET; i++) {
    let layer: 1 | 2 | 3 = 2;
    let type: string;
    let synthetic = false;
    let partition: "B" | "A" | null = null;
    let isOutOfOntology = false;

    if (i < l1Count) {
      layer = 1;
      type = L1_TYPES[i % L1_TYPES.length];
      partition = "B";
    } else if (i < l1Count + l2Count) {
      layer = 2;
      type = L2_TYPES[(i - l1Count) % L2_TYPES.length];
      partition = rand() < 0.45 ? "B" : "A";
      isOutOfOntology = rand() < 0.06;
    } else if (i < l1Count + l2Count + l3BaseCount) {
      layer = 3;
      type = L3_TYPES[(i - l1Count - l2Count) % L3_TYPES.length];
      partition = "A";
    } else {
      layer = 3;
      type = "UNDERCUTS";
      synthetic = true;
      partition = "A";
    }

    const clusterIdx = i % CLUSTER_COUNT;
    const clusterId = `cluster-${clusterIdx}`;
    const id = synthetic ? `undercut-reified-${i}` : `n-${layer}-${i}`;
    clusters[clusterId].push(id);

    const confidence = Number((0.35 + rand() * 0.62).toFixed(3));
    const qbafTau = Number((0.15 + rand() * 0.82).toFixed(3));
    const tier = DECISION_TIERS[Math.floor(rand() * DECISION_TIERS.length)];

    nodes.push({
      id,
      layer,
      type,
      label: synthetic ? `UNDERCUTS #${i}` : `${type} ${i}`,
      partition,
      degree: 0,
      plausibility: confidence,
      confidence,
      resolved: !isOutOfOntology,
      synthetic,
      tenability: {
        cluster_id: clusterId,
        delta_star: Number((rand() * 0.4).toFixed(3)),
      },
      props: synthetic
        ? { reified_inference: true, cluster_id: clusterId }
        : { cluster_id: clusterId, is_retired: rand() < 0.03 },
      empirical_accuracy: Number((0.4 + rand() * 0.55).toFixed(3)),
      modal_strength: Number((0.3 + rand() * 0.65).toFixed(3)),
      base_score: confidence,
      qbaf_tau: qbafTau,
      decision_tier: tier,
      conformal_set_size: tier === "system2" ? 2 : 1,
      is_out_of_ontology: isOutOfOntology,
    });
  }

  const pairCounts = new Map<string, number>();
  let dashedEdgeCount = 0;
  let parallelEdgeCount = 0;

  const pushEdge = (
    sourceIdx: number,
    targetIdx: number,
    type: string,
    layer: 1 | 2 | 3,
    polarity: number | null,
    targetKind: "node" | "edge" = "node",
    diffStatus?: "polarity_inverted" | "gained" | "lost",
  ) => {
    const src = nodes[sourceIdx];
    const tgt = nodes[targetIdx];
    src.degree = (src.degree || 0) + 1;
    tgt.degree = (tgt.degree || 0) + 1;

    const uKey = src.id < tgt.id ? `${src.id}::${tgt.id}` : `${tgt.id}::${src.id}`;
    const prevCount = pairCounts.get(uKey) || 0;
    pairCounts.set(uKey, prevCount + 1);
    if (prevCount > 0) {
      parallelEdgeCount++;
    }

    const id = `e-${edges.length}`;
    if (polarity === null) {
      unmappedPredicates[type] = (unmappedPredicates[type] || 0) + 1;
    }
    if (diffStatus) {
      diffEdgeStatus[id] = diffStatus;
    }
    if (polarity === null || polarity === -1 || diffStatus === "polarity_inverted" || diffStatus === "lost") {
      dashedEdgeCount++;
    }

    edges.push({
      id,
      source: src.id,
      target: tgt.id,
      target_kind: targetKind,
      type,
      layer,
      polarity,
      weight: Number((0.25 + rand() * 0.75).toFixed(3)),
      confidence: Number((0.4 + rand() * 0.58).toFixed(3)),
      tenability: Number((0.3 + rand() * 0.68).toFixed(3)),
      props: { polarity },
      empirical_accuracy: Number((0.4 + rand() * 0.55).toFixed(3)),
      qbaf_tau: Number((0.2 + rand() * 0.78).toFixed(3)),
      is_admissible: rand() > 0.15,
    });
  };

  // 2a. Connect each reified UNDERCUTS node to a source L3 ADU and target L3 ADU (240 edges)
  const undercutStartIdx = l1Count + l2Count + l3BaseCount;
  for (let u = 0; u < undercutNodeCount; u++) {
    const uIdx = undercutStartIdx + u;
    const srcL3 = l1Count + l2Count + ((u * 7) % l3BaseCount);
    const tgtL3 = l1Count + l2Count + ((u * 13 + 5) % l3BaseCount);
    pushEdge(srcL3, uIdx, "UNDERCUTS", 3, -1, "node");
    pushEdge(uIdx, tgtL3, "UNDERCUTS_TARGET", 3, -1, "edge");
  }

  // 2b. Ground L2 nodes to L1 spans (1,000 edges)
  for (let i = 0; i < 1000; i++) {
    const l1Idx = i % l1Count;
    const l2Idx = l1Count + (i % l2Count);
    pushEdge(l1Idx, l2Idx, "GROUNDED_IN", 1, 0);
  }

  // 2c. Add explicit parallel / reciprocal multigraph edges (600 edges across 200 pairs)
  for (let p = 0; p < 200; p++) {
    const a = l1Count + ((p * 5) % l2Count);
    const b = l1Count + ((p * 5 + 1) % l2Count);
    pushEdge(a, b, "SUPPORTS", 2, 1);
    pushEdge(b, a, "CAUSES", 2, 1);
    pushEdge(a, b, "OPEN_VOCAB_MODULATES", 2, null, "node", p % 5 === 0 ? "polarity_inverted" : undefined);
  }

  // 2d. Fill remaining edges up to 6,000 within clusters (80%) and cross-cluster (20%)
  while (edges.length < EDGE_TARGET) {
    const isCrossCluster = rand() < 0.2;
    const srcIdx = Math.floor(rand() * (NODE_TARGET - undercutNodeCount));
    let tgtIdx: number;
    if (isCrossCluster) {
      tgtIdx = Math.floor(rand() * (NODE_TARGET - undercutNodeCount));
    } else {
      const clusterId = srcIdx % CLUSTER_COUNT;
      const step = 1 + Math.floor(rand() * 25);
      tgtIdx = (clusterId + step * CLUSTER_COUNT) % (NODE_TARGET - undercutNodeCount);
    }
    if (srcIdx === tgtIdx) {
      tgtIdx = (srcIdx + 1) % (NODE_TARGET - undercutNodeCount);
    }

    const pred = L2_PREDICATES[Math.floor(rand() * L2_PREDICATES.length)];
    const layer: 1 | 2 | 3 =
      nodes[srcIdx].layer === 3 || nodes[tgtIdx].layer === 3
        ? 3
        : nodes[srcIdx].layer === 1 && nodes[tgtIdx].layer === 1
          ? 1
          : 2;
    const diffRoll = rand();
    const diffStatus =
      diffRoll < 0.04 ? "polarity_inverted" : diffRoll < 0.08 ? "lost" : diffRoll < 0.12 ? "gained" : undefined;

    pushEdge(srcIdx, tgtIdx, pred.type, layer, pred.polarity, "node", diffStatus);
  }

  const graphView: GraphView = {
    nodes,
    edges,
    source: "fixture",
    run_id: "gate-s-benchmark-2500-6000",
    graph_version: "gate-s-v1",
    schema_version: "1.0.0",
    truncated: false,
    dropped_count: 0,
    unmapped_predicates: unmappedPredicates,
    unresolved_count: nodes.filter((n) => !n.resolved).length,
    layer_counts: {
      1: l1Count,
      2: l2Count,
      3: l3BaseCount + undercutNodeCount,
    },
  };

  return {
    graphView,
    clusters,
    diffEdgeStatus,
    stats: {
      nodeCount: nodes.length,
      edgeCount: edges.length,
      layerCounts: { 1: l1Count, 2: l2Count, 3: l3BaseCount + undercutNodeCount },
      reifiedUndercutCount: undercutNodeCount,
      dashedEdgeCount,
      parallelEdgeCount,
      clusterCount: CLUSTER_COUNT,
    },
  };
}
