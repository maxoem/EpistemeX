# [ISSUE-169] Immutable Content-Addressed Schema Revisions & Ontology Audit History

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-169` |
| **Domain / Category** | `21-Studio Workflow & Shell Redesign` — Ontology Versioning & Provenance |
| **Target Package(s)** | `../../../packages/episteme-contracts/src/episteme_contracts` (`schema.py`, `run.py`), `packages/episteme-pipeline/src/episteme_pipeline/runtime/` (`manifest_tracker.py`), `packages/episteme-studio/src/episteme_studio/` (`domain/engine.py`, `adapters/engine_storage.py`, `services/engine_settings_service.py`, `services/config_service.py`, `api/engine.py`) |
| **Priority** | **High** *(Replaces fabricated `DemoEditHistory` with reproducible, cross-package ontology versioning)* |
| **Status** | `Implemented` |
| **Prerequisites** | None |
| **Related Issues** | [ISSUE-170](ISSUE-170-declarative-ontology-validation-and-store-agnostic-graph-validator.md), [ISSUE-171](ISSUE-171-ontology-contextual-inspector-and-tbox-workspace-redesign.md), [ISSUE-157](ISSUE-157-readiness-guidance-and-monolith-decomposition.md) |

---

## 1. Problem Statement

Currently, Episteme treats the active ontology as a mutable local settings blob rather than a versioned scientific artifact:

1. **In-place mutation without history:** [`FileEngineSettingsStorage`](../../../packages/episteme-studio/src/episteme_studio/adapters/engine_storage.py) overwrites `../../../.pipeline_engine_settings.json` on every save and stores only a single `updated_at` timestamp on [`EngineSettings`](../../packages/episteme-studio/src/episteme_studio/domain/engine.py).
2. **Stale `SchemaConfig.version`:** Mutating classes, definitions, polarities, or aliases in Studio leaves `SchemaConfig.version` stuck at `"v1"`, weakening run-to-run reproducibility and cache invalidation previews (`ConfigService.preview_invalidation()`).
3. **Split ontology contract:** `predicate_aliases` currently lives on Studio's `EngineSettings` as `dict[str, Any]` rather than inside [`SchemaConfig`](../../../packages/episteme-contracts/src/episteme_contracts/schema.py), causing drift between CLI/SDK pipeline runs and Studio edits.
4. **Misleading UI mock:** [`DemoEditHistory`](../../packages/episteme-studio/frontend/src/panels/engine/components/DemoMetadataInspector.tsx) renders two hardcoded mock revisions for every ontology item regardless of `itemId` or `itemType`.

A Studio-only append-only diff log (e.g. a sidecar JSONL file) is **not** sustainable: it misses schema changes authored via Python/CLI/benchmarks, cannot cleanly support rollback or named domain schemas, and entrenches the split between `SchemaConfig` and `predicate_aliases`.

---

## 2. Target Architecture & Deliverables

### 2.1 Unify the Ontology Contract (`episteme-contracts`)
- **Typed `PredicateAliasSpec` on `SchemaConfig`:** Move `predicate_aliases: dict[str, PredicateAliasSpec]` (`canonical: str | None`, `polarity: Literal[-1, 0, 1]`, `definition: str = ""`) into [`SchemaConfig`](../../../packages/episteme-contracts/src/episteme_contracts/schema.py) so the complete ontology + alias contract is deterministically fingerprinted via `stable_fingerprint`.
- **Immutable `SchemaRevision` contract:** Add a Pydantic v2 model (stdlib + Pydantic only) in `episteme_contracts/schema.py`:
  - `revision_id: str` — deterministic content hash (`stable_fingerprint(schema)[:12]`)
  - `parent_revision_id: str | None` — pointer to the preceding revision in the DAG
  - `schema_name: str` — named ontology stream (e.g. `"default"`, `"scierc"`, `"philosophy"`)
  - `created_at: str` — UTC ISO 8601 timestamp
  - `message: str` — concise human or system commit summary (e.g. `"Mapped predicate WIDERSPRICHT -> ATTACKS"`)
  - `source: Literal["studio", "cli", "sdk", "reset"]` — origin of the mutation (no fabricated user names)
  - `schema_config: SchemaConfig` — full immutable snapshot
- **Pure structural diff helper:** Add `diff_schema_revisions(before: SchemaConfig, after: SchemaConfig) -> list[SchemaFieldDiff]` in `episteme_contracts/schema.py` so per-item audit entries are derived deterministically from snapshots rather than maintained via error-prone dual writes.

### 2.2 Content-Addressed `OntologyRegistry` Port & Adapter (`episteme-studio`)
- **Hexagonal Port:** Define `OntologyRegistryPort` (`get_head`, `get_revision`, `list_revisions`, `commit_revision`, `rollback_to_revision`) in `episteme_studio/ports/`.
- **File-Backed Adapter:** Store immutable revision snapshots under a content-addressed directory (e.g. `.episteme/ontology/revisions/<revision_id>.json`) with named head pointers (`.episteme/ontology/heads/<schema_name>.json`) written atomically via temp-file + `os.replace`.
- **Service Wiring:** Refactor [`EngineSettingsService`](../../../packages/episteme-studio/src/episteme_studio/services/engine_settings_service.py) so `update_settings`, `reset_settings`, and `map_predicate` commit immutable `SchemaRevision` snapshots instead of mutating `schema_config` in place. Keep non-ontology runtime preferences (`models`, `decision_engine`, `modal_resolver`) cleanly separated from ontology revisions.

### 2.3 Run-to-Schema Lineage (`episteme-pipeline` & `episteme-studio`)
- Record `schema_fingerprint` (and `schema_revision_id` when launched from a registered revision) in run manifests (`manifest_tracker.py`), allowing Studio's read plane to answer *"which runs used this ontology revision?"* without importing `episteme-pipeline`.
- Upgrade `ConfigService.preview_invalidation()` to diff `SchemaConfig` fingerprints/fields directly rather than falling back to coarse `"modified"` markers.

### 2.4 Studio Read & Rollback API (`episteme-studio/api/engine.py`)
- `GET /api/engine/ontology/revisions?schema_name=default&item_type=...&item_id=...` — returns chronological revision metadata and computed per-item diffs (including an empty list when the item has never been modified since factory default).
- `GET /api/engine/ontology/revisions/{revision_id}` — returns the full immutable `SchemaRevision` snapshot and associated run count.
- `POST /api/engine/ontology/revisions/{revision_id}/restore` — creates a new head revision restoring `revision_id` (non-destructive rollback; respects read-only mode).

---

## 3. Acceptance Criteria

- [ ] `episteme-contracts` remains pure stdlib + `pydantic>=2.0` (`../../../tests/architecture/test_package_boundaries.py` and `test_schema_single_source_of_truth.py` pass).
- [ ] Saving ontology edits, mapping an unmapped predicate, or resetting to defaults creates a new immutable `SchemaRevision` with a deterministic `revision_id` and `parent_revision_id`.
- [ ] `GET /api/engine/ontology/revisions` filtered by `item_type` and `item_id` returns only actual changes affecting that item, derived by diffing stored snapshots.
- [ ] Restoring a prior revision creates a new head revision and preserves full history (no destructive overwrite).
- [ ] Run manifests persist `schema_fingerprint` so Studio can display real run usage counts per revision without importing `episteme-pipeline`.
- [ ] Unit tests cover revision creation, deterministic fingerprinting, diffing, rollback, and Studio read-only isolation.
