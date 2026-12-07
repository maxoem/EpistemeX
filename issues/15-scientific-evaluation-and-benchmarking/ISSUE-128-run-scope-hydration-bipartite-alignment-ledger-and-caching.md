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
   - **Even 1-to-1 greedy sorting or naive surplus subtraction can fail:** Greedy sorting misses globally optimal assignments when a high local match steals another node's only partner, while subtracting $\tau_{\min}$ ($W_{ij} = \max(0, S_{ij} - \tau_{\min})$) penalizes matching cardinality by $\tau_{\min}|M|$ and can sacrifice two valid matches for one slightly higher match. Conversely, hard-gating Pass-2 edge alignment solely on Pass-1 node alignment can double-penalize valid extracted triples when an entity-linking pass misses a node.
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
  Concrete stdlib disk readers (`JsonRunManifestReader(runs_dir)` and `JsonArtifactReader(artifacts_dir)`) live in `episteme_eval/hydration/readers.py` (zero `episteme-pipeline` import and zero disk I/O inside `episteme-contracts`) and are instantiated strictly at the outer composition root / CLI and injected into `RunSnapshotLoader`. Unit tests inject `InMemoryRunManifestStore` + `InMemoryArtifactStore` with zero filesystem I/O.
- **Loading Modes Producing Immutable `RunSnapshot` (Exposing the 7 SRP Role Views):**
  1. **`async def load_snapshot(self, run_id: str) -> RunSnapshot`:**
     - Reads `RunManifest` via `self.manifest_reader.read_manifest(run_id)` and loads all envelopes via `await self.artifact_reader.list_run_artifacts(run_id)`.
     - Asserts artifact count consistency against `RunManifest` / `ExecutionResult.report.artifact_counts_by_kind`, making silent empty-graph evaluation impossible.
     - Projects pure artifact payloads through `episteme_contracts.artifact_projection.ArtifactStateProjector` (preserving Stage-4 $\pi_{L2}$ canonicalization, Stage-7 $\pi_{L3}$ fusion, and `TheorySubgraphQuery` with zero `episteme-pipeline` dependency), binds `RetrievalView.graph_reader()` to `InMemoryEmbeddingGraphReader` (numpy cosine search over hydrated entities/atoms using `epistemetrics.core.similarity` and the run's `EmbeddingModel`, with optional `ArtifactSubgraphReader`/`Neo4jGraphReader` when `[pipeline]`/`[neo4j]` are installed), hydrates `CascadeView` from persisted `ConformalDecisionRecord` logs + `RunManifest.decision_metrics`, and harvests real billed-vs-cached token counts, cache hits, stage latencies, and System-1 fast-exit rates from `RunManifest.usage_summary`, `RunManifest.phase_records`, and `RunManifest.decision_metrics` into `CostLatencyProfile` (marking `provenance.authoritative = False` if `usage_summary` is missing on a live run).
  2. **`load_from_external_prediction(path_or_dict, schema) -> RunSnapshot`:**
     - Hydrates standalone JSON / JSON-LD Knowledge Graphs or Theory-Nets produced by external baselines or competing frameworks without requiring `episteme-pipeline` (setting `provenance.authoritative = False` unless manifest hashes are supplied).

### 2.2 Dual-Mode 3-Pass Exact 1-to-1 `OptimalBipartiteAligner` Suite (`episteme_eval/alignment/`)

Separate correspondence resolution from scoring via composable `GraphAligner` implementations backed by exact Kuhn-Munkres maximum-weight 1-to-1 bipartite assignment (`scipy.optimize.linear_sum_assignment`; Kuhn, 1955). To **provably** maximize valid matched cardinality $|M|$ first and break ties by total similarity $\sum S_{ij}$ (avoiding the cardinality-penalty bug of $W_{ij} = \max(0, S_{ij} - \tau_{\min})$), discrete $\tau_{\min}$-gated passes maximize $\sum_{i,j} W_{ij} X_{ij}$ over:
$$W_{ij} = (C + S_{ij}) \cdot \mathbb{I}[S_{ij} \ge \tau_{\min}], \qquad C = \min(m, n) + 1$$
for $S_{ij} \in [0, 1]$, discarding any assigned dummy pair with $W_{ij} = 0$ after solving `linear_sum_assignment(-W)` (since gaining $+1$ valid match adds $\ge C > \min(m,n)$, cardinality is strictly prioritized over similarity). A separate unthresholded assignment maximizing $\sum_{i,j} \max(0, S_{ij}) X_{ij}$ is also emitted for threshold-free continuous Soft $F_1$ (`ISSUE-129`). **`GraphAlignment` and `SPLIT_PARTITION` MUST remain 100% deterministic and non-LLM (using `TextAnchor` span containment plus optional external frozen `NLIVerifier`):**

1. **`OptimalBipartiteTripleAligner` (`KnowledgeGraphView` & `ArgumentGraphView`):**
   - **Schema-Declared Symmetric/Inverse Deduplication & Directionality Tracking:** Deduplicate *only* exact duplicate triples, `SchemaConfig.symmetric_relations` (e.g., `CONTRADICTS`, `COHERES_WITH`, `empiricallyEquivalent`), and explicitly declared `SchemaConfig.inverse_relations` pairs (e.g., `PART_OF` $\leftrightarrow$ `HAS_PART`) prior to alignment/scoring (Akrami et al., 2020; Xue & Zou, 2023 §4.2.2). Asymmetric reversed edges (e.g., `(B, SUBCLASS_OF, A)` vs. `(A, SUBCLASS_OF, B)`) are **never** merged and are tracked explicitly via a **`directionality_inversion_rate`** error metric.
   - **Pass 1 (Node Alignment $\pi_V$):** Computes pairwise node similarity combining normalized surface/canonical names, `EmbeddingModel` cosine similarity (`epistemetrics.core.similarity.l2_normalize` / `cosine_similarity_matrix`), ontological type compatibility, and `TextAnchor` character-span IoU when available. Solves `linear_sum_assignment(-W_nodes)` with $W_{ij} = (C + S_{ij}) \cdot \mathbb{I}[S_{ij} \ge \tau_{\text{node}}]$ (where $\tau_{\text{node}}$ is calibrated via a versioned, topic-disjoint paraphrase/non-paraphrase fixture and ROC-AUC meta-validation; Haurel et al., 2026) to emit 1-to-1 `NodeAlignment` records (`EXACT`, `SOFT_MATCH`, `BORDERLINE`, `SPURIOUS`, `OMITTED`).
   - **Deterministic Granularity Split-Span Tolerance (`1-to-k` Atomic Decomposition & Signed 2-Hop Enthymeme Equivalence):** When a gold assertion is matched by $\hat{v}_1$ and sibling predicted assertions $\hat{v}_2, \dots, \hat{v}_k$ partition the same deterministic `TextAnchor` character span (optionally verified by an external frozen `NLIVerifier`), tag them as `AlignmentStatus.SPLIT_PARTITION` rather than penalizing valid atomic decomposition as `SPURIOUS`. Split-tolerant metrics MUST exclude `SPLIT_PARTITION` from false positives in Precision ($\text{P}_{\text{split}} = \frac{|M_{\text{exact/soft}}| + |\text{SPLIT\_PARTITION}|}{|V_{\text{pred}}|}$) while **capping each gold node's Recall contribution at `1`** ($\text{R}_{\text{split}} \le 1.0$). Additionally, allow 2-hop transitive equivalence *only* across unanchored implicit enthymeme atoms inserted by `ClosedLoopRefinementStage` under **strict signed polarity composition** (`+ ∘ + -> +` and `+ ∘ - -> -`; strictly forbidding `- ∘ - -> -`, since attacking an attacker is a defense, not an attack). Downstream evaluators MUST always report strict 1-to-1 $F_1$ alongside split-tolerant $F_1$.
   - **Hierarchical Dual-Mode Pass 2a & 2b (First-Order Hyperedges $\pi_E$ & Higher-Order Edges $\pi_{E^{(2)}}$):** Verbalizes each first-order edge or multi-premise hyperedge (`pred_premise_ids` $\to$ `pred_target_id`, `target_kind="node"`) in context (`f"{' & '.join(p.name for p in premises)} --{r}--> {target.name}"`) rather than embedding bare predicate strings, and computes **both**:
     1. *Graph-Consistent Edge Alignment (Pass 2a $\to$ Pass 2b):* Pass 2a gates candidate first-order edges/hyperedges by Pass-1 endpoint alignment ($\pi_V$ node matching, using premise-set Jaccard + target match for multi-premise `TheoryInference` hyperedges) and solves 1-to-1 `linear_sum_assignment(-W_edges)`. Pass 2b then aligns higher-order relations targeting another relation (`UNDERCUTS`, `BACKS`, `target_kind="edge"`, where `TheoryRelation.target_relation_id` / generalized `undercuts_relation_id` targets a Pass-2a edge) conditioned on Pass-2a target alignment $\pi_E$.
     2. *Standalone Contextualized Triple Alignment:* Solves 1-to-1 `linear_sum_assignment(-W_triples)` directly over verbalized `(premises, r, target)` tuples without hard Pass-1 node gating, decoupling extraction fidelity from entity-linking errors.
     Both modes record higher-order `EdgeAlignment` entries (`pred_premise_ids`, `pred_target_id`, `target_kind`) gated by a topic-disjoint ROC-AUC-calibrated `edge_sim_threshold` (never a hardcoded `0.95` bi-encoder constant), emit an unthresholded continuous alignment for threshold-free Soft $F_1$, and are accompanied by a deterministic zero-embedding **Token-Overlap Soft $F_1$** anchor (full + $\ge 50\%$ token overlap).
   - **Pass 3 (Property-Graph Attribute Fidelity `AttributeAgreementMatrix`; Kropshofer & Wöß, 2026 §7.5):** Keeping Passes 1–2 structural so attribute bugs do not break correspondence, scores exact/normalized attribute agreement across matched $(\hat{v}, v^*)$ and $(\hat{e}, e^*)$ pairs on `intensional_mode`, `attributed_to`, `scope_type`, `epistemic_status`, and `measurements` (with `temporal_bounds` deferred to Phase B / Suite 17 `ISSUE-136`), storing per-field residuals plus aligned coverage recall inside `GraphAlignment`.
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
- Haurel, M., Brun, A., & d'Aquin, M. (2026). Towards an Evaluation Framework for Generated Formal Knowledge. *ESWC 2026 Workshop on Evaluation of Language Models in Knowledge Engineering* (CEUR-WS Vol. 4246).
- Kabal, O., Harzallah, M., Guillet, F., Takeda, H., & Ichise, R. (2026). A Unified Benchmark for Evaluating Knowledge Graph Construction Methods and Graph Neural Networks. *arXiv:2605.05476*.
- Kropshofer, J., & Wöß, W. (2026). Knowledge Graph Quality Revisited: Recent Methods, Emerging Trends, and Open Challenges. *Applied Computing Review*, 26(3), 34–49 (§7.5).
- Kuhn, H. W. (1955). The Hungarian Method for the Assignment Problem. *Naval Research Logistics Quarterly*, 2(1–2), 83–97.
- Xue, B., & Zou, L. (2023). Knowledge Graph Quality Management: A Comprehensive Survey. *IEEE Transactions on Knowledge and Data Engineering*, 35(5), 4969–4988.

---

## 4. Acceptance Criteria

- [ ] `RunSnapshotLoader.__init__` accepts `RunManifestReader` and `ArtifactReader` protocols with zero concrete `Json*Store` instantiation inside the loader and zero `episteme-pipeline` imports (with `JsonRunManifestReader`/`JsonArtifactReader` living in `episteme-eval/hydration/`); unit tests verify full loading using `InMemoryRunManifestStore` + `InMemoryArtifactStore`.
- [ ] Live `build_graph=True` integration test loads 100% of emitted Stage 1–8 and `PostForwardStage` artifacts via `ArtifactStateProjector` and harvests real `CostLatencyProfile` token/latency metrics from `RunManifest.usage_summary`.
- [ ] `OptimalBipartiteTripleAligner` enforces 3-pass global 1-to-1 bipartite matching (nodes $\pi_V$ $\to$ first-order edges/hyperedges $\pi_E$ $\to$ higher-order `UNDERCUTS`/`BACKS` $\pi_{E^{(2)}}$) using lexicographic cardinality-preserving weights $(C + S_{ij})\cdot\mathbb{I}[S_{ij} \ge \tau_{\min}]$ ($C = \min(m, n) + 1$) in both graph-consistent and standalone contextualized triple modes (plus unthresholded $\max(0, S_{ij})$ alignment for continuous Soft $F_1$): duplicating a predicted edge $k$ times against 1 gold edge yields `1` matched edge and `k - 1` `SPURIOUS` edges, deduplicates strictly `SchemaConfig`-declared symmetric/inverse pairs while flagging reversed asymmetric edges in `directionality_inversion_rate`, handles deterministic non-LLM `SPLIT_PARTITION` (with recall capped at 1) + strictly signed 2-hop enthymeme equivalence (forbidding `- ∘ - -> -`), calibrates thresholds on a versioned topic-disjoint ROC-AUC fixture, emits Pass-3 `AttributeAgreementMatrix` scores with coverage recall, and outperforms row-wise greedy on conflicting bipartite weights.
- [ ] `GraphAlignmentCache` achieves deterministic 100% cache hit on repeated evaluations with identical `(view, gold, aligner, curation_ledger)` fingerprints and invalidates when thresholds or `EmbeddingModel` change.
- [ ] Every aligner, retriever, and evaluator is wrapped via `ensure_observable_evaluator()` emitting `EvaluationStarted` / `AlignmentCompleted` / `EvaluatorSliceCompleted` / `EvaluationCompleted` events and recording `evaluator_fingerprints` in `ProvenanceBinding`.
