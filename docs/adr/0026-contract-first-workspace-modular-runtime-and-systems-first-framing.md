# ADR-0026: Contract-First Workspace Dependency Inversion, Decomposed Runtime & Systems-First Documentation Framing

- **Status:** Accepted
- **Date:** 2026-11-30
- **Extends:** [ADR-0008](0008-diataxis-documentation-framework.md) (Diátaxis Documentation), [ADR-0017](0017-explicit-batch-contracts-and-bulk-io.md) (Artifact-Native Execution), [ADR-0018](0018-decision-engine-architecture-and-contracts.md) (Decision Engine), [ADR-0021](0021-incremental-corpus-evolution-and-persistent-hitl-constraint-ledger.md) (Incremental Corpus & Curation Ledgers), [ADR-0024](0024-closed-loop-hermeneutic-refinement.md) (Closed-Loop Refinement)

---

## Context

As Episteme evolved from a single-engine extraction pipeline into a multi-package platform (`episteme-pipeline`, `epistemetrics`, `episteme-studio`, plus opt-in neuro-symbolic verification and world-model plugins), four structural issues emerged:

1. **Monolithic Package & Inverted Dependencies:** `packages/episteme-pipeline/pyproject.toml` paired pure Pydantic contracts and narrow `Protocol` ports alongside 25+ heavyweight ML, graph-DB, and LLM libraries (`neo4j`, `mteb`, `ogb`, `sentence-transformers`, `langfuse`, and `llama-index-*`), while `CandidatePair.key` imported `stable_fingerprint` upward from `runs/fingerprints.py`.
2. **2,291-Line Orchestrator & Hardcoded Stage Paths:** `ArtifactExecutionEngine` combined manifest tracking, parent-chain hydration, forward DAG phase execution, Neo4j projection, and a 230-line `_run_refinement_stage()` special case.
3. **23-Parameter Composition Root & Slotted Dataclass Blindspot:** `Pipeline.for_task` accepted 23 keyword arguments, `build_standalone_refinement` scraped phases reflectively, and `find_components()` silently returned `{}` on `@dataclass(slots=True)` objects because `vars(root)` raised `TypeError`.
4. **Documentation Drift & Epistemology-First Gatekeeping:** Duplicate landing pages (`docs/index.md` vs. `docs/overview.md`), stale phase/ADR/Python counts, broken `../paper/index.md` links, and philosophical terminology placed ahead of core language-engineering and distributed-systems mechanics.

---

## Decision

We adopt **four platform-wide architectural standards** (with direct `[NO LEGACY]` cutover):

### 1. Contract-First Workspace Dependency Inversion (`packages/episteme-contracts/`)
- Extract pure Pydantic v2 contracts, `SchemaConfig`, `Fingerprintable`, `NonFingerprintable` / `FingerprintExcluded`, `stable_fingerprint`, dataclass-safe `find_components()`, `EpistemicCurationLedger`, `FormalSignatureLedger`, and narrow `Protocol` ports (`TheorySubgraphQuery`, `DecisionEngine`, `ModalStrengthResolver`, `EpistemicQualityGate`, `EmbeddingModel`, `CrossEncoder`, `RelationReranker`, `GraphReader`, `PipelineInput`) into standalone **`packages/episteme-contracts/`** depending solely on `pydantic>=2.0` and Python stdlib.
- Align all workspace packages on `requires-python = ">=3.13"` and enforce import boundaries and zero-`getattr` dispatch via AST fitness tests (`tests/architecture/`).

### 2. Five-Service `ArtifactExecutionEngine` Decomposition & Generic `PostForwardStage`
- Decompose `ArtifactExecutionEngine` into a thin facade coordinating five single-responsibility services: **`ManifestTracker`**, **`RunHydrationService`**, **`PhaseExecutor`**, **`ProjectionCoordinator`**, and **`PostForwardRunner`**.
- Replace hardcoded `_run_refinement_stage()` logic with the uniform **`PostForwardStage`** protocol (`stage_key`, `is_enabled(config)`, `run(collection, context)`) tracked in `RunManifest.post_forward_lineage_fingerprints: dict[str, str]`, incorporating matching `extensions.<stage_key>` fingerprints while ignoring `NonFingerprintable` write-only sinks.

### 3. Typed Port Bundles & `PipelineBuilder` Composition Root
- Replace 23-parameter `Pipeline.for_task` signatures with cohesive frozen port-bundle dataclasses (`ModelPorts`, `ExtractionPorts`, `ArgumentMiningPorts`, `DecisionPorts`, `RefinementPorts`, `StoragePorts`) composed via **`PipelineBuilder`** and `PipelineFactory.from_bundles(...)`.
- Extend `find_components()` to inspect `dataclasses.fields()` via safe descriptor lookup so slotted/frozen bundles never lose component fingerprints.

### 4. Two-Tier "Systems-First Core, Epistemology-Scoped Domain" Documentation & Naming Policy
- **Tier 1 (Language-Engineering & Systems Core):** Root `README.md`, `docs/index.md`, `docs/architecture/`, `getting_started/`, `workflow/`, and `reference/` frame Episteme in standard NLP, hypergraph, and content-addressed DAG runtime terms.
- **Tier 2 (Epistemological & Mathematical Specialty Pillar):** `docs/concepts/`, `docs/research/`, `packages/epistemetrics/`, and Layer-3 `TheoryNet` semantics preserve full formal philosophy-of-science nomenclature (*Sneed/Balzer Theory-Nets, D-QBAF stability proofs, Schurz/Lakatos/Thagard metrics*), bridged explicitly via a **Systems ↔ Epistemology Rosetta Stone**.

---

## Consequences

- **Clean Downward Dependency DAG:** `episteme-studio`, `epistemetrics` adapters, and opt-in symbolic/world-model plugins depend solely on lightweight `episteme-contracts` unless executing full pipelines.
- **Extensible Runtime:** New post-forward verification or operationalization stages attach as `PostForwardStage` plugins with automatic lineage hashing, caching, and projection.
- **Automated Architectural Governance:** `tests/architecture/test_package_boundaries.py` and `test_no_getattr_dispatch.py` enforce contract purity and zero-`getattr` policy continuously in CI.
