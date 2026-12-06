# [ISSUE-128] Port-Injected `RunSnapshotLoader`, `OptimalBipartiteAligner` (`GraphAlignment`), Caching & Observable Hooks

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-128` |
| **Domain / Category** | `15-Scientific Evaluation & Benchmarking` (`WP-2` — Hexagonal Snapshot Loading, Bipartite Alignment & Observability) |
| **Target Package(s)** | `packages/episteme-eval/` (`hydration/`, `alignment/`, `observability/`, `orchestration/`), `packages/episteme-pipeline/` (`runs/observability.py`) |
| **Priority** | **Critical** (Fixes Broken `build_graph=True` & Raw-ID Alignment Bugs; Unblocks `ISSUE-129`, `ISSUE-130` & `ISSUE-134`) |
| **Status** | `Open` |
| **Roadmap Horizon** | Horizon 1 |
| **Prerequisites** | [ISSUE-127](ISSUE-127-evaluation-contracts-typed-scopes-and-package-extraction.md) |
| **Governing ADR & Plan** | [ADR-0027 Proposal](ADR-0027-PROPOSAL-contract-driven-hexagonal-evaluation-and-benchmark-architecture.md) \| [Execution Plan (`WP-2`)](EXECUTION-PLAN.md) |

---

## 1. Architectural Problem Statement

Three systemic flaws in the legacy harness invalidated end-to-end evaluation runs and violated Hexagonal Dependency Inversion:

1. **Silent Empty-Graph Hydration on Live Pipeline Runs:**
   In legacy [`harness.py#L348-L373`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/harness.py#L348-L373), `pipeline.run()` returned `ExecutionResult(manifest, report)` (which carries no `.artifacts` attribute) while [`evaluation/pipelines.py#L166`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/pipelines.py#L166) projected into a private, discarded `InMemoryGraphStore()`. Consequently, `evaluate_manifest(..., build_graph=True)` silently fell through to `ArtifactCollection(artifacts=[])` and `token_cost = 0.0`.
2. **Hardcoded Concrete Stores, Pipeline-Coupled Projection & Missing Cost Telemetry:**
   - Encapsulating concrete `JsonRunManifestStore` and `JsonArtifactStore` defaults inside the loader itself violates Hexagonal Dependency Inversion, while projecting artifacts through `episteme_pipeline`'s `Phase1`–`Phase4ArtifactsView` and `ArtifactSubgraphReader` prevents `episteme-eval` core from hydrating persisted runs without installing `episteme-pipeline`.
   - Meanwhile `CompositeObserver.get_observer_telemetry()` records only `events_delivered`/`observer_errors`, yielding `0.0` token/USD telemetry unless `RunManifest.usage_summary` is populated by `UsageTelemetryObserver`.
3. **Conflated, Greedy & Inconsistent Graph Alignment:**
   - Legacy `GraphBERTScoreEvaluator` ([`gm_gbs.py#L82-L90`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/scorers/gm_gbs.py#L82-L90)) performed greedy many-to-one matching (`argmax` per row), allowing duplicate predicted edges to match a single gold edge and report `score = 1.0`.
   - Even 1-to-1 greedy sorting can miss globally optimal assignments when a high local match steals another node's only partner; conversely, hard-gating Pass-2 edge alignment solely on Pass-1 node alignment can double-penalize valid extracted triples when an entity-linking pass misses a node.
   - Legacy `ModelScorer`, `CalibrationScorer`, and `ExtrinsicRetrievalEvaluator` shared no `GraphAlignment`, causing raw runtime UUIDs to mismatch benchmark IDs (`str:M_CPM_Newton2`, `a1`) and corrupt ECE/MRR.
4. **Missing Required System Hooks (`AGENTS.md` §2):** Evaluators lacked `Fingerprintable` implementations, alignment caching, structured lifecycle events, and Langfuse trace attachment.

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Hexagonal `RunSnapshotLoader` & `RunSnapshot` (`episteme_eval/hydration/`)

Implement `RunSnapshotLoader` strictly following Dependency Inversion and **zero `episteme-pipeline` imports**:

- **Strict `__init__` Port Injection (No Concrete Store Defaults Inside Loader):**
  ```python
  class RunSnapshotLoader:
      def __init__(
          self,
          *,
          manifest_reader: RunManifestReader,
          artifact_reader: ArtifactReader,
          embedding_model: EmbeddingModel | None = None,
      ) -> None: ...
  ```
- **Composition-Root Convenience Factory (`EvaluationSuiteBuilder.from_json_dirs(...)`):**
  Only the outer composition root / CLI constructs `episteme_contracts`'s pure stdlib `JsonRunManifestReader(runs_dir)` and `JsonArtifactReader(artifacts_dir)` and injects them into `RunSnapshotLoader`. Unit tests inject `InMemoryRunManifestStore` + `InMemoryArtifactStore` with zero filesystem I/O.
- **Loading Modes Producing Immutable `RunSnapshot` (Exposing the 7 SRP Role Views):**
  1. **`async def load_snapshot(self, run_id: str) -> RunSnapshot`:**
     - Reads `RunManifest` via `self.manifest_reader.read_manifest(run_id)` and loads all envelopes via `await self.artifact_reader.list_run_artifacts(run_id)`.
     - Asserts artifact count consistency against `RunManifest` / `ExecutionResult.report.artifact_counts_by_kind`, making silent empty-graph evaluation impossible.
     - Projects pure artifact payloads through `episteme_contracts.artifact_projection.ArtifactStateProjector` (preserving Stage-4 $\pi_{L2}$ canonicalization and Stage-7 $\pi_{L3}$ fusion with zero `episteme-pipeline` dependency), binds `RetrievalView.graph_reader()` to `InMemoryEmbeddingGraphReader` (numpy cosine search over hydrated entities/atoms using the run's `EmbeddingModel`, with optional `ArtifactSubgraphReader`/`Neo4jGraphReader` when `[pipeline]`/`[neo4j]` are installed), and harvests real token counts, cache hits, stage latencies, and System-1 fast-exit rates from `RunManifest.usage_summary`, `RunManifest.phase_records`, and `RunManifest.decision_metrics` into `CostLatencyProfile` (marking `provenance.authoritative = False` if `usage_summary` is missing on a live run).
  2. **`load_from_external_prediction(path_or_dict, schema) -> RunSnapshot`:**
     - Hydrates standalone JSON / JSON-LD Knowledge Graphs or Theory-Nets produced by external baselines or competing frameworks without requiring `episteme-pipeline` (setting `provenance.authoritative = False` unless manifest hashes are supplied).

### 2.2 Dual-Mode Exact 1-to-1 `OptimalBipartiteAligner` Suite (`episteme_eval/alignment/`)

Separate correspondence resolution from scoring via composable `GraphAligner` implementations backed by exact Kuhn-Munkres maximum-weight 1-to-1 bipartite assignment (`scipy.optimize.linear_sum_assignment`; Kuhn, 1955) maximizing $\sum_{i,j} S_{ij} X_{ij}$. **`GraphAlignment` and `SPLIT_PARTITION` MUST remain 100% deterministic and non-LLM:**

1. **`OptimalBipartiteTripleAligner` (`KnowledgeGraphView` & `ArgumentGraphView`):**
   - **Canonical Reciprocal / Redundant Edge Deduplication:** Normalize symmetric/inverse relation pairs and duplicate triples prior to alignment/scoring so redundant or reverse triples cannot artificially inflate link/alignment precision and recall (Akrami et al., 2020; Xue & Zou, 2023 §4.2.2).
   - **Pass 1 (Node Alignment $\pi_V$):** Computes pairwise node similarity combining normalized surface/canonical names, `EmbeddingModel` cosine similarity (`l2_normalize` / `cosine_similarity_matrix`), ontological type compatibility, and `TextAnchor` character-span IoU when available. Solves `linear_sum_assignment(-S_nodes)` gated by an **encoder-calibrated** `node_sim_threshold` to emit 1-to-1 `NodeAlignment` records (`EXACT`, `SOFT_MATCH`, `BORDERLINE`, `SPURIOUS`, `OMITTED`).
   - **Deterministic Granularity Split-Span Tolerance (`1-to-k` Atomic Decomposition Check):** When a gold assertion is matched by $\hat{v}_1$ and sibling predicted assertions $\hat{v}_2, \dots, \hat{v}_k$ partition the same deterministic `TextAnchor` character span (optionally verified by a frozen local non-LLM NLI cross-encoder), tag them as `AlignmentStatus.SPLIT_PARTITION` rather than penalizing valid atomic decomposition as `SPURIOUS`. Downstream evaluators MUST always report strict 1-to-1 $F_1$ alongside split-tolerant $F_1$.
   - **Dual-Mode Pass 2 (Edge Alignment $\pi_E$):** Verbalizes each directed edge $e = (u, r, v)$ in context (`f"{u.name} [{u.label}] --{r}--> {v.name} [{v.label}]"`) rather than embedding bare predicate strings, and computes **both**:
     1. *Graph-Consistent Edge Alignment:* Gates candidate edge pairs by Pass-1 endpoint alignment ($\pi_V(u), \pi_V(v)$) and solves 1-to-1 `linear_sum_assignment(-S_edges)` (testing true graph-identity + linking consistency).
     2. *Standalone Contextualized Triple Alignment:* Solves 1-to-1 `linear_sum_assignment(-S_triples)` directly over verbalized `(u.name, r, v.name)` triples without hard Pass-1 node gating, decoupling extraction fidelity from entity-linking errors.
     Both modes record `EdgeAlignment` entries gated by an encoder-calibrated `edge_sim_threshold` (never a hardcoded `0.95` bi-encoder constant).
   - **Pass 3 (Property-Graph Attribute Fidelity `AttributeAgreementMatrix`; Kropshofer & Wöß, 2026 §7.5):** Keeping Passes 1–2 structural so attribute bugs do not break correspondence, scores exact/normalized attribute agreement across matched $(\hat{v}, v^*)$ and $(\hat{e}, e^*)$ pairs on `intensional_mode`, `attributed_to`, `scope_type`, `epistemic_status`, `temporal_bounds`, and `measurements`, storing per-field residuals inside `GraphAlignment`.
2. **`OptimalStructuralistAligner` (`TheoryNetView`):**
   - Wraps `epistemetrics` Bourbaki model-class similarity (`_compute_node_match_similarity` across $\mathcal{M}_p, \mathcal{M}, \mathcal{M}_{pp}, GC, I_0$), replacing greedy sorting in [`epistemetrics/epistemic/model_evaluation.py#L743-L758`](../../packages/epistemetrics/src/epistemetrics/epistemic/model_evaluation.py#L743-L758) with exact class-stratified Kuhn-Munkres assignment and exporting `GraphAlignment`.
3. **Human Curation Override Integration:**
   - Accepts optional `EpistemicCurationLedger`: `must_link` / adjudicated pairs lock $S_{ij} = 1.0$ (`AlignmentStatus.CURATED_MATCH`), while `cannot_link` / rejected pairs mask $S_{ij} = -\infty$.
4. **Content-Addressed `GraphAlignmentCache` (`FingerprintExcluded` Sink):**
   - Caches serialized `GraphAlignment` JSON artifacts under `<reports_dir>/_alignment_cache/<fingerprint>.json` keyed by `stable_fingerprint((view_output_fp, gold_fp, aligner.fingerprint(), curation_ledger_fp))`.

### 2.3 Composition-Root Decorator Hooks (`ensure_observable_evaluator`)

Following [`design_patterns_and_standards.md` §3.3](../../docs/architecture/design_patterns_and_standards.md#L78-L80), implement `ObservableEvaluatorDecorator` and `ObservableAlignerDecorator` applied exclusively at `EvaluationSuiteBuilder.build()`:
- Verifies `find_components(evaluator)` discovers all nested `Fingerprintable` models/configs (including `@dataclass(slots=True)` bundles).
- Emits `EvaluationStarted`, `AlignmentCompleted`, `EvaluatorSliceCompleted`, and `EvaluationCompleted` events via `contextvars`-bound `EventEmitter`, logs structured timings via `logging.getLogger(__name__)`, and attaches run-linked scores when `LangfuseObserver` is active.

---

## 3. References

- Akrami, F., Saeef, M. S., Zhang, Q., Hu, W., & Li, C. (2020). Realistic Re-evaluation of Knowledge Graph Completion Methods: An Experimental Study. *ACM SIGMOD*, 1995–2010.
- Kropshofer, J., & Wöß, W. (2026). Knowledge Graph Quality Revisited: Recent Methods, Emerging Trends, and Open Challenges. *Applied Computing Review*, 26(3), 34–49 (§7.5).
- Kuhn, H. W. (1955). The Hungarian Method for the Assignment Problem. *Naval Research Logistics Quarterly*, 2(1–2), 83–97.
- Xue, B., & Zou, L. (2023). Knowledge Graph Quality Management: A Comprehensive Survey. *IEEE Transactions on Knowledge and Data Engineering*, 35(5), 4969–4988.

---

## 4. Acceptance Criteria

- [ ] `RunSnapshotLoader.__init__` accepts `RunManifestReader` and `ArtifactReader` protocols with zero concrete `Json*Store` instantiation inside the loader and zero `episteme-pipeline` imports; unit tests verify full loading using `InMemoryRunManifestStore` + `InMemoryArtifactStore`.
- [ ] Live `build_graph=True` integration test loads 100% of emitted Stage 1–8 and `PostForwardStage` artifacts via `ArtifactStateProjector` and harvests real `CostLatencyProfile` token/latency metrics from `RunManifest.usage_summary`.
- [ ] `OptimalBipartiteTripleAligner` enforces strict global 1-to-1 bipartite matching in both graph-consistent and standalone contextualized triple modes: duplicating a predicted edge $k$ times against 1 gold edge yields `1` matched edge and `k - 1` `SPURIOUS` edges, deduplicates reciprocal/redundant triples prior to scoring, handles deterministic non-LLM `SPLIT_PARTITION` span decompositions, uses calibrated thresholds, emits Pass-3 property-graph `AttributeAgreementMatrix` scores, and outperforms row-wise greedy on conflicting bipartite weights.
- [ ] `GraphAlignmentCache` achieves deterministic 100% cache hit on repeated evaluations with identical `(view, gold, aligner, curation_ledger)` fingerprints and invalidates when thresholds or `EmbeddingModel` change.
- [ ] Every aligner, retriever, and evaluator is wrapped via `ensure_observable_evaluator()` emitting `EvaluationStarted` / `AlignmentCompleted` / `EvaluatorSliceCompleted` / `EvaluationCompleted` events and recording `evaluator_fingerprints` in `ProvenanceBinding`.
