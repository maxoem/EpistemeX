import type { Capabilities, ContractsManifest } from "./types.ts";

export interface StageOption {
  ordinal: number;
  key: string;
  label: string;
  phaseKey: string;
}

export interface SchemaFieldDescriptor {
  path: string;
  key: string;
  title: string;
  description?: string;
  type: "string" | "number" | "integer" | "boolean" | "array" | "object";
  defaultValue?: unknown;
  enumValues?: unknown[];
  minimum?: number;
  maximum?: number;
}

export interface CapabilityGates {
  artifactsAvailable: boolean;
  neo4jAvailable: boolean;
  pipelineWorkerAvailable: boolean;
  evalWorkerAvailable: boolean;
  dialecticalInquiryAvailable: boolean;
  overlays: string[];
}

const BACKEND_STAGE_TO_PHASE_KEY: Record<string, string> = {
  foundation: "phase1",
  entity_discovery: "phase2",
  global_relations: "phase3",
  entity_consolidation: "phase3b",
  entity_maturation: "phase4_maturation",
  argument_mining: "phase4",
  argument_relations: "phase5",
  theorynet: "phase6",
  theoretical_enrichment: "phase7",
};

/**
 * Map a backend canonical stage key (from `CANONICAL_FORWARD_STAGES`)
 * to the Studio phase registry key.
 */
export function mapManifestStageToPhaseKey(stageKey: string): string {
  return BACKEND_STAGE_TO_PHASE_KEY[stageKey] ?? stageKey;
}

/**
 * Derive ordered stage options from `GET /api/contracts/manifest`.
 * Falls back to `fallbackKeys` when the manifest is not yet loaded.
 */
export function deriveManifestStages(
  manifest: ContractsManifest | null | undefined,
  fallbackKeys: readonly string[] = [],
): StageOption[] {
  const stages = manifest?.stages ?? [];
  if (stages.length === 0) {
    return fallbackKeys.map((key, idx) => ({
      ordinal: idx + 1,
      key,
      label: key,
      phaseKey: key,
    }));
  }

  return [...stages]
    .sort((a, b) => a.ordinal - b.ordinal)
    .map((stage) => ({
      ordinal: stage.ordinal,
      key: stage.key,
      label: stage.label,
      phaseKey: mapManifestStageToPhaseKey(stage.key),
    }));
}

/**
 * Derive capability gates from `GET /api/capabilities` and `GET /api/contracts/manifest`.
 */
export function deriveCapabilityGates(
  capabilities: Capabilities | null | undefined,
  manifest?: ContractsManifest | null | undefined,
): CapabilityGates {
  const packages = capabilities?.packages ?? {};
  const hasWorkerPkg = packages.pipeline_worker
    ? packages.pipeline_worker.available
    : Boolean(capabilities?.execution);
  const hasEvalWorker = packages.eval_worker
    ? packages.eval_worker.available
    : true;

  return {
    artifactsAvailable: Boolean(capabilities?.artifacts ?? true),
    neo4jAvailable: Boolean(capabilities?.neo4j),
    pipelineWorkerAvailable: Boolean(capabilities?.execution && hasWorkerPkg),
    evalWorkerAvailable: hasEvalWorker,
    dialecticalInquiryAvailable: Boolean(capabilities?.dialectical_inquiry),
    overlays: manifest?.overlays ?? capabilities?.overlays ?? [],
  };
}

function resolveRef(
  schema: Record<string, any>,
  ref: string,
): Record<string, any> | null {
  if (!ref.startsWith("#/$defs/") && !ref.startsWith("#/definitions/")) {
    return null;
  }
  const defs = schema.$defs ?? schema.definitions;
  if (!defs || typeof defs !== "object") return null;
  const name = ref.split("/").pop();
  return name && defs[name] && typeof defs[name] === "object" ? defs[name] : null;
}

function unwrapSchemaNode(
  root: Record<string, any>,
  node: Record<string, any>,
): Record<string, any> {
  let current = node;
  if (typeof current.$ref === "string") {
    current = resolveRef(root, current.$ref) ?? current;
  }
  if (Array.isArray(current.anyOf)) {
    const nonNull = current.anyOf.find(
      (opt: any) => opt && typeof opt === "object" && opt.type !== "null",
    );
    if (nonNull) {
      current = {
        ...current,
        ...(typeof nonNull.$ref === "string"
          ? resolveRef(root, nonNull.$ref) ?? nonNull
          : nonNull),
      };
    }
  }
  return current;
}

/**
 * Flatten a Pydantic v2 JSON Schema (`PipelineConfig.model_json_schema()`)
 * into typed `SchemaFieldDescriptor` entries with dot-delimited paths.
 */
export function extractSchemaFields(
  rootSchema: Record<string, any> | null | undefined,
  maxDepth = 2,
): SchemaFieldDescriptor[] {
  if (!rootSchema || typeof rootSchema !== "object") return [];
  const fields: SchemaFieldDescriptor[] = [];

  const visit = (
    node: Record<string, any>,
    prefix: string,
    depth: number,
  ): void => {
    const props = node.properties;
    if (!props || typeof props !== "object") return;

    for (const [key, rawProp] of Object.entries(props)) {
      if (!rawProp || typeof rawProp !== "object") continue;
      const resolved = unwrapSchemaNode(rootSchema, rawProp as Record<string, any>);
      const path = prefix ? `${prefix}.${key}` : key;
      const resolvedType =
        resolved.type === "number" ||
        resolved.type === "integer" ||
        resolved.type === "boolean" ||
        resolved.type === "array" ||
        resolved.type === "object"
          ? resolved.type
          : "string";

      if (resolvedType === "object" && resolved.properties && depth < maxDepth) {
        visit(resolved, path, depth + 1);
        continue;
      }

      fields.push({
        path,
        key,
        title:
          typeof resolved.title === "string" && resolved.title.trim()
            ? resolved.title
            : key,
        description:
          typeof resolved.description === "string"
            ? resolved.description
            : undefined,
        type: resolvedType,
        defaultValue: resolved.default,
        enumValues: Array.isArray(resolved.enum) ? resolved.enum : undefined,
        minimum: typeof resolved.minimum === "number" ? resolved.minimum : undefined,
        maximum: typeof resolved.maximum === "number" ? resolved.maximum : undefined,
      });
    }
  };

  visit(rootSchema, "", 0);
  return fields;
}

/**
 * Extract default values map (`dot.path -> default`) from a JSON Schema.
 */
export function extractSchemaDefaults(
  rootSchema: Record<string, any> | null | undefined,
): Record<string, unknown> {
  const defaults: Record<string, unknown> = {};
  for (const field of extractSchemaFields(rootSchema)) {
    if (field.defaultValue !== undefined) {
      defaults[field.path] = field.defaultValue;
    }
  }
  return defaults;
}
