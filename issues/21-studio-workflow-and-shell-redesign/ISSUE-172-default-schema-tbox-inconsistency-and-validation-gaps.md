# [ISSUE-172] `DEFAULT_SCHEMA` TBox Inconsistency, Incomplete `validate_schema` / `diff_schema_revisions`, and Missing Contract Exports

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-172` |
| **Domain / Category** | `21-Studio Workflow & Shell Redesign` — Core Contracts & TBox Integrity |
| **Target Package(s)** | `packages/episteme-contracts/src/episteme_contracts/` (`schema.py`, `__init__.py`, `events.py`), `packages/episteme-contracts/tests/test_schema_validation.py` |
| **Priority** | **Critical** *(Factory default `DEFAULT_SCHEMA` fails its own TBox validator; revision diffs silently drop axiom edits)* |
| **Status** | `Resolved` |
| **Introduced In** | Commit `f7edc6b` (`feat(studio): redesign ontology contextual inspector and TBox workspace (ISSUE-171)`) |
| **Related Issues** | [ISSUE-170](archive/ISSUE-170-declarative-ontology-validation-and-store-agnostic-graph-validator.md), [ISSUE-173](ISSUE-173-schema-revision-immutability-and-config-ssot-drift.md), [ISSUE-175](ISSUE-175-graph-validator-domain-semantics-and-epistemic-scoping-errors.md) |

---

## 1. Problem Statement

Commit `f7edc6b` expanded [`episteme_contracts/schema.py`](../../packages/episteme-contracts/src/episteme_contracts/schema.py) and [`episteme_contracts/events.py`](../../packages/episteme-contracts/src/episteme_contracts/events.py) to back Studio's TBox inspector and revision workflow, but introduced four contract-level defects:

1. **Factory `DEFAULT_SCHEMA` fails `validate_schema(DEFAULT_SCHEMA)` with two `error` diagnostics:**
   - `INVERSE_RELATIONS` (`schema.py:131-134`) declares `{"PART_OF": "HAS_PART", "HAS_PART": "PART_OF"}`, yet `"HAS_PART"` is missing from `L2_RELATION_DEFINITIONS` / `L2_RELATION_TYPES` (`schema.py:57-68`).
   - Executing `validate_schema(DEFAULT_SCHEMA)` immediately returns two `DANGLING_INVERSE_RELATION` (`severity="error"`) diagnostics for `PART_OF` and `HAS_PART`. In [`test_schema_validation.py`](../../packages/episteme-contracts/tests/test_schema_validation.py), this defect was masked because tests constructed a custom `_clean_schema()` with `inverse_relations={}` rather than validating `DEFAULT_SCHEMA`.
2. **Incomplete TBox checks in [`validate_schema`](../../packages/episteme-contracts/src/episteme_contracts/schema.py#L1083-L1313):**
   - **Dangling axiom references ignored:** `symmetric_relations`, `functional_relations`, and `relation_polarities` are never checked against `all_relations`.
   - **Invalid polarity values ignored:** `relation_polarities` values are typed `dict[str, int]` without checking membership in `{-1, 0, 1}`.
   - **Unvalidated `validation_policies`:** Unknown `rule_id`s or duplicate `SchemaConstraintPolicy` entries for the same `rule_id` are silently accepted (and `SchemaConfig.get_validation_policy` returns only the first match).
   - **Contradictory algebraic axioms undetected:** `validate_schema` does not flag a self-inverse (`inverse_relations[R] == R`, which duplicates `symmetric_relations`) or a relation declared both in `symmetric_relations` and mapped to a distinct inverse `R != Q` in `inverse_relations`.
   - **Case-sensitivity mismatch:** `SchemaConfig` lookup helpers (`is_symmetric_relation`, `is_functional_relation`, `get_inverse_relation`, `is_support_relation`) perform case-insensitive `.upper()` fallbacks, whereas `validate_schema` uses exact case-sensitive membership (`in all_relations`).
3. **Incomplete diffing in [`diff_schema_revisions`](../../packages/episteme-contracts/src/episteme_contracts/schema.py#L1434-L1690):**
   - `diff_schema_revisions(before, after)` omits `domain_range_constraints`, `disjoint_relations`, and `validation_policies`.
   - Editing any of those three fields changes `compute_schema_fingerprint(schema)` and produces a new `SchemaRevision.revision_id`, yet `diff_schema_revisions(before, after)` returns `[]` — breaking audit-trail integrity.
4. **Incomplete public exports and duplicated literal types:**
   - [`episteme_contracts/__init__.py`](../../packages/episteme-contracts/src/episteme_contracts/__init__.py) exports `validate_schema`, `SchemaDiagnostic`, `DomainRangeConstraint`, `SchemaConstraintPolicy`, and `DEFAULT_VALIDATION_POLICIES`, but omits `SchemaRevision`, `SchemaFieldDiff`, `PredicateAliasSpec`, `compute_schema_fingerprint`, `compute_revision_id`, and `diff_schema_revisions`.
   - [`ValidationViolationDetected`](../../packages/episteme-contracts/src/episteme_contracts/events.py#L865-L893) duplicates `Literal["error", "warning", "info"]` inline instead of importing `DiagnosticSeverity` from `episteme_contracts.schema`, and types `item_type` as bare `str` rather than a constrained literal (`SchemaConstraintScope` / `Literal[...]`).

---

## 2. Target Changes & Deliverables

1. **Restore `DEFAULT_SCHEMA` TBox consistency (`schema.py`):**
   - Either add `"HAS_PART"` to `L2_RELATION_DEFINITIONS` (and `RELATION_POLARITIES` with polarity `0`), or remove `"PART_OF"`/`"HAS_PART"` from default `INVERSE_RELATIONS` if `HAS_PART` is not an extraction predicate.
   - Add an unconditional test `assert validate_schema(DEFAULT_SCHEMA) == []` in [`test_schema_validation.py`](../../packages/episteme-contracts/tests/test_schema_validation.py).
2. **Complete `validate_schema` coverage (`schema.py`):**
   - Check dangling relation keys in `symmetric_relations`, `functional_relations`, and `relation_polarities`, plus valid polarity domain `{-1, 0, 1}`.
   - Flag contradictory axioms: self-inverse mappings (`inverse_relations[r] == r`) and relations marked both symmetric and having a non-self inverse.
   - Validate `validation_policies` for unknown or duplicate `rule_id`s.
   - Align normalization semantics between `validate_schema` and `SchemaConfig` lookup methods.
3. **Complete `diff_schema_revisions` (`schema.py`):**
   - Include `domain_range_constraints`, `disjoint_relations`, and `validation_policies` in `diff_schema_revisions`, and verify with unit tests that *every* change altering `compute_schema_fingerprint` produces at least one `SchemaFieldDiff`.
4. **Align exports and event field types (`__init__.py`, `events.py`):**
   - Export `SchemaRevision`, `SchemaFieldDiff`, `PredicateAliasSpec`, `compute_schema_fingerprint`, `compute_revision_id`, and `diff_schema_revisions` in `episteme_contracts.__init__`.
   - Reuse `DiagnosticSeverity` (and a shared item-type literal) on `ValidationViolationDetected`.

---

## 3. Acceptance Criteria

- [x] `validate_schema(DEFAULT_SCHEMA)` returns `[]` (verified by test in `test_schema_validation.py`).
- [x] `validate_schema` reports diagnostics for dangling `symmetric_relations`, `functional_relations`, `relation_polarities`, invalid polarity values, contradictory symmetric/inverse axioms, and duplicate/unknown `validation_policies`.
- [x] For every field on `SchemaConfig`, any mutation that changes `compute_schema_fingerprint` produces a non-empty `diff_schema_revisions` output.
- [x] All newly added public `schema.py` types/helpers are re-exported from `episteme_contracts.__init__`, and `ValidationViolationDetected.severity` reuses `DiagnosticSeverity`.
