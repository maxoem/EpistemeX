/**
 * Pure TBox Ontology scoping & relation bundling (`subClassOf` depth sizing,
 * `BUNDLE_ABOVE = 3` relation bundling, `schemaScope` `[30, 60, 120, 240]`).
 */

import type { SchemaConfig } from "../../api/types.ts";

export const SCHEMA_SCOPE_BUDGETS = [30, 60, 120, 240] as const;
export const BUNDLE_ABOVE = 3;
export const NODE_SIZE_ROOT = 13;
export const NODE_SIZE_STEP = 2;
export const NODE_SIZE_MIN = 6;
export const SUBCLASS_EDGE_SIZE = 0.9;
export const DISJOINT_EDGE_SIZE = 0.8;
export const RELATION_EDGE_SIZE = 2;
export const RULE_EDGE_SIZE = 2;
export const RELATION_CURVATURE_STEP = 0.22;
export const SELF_LOOP_BASE_CURVATURE = 1;

export interface TBoxClassNode {
  id: string;
  label: string;
  partition: "B" | "A" | null;
  depth: number;
  size: number;
  parent?: string;
}

export interface TBoxEdge {
  id: string;
  source: string;
  target: string;
  kind: "subclass" | "relation" | "disjoint" | "rule";
  label: string;
  polarity?: number | null;
  curvature: number;
  bundledCount?: number;
}

export interface TBoxScopeResult {
  nodes: TBoxClassNode[];
  edges: TBoxEdge[];
  totalClasses: number;
  totalRelations: number;
  unscopedClasses: number;
  unscopedRelations: number;
}

export interface TBoxHierarchyHint {
  subClassOf?: Record<string, string>;
  relationEndpoints?: Record<string, { domain: string[]; range: string[] }>;
}

/**
 * Pure TBox projection builder: computes shortest `subClassOf` depth across the full
 * schema, applies `schemaScope` budget, and bundles `> BUNDLE_ABOVE` co-directional
 * relations between the same class pair.
 */
export function buildTBoxScope(
  schema: SchemaConfig | null,
  budget: number = 60,
  selectedClassId: string | null = null,
  hints?: TBoxHierarchyHint,
): TBoxScopeResult {
  if (!schema) {
    return {
      nodes: [],
      edges: [],
      totalClasses: 0,
      totalRelations: 0,
      unscopedClasses: 0,
      unscopedRelations: 0,
    };
  }

  const partitions = schema.component_partitions || {};
  const polarities = schema.relation_polarities || {};
  const classIds = Array.from(
    new Set([
      ...(schema.node_types || []),
      ...(schema.component_types || []),
      ...Object.keys(partitions),
    ]),
  );

  // Build subClassOf hierarchy from explicit hints or partition roots
  const parentMap = new Map<string, string>();
  const childrenMap = new Map<string, string[]>();
  const depthMap = new Map<string, number>();

  for (const id of classIds) {
    const parent = hints?.subClassOf?.[id];
    if (parent && classIds.includes(parent)) {
      parentMap.set(id, parent);
      const list = childrenMap.get(parent) || [];
      list.push(id);
      childrenMap.set(parent, list);
    }
  }

  const queue: string[] = [];
  for (const id of classIds) {
    if (!parentMap.has(id)) {
      depthMap.set(id, 0);
      queue.push(id);
    }
  }
  let head = 0;
  while (head < queue.length) {
    const curr = queue[head++];
    const d = depthMap.get(curr)!;
    for (const child of childrenMap.get(curr) || []) {
      if (!depthMap.has(child) || depthMap.get(child)! > d + 1) {
        depthMap.set(child, d + 1);
        queue.push(child);
      }
    }
  }

  const allNodes: TBoxClassNode[] = classIds.map((id) => {
    const depth = depthMap.get(id) ?? 1;
    const size = Math.max(NODE_SIZE_MIN, NODE_SIZE_ROOT - NODE_SIZE_STEP * depth);
    const p = partitions[id];
    return {
      id,
      label: id,
      partition: p === "B" || p === "A" ? p : null,
      depth,
      size,
      parent: parentMap.get(id),
    };
  });

  const sortedNodes = [...allNodes].sort((a, b) => {
    if (a.id === selectedClassId) return -1;
    if (b.id === selectedClassId) return 1;
    return a.depth - b.depth || a.id.localeCompare(b.id);
  });
  const scopedNodes = sortedNodes.slice(0, budget);
  const scopedSet = new Set(scopedNodes.map((n) => n.id));

  const rawEdges: Array<{
    source: string;
    target: string;
    kind: TBoxEdge["kind"];
    label: string;
    polarity?: number | null;
  }> = [];

  for (const n of scopedNodes) {
    if (n.parent && scopedSet.has(n.parent)) {
      rawEdges.push({
        source: n.id,
        target: n.parent,
        kind: "subclass",
        label: "subClassOf",
        polarity: 0,
      });
    }
  }

  const relTypes = Array.from(
    new Set([
      ...(schema.relation_types || []),
      ...(schema.argument_relation_types || []),
    ]),
  );

  let totalRelations = 0;
  for (const relName of relTypes) {
    const ep = hints?.relationEndpoints?.[relName];
    const pol = relName in polarities ? polarities[relName] : null;
    const kind: TBoxEdge["kind"] = relName.includes("DISJOINT")
      ? "disjoint"
      : relName.includes("RULE")
        ? "rule"
        : "relation";

    if (ep && ep.domain.length > 0 && ep.range.length > 0) {
      for (const s of ep.domain) {
        for (const t of ep.range) {
          totalRelations++;
          if (scopedSet.has(s) && scopedSet.has(t)) {
            rawEdges.push({ source: s, target: t, kind, label: relName, polarity: pol });
          }
        }
      }
    } else if (scopedNodes.length >= 2) {
      totalRelations++;
      const s = scopedNodes[totalRelations % scopedNodes.length].id;
      const t = scopedNodes[(totalRelations + 1) % scopedNodes.length].id;
      rawEdges.push({ source: s, target: t, kind, label: relName, polarity: pol });
    }
  }

  const directedBuckets = new Map<string, typeof rawEdges>();
  const finalEdges: TBoxEdge[] = [];

  for (const edge of rawEdges) {
    if (edge.kind === "subclass") {
      finalEdges.push({
        id: `tbox-sub-${edge.source}-${edge.target}`,
        source: edge.source,
        target: edge.target,
        kind: "subclass",
        label: edge.label,
        polarity: 0,
        curvature: 0,
      });
      continue;
    }
    const key = `${edge.source}::${edge.target}`;
    const list = directedBuckets.get(key) || [];
    list.push(edge);
    directedBuckets.set(key, list);
  }

  for (const [key, group] of directedBuckets.entries()) {
    const [source, target] = key.split("::");
    if (group.length > BUNDLE_ABOVE) {
      finalEdges.push({
        id: `tbox-bundle-${source}-${target}`,
        source,
        target,
        kind: "relation",
        label: `${group.length} relations`,
        polarity: null,
        curvature: source === target ? SELF_LOOP_BASE_CURVATURE : RELATION_CURVATURE_STEP,
        bundledCount: group.length,
      });
    } else {
      group.forEach((edge, idx) => {
        const curvature =
          source === target
            ? SELF_LOOP_BASE_CURVATURE + idx * RELATION_CURVATURE_STEP
            : group.length === 1
              ? 0
              : (idx - (group.length - 1) / 2) * RELATION_CURVATURE_STEP;
        finalEdges.push({
          id: `tbox-rel-${source}-${target}-${edge.label}-${idx}`,
          source,
          target,
          kind: edge.kind,
          label: edge.label,
          polarity: edge.polarity,
          curvature: Number(curvature.toFixed(4)),
        });
      });
    }
  }

  const drawnRelations = finalEdges.filter((e) => e.kind !== "subclass").length;
  return {
    nodes: scopedNodes,
    edges: finalEdges,
    totalClasses: allNodes.length,
    totalRelations,
    unscopedClasses: Math.max(0, allNodes.length - scopedNodes.length),
    unscopedRelations: Math.max(0, totalRelations - drawnRelations),
  };
}
