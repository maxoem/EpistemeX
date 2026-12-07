# [ISSUE-127] Pure Evaluation Contracts, SRP Role-View Protocols & `packages/episteme-eval/` Extraction

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-127` |
| **Domain / Category** | `15-Scientific Evaluation & Benchmarking` (`WP-1` — Contracts, Dependency Inversion & Packaging) |
| **Target Package(s)** | `packages/episteme-contracts/`, `packages/episteme-eval/` *(New)*, `packages/episteme-pipeline/`, Root [`pyproject.toml`](../../pyproject.toml), [`Dockerfile`](../../Dockerfile), [`zensical.toml`](../../zensical.toml), `tests/architecture/` |
| **Priority** | **Critical** (Foundation for `ISSUE-128`–`ISSUE-133` & Suite 12 Stage-0 Spike) |
| **Status** | `Open` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Prerequisites** | `ISSUE-122` (`Implemented`), `ISSUE-125` (`Implemented`) |
| **Governing ADR & Plan** | [ADR-0027 Proposal](ADR-0027-PROPOSAL-contract-driven-hexagonal-evaluation-and-benchmark-architecture.md) \| [Execution Plan (`WP-1`)](EXECUTION-PLAN.md) |

---

## 1. Architectural Problem Statement

Following Suite 13, `episteme_pipeline/evaluation/` remains an unrefactored legacy subsystem inside `episteme-pipeline` with four structural violations of [`docs/architecture/design_patterns_and_standards.md`](../../docs/architecture/design_patterns_and_standards.md) and [`AGENTS.md`](../../AGENTS.md):

1. **Inverted Package & Read-Model Ownership:** Pure evaluation schemas (`EvaluationReport`, `EvaluationResult`, `EvaluationMetric`, `RunComparison`, `EvaluationRubric`, `EvaluationJudgment`) live in [`episteme_pipeline/evaluation/models.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/models.py) and [`comparison.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/comparison.py), while artifact payload DTOs (`DocumentArtifact`..`FusionDecisionArtifact`), bidirectional `*Codec`s (`codecs.py`), `TheorySubgraphQuery` projection logic (`EpistemicStateView`), event-bus contracts (`EventEmitter`, `EventObserver`, `contextvars` helpers), and `StructuredLLM` protocol also live in `episteme-pipeline`. As a result, `episteme-eval` core cannot hydrate persisted run directories, emit `contextvars` evaluation events, query L3 subgraphs, or invoke a `StructuredLLM` without importing `episteme-pipeline`; `episteme-studio` read endpoints cannot inspect reports without importing `episteme-pipeline`; and opt-in plugins (`episteme-formal`, `episteme-worldmodel`) cannot implement evaluator ports without circular dependencies.
2. **Untyped `Any` Signatures & Duck-Typed Dispatch:** `EvaluationStrategy.evaluate(predicted: Any, gold: Any)` ([`strategies.py#L60-L66`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/strategies.py#L60-L66)) forces every strategy to inspect runtime types via `isinstance` cascades, obscuring which pipeline stage, canonicalization pass ($\pi_{L2}$ vs. $\pi_{L3}$), or perspective slice is actually being scored.
3. **Unlinked Provenance, Missing Cost/Conformal Telemetry Producers & Stale Schema Files:** `EvaluationReport` omits `RunManifest` cryptographic fingerprints and token/USD telemetry (`token_cost` is hardcoded to `0.0`), `CompositeObserver.get_observer_telemetry()` in `episteme-pipeline` records only `events_delivered`/`observer_errors` (zero token/cost counts, and `DiskCachedStructuredLLM` emits `cached=True` events without distinguishing billed vs. cached tokens), `episteme-pipeline` never persists `RunManifest.decision_metrics` or per-item conformal prediction sets (leaving `ObservableDecisionEngine.recorded_prediction_sets` strictly in RAM), and [`run_manifest.schema.yaml`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/run_manifest.schema.yaml#L88-L96) still specifies obsolete 5-phase enums (`phase1_chunking`..`phase5_fusion`).
4. **Heavyweight Dependency Coupling & Misplaced Pure Math:** Keeping benchmark loaders, statistical bootstrap machinery (`scipy`), and evaluation baselines inside `episteme-pipeline` bloats the core engine, while pure numpy vector similarity primitives (`utils/similarity.py`) and $Z_1$ empirical grounding (`utils/graph_algorithms.py`) remain trapped in `episteme-pipeline` instead of `epistemetrics`.

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Pure Evaluation Schemas, Read-Only Artifact Projection & Usage Telemetry in `packages/episteme-contracts/`

Define zero-I/O, immutable (`ConfigDict(frozen=True)`) Pydantic v2 contracts importing **only** Python stdlib, `pydantic`, and sibling `episteme_contracts` modules:

1. **Pure Evaluation Schemas (`episteme_contracts/evaluation.py`):**

```python
class EvaluationDomain(StrEnum):
    SPAN_GROUNDING = "span_grounding"          # L1 <-> L2/L3 multi-modal & char-span anchors
    KNOWLEDGE_GRAPH = "knowledge_graph"        # L2 entities, conceptions, local/global triples
    ARGUMENT_HYPERGRAPH = "argument_hypergraph"# L3 ADUs, reified inferences, polarities, scopes
    THEORY_NET = "theory_net"                  # L3/L4 Bourbaki models, posets, D-QBAF & virtues
    VERIFICATION_CASCADE = "verification_cascade" # Conformal C(X); Phase B Lean 4 / World-Model IR
    EXTRINSIC_RETRIEVAL = "extrinsic_retrieval"# Downstream competency IR / graph QA
    DIACHRONIC_DYNAMICS = "diachronic_dynamics"# Multi-epoch Lakatosian / Kuhn-loss trajectories
    SYSTEM_PERFORMANCE = "system_performance"  # Latency, RAM, throughput & token/USD Pareto


class ConfidenceInterval(BaseModel):
    model_config = ConfigDict(frozen=True)
    lower: float
    upper: float
    confidence_level: float = 0.95
    method: Literal["paired_bootstrap", "bca_bootstrap", "multi_seed_t"] = "paired_bootstrap"
    resamples: int = 10_000
    low_power: bool = False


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
    low_power: bool = False


class AlignmentStatus(StrEnum):
    EXACT = "exact"
    SOFT_MATCH = "soft_match"
    CURATED_MATCH = "curated_match"
    BORDERLINE = "borderline"
    SPURIOUS = "spurious"
    GROUNDED_OWA_SURPLUS = "grounded_owa_surplus"
    SPLIT_PARTITION = "split_partition"
    OMITTED = "omitted"


class NodeAlignment(BaseModel):
    model_config = ConfigDict(frozen=True)
    pred_id: str | None = None
    ref_id: str | None = None
    similarity: float = 0.0
    status: AlignmentStatus
    grounding_status: Literal["grounded", "ungrounded", "unchecked"] = "unchecked"
    component_breakdown: dict[str, float] = Field(default_factory=dict)


class EdgeAlignment(BaseModel):
    model_config = ConfigDict(frozen=True)
    pred_edge_key: str | None = None
    ref_edge_key: str | None = None
    pred_premise_ids: tuple[str, ...] = ()
    pred_target_id: str | None = None
    ref_premise_ids: tuple[str, ...] = ()
    ref_target_id: str | None = None
    target_kind: Literal["node", "edge"] = "node"
    pred_relation: str | None = None
    ref_relation: str | None = None
    similarity: float = 0.0
    polarity_concordant: bool | None = None
    status: AlignmentStatus
    grounding_status: Literal["grounded", "ungrounded", "unchecked"] = "unchecked"


class GraphAlignment(BaseModel):
    """Canonical 1-to-1 bipartite correspondence shared across all evaluators and Studio."""
    model_config = ConfigDict(frozen=True)
    alignment_id: str
    run_id: str
    dataset_id: str
    domain: EvaluationDomain
    aligner_fingerprint: str
    curation_ledger_fingerprint: str | None = None
    node_alignments: tuple[NodeAlignment, ...] = ()
    edge_alignments: tuple[EdgeAlignment, ...] = ()

    def ref_id_for_pred(self, pred_id: str) -> str | None: ...
    def is_matched_pred_edge(self, pred_edge_key: str) -> bool: ...


class CostLatencyProfile(BaseModel):
    model_config = ConfigDict(frozen=True)
    wall_clock_seconds: float = 0.0
    stage_latencies_seconds: dict[str, float] = Field(default_factory=dict)
    billed_prompt_tokens: int = 0
    billed_completion_tokens: int = 0
    cached_prompt_tokens: int = 0
    cached_completion_tokens: int = 0
    prompt_tokens: int = 0  # Logical total (billed + cached)
    completion_tokens: int = 0  # Logical total (billed + cached)
    cached_llm_hits: int = 0
    estimated_billed_cost_usd: float = 0.0
    estimated_total_cost_usd: float = 0.0
    peak_memory_mb: float | None = None
    system1_fast_exit_rate: float | None = None
    lean_kernel_seconds: float | None = None


class ConformalDecisionRecord(BaseModel):
    """Persisted per-item conformal triage record for offline CascadeView hydration."""
    model_config = ConfigDict(frozen=True)
    record_id: str
    phase_key: str
    task_id: str
    language: str | None = None
    item_id: str
    prediction_set: tuple[str, ...] = ()
    selected_value: str | None = None
    class_probability: float = 0.0
    empirical_accuracy: float = 0.0
    fast_exit: bool = False
    audited: bool = False
    propensity_score: float = 1.0
    escalated_to_system2: bool = False


class ProvenanceBinding(BaseModel):
    model_config = ConfigDict(frozen=True)
    run_id: str
    code_version: str | None = None
    schema_version: str | None = None
    input_fingerprint: str | None = None
    config_fingerprint: str | None = None
    method_fingerprints: dict[str, str] = Field(default_factory=dict)
    prompts_fingerprints: dict[str, str] = Field(default_factory=dict)
    post_forward_lineage_fingerprints: dict[str, str] = Field(default_factory=dict)
    curation_ledger_fingerprint: str | None = None
    signature_ledger_fingerprint: str | None = None
    dataset_fingerprint: str | None = None
    evaluator_fingerprints: dict[str, str] = Field(default_factory=dict)
    evaluation_regime: Literal["oracle_span", "full_document_haystack", "reference_free"] = "full_document_haystack"
    completeness_regime: Literal["exhaustive_cwa", "core_only_owa"] = "exhaustive_cwa"
    authoritative: bool = True
```

Along with `EvaluationSliceResult`, `EvaluationReport`, `PairedMetricDelta` (with `ci`, `p_value`, `adjusted_p_value`, `effect_size`, `commensurable_domain`, `low_power`), `EvaluationComparison`, `EvaluationRubric`, `EvaluationJudgment`, `ErrorPatternRule` *(Phase B)*, and `ErrorDiagnosisReport` *(Phase B)*. Also add new evaluation lifecycle events (`EvaluationStarted`, `AlignmentCompleted`, `EvaluatorSliceCompleted`) to `episteme_contracts/events.py` while **reconciling and extending the existing `EvaluationCompleted`** contract ([`events.py#L706-L725`](../../packages/episteme-contracts/src/episteme_contracts/events.py#L706-L725))—preserving compatibility with existing `LangfuseObserver` and Studio `event_mapper.py` consumers rather than defining a duplicate event class.

2. **Pure Read-Only Artifact Payload DTOs, `*Codec`s, Projection & `TheorySubgraphQuery` in `episteme-contracts` (Zero Disk I/O):**
   - Lift pure Pydantic v2 read-only payload DTOs (`DocumentPayload`, `ChunkPayload`, `EntityMentionPayload`, `LinkedEntityPayload`, `LocalRelationPayload`, `GlobalRelationPayload`, `CanonicalizationPayload`, `TheoryAtomPayload`, `TheoryRelationPayload`, `FusionDecisionPayload`, `TheoreticalEnrichmentPayload`, `EpistemicDeficitPayload` — zero Neo4j/projection methods) into `episteme_contracts/artifact_payloads.py`, alongside pure bidirectional `*Codec`s (`DocumentCodec`..`EpistemicDeficitCodec`, which depend strictly on stdlib + `episteme_contracts.domain`) in `episteme_contracts/artifact_codecs.py` so payload-to-domain hydration is never duplicated across packages.
   - Lift `ReadOnlyArtifactCollection` + pure stateless `ArtifactStateProjector` (resolving Stage-4 $\pi_{L2}$ canonicalization and Stage-7 $\pi_{L3}$ fusion) AND pure `TheorySubgraphQuery` projection logic (`poset_ancestors`, `k_hop_cone`, `contrastive_anchors`, currently trapped in `episteme_pipeline/artifacts/execution.py`) into `episteme_contracts/artifact_projection.py`. `episteme-contracts` owns **only** the `RunManifestReader`/`ArtifactReader` Protocols and stateless projection logic—concrete disk JSON readers (`JsonRunManifestReader`, `JsonArtifactReader`) reside in `episteme-eval/hydration/` (zero filesystem I/O inside `episteme-contracts`).
   - Refactor `episteme_pipeline/artifacts/models.py`, `codecs.py`, and `execution.py` so polymorphic `*Artifact` classes compose/subclass the pure `*Payload` DTOs (preserving double-dispatch `collect_for_projection` in `episteme-pipeline` without `isinstance` chains) and delegate codecs, canonicalization/fusion resolution, and `TheorySubgraphQuery` to `episteme-contracts` (single source of truth shared across `episteme-pipeline`, `episteme-eval`, and `episteme-studio`).

3. **Event-Bus Contracts, `StructuredLLM` Protocol, `SchemaConfig` Alignment Fields & `epistemetrics` Pure Math Moves:**
   - **Event-Bus Contracts (`episteme_contracts/events_bus.py`):** Lift `EventEmitter`, `EventObserver`, `ResettableTelemetry`, `TelemetryReportingObserver`, `NoOpEventEmitter`, and `contextvars`-bound `get_event_emitter` / `use_event_emitter` into `episteme-contracts` (stdlib `contextvars` + `contextlib` only; update `_CONTRACTS_ALLOWED_ROOTS` in `tests/architecture/test_package_boundaries.py` to allow stdlib `"contextvars"` and `"contextlib"`). `episteme_pipeline/events/` re-exports them and retains concrete `SimpleEventEmitter` / `JsonlObserver` / `LangfuseObserver`.
   - **Pure `StructuredLLM` Protocol (`episteme_contracts/protocols/models.py`):** Lift `StructuredPredictable` and `StructuredLLM` protocols (zero LlamaIndex imports) into `episteme_contracts/protocols/models.py` so `episteme-eval` core (`GraphQAReasoningEvaluator`) depends only on contracts, with `LlamaIndexStructuredLLMAdapter` and `DiskCachedStructuredLLM` remaining in `episteme-pipeline` (and injected at composition roots in `episteme-eval[pipeline]`).
   - **`SchemaConfig` Alignment & Closure Fields (`episteme_contracts/schema.py`):** Add explicit `symmetric_relations: frozenset[str]` (e.g. `CONTRADICTS`, `COHERES_WITH`), `inverse_relations: dict[str, str]` (e.g. `PART_OF` $\leftrightarrow$ `HAS_PART`), and `functional_relations: frozenset[str]` (for `ISSUE-129` Stage-B PCA eligibility) to `SchemaConfig`. Also add optional `table_row: int | None = None` and `table_col: int | None = None` onto `TextAnchor` (`domain.py`) if tabular cell IoU is scored.
   - **Shared Vector & $Z_1$ Math in `epistemetrics` (`packages/epistemetrics/`):** Preserve `epistemetrics` leaf isolation (`zero` core sibling deps) while honoring DRY (`design_patterns_and_standards.md` §5.3): move pure `numpy` vector similarity primitives (`l2_normalize`, `cosine_similarity_matrix`, `cosine_similarity`) from `episteme_pipeline/utils/similarity.py` into `epistemetrics.core.similarity`, and move pure `TheoryGraph` $Z_1$ reachability math from `episteme_pipeline/utils/graph_algorithms.py` into `epistemetrics.epistemic.grounding` with a thin `TheoryAtom`/`TheoryRelation`/`SchemaConfig` bridge in `epistemetrics.adapters.contracts` (`epistemetrics[contracts]`). `episteme_pipeline/utils/` delegates to `epistemetrics` rather than duplicating math.

4. **Run Usage & Conformal Decision Telemetry Producers (`episteme_contracts/runs.py` & `episteme_pipeline/events/observers.py`):**
   - Add pure `RunUsageSummary` (`billed_prompt_tokens`, `billed_completion_tokens`, `cached_prompt_tokens`, `cached_completion_tokens`, `prompt_tokens`, `completion_tokens`, `cached_llm_hits`, `stage_latencies_seconds`, `estimated_billed_cost_usd`, `estimated_total_cost_usd`, `model_pricing_metadata`) onto `RunManifest.usage_summary`.
   - Implement an always-on `UsageTelemetryObserver` in `episteme_pipeline/events/observers.py` (registered by default in `PipelineBuilder`) aggregating `LLMGenerationCompleted` (`cached=True` vs `cached=False`) and `PhaseCompleted` latencies so live runs populate `RunManifest.usage_summary` deterministically rather than leaving `CompositeObserver`'s event-count-only telemetry empty of token/cost data.
   - Persist per-item `ConformalDecisionRecord` logs (e.g., `<artifacts_dir>/{run_id}/conformal_decisions.jsonl` or `ArtifactKind.CONFORMAL_DECISION` / sidecar reader) and populate `RunManifest.decision_metrics` inside `ArtifactExecutionEngine` (from `ObservableDecisionEngine` / `DecisionEvaluationCompleted` + `DecisionGatingTriggered` events) so `CascadeView` hydrates cleanly from persisted runs without RAM-only state. Also add `manifest_store` and `artifact_store` fields to `StoragePorts` (`episteme_pipeline/runtime/ports.py`) so `ArtifactExecutionEngine` accepts injected stores via `PipelineBuilder`.

### 2.2 Seven Narrow Read-Only SRP Role-View Protocols & Persistence Ports in `episteme_contracts/protocols/evaluation.py`

Define explicit, zero-`Any` read-only role-view ports, store reader ports (`RunManifestReader`, `ArtifactReader`), `NLIVerifier` (3-class NLI protocol returning `(entailment, neutral, contradiction)` probabilities per `(premise, hypothesis)` pair, complementing the existing 1D relevance `CrossEncoder` in `episteme_contracts/protocols/models.py`), `ContextRetriever`, and generic evaluator protocols (`Evaluator[ViewT_contra, RefT_contra]`, `UnsupervisedEvaluator[ViewT_contra]`, `GraphAligner[ViewT_contra, RefT_contra]`):

1. **`GroundingView`:** `documents() -> Sequence[L1Document]`, `chunks() -> Sequence[L1Chunk]`, `anchored_spans() -> Sequence[AnchoredAssertion]`.
2. **`KnowledgeGraphView`:** `entities() -> Sequence[L2Entity]` (canonicalized $\pi_{L2}$), `conceptions() -> Sequence[EntityConception]`, `triples(scope: Literal["local", "global", "all"] = "all") -> Sequence[L2Triple]`, `equivalence_clusters() -> Mapping[str, frozenset[str]]`.
3. **`ArgumentGraphView`:** `atoms() -> Sequence[TheoryAtom]` (canonicalized $\pi_{L3}$), `relations() -> Sequence[TheoryRelation]`, `reified_inferences() -> Sequence[ReifiedInferenceView]`, `atoms_by_perspective(perspective: str) -> Sequence[TheoryAtom]`, `fusion_clusters() -> Mapping[str, frozenset[str]]`.
4. **`TheoryNetView`:** `theory_net() -> TheoryNet`, `subgraph_query() -> TheorySubgraphQuery`, `enrichments() -> Sequence[TenabilitySummary]`.
5. **`CascadeView`:** `conformal_records(stage_key: str | None = None) -> Sequence[ConformalDecisionRecord]`, `verification_verdicts() -> Sequence[VerificationVerdictSummary]`, `signature_ledger() -> FormalSignatureLedger | None`, `operationalized_scenarios() -> Sequence[ScenarioSummary]`.
6. **`RetrievalView`:** `graph_reader() -> GraphReader`, `cost_profile() -> CostLatencyProfile`.
7. **`TemporalTrajectoryView`:** `epoch_snapshots() -> Sequence[TheoryNetView]`, `cost_profile() -> CostLatencyProfile`.

Every `Evaluator`, `UnsupervisedEvaluator`, `ContextRetriever`, `NLIVerifier`, and `GraphAligner` inherits `Fingerprintable` from `episteme_contracts.fingerprint`.

### 2.3 Extract `packages/episteme-eval/` & Staged Cutover of `episteme_pipeline/evaluation/`

1. Scaffold `packages/episteme-eval/` (`src/episteme_eval/` layout, `requires-python = ">=3.13"`):
   - Core `[project].dependencies`: `episteme-contracts`, `epistemetrics[contracts]`, `networkx>=3.6.1`, `numpy>=2.5.3`, `scipy>=1.15.0`, `pyyaml>=6.0`, `tiktoken>=0.9.0`. **Zero `episteme-pipeline`, LLM, Neo4j, or `scikit-learn` dependencies** (confusion matrices and summary stats use pure `numpy`/`scipy`).
   - `[project.optional-dependencies]`:
     - `pipeline = ["episteme-pipeline"]`
     - `nli = ["transformers>=4.46", "torch>=2.5"]` *(frozen external 3-way NLI cross-encoder backend for `NLIVerifier`)*
     - `bertscore = ["bert-score>=0.3.13"]` *(optional exact ExplaGraphs/PiVe/Ghanem & Cruz `G-BS` & `GM-GBS`)*
     - `formal = ["episteme-formal"]` *(Phase B / Horizon 2 — Suite 12)*
     - `worldmodel = ["episteme-worldmodel"]` *(Phase B / Horizon 2 — Suite 12)*
     - `perf = ["pytest-benchmark>=5.1.0"]`
     - `measurements = ["pint>=0.24"]` *(Phase B — `LiteralMeasurementEvaluator`)*
     - `external-benchmarks = ["mteb==2.20.5", "ogb>=1.3.6"]`
   - Register CLI entrypoint `episteme-eval = "episteme_eval.cli:main"`.
2. **Staged Cutover Avoiding Broken Studio Tests (`packages/episteme-studio/tests/test_evaluation_backend.py`):**
   - `episteme-studio`'s 3,671-line `evaluation_adapter.py` (tested by 1,733 lines in `test_evaluation_backend.py`) directly instantiates legacy symbols (`EvaluationHarness`, `BaselineNaiveKG`, `BaselineTextRAG`, `ExtrinsicRetrievalEvaluator`, `compute_run_comparisons`) that do not exist until `WP-2`–`WP-6` and have incompatible signatures—so a "mechanical import repoint" in `WP-1` is not possible.
   - Therefore, in `WP-1`: scaffold `packages/episteme-eval/`, register it in `pyproject.toml`, `Dockerfile`, `zensical.toml`, and `tests/architecture/`, and **defer deleting `packages/episteme-pipeline/src/episteme_pipeline/evaluation/` (and removing `"eval"` from `episteme-pipeline/pyproject.toml` + `test_package_boundaries.py#L173`) to the end of `WP-6` final cutover**, paired with updating `episteme-studio`'s `evaluation_adapter.py` (`ISSUE-133` / `episteme-studio[worker]` cutover) so root workspace `pytest` remains green throughout `WP-1`–`WP-6`.
3. Register `episteme-eval[pipeline,perf]` in root [`pyproject.toml`](../../pyproject.toml) workspace dependencies/testpaths, update [`Dockerfile`](../../Dockerfile) and [`zensical.toml`](../../zensical.toml) (`mkdocstrings` paths), and extend [`tests/architecture/test_package_boundaries.py`](../../tests/architecture/test_package_boundaries.py) (adding `"contextvars"`, `"contextlib"` to `_CONTRACTS_ALLOWED_ROOTS` and asserting `episteme-eval` core has zero `episteme_pipeline` imports) + [`test_no_getattr_dispatch.py`](../../tests/architecture/test_no_getattr_dispatch.py) to cover `packages/episteme-eval/src/episteme_eval/`.

---

## 3. Acceptance Criteria

- [ ] `episteme_contracts.evaluation`, `episteme_contracts.protocols.evaluation` (including 3-class `NLIVerifier`, `StructuredLLM`, and higher-order `EdgeAlignment`), `episteme_contracts.events_bus` (`contextvars`), `episteme_contracts.artifact_payloads`, `episteme_contracts.artifact_codecs`, `episteme_contracts.artifact_projection` (including `TheorySubgraphQuery`, zero filesystem I/O in `episteme-contracts`), and `SchemaConfig` (`symmetric_relations`, `inverse_relations`, `functional_relations`) pass `test_episteme_contracts_imports_only_stdlib_and_pydantic` with 100% NumPy-style docstrings and `py.typed` compliance.
- [ ] `epistemetrics` hosts shared numpy similarity helpers and pure `TheoryGraph` $Z_1$ grounding math while keeping zero core workspace sibling dependencies (`test_optional_extras_and_leaf_package_isolation` passes).
- [ ] `packages/episteme-eval/` installs cleanly in an isolated virtualenv without `episteme-pipeline`, `neo4j`, `langfuse`, or `llama-index-*`, hydrates a persisted run directory via `episteme-eval`'s `JsonRunManifestReader`/`JsonArtifactReader` + `episteme-contracts`'s `ArtifactStateProjector`, and runs offline evaluation unit tests with `--disable-socket` (with optional `[nli]` extra cleanly isolated).
- [ ] `UsageTelemetryObserver` is registered by default in `PipelineBuilder` and populates non-zero `RunUsageSummary` (separating billed vs. cached tokens/USD) and persisted `ConformalDecisionRecord` logs + `RunManifest.decision_metrics`.
- [ ] At final `WP-6` cutover (paired with Studio adapter migration), `packages/episteme-pipeline/src/episteme_pipeline/evaluation/` and `run_manifest.schema.yaml` are completely removed (`[NO LEGACY]`), `"eval"` is removed from `episteme-pipeline/pyproject.toml` and `test_package_boundaries.py`, and `episteme-pipeline` never imports `episteme_eval`.
- [ ] `test_no_getattr_dispatch.py` enforces zero `getattr` / `hasattr` calls across all 5 workspace `src/` trees (`contracts`, `epistemetrics`, `pipeline`, `eval`, `studio`).
