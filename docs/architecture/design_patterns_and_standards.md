# Design Patterns, Cross-Cutting Conventions & Architectural Standards

## 1. Purpose: Clean Code as Epistemic Infrastructure

**Episteme** separates **Systems Infrastructure** (contracts, orchestration, caching, telemetry) from **Domain Science** (span-grounded extraction, conformal gating, Layer-3 argumentation, D-QBAF semantics). Maintaining agility across rapid research iterations relies on five enforced engineering pillars:

- **Hexagonal Architecture (Ports & Adapters)**: Domain logic depends strictly on narrow `Protocol` / `ABC` interfaces in `episteme_contracts.protocols.*` and `episteme_pipeline.protocols.*`, never on concrete database, LLM, or telemetry vendors.
- **SOLID & Dependency Inversion**: Swapping an algorithm (e.g., Union-Find vs. clique-constrained clustering, or raw cosine vs. CSLS) requires implementing a single narrow protocol injected at the `PipelineBuilder` composition root.
- **DRY Shared Primitives**: Mathematical primitives (`utils/similarity.py`, `utils/graph_algorithms.py`), unit-of-work batching (`CheckpointedBatchExecutor`), and conformal cascades (`TriageDecision`) live in single tested modules.
- **YAGNI & Constructor Hygiene**: Phase runners accept and store only the dependencies they actually invoke—unused constructor parameters pollute `method_fingerprints` and cause false cache invalidations.
- **Zero-`getattr` Static Typing**: `AGENTS.md §2` forbids `getattr`, `hasattr`, and ad-hoc `isinstance` dispatch across all five workspace `src/` trees, enforced automatically by `tests/architecture/test_no_getattr_dispatch.py`.

---

## 2. Decision Matrix: Recurring Problems $\to$ Canonical Patterns

| Recurring Problem | Canonical Pattern | Required Infrastructure | Where It Applies |
| :--- | :--- | :--- | :--- |
| **Stage execution lifecycle** (progress scopes, batch slicing, atomic WAL checkpointing, systematic failure circuit-breaking) | **Template Method** + **Unit of Work** | `PhaseRunner[InputT]`, `CheckpointedBatchExecutor`, `CheckpointedStreamExecutor`, `progress_scope()` | `Stage 1`–`Stage 8` runners & `TheoreticalEnrichmentRunner` |
| **System 1 (`DecisionEngine`) fast triage $\to$ System 2 (`StructuredLLM`) fallback** | **Chain of Responsibility** | `TriageDecision[T]`, `should_audit_deterministically()` (`decision/cascade.py`) | Stage 2 linking, Stage 3 gating, Stage 4 consolidation, Stage 6 ACC/ARC, Stage 7 fusion |
| **Cross-cutting operational hooks** (LLM disk caching, decision telemetry, embedding wrapping) | **Decorator Pattern** (Composition Root) | `ensure_structured_llm()` (`DiskCachedStructuredLLM`), `ensure_observable_decision_engine()`, `ensure_embedding_model()` | `PipelineFactory.from_bundles()` — never inside domain extractors |
| **Swappable domain algorithms** (NER, entity linking, relation reranking, subgraph formatting, modal resolution) | **Strategy Pattern** + **DIP** | Protocols in `episteme_contracts/protocols/` & `episteme_pipeline/protocols/` + `__init__` injection | All extractors, linkers, classifiers, and formatters |
| **Component discovery for manifest lineage & cache invalidation** | **Composite / Visitor Pattern** | `Fingerprintable`, `NonFingerprintable` / `FingerprintExcluded`, `find_components()` (`episteme_contracts/fingerprint.py`) | All `PhaseRunner`s, `PostForwardStage`s, and port bundles |
| **Lossless translation across Domain $\leftrightarrow$ Artifact $\leftrightarrow$ Graph** | **Bidirectional Codec / Mapper** | `ArtifactCodec[DomainT, PayloadT]` (`artifacts/codecs.py`), `MentionId` (`episteme_contracts/artifacts.py`) | `artifacts/builders.py`, `artifacts/execution.py`, `projection/artifact_projector.py` |
| **Concurrent batch extraction with sequential state transitions** | **Two-Stage Map-Reduce / State Reducer** | Parallel stateless extraction (`asyncio.gather`) + sequential deterministic fold $S_t = f(S_{t-1}, x_t)$ | Stage 2 `EpisodicWorkingMemoryManager`, Stage 5 maturation, `TheoreticalEnrichmentRunner` |
| **Shared vector & graph mathematics** | **Pure Functional Domain Utilities** | `episteme_pipeline/utils/similarity.py` & `utils/graph_algorithms.py` | Stages 2, 3, 4, 5, 6, 7, and Refinement |

---

## 3. Canonical Pattern Specifications

### 3.1 Hexagonal Ports, Composition Root & Constructor Hygiene

1. **Depend on Narrow Protocols split by Package Layer**:
   - Pure cross-package ports live in `episteme_contracts/protocols/` (`PhaseRunner` base protocol, `PipelineInput`, `GraphReader`, `TheorySubgraphQuery`, `DecisionEngine`, `ModalStrengthResolver`, `EpistemicQualityGate`, `EmbeddingModel`, `CrossEncoder`, `RelationReranker`).
   - Runtime/persistence/strategy ports live in `episteme_pipeline/protocols/` (`PhaseRunner` ABC, `PostForwardStage`, `GraphWriter`, `PhaseCheckpointStore`, `extraction_strategies`, `argument_mining`, `entity_maturation`, `fusion`, `refinement`).
   - Never type a read-only `GraphReader` port as a mutable `graph_store`, and never inject `projection_graph` into stage runners. Use `PhaseCheckpointStore | None` when within-phase checkpointing is needed.
2. **Bind Sub-Components in `__init__` (Never Lazy Inside Loops)**:
   - All sub-components (`ADUSegmenter`, `ACCClassifier`, `ARCClassifier`, `EntityLinker`, `ModalStrengthResolver`, etc.) must be bound as attributes in `__init__` so `find_components(self)` discovers them before execution begins.
3. **Implement `Fingerprintable` (or `NonFingerprintable` for Sinks)**:
   - Every strategy influencing outputs implements `Fingerprintable.fingerprint() -> Any`.
   - Write-only telemetry or trajectory sinks inherit `FingerprintExcluded` (`NonFingerprintable`) so replay/audit buffers never bust upstream run caches.
4. **Accept Only Used Dependencies**:
   - Stage runners without LLM calls (such as Stage 4 `Phase3bLatentConsolidationRunner` or Stage 1 when LLM ingestion is disabled with `llm=None`) must not store unused model references on `self`.

```mermaid
flowchart TD
    subgraph CompositionRoot ["Composition Root (PipelineBuilder & PipelineFactory)"]
        Config["PipelineConfig (Pure Pydantic)"]
        Bundles["Frozen Port Bundles (ModelPorts..StoragePorts)"]
        Wrap["Idempotent Decorators<br/>ensure_structured_llm() / ensure_observable_decision_engine()"]
        Config --> Wrap
        Bundles --> Wrap
    end

    subgraph HexagonalCore ["Hexagonal Core (PhaseRunner / PostForwardStage)"]
        Runner["Stage Runner<br/>(Pure Orchestration)"]
        PortLLM["StructuredLLM"]
        PortDec["DecisionEngine"]
        PortStore["PhaseCheckpointStore"]
        Strategy["Domain Strategy + Fingerprintable"]

        Runner --> PortLLM
        Runner --> PortDec
        Runner --> PortStore
        Runner --> Strategy
    end

    Wrap -->|"Injects Decorated Ports"| Runner
```

### 3.2 Template Method & Unit-of-Work (`CheckpointedBatchExecutor`)

- **Symmetric Lifecycle Brackets (`PhaseRunner`)**: Every runner inherits `self.event_emitter` and `self.progress_scope(task_name, total_items, description)` (`episteme_pipeline/protocols/phase_runner.py`), which guarantees `ProgressStarted` and `ProgressCompleted` emission inside a `try ... finally:` block.
- **Unified Batch Checkpointing (`episteme_pipeline/runtime/batch_executor.py`)**: Stages processing collections of independent items delegate batch slicing, unprocessed-item filtering, concurrent `asyncio.gather` execution, systematic failure circuit-breaking (`SystematicBatchFailureError`), and atomic WAL commits (`PhaseCheckpointStore`) to `CheckpointedBatchExecutor[ItemT, OutT]` or `CheckpointedStreamExecutor[StreamKeyT, ItemT, StateT, OutT]`.

### 3.3 Idempotent Decorator Wrapping (`ensure_*`)

Non-domain operational concerns—**LLM disk caching**, **decision observability**, and **port normalization**—are applied exclusively at the composition root via idempotent `ensure_*` wrappers (`ensure_structured_llm()`, `ensure_observable_decision_engine()`, `ensure_embedding_model()`, `ensure_quality_gates()`, `ensure_post_forward_stages()`). Domain extractors and classifiers remain pure prompt construction, structured decoding, and domain post-processing.

### 3.4 Calibrated System 1 / System 2 Cascades (`TriageDecision[T]`)

Episteme pairs a fast, calibrated System 1 `DecisionEngine` with System 2 `StructuredLLM` / `CrossEncoder` fallbacks (`episteme_pipeline/decision/cascade.py`):

```mermaid
flowchart LR
    Item["Candidate Item x"] --> Sys1["System 1 Strategy<br/>evaluate(x) -> TriageDecision[T]"]
    Sys1 --> Check{"1. Conformal Check<br/>|C(X)| == 1 and<br/>empirical_accuracy >= tau?"}
    Check -->|"No (Ambiguous / OOD)"| Sys2["System 2 Fallback<br/>(LLM / CrossEncoder)"]
    Check -->|"Yes (Fast-Exit Candidate)"| Audit{"2. Deterministic SHA-256 PRF<br/>should_audit_deterministically(...)?"}
    Audit -->|"Yes (Audit Sample)"| Sys2Audit["System 2 Verification<br/>+ Calibration Audit Event"]
    Audit -->|"No"| FastExit["Return System 1 Result T<br/>(Zero LLM Tokens)"]
```

Every cascade enforces four invariants:
1. **Typed `TriageDecision[T]` Envelope**: Exposes `value`, `empirical_accuracy`, `prediction_set`, and `is_ambiguous` uniformly—never `isinstance` checks on concrete linkers or classifiers.
2. **Per-Item Escalation**: Batch cascades partition items into fast-accepted vs. escalated subsets and invoke System 2 *only* on escalated or audited items.
3. **Deterministic Seeded Auditing**: Use `should_audit_deterministically(run_seed, phase_key, item_id, audit_rate)` (SHA-256 PRF over `(run_seed, phase_key, item_id)`) rather than unseeded `random.random()`.
4. **Audit Means Verify**: Triggering an audit routes the item to System 2 verification—never inverting a negative decision to positive.

### 3.5 Bidirectional Artifact Codecs (`ArtifactCodec[DomainT, PayloadT]`)

Domain-to-artifact round-tripping lives in `episteme_pipeline/artifacts/codecs.py` (`DocumentCodec`, `ChunkCodec`, `LinkedEntityCodec`, `LocalRelationCodec`, `GlobalRelationCodec`, `TripleCodec`, `TheoryAtomCodec`, `TheoryRelationCodec`, `EpistemicDeficitCodec`):

1. **Single Codec per Domain Type**: Pairs `to_payload(domain_obj)` and `to_domain(payload)` in one location so `EpistemicStateView` hydration and `ArtifactGraphProjector` serialization never drop fields.
2. **Structured Typed IDs**: Construct and parse mention IDs strictly via `MentionId.format()` / `MentionId.parse()` (`episteme_contracts/artifacts.py`).
3. **Pure Serialization Payloads**: Artifact payload models remain pure Pydantic data schemas without embedded graph-math fallbacks.

### 3.6 Two-Stage Map-Reduce for Sequential State ($S_t = f(S_{t-1}, x_t)$)

Whenever a stage combines concurrent extraction with order-dependent state or cross-item lookups:
- **Immutable Working-Memory Fold**: Extract chunk candidates concurrently (or per isolated document stream via `CheckpointedStreamExecutor`) and fold sequential state transitions deterministically along reading order.
- **Two-Pass Map Construction**: Populate all cluster/entity lookup maps in Pass 1 before resolving cross-cluster or cross-node edges in Pass 2.

---

## 4. Cross-Cutting Engineering Conventions

*(Consolidated from the retired `cross_cutting_concerns.md` specification)*

### Pure Serializable Configuration (`episteme_pipeline/config.py`)

`PipelineConfig` and all per-stage sub-configs are pure, JSON-serializable Pydantic `BaseModel` schemas. Never attach live LLM clients, DB drivers, or event emitters onto config objects so `RunManifest.config_snapshot` and `phase_config_fingerprints` remain deterministic.

### Unified Prompt Injection (`StructuredPromptBundle`)

Prompt templates live in `episteme_pipeline/prompts/default_prompts.py` and are injected into extractors/classifiers via `StructuredPromptBundle` (`episteme_pipeline/prompts/models.py`) in `__init__`:

```python
class LLMNERExtractor(NERExtractor):
    def __init__(
        self,
        llm: Any,
        prompts: StructuredPromptBundle | None = None,
        max_gleanings: int = 0,
    ) -> None:
        self.llm = ensure_structured_llm(llm)
        self.prompts = prompts or DEFAULT_NER_PROMPTS
        self.max_gleanings = max_gleanings
```

### Standard Module-Level Logging

Operational logging uses Python's standard `logging` module bound per module (no logger dependency injection):

```python
import logging

logger = logging.getLogger(__name__)
```

### Context-Bound Events & LLM Disk Caching

- **Events**: Task-local `contextvars` dispatch (`use_event_emitter`, `get_event_emitter`) is specified in [Event System Architecture](event-system.md).
- **LLM Caching**: Decorator-based SHA-256 disk caching (`DiskCachedStructuredLLM`) is specified in [Constrained Decoding Architecture](constrained_decoding.md).

---

## 5. Forbidden Anti-Patterns & Automated Fitness Guards

Workspace invariants are enforced continuously by `tests/architecture/test_package_boundaries.py` and `tests/architecture/test_no_getattr_dispatch.py` across all five `packages/*/src/` trees:

1. **No Reflection / Duck-Typing (`getattr`, `hasattr`)**:

| Forbidden Anti-Pattern | Enforced Standard |
| :--- | :--- |
| `getattr(config.phase3, "flag", False)` | Declare explicit typed fields on the Pydantic config model. |
| `if hasattr(self.projector, "aproject"): ...` | Declare `aproject` on the protocol itself. |
| `node.text if hasattr(node, "text") else ...` | Narrow via typed unions or define a shared `Protocol`. |

2. **No Fake Cross-Layer Domain Adapters**: Never construct dummy `L2Entity` instances around `TheoryAtom`s just to reuse an L2 formatter; accept node IDs and display metadata directly.
3. **No Duplicated Math Primitives**: Always call `l2_normalize`, `cosine_similarity_matrix`, `csls_similarity_matrix`, `dynamic_k_effective`, `z_score_normalize` (`utils/similarity.py`), and `union_find_components`, `clique_constrained_components`, `compute_z1_grounding` (`utils/graph_algorithms.py`).
4. **No Divergent Execution Paths on Strategies**: Maintain one canonical execution path per strategy class so concurrency limits, thresholds, and telemetry apply uniformly.
5. **Upward Import Isolation**: `episteme_contracts` imports only stdlib and `pydantic`; `episteme_studio`'s read plane never imports `episteme_pipeline` outside optional `[worker]` entrypoints; `episteme_pipeline` never imports optional `episteme_formal` or `episteme_worldmodel` packages.

---

## 6. Pre-Merge Architecture Checklist

- [ ] Dependencies injected via `episteme_contracts.protocols.*` or `episteme_pipeline.protocols.*`; all sub-components bound in `__init__`; no unused dependencies stored on `self`.
- [ ] Every output-affecting strategy implements `Fingerprintable`; write-only sinks inherit `FingerprintExcluded`.
- [ ] Zero `getattr` / `hasattr` calls across `packages/*/src/` (verified by `rtk uv run pytest tests/architecture`).
- [ ] Bidirectional `ArtifactCodec` preserves 100% of domain fields; NumPy-style docstrings present on all modules, classes, functions, and methods (`AGENTS.md §3`).
