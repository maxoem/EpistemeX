# 21 — `episteme-studio` Workflow, Shell & Core Contract Follow-up Audit

Completed issues from the initial Studio workflow, shell, and ontology redesign (`ISSUE-155` through `ISSUE-171`) are archived in [`archive/index.md`](archive/index.md).

The issues below capture sustainability, contract, domain-logic, and architectural defects introduced in core non-Studio packages (`episteme-contracts`, `episteme-pipeline`) during branch `fix_minor_various_issues_bugs` (specifically commit `f7edc6b`).

---

## Audit Issue Registry

| Issue ID | Title | Scope | Priority | Status |
| :--- | :--- | :--- | :--- | :--- |
| [**ISSUE-172**](ISSUE-172-default-schema-tbox-inconsistency-and-validation-gaps.md) | `DEFAULT_SCHEMA` TBox Inconsistency, Incomplete `validate_schema` / `diff_schema_revisions`, and Missing Contract Exports | `episteme-contracts` (`schema.py`, `__init__.py`, `events.py`) | **Critical** | `Resolved` |
| [**ISSUE-173**](ISSUE-173-schema-revision-immutability-and-config-ssot-drift.md) | `SchemaRevision` Shallow Immutability, `PipelineConfig.schema_revision_id` SSOT Drift, and `schema.py` Bloat | `episteme-contracts/schema.py`, `episteme-pipeline` (`config.py`, `manifest_tracker.py`) | **High** | `Resolved` |
| [**ISSUE-174**](ISSUE-174-graph-validator-hexagonal-boundaries-cypher-injection-and-unwired-lifecycle.md) | `GraphValidator` Hexagonal Boundary Violations, Cypher Injection, Divergent Paths & Unwired Lifecycle | `episteme-pipeline/graph/validation.py`, `episteme-pipeline/runtime/` | **Critical** | `Resolved` |
| [**ISSUE-175**](ISSUE-175-graph-validator-domain-semantics-and-epistemic-scoping-errors.md) | `GraphValidator` Domain Semantics, Epistemic Scoping (`IntensionalMode`), and Open-World KG Misunderstandings | `episteme-pipeline/graph/validation.py`, `episteme-contracts/schema.py` | **High** | `Resolved` |
