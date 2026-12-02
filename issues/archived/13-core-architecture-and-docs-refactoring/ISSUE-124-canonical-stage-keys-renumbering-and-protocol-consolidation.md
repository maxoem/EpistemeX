# [ISSUE-124] Canonical Stage Keys (`Stage 1`–`Stage 8`), `run_from_stage()` Resumption & Protocol Namespace Consolidation

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-124` |
| **Domain / Category** | `13-Core Architecture & Docs Refactoring` (Wave 2 — Workflow Naming, Resumption API & Protocol Hygiene) |
| **Target Package(s)** | `packages/episteme-contracts` (`protocols/`), `packages/episteme-pipeline` (`pipeline.py`, `runtime/`, `phases/`, `protocols/`, `config.py`), [`zensical.toml`](../../../zensical.toml), `docs/` |
| **Priority** | **High** (Eliminates Off-by-One `run_from_phase(4)` Trap & Protocol Module Collisions) |
| **Status** | `Implemented` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Prerequisites** | [ISSUE-122](ISSUE-122-slim-pipeline-extras-run-contracts-and-studio-decoupling.md), [ISSUE-123](ISSUE-123-self-contained-post-forward-lineage-and-extension-consolidation.md) |
| **Governing ADR & Plan** | [ADR-0026 Proposal](ADR-0026-PROPOSAL-contract-first-workspace-modular-runtime-and-systems-first-framing.md) \| [Execution Plan (`WP-9`)](EXECUTION-PLAN.md) |

---

## 1. Architectural Problem Statement

1. **Historical Phase Numbering Drift & Off-by-One `run_from_phase(int)` Footgun:**
   - Because `Phase 3b` and `Phase 4: Entity Maturation` were inserted mid-evolution, the 8 forward stages receive 1-based `WorkflowNode.index` ordinals `1..8` in [`workflow_dag.py`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/workflow_dag.py#L52) and [`pipeline_factory.py#L861-L926`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/pipeline_factory.py#L861-L926), while retaining inconsistent historical numbers (`Phase 1`, `Phase 2`, `Phase 3`, `Phase 3b`, `Phase 4: Entity Maturation` / `4m`, `Phase 4: Argument Mining` / `Stage 4b`, `Phase 5`, `Phase 6`).
   - Calling [`Pipeline.run_from_phase(4)`](../../../packages/episteme-pipeline/episteme_pipeline/pipeline.py#L301) (`ArtifactExecutionEngine.run_from_phase`) executes **`Phase3bLatentConsolidationRunner` (ordinal 4)** rather than Entity Maturation (ordinal 5) or Argument Mining (ordinal 6), creating a subtle correctness trap for both engineers and researchers.
2. **Colliding Protocol Module Names Across Packages:**
   - `protocols/extractors.py` exists in **both** [`episteme_contracts/protocols/extractors.py`](../../../packages/episteme-contracts/src/episteme_contracts/protocols/extractors.py) (pure `EmbeddingModel`, `CrossEncoder`, `RelationReranker`) and [`episteme_pipeline/protocols/extractors.py`](../../../packages/episteme-pipeline/episteme_pipeline/protocols/extractors.py) (runtime `NERExtractor`, `EntityLinker`, `GlobalRelationExtractor`, plus stale `Pipeline.for_task` docstrings).
   - `GraphReader` is defined in [`episteme_contracts/protocols/query.py`](../../../packages/episteme-contracts/src/episteme_contracts/protocols/query.py#L31) and re-exported/mixed with writer contracts in [`episteme_pipeline/protocols/graph_store.py`](../../../packages/episteme-pipeline/episteme_pipeline/protocols/graph_store.py#L14), making protocol ownership ambiguous.

---

## 2. Target Architecture & Deliverables

### 2.1 Canonical 8-Stage Table & Machine Keys (`Stage 1` – `Stage 8`)
Standardize the 8 forward `WorkflowDAG` stages on sequential `Stage 1`–`Stage 8` ordinals and canonical `stage_key` identifiers across `WorkflowDAG`, `RunPhaseRecord`, `PipelineConfig`, `zensical.toml`, and `docs/`:

| Ordinal | Canonical Stage Label | Canonical `stage_key` | Former Alias(es) | Primary Artifact(s) |
| :--- | :--- | :--- | :--- | :--- |
| `1` | `Stage 1: Span-Grounded Ingestion` | `ingestion` | `phase1` | `DocumentArtifact`, `ChunkArtifact` |
| `2` | `Stage 2: Entity & Local Relation Discovery` | `entity_discovery` | `phase2` | `EntityMentionArtifact`, `LinkedEntityArtifact`, `LocalRelationArtifact` |
| `3` | `Stage 3: Global Relation Extraction` | `global_relations` | `phase3` | `GlobalRelationArtifact` |
| `4` | `Stage 4: Latent Entity Consolidation` | `entity_consolidation` | `phase3b` | `CanonicalizationArtifact` |
| `5` | `Stage 5: Entity & Sense Maturation` | `entity_maturation` | `phase4_maturation`, `4m` | Matured `LinkedEntityArtifact` |
| `6` | `Stage 6: Argument Hypergraph Mining` | `argument_mining` | `phase4`, `4b` | `TheoryAtomArtifact`, `TheoryRelationArtifact` |
| `7` | `Stage 7: Cross-Document Argument Fusion` | `cross_doc_fusion` | `phase5` | `FusionDecisionArtifact` |
| `8` | `Stage 8: TheoryNet Equilibrium & Projection` | `theorynet_equilibrium` | `phase6` | Converged `TheoryAtomArtifact` / `TheoryRelationArtifact` |

- Align `PhaseRunner.phase_key` (or `stage_key`) and `WorkflowNode.phase_key` on these canonical keys (`[NO LEGACY]`), updating `ManifestTracker`, `PhaseExecutor`, and `RunManifest.phase_config_fingerprints`.

### 2.2 Stage-Key Resumption API (`run_from_stage`)
- Replace ordinal-based [`Pipeline.run_from_phase(phase_number: int)`](../../../packages/episteme-pipeline/episteme_pipeline/pipeline.py#L301) and `ArtifactExecutionEngine.run_from_phase` with **`run_from_stage(stage_key: str, input: PipelineInput | None = None, ...)`** (`[NO LEGACY]`).
- Replace `from_phase: int | None` on [`Pipeline.resume_from_run`](../../../packages/episteme-pipeline/episteme_pipeline/pipeline.py#L334) with **`from_stage: str | None = None`**.
- Validate `stage_key` against `WorkflowDAG` node keys and raise a descriptive `ValueError` listing available canonical keys on unknown input.

### 2.3 Disjoint Protocol Namespace Ownership
Eliminate module-name collisions between `episteme-contracts` and `episteme-pipeline`:
- **`episteme_contracts.protocols`:**
  - `models.py`: Pure model/scorer protocols (`EmbeddingModel`, `CrossEncoder`, `RelationReranker`, replacing `extractors.py` in `episteme-contracts`).
  - `query.py`: Canonical read-only query ports (`GraphHandle`, `GraphReader`, `TheorySubgraphQuery`).
  - `decision.py`, `quality_gate.py`, `phase.py`: Calibrated decision, quality gate, and `PipelineInput` contracts (plus upcoming Suite 12 verification/world-model ports).
- **`episteme_pipeline.protocols`:**
  - `extraction_strategies.py` (renamed from colliding `extractors.py`): Runtime-internal extraction/linking strategies (`NERExtractor`, `EntityLinker`, `GlobalRelationExtractor`, `ensure_embedding_model`).
  - `graph_store.py`: Strictly write/checkpoint ports (`GraphWriter`, `ProjectionGraph`, `PhaseCheckpointStore`), importing `GraphReader` from `episteme_contracts.protocols.query` without re-export confusion.
  - `post_forward.py`, `refinement.py`, `phase_runner.py`, `argument_mining.py`, `entity_maturation.py`, `fusion.py`, `graph_projection.py`, `memory.py`, `prompts.py`, `tracing.py`.

---

## 3. Acceptance Criteria

- [x] All 8 forward stages expose sequential `Stage 1`–`Stage 8` labels and canonical machine `stage_key`s (`ingestion` .. `theorynet_equilibrium`) across `WorkflowDAG`, `PhaseRunner`, `RunPhaseRecord`, and `zensical.toml`.
- [x] `Pipeline.run_from_phase` is replaced by `Pipeline.run_from_stage(stage_key: str, ...)` and `Pipeline.resume_from_run(..., from_stage: str | None = None)` (`[NO LEGACY]`), validated against `WorkflowDAG` keys.
- [x] Zero colliding `protocols/*.py` module names exist between `episteme_contracts` and `episteme_pipeline` (`episteme_contracts.protocols.models` vs. `episteme_pipeline.protocols.extraction_strategies`), and stale `Pipeline.for_task` docstring references in `protocols/` are removed.
- [x] All workspace tests, Ruff checks, and architecture boundary tests pass via `rtk uv run pytest` and `rtk uv run ruff check .`.
