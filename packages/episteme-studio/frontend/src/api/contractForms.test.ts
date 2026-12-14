import test from "node:test";
import assert from "node:assert/strict";
import {
  deriveCapabilityGates,
  deriveManifestStages,
  extractSchemaDefaults,
  extractSchemaFields,
  mapManifestStageToPhaseKey,
} from "./contractForms.ts";
import type { Capabilities, ContractsManifest } from "./types.ts";

test("deriveManifestStages maps CANONICAL_FORWARD_STAGES in ordinal order", () => {
  const manifest = {
    stages: [
      { ordinal: 3, key: "global_relations", label: "Global Relations" },
      { ordinal: 1, key: "foundation", label: "Foundation" },
      { ordinal: 2, key: "entity_discovery", label: "Entity Discovery" },
    ],
  } as unknown as ContractsManifest;

  const stages = deriveManifestStages(manifest);
  assert.deepEqual(
    stages.map((s) => ({ ordinal: s.ordinal, key: s.key, phaseKey: s.phaseKey })),
    [
      { ordinal: 1, key: "foundation", phaseKey: "phase1" },
      { ordinal: 2, key: "entity_discovery", phaseKey: "phase2" },
      { ordinal: 3, key: "global_relations", phaseKey: "phase3" },
    ],
  );
  assert.equal(mapManifestStageToPhaseKey("theoretical_enrichment"), "phase7");
});

test("deriveCapabilityGates degrades gracefully when [worker] packages are absent", () => {
  const readOnlyCaps: Capabilities = {
    artifacts: true,
    neo4j: false,
    execution: false,
    overlays: ["b_consistency"],
    packages: {
      pipeline_worker: { available: false, version: null },
      eval_worker: { available: false, version: null },
    },
  };

  const gates = deriveCapabilityGates(readOnlyCaps);
  assert.equal(gates.artifactsAvailable, true);
  assert.equal(gates.neo4jAvailable, false);
  assert.equal(gates.pipelineWorkerAvailable, false);
  assert.equal(gates.evalWorkerAvailable, false);
  assert.deepEqual(gates.overlays, ["b_consistency"]);
});

test("extractSchemaFields resolves $defs/$ref and anyOf nullable Pydantic v2 schemas", () => {
  const pydanticSchema = {
    type: "object",
    $defs: {
      ModelSettings: {
        type: "object",
        properties: {
          temperature: {
            type: "number",
            title: "Temperature",
            default: 0.0,
            minimum: 0.0,
            maximum: 2.0,
          },
          llm_model: {
            anyOf: [{ type: "string" }, { type: "null" }],
            default: "openai/gpt-4o-mini",
          },
        },
      },
    },
    properties: {
      models: { $ref: "#/$defs/ModelSettings" },
      allow_reuse: { type: "boolean", default: true },
    },
  };

  const fields = extractSchemaFields(pydanticSchema);
  assert.equal(fields.length, 3);
  assert.deepEqual(
    fields.map((f) => [f.path, f.type, f.defaultValue]),
    [
      ["models.temperature", "number", 0.0],
      ["models.llm_model", "string", "openai/gpt-4o-mini"],
      ["allow_reuse", "boolean", true],
    ],
  );

  assert.deepEqual(extractSchemaDefaults(pydanticSchema), {
    "models.temperature": 0.0,
    "models.llm_model": "openai/gpt-4o-mini",
    allow_reuse: true,
  });
});
