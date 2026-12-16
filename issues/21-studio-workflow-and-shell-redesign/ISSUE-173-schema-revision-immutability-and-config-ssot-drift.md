# [ISSUE-173] `SchemaRevision` Shallow Immutability, `PipelineConfig.schema_revision_id` SSOT Drift, and `schema.py` Bloat

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-173` |
| **Domain / Category** | `21-Studio Workflow & Shell Redesign` — Provenance Integrity & Contract Modularity |
| **Target Package(s)** | `packages/episteme-contracts/src/episteme_contracts/schema.py`, `packages/episteme-pipeline/src/episteme_pipeline/` (`config.py`, `runtime/manifest_tracker.py`) |
| **Priority** | **High** *(Breaks content-addressed provenance guarantees and violates Single Source of Truth)* |
| **Status** | `Resolved` |
| **Introduced In** | Commit `f7edc6b` (`feat(studio): redesign ontology contextual inspector and TBox workspace (ISSUE-171)`) |
| **Related Issues** | [ISSUE-169](archive/ISSUE-169-immutable-schema-revisions-and-ontology-audit-history.md), [ISSUE-172](ISSUE-172-default-schema-tbox-inconsistency-and-validation-gaps.md) |

---

## 1. Problem Statement

The content-addressed schema revision plumbing introduced across `episteme-contracts` and `episteme-pipeline` in commit `f7edc6b` has three sustainability and correctness defects:

1. **Shallow immutability and unverified `revision_id` on [`SchemaRevision`](../../packages/episteme-contracts/src/episteme_contracts/schema.py#L1348-L1387):**
   - `SchemaRevision` declares `model_config = ConfigDict(frozen=True)`, yet embeds a mutable `SchemaConfig` containing mutable `list` and `dict` containers (`node_types`, `relation_definitions`, `domain_range_constraints`, etc.). Mutating `rev.schema_config.node_types.append(...)` succeeds in-place and silently invalidates `rev.revision_id`.
   - `_populate_revision_id` only computes `compute_revision_id(self.schema_config)` when `self.revision_id` is empty (`if not self.revision_id:`). Passing a forged or stale `revision_id` alongside a different `schema_config` succeeds without raising a validation error, violating content-addressed integrity.
2. **Single Source of Truth (SSOT) violation via [`PipelineConfig.schema_revision_id`](../../packages/episteme-pipeline/src/episteme_pipeline/config.py#L961) and [`ManifestTracker`](../../packages/episteme-pipeline/src/episteme_pipeline/runtime/manifest_tracker.py#L466-L467):**
   - `PipelineConfig` gained a stored `schema_revision_id: str | None = None` field despite `revision_id` being deterministically derived from `graph_schema` (`compute_schema_fingerprint(graph_schema)[:12]`).
   - `ManifestTracker` resolves `schema_rev_id = self.config.schema_revision_id or schema_fp[:12]`. If `graph_schema` is modified programmatically or via config overrides without clearing `schema_revision_id`, `RunManifest` records a `schema_revision_id` that contradicts `schema_fingerprint` and pollutes `config_snapshot` / `phase_config_fingerprints`.
3. **Unbounded module growth and brittle zero-`getattr` dispatch in [`schema.py`](../../packages/episteme-contracts/src/episteme_contracts/schema.py) (1,741 lines):**
   - `schema.py` grew by +769 lines to 1,741 lines, conflating four responsibilities: (a) ontology defaults & Schurz enums, (b) `SchemaConfig`, (c) TBox validator `validate_schema`, and (d) `SchemaRevision` + `diff_schema_revisions`.
   - To satisfy `test_no_getattr_dispatch.py`, `diff_schema_revisions` (`schema.py:1474-1571`) embeds 8-branch nested ternary expressions inside loops over string field names. This duplicates field-name strings in two places and makes adding new `SchemaConfig` fields error-prone (as already demonstrated by the three omitted fields in ISSUE-172).

---

## 2. Target Changes & Deliverables

1. **Enforce content-addressed integrity on `SchemaRevision`:**
   - Validate in `_populate_revision_id` that when `revision_id` is explicitly provided, it equals `compute_revision_id(self.schema_config)` (raising `ValueError` on mismatch).
   - Protect `SchemaRevision.schema_config` from accidental in-place mutation (e.g., expose a deep-copied/frozen accessor or defensive copy on construction/access) so `revision_id` remains invariant.
2. **Eliminate redundant `PipelineConfig.schema_revision_id` state:**
   - Derive `schema_revision_id = compute_revision_id(self.config.graph_schema)` directly in `ManifestTracker` (or validate consistency if an explicit ID is kept for Studio metadata, rejecting mismatches). Per `AGENTS.md §2` (`[NO LEGACY]`), removing the redundant field from `PipelineConfig` and deriving it purely from `graph_schema` is preferred.
3. **Modularize `schema.py` while preserving `test_schema_single_source_of_truth.py`:**
   - Keep ontology enums (`ScopeType`, `EpistemicStatus`, `IntensionalMode`, `StructuralRelationType`), `SchemaConfig`, and `DEFAULT_SCHEMA` in `episteme_contracts/schema.py` (as required by `AGENTS.md §2` and `tests/architecture/test_schema_single_source_of_truth.py`).
   - Extract TBox validation (`validate_schema`, `SchemaDiagnostic`) and revision/diff logic (`SchemaRevision`, `SchemaFieldDiff`, `diff_schema_revisions`) into dedicated pure modules (e.g. `schema_validation.py`, `schema_revisions.py`) re-exported cleanly from `episteme_contracts`.
   - Replace the nested ternary dispatch in `diff_schema_revisions` with typed `(field_name, item_type, before_seq, after_seq)` descriptor tuples.

---

## 3. Acceptance Criteria

- [x] Constructing `SchemaRevision` with a mismatched `revision_id` raises `ValidationError` / `ValueError`.
- [x] `RunManifest.schema_revision_id` is always consistent with `RunManifest.schema_fingerprint[:12]` (`compute_revision_id`), with no stale `PipelineConfig.schema_revision_id` drift.
- [x] `diff_schema_revisions` uses typed field descriptors without nested 8-branch ternary chains.
- [x] `rtk uv run pytest tests/architecture packages/episteme-contracts/tests` passes with `test_schema_single_source_of_truth.py` and `test_contracts_purity.py` green.
