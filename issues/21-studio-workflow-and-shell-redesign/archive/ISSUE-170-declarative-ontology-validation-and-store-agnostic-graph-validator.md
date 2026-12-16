# [ISSUE-170] Three-Layer Declarative Ontology Validation & Store-Agnostic `GraphValidator`

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-170` |
| **Domain / Category** | `21-Studio Workflow & Shell Redesign` — Formal TBox/ABox Validation |
| **Target Package(s)** | `../../../packages/episteme-contracts/src/episteme_contracts` (`schema.py`, `events.py`), `packages/episteme-pipeline/src/episteme_pipeline/graph/` (`validation.py`), `packages/episteme-studio/src/episteme_studio/` (`api/engine.py`, `services/engine_settings_service.py`, `adapters/artifact_reader.py`) |
| **Priority** | **High** *(Replaces fabricated `DemoValidationRules` and Neo4j-hardcoded `GraphValidator` with contract-driven validation)* |
| **Status** | `Implemented` |
| **Prerequisites** | None (synergizes with [ISSUE-169](ISSUE-169-immutable-schema-revisions-and-ontology-audit-history.md)) |
| **Related Issues** | [ISSUE-169](ISSUE-169-immutable-schema-revisions-and-ontology-audit-history.md), [ISSUE-171](ISSUE-171-ontology-contextual-inspector-and-tbox-workspace-redesign.md), [ISSUE-137](../../17-kg-quality-ingestion-and-self-repair/ISSUE-137-dual-regime-objective-verifier-self-repair-and-offline-constraint-engine.md) |

---

## 1. Problem Statement

Ontology validation is currently fractured across three disconnected and inconsistent places:

1. **Fabricated UI rules:** [`DemoValidationRules`](../../packages/episteme-studio/frontend/src/panels/engine/components/DemoMetadataInspector.tsx) renders three static mock rules for every ontology element regardless of type, conflating **pipeline execution thresholds** (*"LLM confidence >= 0.85 during Phase 2"*), **entity maturation policies** (*"Wikidata QID anchor"*), and **formal TBox axioms** (*"Dialectical Non-Contradiction"*).
2. **Neo4j-only, hardcoded `GraphValidator`:** [`GraphValidator`](../../../packages/episteme-pipeline/src/episteme_pipeline/graph/validation.py) executes Cypher queries directly against Neo4j and hardcodes `POS_TYPES`, `NEG_TYPES`, and `L3_COMPONENT_TYPES` instead of reading `SchemaConfig`. This violates both offline-first / `InMemoryGraphStore` parity and Schema Single Source of Truth.
3. **Missing TBox self-validation & declarative constraints:** [`SchemaConfig`](../../../packages/episteme-contracts/src/episteme_contracts/schema.py) already models `symmetric_relations`, `functional_relations`, `inverse_relations`, `relation_polarities`, and `component_partitions`, but has no pure TBox validator (`validate_schema`), no declarative `domain_range_constraints` / `disjoint_relations`, and no typed constraint severity/enablement policies.

---

## 2. Target Architecture & Deliverables

Establish a clean **three-layer validation architecture** with strict separation of concerns across packages:

### Layer 1 — Pure TBox Well-Formedness (`episteme-contracts/schema.py`)
- Implement `validate_schema(schema: SchemaConfig) -> list[SchemaDiagnostic]` (pure stdlib + Pydantic, zero external deps) returning typed diagnostics (`code`, `severity: "error" | "warning" | "info"`, `item_type`, `item_id`, `message`):
  - Missing or blank prompt definitions (`node_definitions`, `relation_definitions`, `component_definitions`, `argument_relation_definitions`).
  - Asymmetric or dangling `inverse_relations` (e.g. `inverse[A] = B` where `B` is not in `relation_types` or `inverse[B] != A`).
  - Dangling `predicate_aliases` pointing to canonical relations not present in `relation_types` / `argument_relation_types`.
  - Components missing an explicit `component_partitions` (`"A"` / `"B"`) assignment.
  - Conflicting or invalid `domain_range_constraints` / `disjoint_relations` referencing unknown class/relation identifiers.
- Invoked identically by Studio (live while editing), CLI, and pipeline startup.

### Layer 2 — Declarative Ontological Constraints on `SchemaConfig` (`episteme-contracts/schema.py`)
- Extend `SchemaConfig` with declarative, JSON-serializable TBox→ABox constraints (no raw Python or Cypher strings):
  - `domain_range_constraints: dict[str, DomainRangeConstraint]` — allowed source and target class types per relation.
  - `disjoint_relations: list[tuple[str, str]]` — explicitly mutually exclusive relation pairs (in addition to polarity-derived support/attack disjointness via `relation_polarities`).
  - `validation_policies: list[SchemaConstraintPolicy]` — typed policy toggles (`rule_id`, `scope: "node" | "relation" | "component" | "arg_relation" | "global"`, `severity: "error" | "warning" | "info"`, `enabled: bool`) governing enforcement of built-in formal axioms (direct disjointness, transitive disjointness, type constraints, functional cardinality, inverse symmetry, domain/range conformance).
- **Strict boundary:** Keep runtime extraction thresholds (`fast_exit_threshold`, `uncertainty_threshold`, confidence cutoffs, entity-maturation policies) in `PipelineConfig` / `DecisionEngineSettings` / `quality_gates.py`. Do **not** duplicate pipeline heuristics into `SchemaConfig`.

### Layer 3 — Store-Agnostic `GraphValidator` & Event-Sourced Violations (`episteme-pipeline` → `episteme-studio`)
- **Refactor [`GraphValidator`](../../../packages/episteme-pipeline/src/episteme_pipeline/graph/validation.py):**
  - Accept `schema: SchemaConfig` and evaluate declarative constraints directly against `EpistemicStateView` / `TheoryNet` (pure Python, works offline on artifacts and `InMemoryGraphStore`, with optional Neo4j adapter parity).
  - Remove hardcoded `POS_TYPES`, `NEG_TYPES`, and `L3_COMPONENT_TYPES` lists; derive positive/negative relation sets from `schema.get_relations_with_polarity(...)` and valid component types from `schema.component_types`.
- **Persist Violations via Existing Event Contract:**
  - Enrich [`ValidationViolationDetected`](../../../packages/episteme-contracts/src/episteme_contracts/events.py#L865-L884) with `severity: Literal["error", "warning", "info"]`, `item_type`, and `schema_fingerprint`, and persist violation summaries into run artifacts.
- **Studio Read-Plane Integration (`episteme-studio`):**
  - Expose `POST /api/engine/ontology/validate` (runs pure `validate_schema` from `episteme-contracts` on a draft schema) and `GET /api/engine/ontology/violations` (aggregates persisted `ValidationViolationDetected` counts from run artifacts via `ArtifactReader`, keeping Studio's read plane strictly free of `episteme-pipeline` and Neo4j imports).

---

## 3. Acceptance Criteria

- [ ] `validate_schema(schema)` lives in `episteme_contracts/schema.py` with zero non-stdlib/Pydantic imports and deterministic unit tests covering all TBox checks.
- [ ] `GraphValidator` reads all relation polarities, axioms, and component types exclusively from `SchemaConfig` (no hardcoded `POS_TYPES`/`NEG_TYPES`) and runs offline without Neo4j.
- [ ] Violations are emitted via `ValidationViolationDetected` and persisted to run artifacts.
- [ ] Studio exposes live TBox diagnostics and historical ABox violation counts per rule/item without importing `episteme-pipeline` (`../../../tests/architecture/test_package_boundaries.py` passes).
- [ ] Pipeline execution thresholds remain cleanly separated in `PipelineConfig` / `DecisionEngineSettings` rather than mixed into ontology validation rules.
