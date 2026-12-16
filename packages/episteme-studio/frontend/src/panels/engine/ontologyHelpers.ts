import type { SchemaConfig } from "../../api/types";

export interface QuickMapTarget {
  canonical: string;
  polarity: -1 | 0 | 1;
  label: string;
}

/**
 * Derive representative canonical quick-map targets (+1, 0, -1) from the active
 * SchemaConfig without hardcoding predicate names.
 */
export function deriveQuickMapTargets(schema: SchemaConfig): QuickMapTarget[] {
  const allRelations = [
    ...(schema.argument_relation_types || []),
    ...(schema.relation_types || []),
  ];
  const polarities = schema.relation_polarities || {};
  const targets: QuickMapTarget[] = [];

  const pos = allRelations.find((r) => (polarities[r] ?? 0) > 0);
  if (pos) {
    targets.push({ canonical: pos, polarity: 1, label: `+1 ${pos}` });
  }

  const neu =
    allRelations.find((r) => polarities[r] === 0) ??
    allRelations.find((r) => (polarities[r] ?? 0) === 0);
  if (neu) {
    targets.push({ canonical: neu, polarity: 0, label: `0 ${neu}` });
  }

  const neg = allRelations.find((r) => (polarities[r] ?? 0) < 0);
  if (neg) {
    targets.push({ canonical: neg, polarity: -1, label: `-1 ${neg}` });
  }

  return targets;
}

/**
 * Count configured predicate aliases grouped by their canonical target relation.
 */
export function countAliasesByCanonical(
  aliases: Record<string, any>,
): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const details of Object.values(aliases || {})) {
    if (details && typeof details === "object" && typeof details.canonical === "string" && details.canonical) {
      counts[details.canonical] = (counts[details.canonical] || 0) + 1;
    }
  }
  return counts;
}

export interface SchemaSummaryStats {
  nodeCount: number;
  componentCount: number;
  relationCount: number;
  argRelationCount: number;
  missingDefinitionsCount: number;
  mappedAliasesCount: number;
  pendingUnmappedCount: number;
  version: string;
}

/**
 * Compute real summary counts from the current draft SchemaConfig and aliases.
 */
export function computeSchemaSummary(
  schema: SchemaConfig,
  aliases: Record<string, any>,
  pendingUnmappedCount: number,
): SchemaSummaryStats {
  const nodeTypes = schema.node_types || [];
  const componentTypes = schema.component_types || [];
  const relationTypes = schema.relation_types || [];
  const argRelationTypes = schema.argument_relation_types || [];

  let missingDefinitionsCount = 0;
  for (const id of nodeTypes) {
    if (!(schema.node_definitions?.[id] || "").trim()) missingDefinitionsCount += 1;
  }
  for (const id of componentTypes) {
    if (!(schema.component_definitions?.[id] || "").trim()) missingDefinitionsCount += 1;
  }
  for (const id of relationTypes) {
    if (!(schema.relation_definitions?.[id] || "").trim()) missingDefinitionsCount += 1;
  }
  for (const id of argRelationTypes) {
    if (!(schema.argument_relation_definitions?.[id] || "").trim()) missingDefinitionsCount += 1;
  }

  return {
    nodeCount: nodeTypes.length,
    componentCount: componentTypes.length,
    relationCount: relationTypes.length,
    argRelationCount: argRelationTypes.length,
    missingDefinitionsCount,
    mappedAliasesCount: Object.keys(aliases || {}).length,
    pendingUnmappedCount,
    version: schema.version || "unversioned",
  };
}
