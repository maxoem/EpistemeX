# [ISSUE-125] Phase Constructor Dependency Hygiene & Workspace-Wide Zero-`getattr` Enforcement

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-125` |
| **Domain / Category** | `13-Core Architecture & Docs Refactoring` (Wave 2 — SOLID Constructor Hygiene, Clean Fingerprints & Static AST Guards) |
| **Target Package(s)** | `packages/episteme-pipeline` (`runtime/pipeline_factory.py`, `phases/`, `llm/structured.py`), `packages/episteme-studio`, `packages/epistemetrics`, `tests/architecture/test_no_getattr_dispatch.py` |
| **Priority** | **Medium-High** (Enforces `AGENTS.md` §2 Zero-`getattr` & Prevents False Cache Invalidation) |
| **Status** | `Implemented` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Prerequisites** | [ISSUE-124](ISSUE-124-canonical-stage-keys-renumbering-and-protocol-consolidation.md) |
| **Governing ADR & Plan** | [ADR-0026 Proposal](ADR-0026-PROPOSAL-contract-first-workspace-modular-runtime-and-systems-first-framing.md) \| [Execution Plan (`WP-10`)](EXECUTION-PLAN.md) |

---

## 1. Architectural Problem Statement

Two code-quality and fingerprint-integrity gaps remain in `episteme-pipeline` and across the workspace test harness:

1. **Unused Constructor Dependencies & Misleading `graph_store` Kwargs in `PipelineFactory`:**
   - In [`pipeline_factory.py#L862-L950`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/pipeline_factory.py#L862-L950), `Phase1Runner` is unconditionally passed `llm=components.llm` even when LLM-backed ingestion features are disabled—violating [`design_patterns_and_standards.md#L54`](../../../docs/architecture/design_patterns_and_standards.md#L54) (*"Never Inject Unused Dependencies"*) and polluting Stage 1 `method_fingerprints` so unrelated LLM parameter edits invalidate deterministic ingestion/chunking caches.
   - `Phase2Runner`, `Phase3Runner`, and `Phase4Runner` still receive `components.checkpoint_store` via a legacy constructor parameter named `graph_store`, while `Phase1Runner`, `Phase3bLatentConsolidationRunner`, `Phase4EntityMaturationRunner`, `Phase5ArgumentWebRunner`, `Phase6Runner`, and `TheoreticalEnrichmentRunner` still accept unused `graph_store=None` parameters.
2. **Incomplete Zero-`getattr` AST Guard Coverage:**
   - [`tests/architecture/test_no_getattr_dispatch.py#L12-L28`](../../../tests/architecture/test_no_getattr_dispatch.py#L12-L28) currently audits only `episteme_contracts` plus a subset of `episteme_pipeline` (`runtime/`, `artifacts/`, `runs/`, `pipeline.py`, `protocols/post_forward.py`, `refinement/stage.py`).
   - Dynamic `getattr` / `hasattr` calls remain active in [`episteme_pipeline/llm/structured.py#L113-L117`](../../../packages/episteme-pipeline/episteme_pipeline/llm/structured.py#L113-L117) (`getattr(prompt_bundle, "direct_template", prompt_bundle)`, `hasattr(prompt, "format")`), phase runners, and sibling packages—violating `AGENTS.md` §2.

---

## 2. Target Architecture & Deliverables

### 2.1 Clean Phase Runner Constructors (`PipelineFactory` & `phases/`)
- Remove dead `graph_store` parameters across all phase runners (`Stage 1`–`Stage 8` and `TheoreticalEnrichmentRunner`, `[NO LEGACY]`).
- Standardize within-phase checkpointing on an explicit `checkpoint_store: PhaseCheckpointStore | None = None` parameter strictly on runners that persist intra-phase checkpoints (`entity_discovery`, `global_relations`, `argument_mining`, and `theoretical_enrichment` if applicable).
- Inject `llm` into Stage 1 (`Phase1Runner` / `Stage1IngestionRunner`) **only** when LLM-assisted ingestion (e.g., ToC/summary synthesis) is enabled in config; otherwise pass `llm=None` so pure deterministic parsing/chunking remains isolated from LLM model/temperature changes.

### 2.2 Replace Remaining `getattr` / `hasattr` Dispatch with Typed Protocols & Union Narrowing
- Refactor [`episteme_pipeline/llm/structured.py`](../../../packages/episteme-pipeline/episteme_pipeline/llm/structured.py) decoding handlers to accept `StructuredPromptBundle | str | BasePromptTemplate` explicitly via `isinstance(...)` narrowing or a typed prompt adapter helper rather than `getattr` / `hasattr`.
- Audit and eliminate remaining `getattr` / `hasattr` dispatch across `episteme_pipeline` (`phases/`, `decision/`, `refinement/`, `projection/`, `evaluation/`), `epistemetrics/`, and `episteme-studio/`.

### 2.3 Workspace-Wide Zero-`getattr` Fitness Gate
- Update `_guarded_files()` in [`tests/architecture/test_no_getattr_dispatch.py`](../../../tests/architecture/test_no_getattr_dispatch.py) to AST-scan **every** `.py` source module across all four workspace packages (`packages/episteme-contracts/src`, `packages/episteme-pipeline/src`, `packages/epistemetrics/src`, `packages/episteme-studio/src`).

---

## 3. Acceptance Criteria

- [x] Dead `graph_store` constructor arguments are removed from all phase runners; `checkpoint_store: PhaseCheckpointStore | None` is used explicitly where intra-phase checkpointing occurs; Stage 1 receives `llm=None` when LLM ingestion features are disabled (verified by a manifest fingerprint stability test).
- [x] Zero `getattr()` or `hasattr()` dispatch calls remain in `episteme_pipeline/llm/structured.py` or any workspace `src/` module.
- [x] `tests/architecture/test_no_getattr_dispatch.py` scans all 4 workspace `src/` trees and passes via `rtk uv run pytest`.
- [x] Full `rtk uv run pytest` and `rtk uv run ruff check .` pass with zero regressions.
