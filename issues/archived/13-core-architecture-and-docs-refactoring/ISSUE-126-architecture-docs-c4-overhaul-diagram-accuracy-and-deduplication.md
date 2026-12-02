# [ISSUE-126] `docs/architecture/` C4 Overhaul, Diagram Accuracy, `conformal_prediction.md` Wiring & Cross-File Deduplication

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-126` |
| **Domain / Category** | `13-Core Architecture & Docs Refactoring` (Wave 2 — Technical Architecture Documentation & C4 Restructuring) |
| **Target Paths** | [`docs/architecture/`](../../../docs/architecture/overview.md), [`zensical.toml`](../../../zensical.toml) |
| **Priority** | **High** (Synchronizes Architecture Docs with Suite 13 Wave 1 & Wave 2 Codebase and Prepares for Suite 12) |
| **Status** | `Implemented` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Prerequisites** | [ISSUE-120](ISSUE-120-documentation-and-readme-systems-first-restructuring.md) (`Implemented`), [ISSUE-122](ISSUE-122-slim-pipeline-extras-run-contracts-and-studio-decoupling.md), [ISSUE-123](ISSUE-123-self-contained-post-forward-lineage-and-extension-consolidation.md), [ISSUE-124](ISSUE-124-canonical-stage-keys-renumbering-and-protocol-consolidation.md), [ISSUE-125](ISSUE-125-phase-constructor-hygiene-and-workspace-zero-getattr-enforcement.md) |
| **Governing ADR & Plan** | [ADR-0026 Proposal](ADR-0026-PROPOSAL-contract-first-workspace-modular-runtime-and-systems-first-framing.md) \| [ADR-0008 (Diátaxis)](../../../docs/adr/0008-diataxis-documentation-framework.md) \| [Execution Plan (`WP-11`)](EXECUTION-PLAN.md) |

---

## 1. Audit of `docs/architecture/` Defects Observed on Disk

While [`ISSUE-120`](ISSUE-120-documentation-and-readme-systems-first-restructuring.md) updated `README.md`, `docs/index.md`, `zensical.toml`, and the top section of `docs/architecture/overview.md`, a deep audit of [`docs/architecture/`](../../../docs/architecture/overview.md) against Suite 13 and the actual codebase surfaced **four categories of systemic defects**:

### 1.1 Factual Deviations & Broken / Orphaned References

| File | Verified Defect on Disk | Ground-Truth State (Suite 13 Wave 1 + Wave 2) |
| :--- | :--- | :--- |
| [`conformal_prediction.md`](../../../docs/architecture/conformal_prediction.md) & [`zensical.toml#L84-L93`](../../../zensical.toml#L84-L93) | **Orphaned** from `zensical.toml` and unlinked across `docs/`. Contains dead links to `episteme_pipeline/protocols/decision.py` (`#L16`) and `episteme_pipeline/protocols/fingerprint.py` (`#L144`), and cites non-existent `PipelineExecutionEngine.choose_reuse_source()` (`#L147`). | Wire into `zensical.toml` under `System Design`; point links to `episteme_contracts` and `ManifestTracker.choose_reuse_source()`. |
| [`overview.md`](../../../docs/architecture/overview.md) | Claims `episteme_pipeline` has zero hard vendor deps (`#L13`), omits `epistemetrics`, `episteme-studio`, and Suite 12 opt-in plugin slots, and still describes a Neo4j "Dual-Graph Strategy (*Processing Graph* vs. *Projection Graph*)" (`#L106-L109`). | Align with `ISSUE-122` optional extras, 4-core + 2-opt-in workspace layout, and offline `JsonArtifactStore` + `FileSystemCheckpointStore` execution. |
| [`artifact_run_model.md`](../../../docs/architecture/artifact_run_model.md) | Core diagram (`#L30`) and prose (`#L254-L260`) attribute orchestration/hydration directly to monolithic `execution_engine.py` and `ArtifactExecutionEngine.hydrate_previous_collection()`. `RunManifest` field list (`#L65-L78`) **omits `post_forward_lineage_fingerprints`**. | Reflect the 5-service decomposition (`ManifestTracker`, `RunHydrationService`, `PhaseExecutor`, `ProjectionCoordinator`, `PostForwardRunner`), `episteme-contracts` schemas (`ISSUE-122`), and `post_forward_lineage_fingerprints`. |
| [`invalidation_and_resume.md`](../../../docs/architecture/invalidation_and_resume.md) | Attributes reuse & hydration to `ArtifactExecutionEngine.choose_reuse_source` / `hydrate_previous_collection` (`#L14-L31`, `#L194`); locates `EpistemicCurationLedger` in `episteme_pipeline/contracts/phase_contracts.py` (`#L291`) and fingerprints in `episteme_pipeline/runs/fingerprints.py` (`#L108`), omitting `episteme_contracts/fingerprint.py` and `FormalSignatureLedger`; documents `run_from_phase(int)`. | Update to `ManifestTracker`, `RunHydrationService`, `episteme_contracts/{fingerprint,curation,signatures}.py`, `PostForwardStage.config_fingerprint` (`ISSUE-123`), and `run_from_stage(stage_key)` (`ISSUE-124`). |
| [`pipeline_architecture.md`](../../../docs/architecture/pipeline_architecture.md) | Claims Episodic Working Memory uses `"Long-Term Memory Neo4j Disk"` (`#L17-L18`); lists **two** `Phase 4:` headings (`#L168`, `#L180`); claims protocols live in `episteme_pipeline/protocols/` (`#L334`); still exhibits Tier-2 epistemology-first framing (`Hermeneutic Refinement`, unbridged $\Phi_{\text{spec}} \circ \Phi_{\text{gen}}$). | Update to `Stage 1`–`Stage 8` (`ISSUE-124`), `ArtifactSubgraphReader`, `episteme_contracts.protocols`, `PipelineBuilder.with_dag_stages`/`with_post_forward_stages` (`ISSUE-123`), and Tier-1 Systems-First framing (`ISSUE-120`). |
| [`constrained_decoding.md`](../../../docs/architecture/constrained_decoding.md) | Describes `guidance`, `outlines`, `<schema_start>` trigger tokens, `per-entity-maturation` flags, and a `SchemaValidationFailed` Langfuse event (`#L49-L69`) that do not match [`llm/structured.py`](../../../packages/episteme-pipeline/episteme_pipeline/llm/structured.py). | Rewrite around actual `StructuredLLM`, `StructuredPromptBundle`, `BaseOutputDecodingStrategyHandler`, `StructuredDecodingStrategy`, and `DiskCachedStructuredLLM`. |

### 1.2 Inaccurate or Low-Signal Architectural Diagrams

- [`overview.md#L49-L80`](../../../docs/architecture/overview.md#L49-L80) mixes static `import` arrows with runtime data calls and an undirected `LLM --- L1` line while omitting `JsonArtifactStore`, `epistemetrics`, and `episteme-studio`.
- [`overview.md#L135-L153`](../../../docs/architecture/overview.md#L135-L153) draws **`PhaseFlow <--> Neo4j`** (architecturally false: phases never read or write `projection_graph`) and references a non-existent `uv run pipeline.py` CLI entrypoint.
- [`pipeline_architecture.md#L32-L106`](../../../docs/architecture/pipeline_architecture.md#L32-L106) is an overloaded 22-node emoji "God Diagram" that wrongly wires `WM -.-> P3` and omits `EpistemicQualityGate`s and `PostForwardRunner`; [`#L241-L252`](../../../docs/architecture/pipeline_architecture.md#L241-L252) embeds private module filenames (`_detector_analysis.py`, `_sub_detectors.py`) inside diagram nodes.

### 1.3 Cross-Document Redundancy & Genre Mixing

1. **3× Duplication of Hydration, Curation & Refinement Overlays:** `ArtifactHydrator` / `IncrementalRetentionScope`, `EpistemicCurationLedger`, and `latest_by_identity` pass overlays are explained three times across `pipeline_architecture.md` (`#L237-L272`), `artifact_run_model.md` (`#L173-L275`), and `invalidation_and_resume.md` (`#L236-L380`).
2. **2× Duplication of `contextvars` & Decorators:** [`cross_cutting_concerns.md`](../../../docs/architecture/cross_cutting_concerns.md) duplicates [`event-system.md`](../../../docs/architecture/event-system.md) (`contextvars`) and [`design_patterns_and_standards.md`](../../../docs/architecture/design_patterns_and_standards.md) (Decorators/Prompts), while `event-system.md` sits in Pillar 2 of `zensical.toml` and `cross_cutting_concerns.md` sits in Pillar 3.
3. **2× Duplication of Per-Stage NLP Walkthroughs & Config Dumps:** `pipeline_architecture.md` (`#L110-L234`, `#L254-L271`) duplicates `docs/workflow/` and `docs/reference/config.md` (12 raw hyperparameter defaults).
4. **Historical Bug Post-Mortems in Standards Docs:** `design_patterns_and_standards.md` repeatedly opens sections with historical refactoring war stories (*"Previously, every `PhaseRunner` manually re-implemented..."*, *"When `builders.py` wrote manual mappings..."*) instead of concise architectural invariants suited to architects and researchers.

---

## 2. Target 8-Document C4 Architecture Blueprint (`docs/architecture/` & `zensical.toml`)

Restructure `docs/architecture/` into **8 non-overlapping, C4-ordered specifications** (all linked in [`zensical.toml`](../../../zensical.toml) under `Architecture & API Reference -> System Design`):

| # | Document | C4 Scope & Single Responsibility | Key Changes |
| :--- | :--- | :--- | :--- |
| **1** | [`overview.md`](../../../docs/architecture/overview.md) | **C4 Level 1 & 2 — Platform & Workspace Architecture** | Promote the clean workspace package DAG, hexagonal port wiring, and end-to-end runtime `sequenceDiagram` from [`COMPONENT-INTERACTIVITY.md`](COMPONENT-INTERACTIVITY.md); remove the false `PhaseFlow <--> Neo4j` diagram and `Neo4j Processing Graph` claim; include `epistemetrics`, `episteme-studio`, Suite 12 opt-in plugin boundaries, and a concise Systems $\leftrightarrow$ Epistemology Rosetta Stone. |
| **2** | [`pipeline_architecture.md`](../../../docs/architecture/pipeline_architecture.md) | **C4 Level 3 — Runtime Orchestration, `WorkflowDAG` & `PostForwardStage`** | Focus strictly on orchestration mechanics (`PipelineBuilder` bundles, 5-service `ArtifactExecutionEngine`, `WorkflowDAG` + `EpistemicQualityGate`s, `PostForwardRunner` loop, 3-level extensibility); replace the 22-node emoji God Diagram with two clean diagrams (Layer Promotion DAG + Post-Forward Overlay Loop); drop private `_*.py` filenames, raw hyperparameter dumps, and the 125-line Phase 1–6 duplication (link to `docs/workflow/` instead). |
| **3** | [`artifact_run_model.md`](../../../docs/architecture/artifact_run_model.md) | **State, Persistence & Projection Specification** *(Single Source of Truth for Overlays & Ledgers)* | Align schemas with `episteme_contracts` (`RunManifest` incl. `post_forward_lineage_fingerprints`, `ArtifactEnvelope`, `EpistemicCurationLedger`, `FormalSignatureLedger`); add a **Dual-ID & Pass/Sidecar Overlay Diagram** (`artifact_id` `::pass<r>` vs `identity_key` `latest_by_identity` + sidecar `VERIFICATION_VERDICT` projection); document `RunHydrationService` and `ProjectionCoordinator`. |
| **4** | [`invalidation_and_resume.md`](../../../docs/architecture/invalidation_and_resume.md) | **Caching, Lineage & Corpus-Delta Hydration Specification** | Align with `ManifestTracker.choose_reuse_source`, `episteme_contracts/fingerprint.py` (`stable_fingerprint`, dataclass-safe `find_components`), `PostForwardStage.config_fingerprint`, `run_from_stage(stage_key)`, `ArtifactHydrator` retention invariants, and `ArtifactDependencyGraph` diffing; link to `artifact_run_model.md` for overlay/ledger schemas rather than duplicating them. |
| **5** | [`conformal_prediction.md`](../../../docs/architecture/conformal_prediction.md) | **Algorithmic Deep-Dive 1 — Calibrated Decision Routing** | Register in `zensical.toml` under `System Design`; fix broken links (`episteme_contracts`, `ManifestTracker.choose_reuse_source`); align with `TriageDecision` / `CalibratedCascade`, Mondrian strata, HMAC-SHA256 auditing, and Bonferroni risk budget $\alpha_{\text{global}}$. |
| **6** | [`constrained_decoding.md`](../../../docs/architecture/constrained_decoding.md) | **Algorithmic Deep-Dive 2 — Structured LLM Decoding** | Rewrite to accurately document [`llm/structured.py`](../../../packages/episteme-pipeline/episteme_pipeline/llm/structured.py) (`StructuredLLM`, `StructuredPromptBundle`, `BaseOutputDecodingStrategyHandler`, `StructuredDecodingStrategy`, `DiskCachedStructuredLLM`, and repair/omission fallback). |
| **7** | [`runtime_analysis.md`](../../../docs/architecture/runtime_analysis.md) | **Algorithmic Deep-Dive 3 — Asymptotic Complexity** | Update stage table labels to canonical `Stage 1`–`Stage 8` (`ISSUE-124`) and add bounded complexity notes for `ClosedLoopRefinementStage` ($O(R_{\max} \cdot |\Delta|)$). |
| **8** | [`event-system.md`](../../../docs/architecture/event-system.md) & [`design_patterns_and_standards.md`](../../../docs/architecture/design_patterns_and_standards.md) | **Observability & Architectural Standards** | Fold unique content from `cross_cutting_concerns.md` (prompt injection + stdlib logging) into `design_patterns_and_standards.md`, **delete `docs/architecture/cross_cutting_concerns.md`** (`[NO LEGACY]`), place `event-system.md` cleanly in `zensical.toml` under `System Design` (removing broken/legacy `TraceSink` drift if outdated), and rewrite `design_patterns_and_standards.md` as crisp, present-tense invariants without historical PR bug post-mortems. |

---

## 3. Acceptance Criteria

- [x] Every file in `docs/architecture/` accurately reflects Suite 13 Wave 1 + Wave 2 (`episteme-contracts` schemas, `src/` paths, 5-service `ArtifactExecutionEngine`, self-contained `PostForwardStage`, `PipelineBuilder.with_dag_stages` / `with_post_forward_stages`, canonical `Stage 1`–`Stage 8` keys, and `run_from_stage`).
- [x] `conformal_prediction.md` is linked in `zensical.toml` with zero broken relative links; `cross_cutting_concerns.md` is folded and deleted (`[NO LEGACY]`).
- [x] `overview.md`, `pipeline_architecture.md`, `artifact_run_model.md`, and `invalidation_and_resume.md` contain accurate Mermaid diagrams free of false `PhaseFlow <--> Neo4j` / `WM -.-> P3` edges, emoji clutter, or private `_*.py` filenames.
- [x] `constrained_decoding.md` accurately documents `episteme_pipeline/llm/structured.py`; `design_patterns_and_standards.md` states present-tense invariants without historical bug post-mortems; 3× duplicated overlay/ledger sections are consolidated to single canonical owners.
- [x] `rtk uv run zensical build --strict` completes with exit code `0` and zero warnings or broken links.
