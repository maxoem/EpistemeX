# Execution Plan: Core Platform Refactoring & Systems-First Documentation (`WP-1` – `WP-12`)

- **Governing Index:** [Suite Index](index.md)
- **Governing ADR:** [ADR-0026 Proposal](ADR-0026-PROPOSAL-contract-first-workspace-modular-runtime-and-systems-first-framing.md)
- **Component & Module Interactivity:** [COMPONENT-INTERACTIVITY.md](COMPONENT-INTERACTIVITY.md)
- **Downstream Consumers:** [Suite 14 (`ISSUE-121`)](../../14-monorepo-cicd-and-governance/ISSUE-121-monorepo-cicd-hardening-and-plugin-isolation.md) \| [Suite 12 Execution Plan](../../12-neuro-symbolic-world-models-and-lean/EXECUTION-PLAN.md)
- **Policy:** Direct cutover with zero backward-compatibility shims (`AGENTS.md` §2 `[NO LEGACY]`)

---

## 1. Execution Critical Path & Parallel Workstreams

Suite 13 executes in two waves:
- **Wave 1 (`WP-1`–`WP-6`, `Implemented`):** Extracted `episteme-contracts`, split `ArtifactExecutionEngine` into 5 services + `PostForwardStage`, introduced `PipelineBuilder` port bundles, aligned `requires-python >= 3.13`, and restructured `README.md` / `zensical.toml`.
- **Wave 2 (`WP-7`–`WP-12`, `Implemented` — Follow-Up Hardening & Architecture Docs Overhaul):** Resolves the structural debts exposed during post-Wave-1 review (`ISSUE-122`–`ISSUE-126`) **before** locking in [`ISSUE-121`](../../14-monorepo-cicd-and-governance/ISSUE-121-monorepo-cicd-hardening-and-plugin-isolation.md)'s strict CI gates and starting Suite 12 implementation (`ISSUE-111`–`ISSUE-115`).

### Wave 2 Execution Order & Sequencing Rationale

1. **Step 1 (Parallel Foundation — `WP-7` & `WP-8`):**
   - **`WP-7` ([`ISSUE-122`](ISSUE-122-slim-pipeline-extras-run-contracts-and-studio-decoupling.md)):** Relocate pure `RunManifest`/`ArtifactEnvelope`/`BaseEvent` schemas into `episteme-contracts`, partition `episteme-pipeline` optional extras, standardize `episteme-pipeline` onto `src/` layout, decouple `episteme-studio` read plane (`[worker]` extra), and add `epistemetrics[contracts]`. *Must land before `WP-9`/`WP-10` to avoid double path churn when moving to `src/`, and immediately unblocks `ISSUE-121`'s Docker/leaf-venv CI and Suite 12 `ISSUE-112`.*
   - **`WP-8` ([`ISSUE-123`](ISSUE-123-self-contained-post-forward-lineage-and-extension-consolidation.md)):** Fix `PostForwardRunner` silent cache-miss bug via self-contained `PostForwardStage.config_fingerprint` + `find_components(stage)`, and collapse `extra_phases`/`post_processors`/`post_forward_stages` onto `PipelineBuilder.with_dag_stages` / `with_post_forward_stages`. *Immediately unblocks Suite 12 `Phase 1C` (`ISSUE-111` / `ISSUE-115`) shared `VerificationPorts` caching.*
2. **Step 2 (Sequential Stage, Protocol & Constructor Hygiene — `WP-9` $\to$ `WP-10`):**
   - **`WP-9` ([`ISSUE-124`](ISSUE-124-canonical-stage-keys-renumbering-and-protocol-consolidation.md)):** Unify canonical `Stage 1`–`Stage 8` keys, replace `run_from_phase(int)` with `run_from_stage(stage_key)`, and eliminate colliding `protocols/` module names between `contracts` and `pipeline`. *Depends on `WP-7` (`src/` layout) and `WP-8` (`PipelineBuilder` consolidation).*
   - **`WP-10` ([`ISSUE-125`](ISSUE-125-phase-constructor-hygiene-and-workspace-zero-getattr-enforcement.md)):** Remove dead `graph_store` / unused `Phase1Runner.llm` constructor parameters and expand `test_no_getattr_dispatch.py` across all 4 workspace `src/` trees. *Depends on `WP-9` so runner `__init__` signatures and protocol imports settle once.*
3. **Step 3 (Architecture Docs Overhaul & Strict Cutover — `WP-11` $\to$ `WP-12` $\to$ `ISSUE-121` & Suite 12):**
   - **`WP-11` ([`ISSUE-126`](ISSUE-126-architecture-docs-c4-overhaul-diagram-accuracy-and-deduplication.md)):** Execute the C4 overhaul of `docs/architecture/` (`overview.md`, `pipeline_architecture.md`, `artifact_run_model.md`, `invalidation_and_resume.md`, `conformal_prediction.md`, `constrained_decoding.md`, `runtime_analysis.md`, `event-system.md`, `design_patterns_and_standards.md`; delete `cross_cutting_concerns.md`). *Runs after `WP-7`–`WP-10` so every documented `src/` path, `PipelineBuilder` hook, `PostForwardStage` method, and `Stage 1`–`Stage 8` name matches the final code.*
   - **`WP-12` (Wave-2 Parity Gate):** Run `rtk uv run pytest`, `rtk uv run ruff check .`, and `rtk uv run zensical build --strict`, then hand off cleanly to [`ISSUE-121`](../../14-monorepo-cicd-and-governance/ISSUE-121-monorepo-cicd-hardening-and-plugin-isolation.md) PR CI gates and Suite 12 `Phase 1C` (`ISSUE-111`).

```mermaid
flowchart TD
    W1["Wave 1 (WP-1..WP-6): Implemented"] --> WP7["WP-7 (ISSUE-122): Contracts Run/Event Schemas, Extras, src/ Layout & Studio Split"]
    W1 --> WP8["WP-8 (ISSUE-123): Self-Contained PostForwardStage Lineage & Builder Consolidation"]
    WP7 --> WP9["WP-9 (ISSUE-124): Canonical Stage 1-8 Keys, run_from_stage & Protocol Split"]
    WP8 --> WP9
    WP9 --> WP10["WP-10 (ISSUE-125): Phase Constructor Hygiene & Workspace Zero-getattr Guard"]
    WP10 --> WP11["WP-11 (ISSUE-126): docs/architecture/ C4 Overhaul, Diagrams & Deduplication"]
    WP11 --> WP12["WP-12: Wave-2 Parity Gate (pytest + ruff + zensical --strict)"]
    WP12 --> I121["Suite 14 (ISSUE-121): Leaf-Isolation & PR Strict-Docs CI Gates"]
    WP12 --> S12C["Suite 12 Phase 1C (ISSUE-111..ISSUE-115): Neuro-Symbolic Verification & World Models"]
```

---

## 2. Work Package Specifications

### `WP-1` — Extract `packages/episteme-contracts/` ([ISSUE-116](ISSUE-116-extract-episteme-contracts-and-workspace-dependency-inversion.md))
- **Goal:** Establish the zero-heavy-dependency foundation at the bottom of the workspace DAG.
- **Concrete Code Moves:**
  1. Scaffold `packages/episteme-contracts/pyproject.toml` (`requires-python = ">=3.13"`, `dependencies = ["pydantic>=2.0"]`) using `src/episteme_contracts/` layout and register in root [`pyproject.toml`](../../../pyproject.toml).
  2. Move pure modules into `episteme_contracts/`:
     - `fingerprint.py`: `Fingerprintable`, `is_component`, `find_components`, and `stable_fingerprint` (eliminating `CandidatePair.key`'s upward import in [`domain.py#L1037`](../../../packages/episteme-pipeline/episteme_pipeline/contracts/domain.py#L1037)).
     - `schema.py`: `SchemaConfig`, `DEFAULT_SCHEMA`, taxonomy enums (`COMPONENT_PARTITIONS`, `EPISTEMIC_STATUSES`, `ScopeType`, `IntensionalMode`).
     - `domain.py`: `L1Document`, `L1Chunk`, `L2Entity`, `L2Triple`, `EntityConception`, `TheoryAtom`, `TheoryRelation`, `TheoryNet`, `EpistemicDeficit`, `EpistemicDeficitKind`, `RefinementDelta`, `CandidatePair`, `Measurement`, `TenabilityResult`, `SubGraph`, `SearchResult`.
     - `curation.py`: `RelationOverride`, `EpistemicCurationLedger` (split cleanly out of [`phase_contracts.py`](../../../packages/episteme-pipeline/episteme_pipeline/contracts/phase_contracts.py#L105)).
     - `protocols/`: pure read-only ports (`PhaseRunner`, `DecisionEngine`, `ModalStrengthResolver`, `EpistemicQualityGate`, `TheorySubgraphQuery`) free of `artifacts/execution.py` imports.
  3. Update imports across `episteme-pipeline` and `episteme-studio` directly—leaving **no** compatibility aliases or circular re-exports.
- **Verification Gate:** `python -c "import episteme_contracts"` passes in a fresh venv with only `pydantic`; `rtk uv run pytest` passes across all existing suites.

---

### `WP-2` — Decompose `ArtifactExecutionEngine` & Add `PostForwardStage` ([ISSUE-117](ISSUE-117-execution-engine-decomposition-and-post-forward-stage-port.md))
- **Goal:** Split the 2,291-line [`execution_engine.py`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/execution_engine.py) into five single-responsibility modules and remove `_run_refinement_stage()` special-casing.
- **Concrete Deliverables:**
  1. Create cohesive services under `packages/episteme-pipeline/episteme_pipeline/runtime/`:
     - `manifest_tracker.py` (`ManifestTracker`): manifest construction, config/method/ledger lineage hashes, reuse invalidation decisions, `RunReport` assembly.
     - `hydration_service.py` (`RunHydrationService`): parent-run chain walking, deterministic envelope deduplication, phase-input collection hydration.
     - `phase_executor.py` (`PhaseExecutor`): topological `WorkflowDAG` traversal, inter-phase quality gates, checkpoint clearing, scoped lifecycle telemetry.
     - `projection_coordinator.py` (`ProjectionCoordinator`): `ArtifactCollection.latest_by_identity` resolution and batched `ArtifactGraphProjector` writes.
     - `post_forward_runner.py` (`PostForwardRunner`): generic loop executing any ordered sequence of `PostForwardStage` implementations.
  2. Replace `RunManifest.refinement_lineage_fingerprint` with `RunManifest.post_forward_lineage_fingerprints: dict[str, str]`.
  3. Wrap `ClosedLoopRefinementCoordinator` as `ClosedLoopRefinementStage` implementing `PostForwardStage` (`stage_key = "refinement"`).
  4. Reduce `ArtifactExecutionEngine` to a slim facade delegating cleanly to the five services.
- **Verification Gate:** Byte-for-byte parity on existing DAG reuse, `run_from_phase`, `resume_from_run`, `diff_artifacts`, and closed-loop refinement integration tests.

---

### `WP-3` — `PipelineBuilder` Typed Port Bundles & Dataclass-Safe Discovery ([ISSUE-118](ISSUE-118-pipeline-builder-typed-port-bundles-and-component-discovery.md))
- **Goal:** Eliminate the 23-argument [`Pipeline.for_task`](../../../packages/episteme-pipeline/episteme_pipeline/pipeline.py#L239-L264) signature and reflective scraping in [`build_standalone_refinement`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/pipeline_factory.py#L353-L384).
- **Concrete Deliverables:**
  1. Update `find_components()` in `episteme_contracts/fingerprint.py` to support `dataclasses.is_dataclass(root)` + `dataclasses.fields(root)` so `@dataclass(slots=True)` objects never fall through `vars(root)` with `TypeError` and return `{}`.
  2. Define frozen port bundles (`ModelPorts`, `ExtractionPorts`, `ArgumentMiningPorts`, `DecisionPorts`, `RefinementPorts`, `StoragePorts`, plus extension hook for `VerificationPorts`).
  3. Implement `PipelineBuilder` and `PipelineFactory.from_bundles(...)`; migrate all `episteme-pipeline` tests, examples, and `episteme-studio` callers off the 23-kwarg signature.
- **Verification Gate:** Zero occurrences of `find_components()` returning `{}` on slotted dataclasses; full test suite passes.

---

### `WP-4` — Monorepo `uv` Packaging Hygiene & Boundary Fitness Tests ([ISSUE-119](ISSUE-119-monorepo-uv-packaging-hygiene-and-plugin-isolation.md))
- **Goal:** Lock down workspace packaging consistency and enforce clean hexagonal boundaries automatically in CI.
- **Concrete Deliverables:**
  1. Unify `requires-python = ">=3.13"` across root [`pyproject.toml`](../../../pyproject.toml), [`epistemetrics/pyproject.toml`](../../../packages/epistemetrics/pyproject.toml#L13), and [`episteme-studio/pyproject.toml`](../../../packages/episteme-studio/pyproject.toml#L10).
  2. Ensure optional/future packages (`episteme-formal`, `episteme-worldmodel`) are workspace members omitted from mandatory root `dependencies` and configured with explicit extras (`[formal]`, `worldmodel[train]`).
  3. Audit `episteme-studio` read endpoints to import pure response/domain models from `episteme_contracts` directly rather than pulling runtime classes where unnecessary.
  4. Add workspace architecture fitness tests:
     - `test_package_boundaries.py` (AST verification ensuring `episteme_contracts` never imports `episteme_pipeline` / DB / ML libs, and `episteme_pipeline` contains zero imports from `episteme_formal` or `episteme_worldmodel`),
     - `test_no_getattr_dispatch.py` (guarding `AGENTS.md` §2 zero-`getattr` policy across new/refactored modules).
- **Verification Gate:** `rtk uv run pytest` passes offline in default dev environment; AST architecture tests enforce zero regressions.

---

### `WP-5` — Systems-First `README.md`, Docs & Naming Restructuring ([ISSUE-120](ISSUE-120-documentation-and-readme-systems-first-restructuring.md))
- **Goal:** Re-anchor Episteme's public identity and onboarding documentation on **Language & Graph Engineering**, fix factual drift, and quarantine deep philosophy of science cleanly into Tier-2 conceptual/evaluation pillars.
- **Concrete Deliverables:**
  1. **Consolidate Home Pages:** Merge [`docs/index.md`](../../../docs/index.md) and [`docs/overview.md`](../../../docs/overview.md) into a single canonical home page referenced by [`zensical.toml`](../../../zensical.toml#L24), eliminating stale counts ("5-phase", "18 ADRs", `>=3.12`) and dead `../paper/index.md` links.
  2. **Rewrite [`README.md`](../../../README.md):** Lead with the 8-stage + post-forward **Language-to-Argument-Graph Engine** architecture, updated package matrix (`episteme-contracts`, `episteme-pipeline`, `epistemetrics`, `episteme-studio`, plus opt-in plugins), `PipelineBuilder` snippet, and a concise **Systems $\leftrightarrow$ Epistemology Rosetta Stone** showing why Episteme's Theory-Graph abstraction beats flat RAG/KGs.
  3. **Restructure [`zensical.toml`](../../../zensical.toml):** Reorganize navigation into 5 crisp pillars (`Getting Started`, `Language & Pipeline Engineering`, `Packages & API Reference`, `Architecture & ADRs`, `Theory & Epistemetrics Research`), adding package-scoped reference indexes (`contracts`, `pipeline`, `epistemetrics`, `studio`).
  4. **Update Runtime Docstrings & Guides:** Reframe core runtime docs ([`docs/architecture/overview.md`](../../../docs/architecture/overview.md)) around CS/systems primitives while preserving exact Layer-3 mathematical/epistemic terminology in `docs/concepts/` and `epistemetrics`.
- **Verification Gate:** `rtk uv run zensical build` builds cleanly with zero broken internal links; all phase/package/ADR counts verified against disk.

---

### `WP-6` — Parity Sign-Off & Cutover Validation
- **Execution Command:** Run full workspace pytest + Ruff + Zensical build + AST boundary suite:
  ```bash
  rtk uv run pytest
  rtk uv run ruff check .
  rtk uv run zensical build --strict
  ```
- **Exit Criteria:** Zero test failures, zero Ruff warnings, clean Zensical docs build, and green downstream readiness for Suite 12 `Phase 1C` / `Phase 2` / `Phase 3B`. *(Completed in Wave 1.)*

---

### `WP-7` — Slim `episteme-pipeline` Extras, Relocate Run/Artifact/Event Contracts & Decouple `episteme-studio` ([ISSUE-122](ISSUE-122-slim-pipeline-extras-run-contracts-and-studio-decoupling.md))
- **Goal:** Eliminate dependency bloat in `episteme-pipeline`, truly decouple `episteme-studio`'s read plane onto `episteme-contracts`, add the canonical `epistemetrics[contracts]` bridge, and standardize `episteme-pipeline` on `src/` layout.
- **Concrete Deliverables:**
  1. Move pure `RunManifest`/`RunPhaseRecord`/`RunReport`, `ArtifactKind`/`ArtifactProvenance`/`ArtifactEnvelope`, and `BaseEvent`/domain event payload schemas into `episteme_contracts/{runs,artifacts,events}.py`.
  2. Partition `neo4j`, `langfuse`, `sentence-transformers`, and `mteb`/`ogb`/`pyvis`/`ipykernel` into optional extras in `packages/episteme-pipeline/pyproject.toml` (with `[full]` for full dev/CI parity).
  3. Update `episteme-studio` read endpoints & `event_mapper.py` to import `episteme_contracts` directly; move `episteme-pipeline` to `episteme-studio[worker]`, guarded by `test_package_boundaries.py`.
  4. Add `epistemetrics[contracts]` (`adapters/contracts.py`) while keeping core `epistemetrics` workspace-sibling-free (`ISSUE-121` leaf-isolation compatibility).
  5. Move `packages/episteme-pipeline/episteme_pipeline/` to `packages/episteme-pipeline/src/episteme_pipeline/` and update `pyproject.toml`, `zensical.toml`, and `Dockerfile`.
- **Verification Gate:** `rtk uv run pytest` passes; AST boundary tests confirm `episteme-contracts` purity and `episteme-studio` read-plane isolation.

---

### `WP-8` — Self-Contained `PostForwardStage` Lineage & Post-Core Extension Consolidation ([ISSUE-123](ISSUE-123-self-contained-post-forward-lineage-and-extension-consolidation.md))
- **Goal:** Prevent silent cache-invalidation misses across shared extension bundles and collapse overlapping post-core extension mechanisms.
- **Concrete Deliverables:**
  1. Add `config_fingerprint(self, config: PipelineConfig) -> str | None` to `PostForwardStage`.
  2. Update `PostForwardRunner.compute_stage_lineage_fingerprint()` to compute hashes from `stage.fingerprint()` + `find_components(stage)` + `stage.config_fingerprint(config)` instead of scraping `manifest.method_fingerprints` by string prefix.
  3. Remove `extra_phases`, `post_processors`, and `post_forward_stages` from `RefinementPorts` (`[NO LEGACY]`) and introduce `PipelineBuilder.with_dag_stages(...)` and `PipelineBuilder.with_post_forward_stages(...)`.
- **Verification Gate:** Regression test proves two `PostForwardStage`s sharing one frozen `@dataclass(slots=True)` extension bundle both invalidate on nested `Fingerprintable` edits while ignoring non-`Fingerprintable` sinks.

---

### `WP-9` — Canonical `Stage 1`–`Stage 8` Keys, `run_from_stage()` & Protocol Namespace Consolidation ([ISSUE-124](ISSUE-124-canonical-stage-keys-renumbering-and-protocol-consolidation.md))
- **Goal:** Eliminate the `run_from_phase(4)` off-by-one trap and colliding `protocols/` filenames across packages.
- **Concrete Deliverables:**
  1. Standardize `Stage 1`–`Stage 8` ordinals and canonical `stage_key`s (`ingestion` .. `theorynet_equilibrium`) across `WorkflowDAG`, `PhaseRunner`, `RunPhaseRecord`, and `zensical.toml`.
  2. Replace `Pipeline.run_from_phase(int)` and `from_phase: int` with `Pipeline.run_from_stage(stage_key: str, ...)` and `from_stage: str | None = None` (`[NO LEGACY]`).
  3. Rename colliding `protocols/extractors.py` modules (`episteme_contracts.protocols.models` vs. `episteme_pipeline.protocols.extraction_strategies`) and keep `GraphReader` solely in `episteme_contracts.protocols.query`.
- **Verification Gate:** `rtk uv run pytest` passes with explicit coverage of `run_from_stage()` validation errors and stage-key reuse.

---

### `WP-10` — Phase Constructor Hygiene & Workspace-Wide Zero-`getattr` Enforcement ([ISSUE-125](ISSUE-125-phase-constructor-hygiene-and-workspace-zero-getattr-enforcement.md))
- **Goal:** Eliminate unused constructor dependencies polluting fingerprints and enforce `AGENTS.md` §2 zero-`getattr` across all 4 workspace `src/` trees.
- **Concrete Deliverables:**
  1. Remove dead `graph_store` parameters on phase runners; standardize on `checkpoint_store: PhaseCheckpointStore | None` where checkpointing is used; pass `llm=None` to Stage 1 when LLM-assisted ingestion is disabled.
  2. Replace `getattr`/`hasattr` dispatch in `llm/structured.py` and phase/sibling modules with typed union narrowing / protocols.
  3. Expand `tests/architecture/test_no_getattr_dispatch.py` to scan all `.py` modules under `packages/*/src/`.
- **Verification Gate:** `rtk uv run pytest tests/architecture` and full `rtk uv run pytest` pass cleanly.

---

### `WP-11` — `docs/architecture/` C4 Overhaul, Diagram Accuracy & Deduplication ([ISSUE-126](ISSUE-126-architecture-docs-c4-overhaul-diagram-accuracy-and-deduplication.md))
- **Goal:** Synchronize every document and Mermaid diagram in `docs/architecture/` with Suite 13 Wave 1 + Wave 2 and structure them as a clean 8-document C4 progression for architects and researchers.
- **Concrete Deliverables:**
  1. Register `conformal_prediction.md` in `zensical.toml` and repair its stale protocol/method links.
  2. Promote workspace DAG, hexagonal port wiring, and runtime `sequenceDiagram` into `overview.md`; remove false `PhaseFlow <--> Neo4j` and `Neo4j Processing Graph` claims.
  3. Update `pipeline_architecture.md`, `artifact_run_model.md`, `invalidation_and_resume.md`, and `runtime_analysis.md` to canonical `Stage 1`–`Stage 8`, 5-service runtime, `run_from_stage`, `episteme-contracts` schemas, and non-redundant single-owner sections (replacing emoji God Diagrams).
  4. Rewrite `constrained_decoding.md` around `llm/structured.py`; fold `cross_cutting_concerns.md` into `event-system.md` / `design_patterns_and_standards.md` and delete `cross_cutting_concerns.md`; strip historical PR bug post-mortems from `design_patterns_and_standards.md`.
- **Verification Gate:** `rtk uv run zensical build --strict` exits 0 with zero warnings or broken links. *(Completed in Wave 2.)*

---

### `WP-12` — Wave-2 Parity Gate & Hand-Off to `ISSUE-121` / Suite 12
- **Execution Command:**
  ```bash
  rtk uv run pytest
  rtk uv run ruff check .
  rtk uv run zensical build --strict
  ```
- **Exit Criteria:** All workspace unit/integration/AST-fitness tests pass, Ruff is clean, strict Zensical docs build passes, and the repository is ready for [`ISSUE-121`](../../14-monorepo-cicd-and-governance/ISSUE-121-monorepo-cicd-hardening-and-plugin-isolation.md) CI hardening and Suite 12 (`ISSUE-111`–`ISSUE-115`). *(Completed in Wave 2.)*

---

## 3. Codebase Pitfalls & Verification Matrix

| Audit Finding | Location | Guardrail During Execution |
| :--- | :--- | :--- |
| **`CandidatePair.key` upward import** | [`domain.py#L1037`](../../../packages/episteme-pipeline/episteme_pipeline/contracts/domain.py#L1037) | Relocate `stable_fingerprint` first inside `WP-1` before extracting `domain.py`. |
| **`find_components()` fails on slotted dataclasses** | [`fingerprint.py#L120-L125`](../../../packages/episteme-pipeline/episteme_pipeline/protocols/fingerprint.py#L120-L125) | Patch `find_components()` for `dataclasses.fields()` *before* switching `PipelineFactory` to port-bundle dataclasses in `WP-3`. |
| **Refinement protocol imports runtime artifacts** | [`refinement.py#L16-L23`](../../../packages/episteme-pipeline/episteme_pipeline/protocols/refinement.py#L16-L23) | Keep `ArtifactCollection` / `ArtifactExecutionContext` out of `episteme-contracts`; expose narrow read-only query protocols instead. |
| **Docs refer to `../paper/index.md` & wrong phase counts** | [`docs/overview.md#L59`](../../../docs/overview.md#L59), [`README.md#L92`](../../../README.md#L92) | Remove dead links and verify phase/ADR counts dynamically before running `zensical build`. |
| **`PostForwardRunner` prefix scraping misses shared `extensions.verification.*`** | [`post_forward_runner.py#L119-L131`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/post_forward_runner.py#L119-L131) | Replace prefix filtering with `stage.fingerprint()` + `find_components(stage)` + `stage.config_fingerprint(config)` in `WP-8` (`ISSUE-123`). |
| **`run_from_phase(4)` executes Phase 3b instead of Entity Maturation / Argument Mining** | [`pipeline.py#L301`](../../../packages/episteme-pipeline/episteme_pipeline/pipeline.py#L301), [`workflow_dag.py#L52`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/workflow_dag.py#L52) | Standardize canonical `Stage 1`–`Stage 8` keys and replace integer ordinals with `run_from_stage(stage_key)` in `WP-9` (`ISSUE-124`). |
| **`epistemetrics` core dependency on `episteme-contracts` breaks `ISSUE-121` leaf isolation** | [`epistemetrics/pyproject.toml`](../../../packages/epistemetrics/pyproject.toml), [`ISSUE-121`](../../14-monorepo-cicd-and-governance/ISSUE-121-monorepo-cicd-hardening-and-plugin-isolation.md) | Keep `episteme-contracts` strictly inside `[project.optional-dependencies] contracts = [...]` on `epistemetrics` in `WP-7` (`ISSUE-122`). |
