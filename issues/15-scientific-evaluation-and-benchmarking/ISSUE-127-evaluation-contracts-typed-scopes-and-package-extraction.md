# [ISSUE-127] Pure Evaluation Contracts, Role Views, Store Ports & `packages/episteme-eval/` Extraction

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-127` |
| **Domain / Category** | `15-Scientific Evaluation & Benchmarking` (`WP-1` — Contracts, Dependency Inversion, Store Ports & Packaging) |
| **Target Package(s)** | `packages/episteme-contracts/`, `packages/episteme-eval/` *(New)*, `packages/episteme-pipeline/`, `packages/episteme-studio/` *(mechanical repoint only)*, Root [`pyproject.toml`](../../pyproject.toml), [`Dockerfile`](../../Dockerfile), [`zensical.toml`](../../zensical.toml), `tests/architecture/` |
| **Priority** | **Critical** (Foundation for `ISSUE-128`–`ISSUE-134` & Suite 12 Stage-0 Spike) |
| **Status** | `Open` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Prerequisites** | [ISSUE-122](../13-core-architecture-and-docs-refactoring/ISSUE-122-slim-pipeline-extras-run-contracts-and-studio-decoupling.md) (`Implemented`), [ISSUE-125](../13-core-architecture-and-docs-refactoring/ISSUE-125-phase-constructor-hygiene-and-workspace-zero-getattr-enforcement.md) (`Implemented`) |
| **Governing ADR & Plan** | [ADR-0027 Proposal](ADR-0027-PROPOSAL-contract-driven-hexagonal-evaluation-and-benchmark-architecture.md) \| [Execution Plan (`WP-1`)](EXECUTION-PLAN.md) |

---

## 1. Architectural Problem Statement

Following Suite 13, `episteme_pipeline/evaluation/` remains an unrefactored legacy subsystem inside `episteme-pipeline` with five structural violations of [`docs/architecture/design_patterns_and_standards.md`](../../docs/architecture/design_patterns_and_standards.md) and [`AGENTS.md`](../../AGENTS.md):

1. **Inverted Package Ownership:** Pure evaluation schemas (`EvaluationReport`, `EvaluationResult`, `EvaluationMetric`, `RunComparison`, `EvaluationRubric`, `EvaluationJudgment`) live in [`episteme_pipeline/evaluation/models.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/models.py) and [`comparison.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/comparison.py), preventing opt-in plugins (`episteme-formal`, `episteme-worldmodel`) from implementing evaluator ports without circular dependencies.
2. **Untyped `Any` Signatures & Duck-Typed Dispatch:** `EvaluationStrategy.evaluate(predicted: Any, gold: Any)` ([`strategies.py#L60-L66`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/strategies.py#L60-L66)) relies on `isinstance` cascades, obscuring which pipeline stage, canonicalization pass ($\pi_{L2}$ vs. $\pi_{L3}$), or perspective slice is being scored.
3. **Persistence Port Debt in `episteme-pipeline` & `episteme-contracts`:**
   - [`store.py`](../../packages/episteme-pipeline/src/episteme_pipeline/artifacts/store.py#L17-L101) defines `ArtifactStoreProtocol` + `InMemoryArtifactStore`, whereas [`persistence.py`](../../packages/episteme-pipeline/src/episteme_pipeline/runs/persistence.py#L11) implements concrete `JsonRunManifestStore` with **no `ManifestStoreProtocol` or `InMemoryRunManifestStore`**, and [`RunHydrationService`](../../packages/episteme-pipeline/src/episteme_pipeline/runtime/hydration_service.py#L37-L46) type-hints the concrete JSON store classes.
   - [`StoragePorts`](../../packages/episteme-pipeline/src/episteme_pipeline/runtime/ports.py#L120-L138) omits `manifest_store` and `artifact_store`, and `episteme-contracts` defines no narrow read-only `RunManifestReader` or `ArtifactReader` ports for downstream consumers like `episteme-eval`.
4. **Unlinked Provenance & Stale Schema Files:** `EvaluationReport` omits `RunManifest` cryptographic fingerprints and token/USD telemetry (`token_cost` is hardcoded to `0.0`), while [`run_manifest.schema.yaml`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/run_manifest.schema.yaml#L88-L96) specifies obsolete 5-phase enums (`phase1_chunking`..`phase5_fusion`).
5. **Heavyweight Dependency Coupling:** Keeping benchmark loaders, statistical bootstrap machinery (`scipy`), and evaluation baselines inside `episteme-pipeline` bloats the core engine and prevents standalone offline scoring without LLM/DB SDKs.

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Pure Evaluation Schemas in `packages/episteme-contracts/src/episteme_contracts/evaluation.py`

Define zero-I/O, immutable (`ConfigDict(frozen=True)`) Pydantic v2 contracts importing **only** Python stdlib, `pydantic`, and sibling `episteme_contracts` modules:

```python
class EvaluationDomain(StrEnum):
    SPAN_GROUNDING = "span_grounding"           # L1 <-> L2/L3 multi-modal & char-span anchors
    KNOWLEDGE_GRAPH = "knowledge_graph"         # L2 entities, conceptions, local/global triples
    ARGUMENT_HYPERGRAPH = "argument_hypergraph" # L3 ADUs, reified inferences, polarities, scopes
    THEORY_NET = "theory_net"                   # L3/L4 Bourbaki models, posets, D-QBAF & virtues
    VERIFICATION_CASCADE = "verification_cascade" # Conformal C(X), Lean 4 verdicts, World-Model IR
    EXTRINSIC_RETRIEVAL = "extrinsic_retrieval" # Downstream competency IR / Graph-QA reasoning
    DIACHRONIC_DYNAMICS = "diachronic_dynamics" # Multi-epoch Lakatosian / Kuhn-loss trajectories
    SYSTEM_PERFORMANCE = "system_performance"   # Latency, RAM, throughput & token/USD Pareto


class ConfidenceInterval(BaseModel):
    model_config = ConfigDict(frozen=True)
    lower: float
    upper: float
    confidence_level: float = 0.95
    method: Literal["paired_bootstrap", "bca_bootstrap", "multi_seed_t"] = "paired_bootstrap"
    resamples: int = 10_000


class MetricValue(BaseModel):
    model_config = ConfigDict(frozen=True)
    name: str
    domain: EvaluationDomain
    value: float
    higher_is_better: bool = True
    unit: str = "ratio"
    std_dev: float | None = None
    ci: ConfidenceInterval | None = None
    threshold: float | None = None
    passes_threshold: bool | None = None
    sample_size: int | None = None


class MatchStatus(StrEnum):
    EXACT = "exact"
    SOFT_MATCH = "soft_match"
    CURATED_MATCH = "curated_match"
    BORDERLINE = "borderline"
    HALLUCINATED = "hallucinated"
    OMITTED = "omitted"


class NodeMatch(BaseModel):
    model_config = ConfigDict(frozen=True)
    pred_id: str | None = None
    ref_id: str | None = None
    similarity: float = 0.0
    status: MatchStatus
    component_breakdown: dict[str, float] = Field(default_factory=dict)


class EdgeMatch(BaseModel):
    model_config = ConfigDict(frozen=True)
    pred_edge_key: str | None = None
    ref_edge_key: str | None = None
    pred_endpoints: tuple[str, str] | None = None
    ref_endpoints: tuple[str, str] | None = None
    pred_relation: str | None = None
    ref_relation: str | None = None
    similarity: float = 0.0
    polarity_concordant: bool | None = None
    status: MatchStatus


class GraphAlignment(BaseModel):
    """Single-evaluation 1-to-1 bipartite correspondence map shared across evaluators."""
    model_config = ConfigDict(frozen=True)
    alignment_id: str
    run_id: str
    dataset_id: str
    domain: EvaluationDomain
    aligner_fingerprint: str
    curation_ledger_fingerprint: str | None = None
    node_matches: tuple[NodeMatch, ...] = ()
    edge_matches: tuple[EdgeMatch, ...] = ()

    def ref_id_for_pred(self, pred_id: str) -> str | None: ...
    def is_matched_pred_edge(self, pred_edge_key: str) -> bool: ...


class ConfusionMatrixResult(BaseModel):
    """Multiclass confusion matrix & correlation metrics for classification/triage tasks."""
    model_config = ConfigDict(frozen=True)
    task_name: str
    labels: tuple[str, ...]
    counts: tuple[tuple[int, ...], ...]   # K x K matrix: rows=gold, cols=predicted
    per_class_precision: dict[str, float]
    per_class_recall: dict[str, float]
    per_class_f1: dict[str, float]
    per_class_support: dict[str, int]
    macro_f1: float
    weighted_f1: float
    matthews_corrcoef: float              # Multiclass Gorodkin MCC (distinct from Bourbaki completeness)
    cohens_kappa: float
    top_confusions: tuple[tuple[str, str, int], ...] = ()


class ReasoningFaithfulnessMatrix(BaseModel):
    """2x2 matrix cross-tabulating (Label Correct/Wrong) x (Warrant Grounded/Ungrounded)."""
    model_config = ConfigDict(frozen=True)
    correct_grounded: int = 0
    correct_ungrounded: int = 0   # "Right answer for hallucinated reason" shortcut
    wrong_grounded: int = 0
    wrong_ungrounded: int = 0
    unfaithful_shortcut_rate: float = 0.0


class RetrievedContext(BaseModel):
    """Token-budgeted serialized context emitted by a ContextRetriever adapter."""
    model_config = ConfigDict(frozen=True)
    query: str
    serialized_context: str
    token_count: int
    retrieved_item_ids: tuple[str, ...] = ()
    retrieved_text_spans: tuple[str, ...] = ()
    retriever_kind: str
```

Along with `CostLatencyProfile`, `ProvenanceBinding`, `EvaluationResult`, `EvaluationReport`, `PairedMetricDelta` (with `ci`, `p_value`, `adjusted_p_value`, `effect_size`, `commensurable_domain`), `EvaluationComparison`, `EvaluationRubric`, and `EvaluationJudgment`. Also add evaluation lifecycle events (`EvaluationStarted`, `AlignmentCompleted`, `EvaluatorCompleted`) to `episteme_contracts/events.py`.

### 2.2 Read-Only Persistence Ports, Role Views & Evaluator Protocols (`episteme_contracts/protocols/evaluation.py`)

Define explicit, zero-`Any` ports cleanly separated by responsibility:

1. **Read-Only Persistence Ports (Hexagonal DIP):**
   - `RunManifestReader(Protocol)`: `read_manifest(run_id: str) -> RunManifest | None`, `latest_manifest(*, only_completed: bool = True) -> RunManifest | None`, `list_manifests() -> list[RunManifest]`.
   - `ArtifactReader(Protocol)`: `async def list_run_artifacts(self, run_id: str) -> list[ArtifactEnvelope[Any]]`, `async def get_artifact(self, artifact_id: str) -> ArtifactEnvelope[Any] | None`.
2. **SRP `@runtime_checkable` Role-View Protocols (`RunSnapshot` Projections):**
   - `GroundingView` (`documents()`, `chunks()`, `anchored_spans()`),
   - `KnowledgeGraphView` (`entities()`, `conceptions()`, `triples(scope=...)`, `equivalence_clusters()`),
   - `ArgumentGraphView` (`atoms()`, `relations()`, `reified_inferences()`, `atoms_by_perspective(...)`, `fusion_clusters()`),
   - `TheoryNetView` (`theory_net()`, `subgraph_query()`, `enrichments()`),
   - `CascadeView` (`conformal_records(stage_key=...)`, `verification_verdicts()`, `signature_ledger()`, `operationalized_scenarios()`),
   - `RetrievalView` (`graph_reader()`, `embedding_model()`),
   - `TemporalTrajectoryView` (`epoch_snapshots()`, `cost_profile()`).
   *(Evaluators also accept plain domain value objects such as `TheoryNet` or `Sequence[ClassificationRecord]` directly in unit tests without requiring wrapper classes.)*
3. **Evaluator, Aligner & Context Retriever Protocols:**
   - `Evaluator[TargetT_contra, RefT_contra](Fingerprintable, Protocol)`: `async def evaluate(self, target: TargetT_contra, reference: RefT_contra, *, alignment: GraphAlignment | None = None) -> list[EvaluationResult]`
   - `UnsupervisedEvaluator[TargetT_contra](Fingerprintable, Protocol)`: `async def evaluate(self, target: TargetT_contra) -> list[EvaluationResult]`
   - `GraphAligner[TargetT_contra, RefT_contra](Fingerprintable, Protocol)`: `async def align(self, target: TargetT_contra, reference: RefT_contra, *, run_id: str, dataset_id: str) -> GraphAlignment`
   - `ContextRetriever(Fingerprintable, Protocol)`: `def retrieve_context(self, query: str, *, max_tokens: int) -> RetrievedContext`

### 2.3 Store-Port Hygiene in `episteme-pipeline`

Close the hexagonal store debt in `packages/episteme-pipeline/`:
1. Add `ManifestStoreProtocol` (`write_manifest`, `read_manifest`, `list_manifests`, `latest_manifest`) and `InMemoryRunManifestStore` in `episteme_pipeline/runs/persistence.py`.
2. Type-hint `ManifestTracker`, `RunHydrationService`, `PhaseExecutor`, and `PostForwardRunner` against `ManifestStoreProtocol` and `ArtifactStoreProtocol` rather than concrete JSON classes.
3. Add optional `manifest_store: ManifestStoreProtocol | None = None` and `artifact_store: ArtifactStoreProtocol | None = None` fields to `StoragePorts` (`runtime/ports.py`) and wire them through `PipelineBuilder` / `PipelineFactory` / `ArtifactExecutionEngine`, keeping `JsonRunManifestStore` / `JsonArtifactStore` defaulting strictly at the outer `ArtifactExecutionEngine` composition boundary.

### 2.4 Extract `packages/episteme-eval/`, Retire `episteme_pipeline/evaluation/` & Repoint Studio

1. Scaffold `packages/episteme-eval/` (`src/episteme_eval/` layout, `requires-python = ">=3.13"`):
   - Core `[project].dependencies`: `episteme-contracts`, `epistemetrics[contracts]`, `networkx>=3.6.1`, `numpy>=2.5.3`, `scipy>=1.15.0`, `pyyaml>=6.0`.
   - `[project.optional-dependencies]`: `pipeline = ["episteme-pipeline"]`, `formal = ["episteme-formal"]`, `worldmodel = ["episteme-worldmodel"]`, `perf = ["pytest-benchmark>=5.1.0"]`, `external-benchmarks = ["mteb==2.20.5", "ogb>=1.3.6"]`.
   - Register CLI entrypoint `episteme-eval = "episteme_eval.cli:main"`.
2. Delete `packages/episteme-pipeline/src/episteme_pipeline/evaluation/` (including the obsolete `run_manifest.schema.yaml`) and remove the `[eval]` extra (`mteb`, `ogb`, `pyvis`, `ipykernel`) from `packages/episteme-pipeline/pyproject.toml`.
3. **Minimal Mechanical Guardrail for Deferred Studio ([Suite 16 / ISSUE-133](../16-episteme-studio-deferred/ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md)):** Perform *only* a mechanical import-target repoint in `packages/episteme-studio/src/episteme_studio/adapters/evaluation_adapter.py` (`episteme_pipeline.evaluation.*` $\to$ `episteme_eval.*` + adding `episteme-eval` to `episteme-studio[worker]`) so existing Studio tests remain green without prematurely redesigning Studio.
4. Register `episteme-eval[pipeline,perf]` in root [`pyproject.toml`](../../pyproject.toml), update [`Dockerfile`](../../Dockerfile) and [`zensical.toml`](../../zensical.toml), and extend [`tests/architecture/test_package_boundaries.py`](../../tests/architecture/test_package_boundaries.py) + [`test_no_getattr_dispatch.py`](../../tests/architecture/test_no_getattr_dispatch.py) to cover `packages/episteme-eval/src/episteme_eval/`.

---

## 3. Acceptance Criteria

- [ ] `episteme_contracts.evaluation` and `episteme_contracts.protocols.evaluation` pass `test_episteme_contracts_imports_only_stdlib_and_pydantic` with 100% NumPy-style docstrings and `py.typed` compliance.
- [ ] `episteme-pipeline` defines `ManifestStoreProtocol`, `InMemoryRunManifestStore`, and `StoragePorts.manifest_store`/`artifact_store`, allowing `ArtifactExecutionEngine` to run 100% in memory with zero JSON disk writes.
- [ ] `packages/episteme-eval/` installs cleanly in an isolated virtualenv without `episteme-pipeline`, `neo4j`, `langfuse`, or `llama-index-*`, and runs offline evaluation unit tests with `--disable-socket`.
- [ ] `packages/episteme-pipeline/src/episteme_pipeline/evaluation/` and `run_manifest.schema.yaml` are removed (`[NO LEGACY]`), existing `episteme-studio/tests` stay green via the mechanical repoint, and `episteme-pipeline` never imports `episteme_eval`.
- [ ] `test_no_getattr_dispatch.py` enforces zero `getattr` / `hasattr` calls across all 5 workspace `src/` trees (`contracts`, `epistemetrics`, `pipeline`, `eval`, `studio`).
