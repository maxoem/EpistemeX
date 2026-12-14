/**
 * Multigraph parallel edge curvature layout & inverse derived edge folding (`alsoLabels`).
 */

import type MultiGraph from "graphology";

export const EDGE_CURVATURE_STEP = 0.18;

export interface ParallelEdgeInput {
  id: string;
  source: string;
  target: string;
  type: string;
  label?: string;
  dashed?: boolean;
  inferred?: boolean;
  inverseOf?: string;
}

export interface ParallelEdgeLayoutResult {
  id: string;
  curvature: number;
  hidden: boolean;
  alsoLabels: string[];
  programType: "line" | "curved" | "dashed" | "dashedCurved";
}

/**
 * Pure computation of parallel-edge curvatures and inverse `alsoLabels` folding.
 *
 * 1. Inverse derived edges (`inferred` / `inverseOf`) between `B -> A` when `A -> B`
 *    exists are folded into `alsoLabels` on the primary edge and hidden.
 * 2. Remaining edges sharing an undirected pair `(min(s,t), max(s,t))` receive
 *    signed curvatures in steps of `EDGE_CURVATURE_STEP` (`0.18`), with sign flipped
 *    relative to `source -> target` direction so forward and reverse edges bow on
 *    opposite sides.
 */
export function computeParallelEdgeLayout(
  edges: ParallelEdgeInput[],
  curvatureStep = EDGE_CURVATURE_STEP,
): Map<string, ParallelEdgeLayoutResult> {
  const results = new Map<string, ParallelEdgeLayoutResult>();
  const primaryByDirected = new Map<string, ParallelEdgeInput>();
  const alsoLabelsById = new Map<string, string[]>();
  const foldedIds = new Set<string>();

  for (const edge of edges) {
    alsoLabelsById.set(edge.id, []);
    const dirKey = `${edge.source}::${edge.target}`;
    if (!primaryByDirected.has(dirKey) && !edge.inferred && !edge.inverseOf) {
      primaryByDirected.set(dirKey, edge);
    }
  }

  // Pass 1: Fold inverse derived edges into primary reciprocal edge's `alsoLabels`
  for (const edge of edges) {
    if (edge.source === edge.target) continue;
    if (!edge.inferred && !edge.inverseOf) continue;

    const reverseKey = `${edge.target}::${edge.source}`;
    const primary = primaryByDirected.get(reverseKey);
    if (primary && primary.id !== edge.id) {
      const label = edge.label || edge.type;
      alsoLabelsById.get(primary.id)!.push(label);
      foldedIds.add(edge.id);
    }
  }

  // Pass 2: Group remaining visible edges by undirected node pair
  const groups = new Map<string, ParallelEdgeInput[]>();
  for (const edge of edges) {
    if (foldedIds.has(edge.id)) {
      results.set(edge.id, {
        id: edge.id,
        curvature: 0,
        hidden: true,
        alsoLabels: [],
        programType: edge.dashed ? "dashed" : "line",
      });
      continue;
    }

    if (edge.source === edge.target) {
      results.set(edge.id, {
        id: edge.id,
        curvature: 1.0,
        hidden: false,
        alsoLabels: alsoLabelsById.get(edge.id) || [],
        programType: edge.dashed ? "dashedCurved" : "curved",
      });
      continue;
    }

    const uKey =
      edge.source < edge.target
        ? `${edge.source}::${edge.target}`
        : `${edge.target}::${edge.source}`;
    const list = groups.get(uKey);
    if (list) {
      list.push(edge);
    } else {
      groups.set(uKey, [edge]);
    }
  }

  // Pass 3: Assign symmetric curvature steps & flip sign relative to canonical direction
  for (const group of groups.values()) {
    const count = group.length;
    for (let i = 0; i < count; i++) {
      const edge = group[i];
      let rawCurvature = 0;
      if (count > 1) {
        const offset = i - (count - 1) / 2;
        rawCurvature = Number((offset * curvatureStep).toFixed(4));
        if (Math.abs(rawCurvature) < 1e-4) {
          rawCurvature = 0;
        }
      }
      // Flip sign when edge runs opposite to canonical (min -> max) direction
      const dirSign = edge.source < edge.target ? 1 : -1;
      const curvature = Number((rawCurvature * dirSign).toFixed(4));
      const isCurved = Math.abs(curvature) > 1e-4;
      const programType = edge.dashed
        ? isCurved
          ? "dashedCurved"
          : "dashed"
        : isCurved
          ? "curved"
          : "line";

      results.set(edge.id, {
        id: edge.id,
        curvature,
        hidden: false,
        alsoLabels: alsoLabelsById.get(edge.id) || [],
        programType,
      });
    }
  }

  return results;
}

/**
 * Apply `computeParallelEdgeLayout` in-place onto a `graphology` `MultiGraph`.
 */
export function layOutParallelEdges(
  graph: MultiGraph,
  curvatureStep = EDGE_CURVATURE_STEP,
): void {
  const inputs: ParallelEdgeInput[] = [];
  graph.forEachEdge((edgeKey, attrs, source, target) => {
    inputs.push({
      id: edgeKey,
      source,
      target,
      type: String(attrs.edgeType || attrs.type || ""),
      label: typeof attrs.baseLabel === "string" ? attrs.baseLabel : typeof attrs.label === "string" ? attrs.label : undefined,
      dashed: Boolean(attrs.dashed),
      inferred: Boolean(attrs.inferred),
      inverseOf: typeof attrs.inverseOf === "string" ? attrs.inverseOf : undefined,
    });
  });

  const layout = computeParallelEdgeLayout(inputs, curvatureStep);
  for (const [edgeKey, res] of layout.entries()) {
    if (!graph.hasEdge(edgeKey)) continue;
    graph.mergeEdgeAttributes(edgeKey, {
      curvature: res.curvature,
      hidden: res.hidden,
      alsoLabels: res.alsoLabels,
      baseType: res.programType,
      type: res.programType,
    });
  }
}
