# [ISSUE-129] Scoped Domain Evaluators: Grounding, Knowledge Graphs, Argument Hypergraphs, Confusion Matrices, Theory-Nets & Calibration

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-129` |
| **Domain / Category** | `15-Scientific Evaluation & Benchmarking` (`WP-3` — Core Domain Evaluators, Confusion Matrices & Metric Soundness) |
| **Target Package(s)** | `packages/episteme-eval/` (`evaluators/`), `packages/epistemetrics/` (`epistemic/model_evaluation.py`) |
| **Priority** | **High** (Repairs Accuracy, Calibration & Retrieval Scorers + Adds Multiclass & Reasoning-Faithfulness Confusion Matrices) |
| **Status** | `Open` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Prerequisites** | [ISSUE-127](ISSUE-127-evaluation-contracts-typed-scopes-and-package-extraction.md), [ISSUE-128](ISSUE-128-run-scope-hydration-bipartite-alignment-ledger-and-caching.md) |
| **Governing ADR & Plan** | [ADR-0027 Proposal](ADR-0027-PROPOSAL-contract-driven-hexagonal-evaluation-and-benchmark-architecture.md) \| [Execution Plan (`WP-3`)](EXECUTION-PLAN.md) |

---

## 1. Architectural Problem Statement

Existing scorers in `episteme_pipeline/evaluation/` suffer from severe methodological flaws and omit critical pipeline capabilities (Stage-4 consolidation clustering, `EntityConception` sense splitting, Stage-6 reified hyperedges, `IntensionalMode`/perspective isolation, and multiclass classification/reasoning confusion matrices):

1. **Mislabeled, Uncalibrated "GM-GBS" & Missing Exact-Match Anchors:** [`gm_gbs.py#L68-L92`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/scorers/gm_gbs.py#L68-L92) embeds bare predicate strings (`data="label"`), computes greedy many-to-one precision only, and mislabels bi-encoder cosine matching at an uncalibrated `0.95` threshold as "GM-GBS" (whereas Saha et al., 2021, Han et al., 2023, and Ghanem & Cruz, 2025 define `G-BS` via token-level BERTScore and `GM-GBS` as graph-level fraction $> 0.95$). Evaluation also lacks unforgiving exact-match `T-F1` / `G-F1` anchors, and [`oep.py#L42-L43`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/scorers/oep.py#L42-L43) returns `hallucination_rate = 0.0` on empty predicted graphs (`|E_pred| == 0`).
2. **Calibration Scorer Fails on Runtime IDs & Mismatched Keys:** [`calibration.py#L208-L218`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/scorers/calibration.py#L208-L218) formats `TheoryAtom` predictions as `f"{data.id}::{data.component_type}"` while `extract_gold_keys` ([`calibration.py#L341-L343`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/scorers/calibration.py#L341-L343)) formats gold keys as `str(data.id)`, guaranteeing 0% match; on real runs with fresh UUIDs, raw-ID matching marks every predicted relation as a false positive (`label = 0`).
3. **Rigid Paired-List Grounding Scorer:** [`grounding.py#L404-L407`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/scorers/grounding.py#L404-L407) raises `ValueError` unless `len(reference_anchors) == len(predicted_anchors)` and never checks whether `verbatimQuote` actually exists inside `L1Chunk.text`.
4. **Extrinsic Retrieval Hash Fallback & Unmapped Runtime Nodes:** [`retrieval.py#L20-L56`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/scorers/retrieval.py#L20-L56) defaults to a 128-dim MD5 word-hash embedder and compares retrieved runtime `TheoryAtom` IDs directly against benchmark `gold_target_ids` without resolving `GraphAlignment`.
5. **No Classification Confusion Matrices or Reasoning-Faithfulness Diagnostics:** Episteme performs multiclass classification across entity/relation typing, `ACC`, `ARC`, `IntensionalMode`, and Bourbaki model classes, yet collapses errors into scalar F1 without per-class confusion matrices, `matthews_corrcoef`, or checks for "right label for ungrounded/hallucinated reasoning".

---

## 2. Evaluator Design, Role Views & Concrete Deliverables

All evaluators implement `Evaluator[TargetT, RefT]` or `UnsupervisedEvaluator[TargetT]` strictly typed to the narrow SRP role-view protocols (`GroundingView`, `KnowledgeGraphView`, `ArgumentGraphView`, `TheoryNetView`, `RetrievalView`), bind collaborators in `__init__`, implement `Fingerprintable.fingerprint()`, and consume the shared `GraphAlignment` ($\mathcal{A}$) from [`ISSUE-128`](ISSUE-128-run-scope-hydration-bipartite-alignment-ledger-and-caching.md). Unit tests construct lightweight `InMemoryKnowledgeGraphView` / `InMemoryArgumentGraphView` / `InMemoryTheoryNetView` adapters rather than adding runtime `isinstance` union branching inside evaluators (`design_patterns_and_standards.md` §1 & §5).

### 2.1 Layer 1 $\leftrightarrow$ Layer 2/3 Provenance: `MultiModalGroundingEvaluator` (`GroundingView`)
- **Evaluated Metrics:**
  - **Aligned Anchor IoU ($AG_{\text{IoU}}$):** Mean character-span, 2D `bbox`, tabular `(table_id, table_row, table_col)`, and `formula_id` IoU across `GraphAlignment`-matched assertion pairs (no equal-length list requirement).
  - **Reference-Free Verbatim Quote Faithfulness:** Percentage of extracted assertions whose `verbatimQuote` / `[char_start:char_end]` slice matches actual `L1Chunk.text`.
  - **Chunk-Boundary Split Error Rate:** Fraction of omitted gold spans (`AlignmentStatus.OMITTED`) straddling two consecutive `L1Chunk` boundaries (`error_bucket = "chunk_boundary_error"`).

### 2.2 Layer 2 Knowledge Graph Suite (`KnowledgeGraphView` — Phase A)
1. **`StrictExactTripleEvaluator` *(Mandatory Exact-Match Anchor)*:** Computes unforgiving exact-match `T-F1` (triple $F_1$), `G-F1` (exact whole-graph match), and strict span-level NER/RE $F_1$ under closed `SchemaConfig` so soft semantic scorers are always anchored against strict exact baselines.
2. **`SemanticTripleAlignScorer`, Deterministic `TokenOverlapTripleScorer` & Optional `LiteratureGBSEvaluator`:**
   - `TokenOverlapTripleScorer` provides a deterministic, zero-embedding soft baseline computing **Full Token-Overlap $F_1$** and **Partial ($\ge 50\%$ token) Overlap $F_1$** over subject/predicate/object spans (Al-Khatib et al., 2020).
   - `SemanticTripleAlignScorer` computes 1-to-1 Hungarian Soft Precision, Soft Recall, and Soft $F_1$ over entity-contextualized triples (reporting **both** graph-consistent $\pi_V$-gated and standalone triple alignments, stratified by `scope="local"`/`"global"`/`"all"`), emitting **both** threshold-free continuous similarity-weighted Soft $F_1$ (computed on the separate unthresholded $\max(0, S_{ij})$ optimal assignment so pairs in $(0, \tau_{\min})$ are not pre-pruned) AND **encoder-calibrated** thresholded Soft $F_1$ from $\mathcal{A}$ (threshold calibrated per `EmbeddingModel` on a versioned, **topic-disjoint** paraphrase/non-paraphrase split with ROC-AUC meta-validation rather than a hardcoded `0.95`; Haurel et al., 2026).
   - `LiteratureGBSEvaluator` (optional `episteme-eval[bertscore]` extra) implements exact ExplaGraphs / PiVe / Ghanem & Cruz (2025) token-level `G-BS` and graph-level `GM-GBS` (`G-BS > 0.95`) strictly for apples-to-apples T2KG paper comparisons.
3. **`GraphEditRateScorer` & `PolarityConcordanceEvaluator` (OWA/PCA-Stratified):**
   - Rejects Ghanem & Cruz (2025)'s mixed-denominator `Hall_Rate = h/n` (`n = matched + h + o`) and $O(n!)$ exact-string NetworkX OEP. Always reports **`empty_prediction_rate`**, **`schema_parse_failure_rate`**, and **`directionality_inversion_rate`** alongside `SER` and `OR` so empty outputs (`|E_pred| == 0`) or flipped asymmetric edges cannot masquerade as clean extractions.
   - Under `completeness_regime="exhaustive_cwa"`, computes Spurious Error Rate ($SER = |E_{\text{pred}}^{\text{unmatched}}| / |E_{\text{pred}}|$, framing unmatched predictions against gold as extraction/modeling errors rather than conflating them with ungrounded hallucinations), Omission Rate ($OR = |E_{\text{ref}}^{\text{unmatched}}| / |E_{\text{ref}}|$), and schema-driven polarity accuracy/conflict rates over $\mathcal{A}$ (always paired with aligned edge coverage recall).
   - Under `completeness_regime="core_only_owa"` (e.g., Full-Document Haystack STNB where gold graphs curate macro-claims only), executes a **Three-Stage OWA/PCA & Sampling Protocol** (Xue & Zou, 2023; Galárraga et al., 2013; Gao et al., 2019):
     1. *Stage A — Decorrelated Source-Span Grounding Sieve:* Check deterministic verbatim quote slice + local span entailment using an injected external frozen 3-class **`NLIVerifier`** (`episteme-eval[nli]`, e.g., DeBERTa-v3-NLI) or strictly cross-family verifier with entity-masked counterfactual endpoint/polarity swaps. **Using the evaluated pipeline's own `DecisionEngine` is strictly forbidden** to avoid circular LLM self-validation (Marchesin et al., 2025; Yuan et al., 2026; Kropshofer & Wöß, 2026 §7.1.3). Unmatched predictions failing source grounding are **Confirmed Extraction Errors**.
     2. *Stage B — Partial-Completeness Assumption (`PCA`, Functional Predicates Only):* Restrict PCA local closure strictly to `(subject, predicate)` pairs where `predicate in SchemaConfig.functional_relations` (Galárraga et al., 2013): unmatched predictions on a locally covered functional `(subject, predicate)` are scored `SPURIOUS`. Grounded predictions on **many-to-many** scientific predicates (`CAUSES`, `SUPPORTS`, `ATTACKS`, `PART_OF`) or on subjects uncovered by sparse gold $G$ are classified as `GROUNDED_OWA_SURPLUS` (reported separately without penalizing core Precision or `CalibrationEvaluator`).
     3. *Stage C — Clustered Spot-Sampling:* Supports stratified cluster sampling (`(predicate/type, confidence_bin)`) for human/oracle auditing on unlabeled runs with statistical precision bounds independent of total KG size (Gao et al., 2019).
4. **`ConsolidationClusterEvaluator` *(Covers Stages 4 & 5)*:** Evaluates entity consolidation clusters and `EntityConception` polysemy splits using **B-Cubed Precision, Recall, and $F_1$** (Bagga & Baldwin, 1998) and **V-Measure** (Rosenberg & Hirschberg, 2007), emitting `false_merge` and `polysemy_collapse` error buckets.
5. **`GraphHealthCheck` & `SchemaDefaultCollapseCheck` *(Lightweight Phase-A Structural & Attribute Guards)*:**
   - Computes pure-`networkx`, zero-LLM structural health metrics moved into Phase A (Kabal et al., 2026; Haurel et al., 2026): `connected_components`, `largest_component_ratio`, `isolated_node_rate`, `self_loop_rate`, `distinct_predicate_count`, `generic_relation_rate` (`RELATED_TO` dilution), and **query/conclusion reachability (`S_used`)** (fraction of extracted nodes/edges reachable by conclusions or queries).
   - Computes per-field null rates and default-value saturation across `L2Entity`/`TheoryAtom`/`TheoryRelation` attributes (`modal_prior`, `scope_type`, `epistemic_status`, `intensional_mode`, `attributed_to`) to catch silent prompt regressions ($\ge 95\%$ default collapse) without requiring Horizon-2 `ISSUE-147`.

### 2.3 Layer 3 Bipolar Argument Hypergraph: `ArgumentHypergraphEvaluator` (`ArgumentGraphView`)
- **ADU Identification $F_1$** (exact/normalized and soft span/embedding bipartite match via $\mathcal{A}$).
- **ASPIC+ Stratified Bipolar Attack & Stance $F_1$:** Reports overall `SUPPORTS_ARG`, `ATTACKS`, `UNDERCUTS` accuracy alongside ASPIC+ attack decomposition (Bhattacharjee & Anand, 2025) stratified strictly by the **gold graph's** structural role via $\pi_V$ (never noisy $G_{\text{pred}}$ topology, which conflates omitted support edges with undermining errors): **Premise-Undermining $F_1$** (gold target has `in_support_degree == 0` or benchmark `Premise` role), **Conclusion-Rebuttal $F_1$** (gold target has `in_support_degree > 0` or benchmark `Claim` role), and **Inference-Undercutting $F_1$** (`undercuts_relation_id != None` aligned via Pass 2b $\pi_{E^{(2)}}$), plus an **Enthymeme Recovery** slice evaluating implicit premises recovered by `ClosedLoopRefinementStage`.
- **Linked-Premise Hyperedge Jaccard $F_1$:** Evaluates reified `:TheoryInference` nodes (`HAS_PREMISE` $\to$ `CONCLUDES`) by premise-set Jaccard overlap $\frac{|\pi_V(\hat{P}) \cap P^*|}{|\pi_V(\hat{P}) \cup P^*|}$ paired with conclusion alignment.
- **Aligned `D-QBAF` $\tau^*$ Equilibrium Concordance (Semantics-Level Agreement):** Across aligned claim/conclusion atoms in $\mathcal{A}$, evaluates Spearman $\rho$, MAE, and top-claim acceptability $F_1$ between $\tau^*_{\text{pred}}$ and $\tau^*_{\text{ref}}$ so structurally small edge omissions that flip core dialectical verdicts are caught directly (discrete `ExtensionPartition` Jaccard is added in Phase B once `ISSUE-144` lands).
- **Perspectival & Intensional Scope Accuracy:** Verifies all 4 `IntensionalMode` classes (`asserted`, `attributed`, `suppositional`, `historical`) and `TheoryAtom.attributed_to` (plus `EntityConception.perspective` on L2) attribution accuracy.

### 2.4 Layer 3/4 Formal Theory-Nets & Virtues (`TheoryNetView`)
1. **`StructuralistSubsumptionEvaluator`:** Evaluates capability subsumption $G_{\text{pred}} \succeq_{\text{cap}} G_{\text{ref}}$ (**`component_completeness`**—renamed from `mcc` to prevent collision with `matthews_corrcoef`—strict zero-omission $AOR = 0.0$, $PFS$, per-class completeness across $\mathcal{M}_p, \mathcal{M}, \mathcal{M}_{pp}, GC, I_0$, and edge fidelity) using `OptimalStructuralistAligner`. Fixes the fallback bug in `epistemetrics.adapters.contracts.theory_node_from_atom` (stop unconditionally stamping `"formalAxiom": atom.text` onto every `TheoryAtom`, which causes `model_evaluation.py` to dump 100% of `DEFAULT_SCHEMA` atoms into `actual_models`).
2. **`SpecializationPosetEvaluator`:** Evaluates DAG acyclicity (`is_dag`), root element conformity $B(TN) = \{T_0\}$, direct specialization $F_1$, and transitive reachability $F_1$ over $\mathcal{A}$-mapped `TheoryElement`s.
3. **`ReferenceFreeVirtueEvaluator` *(Phase A: Implemented Virtues Only; Strict Anti-Circularity)*:** Computes purely mathematical D-QBAF equilibrium stability ($\|\Delta \tau^*\|_\infty$) and $Z_1$ empirical grounding ratio via `epistemetrics.epistemic.grounding` (`[contracts]` bridge)—**strictly prohibiting LLM-as-a-Judge on Layer 3/4** per [`evaluation_methodology.md`](../../docs/research/evaluation_methodology.md#L101-L103). *(Schurzian unification, MDL compression, and Thagardian coherence are not yet implemented in `packages/epistemetrics/src/epistemetrics/` and are deferred to **Phase B** pending [`ISSUE-138`](../17-kg-quality-ingestion-and-self-repair/ISSUE-138-mdl-compression-virtue-implementation-and-anomaly-post-processing.md), [`ISSUE-081`](../11-epistemetrics-formal-concept/metatheoretical/ISSUE-081-UNIFICATION.md), and [`ISSUE-090`](../11-epistemetrics-formal-concept/epistemic_coherence/ISSUE-090-ELEGANCE-AND-ECONOMY.md).)*

### 2.5 Cross-Layer `CalibrationEvaluator` & `SubgraphRetrievalEvaluator`
1. **`CalibrationEvaluator` (`KnowledgeGraphView | ArgumentGraphView | TheoryNetView`):**
   - Determines binary empirical correctness $y_i \in \{0, 1\}$ strictly via `alignment.is_matched_pred_node(...)` / `alignment.is_matched_pred_edge(...)` (fixing runtime-UUID false negatives and `TheoryAtom` key mismatches). In `core_only_owa` mode, excludes `GROUNDED_OWA_SURPLUS` and `SPLIT_PARTITION` items from negative $y_i = 0$ corruption.
   - Computes **ECE** (Guo et al., 2017), **Adaptive / Equal-Mass Calibration Error (ACE)** (Nixon et al., 2019), **MCE**, **Brier Score**, and 10-bin reliability diagrams.
2. **`SubgraphRetrievalEvaluator` (`RetrievalView`):**
   - Requires an explicit `EmbeddingModel` injected via `__init__` (moving `default_deterministic_embedder` strictly to `tests/fixtures/` as `MockHashEmbeddingModel`).
   - Resolves retrieved runtime `node_id`s against query `gold_target_ids` through `GraphAlignment.ref_id_for_pred(node_id)`. For passage-level baselines (`DenseChunkRAGBaseline`), evaluates grounding parity via **span containment recall** ($|\text{chunk\_span} \cap \text{gold\_span}| / |\text{gold\_span}| \ge 0.8$) rather than raw character-span IoU $\ge 0.5$ (which structurally penalizes 400-token chunks containing 30-token gold atoms with $\text{IoU} \approx 0.07$).

### 2.6 `ClassificationConfusionEvaluator` & Reasoning-Faithfulness $2 \times 2$ Diagnostics *(New)*
Dedicated evaluator implementing `Evaluator` over aligned predictions (`KnowledgeGraphView`, `ArgumentGraphView`, `TheoryNetView`, `CascadeView`, or plain `Sequence[ClassificationRecord]`):
- **Multiclass $K \times K$ `ConfusionMatrixResult`:**
  - Evaluates discrete taxonomic predictions conditioned on `GraphAlignment`-matched spans/pairs across:
    1. Stage 2 Entity Type (`Concept`, `Person`, `Work`, `Theory`, `Institution` or benchmark `SchemaConfig.node_types`) and Relation Type (`PART_OF`, `CAUSES`, etc.),
    2. Stage 6 `ACC` Component Class (active `SchemaConfig.component_types` — default `ObservationUnit`, `EmpiricalStatement`, `TheoreticalHypothesis`, `CoreExpansion`, or benchmark classes such as `MajorClaim`/`Claim`/`Premise`) and `ARC` Stance (`SUPPORTS_ARG`, `ATTACKS`, `UNDERCUTS`),
    3. 4-Class `IntensionalMode` (`asserted`, `attributed`, `suppositional`, `historical`) and Bourbaki Model Classes ($\mathcal{M}_p, \mathcal{M}, \mathcal{M}_{pp}, GC, I_0$).
  - Always embeds **`aligned_recall_coverage`** alongside conditioned metrics AND emits an **unconditioned $(K+2) \times (K+2)$ matrix with `OMITTED` and `SPURIOUS` margins** (Kabal et al., 2026) so low-recall extractors cannot inflate conditioned accuracy/MCC.
  - Reports per-class Precision/Recall/$F_1$/Support, Macro-$F_1$, Weighted-$F_1$, multiclass **Gorodkin `matthews_corrcoef`** (Gorodkin, 2004), Cohen's $\kappa$, and top off-diagonal error pairs mapped to `type_confusion` error buckets.
- **2 $\times$ 2 Reasoning-Faithfulness Matrix (`ReasoningFaithfulnessMatrix`):**
  - Cross-tabulates `(Predicted Classification == Gold)` $\times$ `(Cited Warrant / Span / Inference Path Grounded & Valid)` (Turpin et al., 2023), explicitly quantifying `unfaithful_shortcut_rate` (right classification label accompanied by ungrounded or contradictory supporting evidence).

### 2.7 Phase B (Horizon 2 Deferred Diagnostics)
The following diagnostics are explicitly deferred out of Phase A so core L1–L4 evaluation lands cleanly:
1. **`LiteralMeasurementEvaluator` (`episteme-eval[measurements]` / `pint`):** Evaluates extracted `Measurement(dimension, value, unit)` and `TheoreticalParameter` literals against gold references, verifying SI unit/dimensional normalization equivalence (`50 mL/min == 0.05 L/min`), dimensional compatibility, and numeric scale-outlier error rates (Xue & Zou, 2023 §7.1.2).
2. **`ErrorPatternDiagnoser` (Data X-Ray / Rule Induction):** Deterministic subgroup error pattern induction (`max_depth=3` tree over `chunk_token_count`, `distance_to_chunk_boundary`, `has_latex_math`, `language`, `node_degree`, `intensional_mode`, `conformal_set_size`) emitting `ErrorDiagnosisReport` (Wang et al., 2015; Melo & Paulheim, 2020).
3. **Unimplemented Theory Virtues:** Adding Schurzian unification, MDL compression, and Thagardian coherence to `ReferenceFreeVirtueEvaluator` once `ISSUE-138`, `ISSUE-081`, and `ISSUE-090` land in `epistemetrics`.
4. **Reference-Free Profiling, Conciseness, `RIDE` & `ABECTO` Companion Suite:** Specified in deferred [`ISSUE-147`](ISSUE-147-unsupervised-property-graph-profiling-conciseness-and-reference-free-completeness.md).

---

## 3. References

- Al-Khatib, K., Hou, Y., Wachsmuth, H., Jochim, C., Bonin, F., & Stein, B. (2020). End-to-End Argumentation Knowledge Graph Construction. *AAAI*, 7367–7374.
- Bagga, A., & Baldwin, B. (1998). Algorithms for Scoring Coreference Chains. *LREC*, 563–566.
- Balzer, W., Moulines, C. U., & Sneed, J. D. (1987). *An Architectonic for Science: The Structuralist Program*. D. Reidel.
- Bhattacharjee, D., & Anand, A. (2025). From Argumentative Text to Argument Knowledge Graph: A New Framework for Structured Argumentation. *arXiv:2506.00713*.
- Galárraga, L. A., Teflioudi, C., Hose, K., & Suchanek, F. (2013). AMIE: Association Rule Mining Under Incomplete Evidence in Ontological Knowledge Bases. *WWW*, 413–422.
- Gao, J., Li, X., Xu, Y. E., Sisman, B., Dong, X. L., & Yang, J. (2019). Efficient Knowledge Graph Accuracy Evaluation. *arXiv:1907.09657*.
- Ghanem, H., & Cruz, C. (2025). *Enhancing Knowledge Graph Construction: Evaluating with Emphasis on Hallucination, Omission, and Graph Similarity Metrics*. arXiv:2502.05239.
- Gorodkin, J. (2004). Comparing Two K-Category Assignments by a K-Category Correlation Coefficient. *Computational Biology and Chemistry*, 28(5–6), 367–374.
- Guo, C., Pleiss, G., Sun, Y., & Weinberger, K. Q. (2017). On Calibration of Modern Neural Networks. *ICML*, 1321–1330.
- Han, J., Collier, N., Buntine, W., & Shareghi, E. (2023). PiVe: Prompting with Iterative Verification Improving Graph-Based Generative Capability of LLMs. *arXiv:2305.12392*.
- Haurel, M., Brun, A., & d'Aquin, M. (2026). Towards an Evaluation Framework for Generated Formal Knowledge. *ESWC 2026 Workshop on Evaluation of Language Models in Knowledge Engineering* (CEUR-WS Vol. 4246).
- Kabal, O., Harzallah, M., Guillet, F., Takeda, H., & Ichise, R. (2026). A Unified Benchmark for Evaluating Knowledge Graph Construction Methods and Graph Neural Networks. *arXiv:2605.05476*.
- Kropshofer, J., & Wöß, W. (2026). Knowledge Graph Quality Revisited: Recent Methods, Emerging Trends, and Open Challenges. *Applied Computing Review*, 26(3), 34–49 (§7.1.3).
- Marchesin, S., Silvello, G., & Alonso, O. (2025). Large Language Models and Data Quality for Knowledge Graphs. *IPM*, 62(6), 104281.
- Melo, A., & Paulheim, H. (2020). Automatic Detection of Relation Assertion Errors and Induction of Relation Constraints. *Semantic Web*, 11(5), 801–830.
- Nixon, J., et al. (2019). Measuring Calibration in Deep Learning. *CVPR Workshops*, 38–41.
- Rosenberg, A., & Hirschberg, J. (2007). V-Measure: A Conditional Entropy-Based External Cluster Evaluation Measure. *EMNLP-CoNLL*, 410–420.
- Turpin, M., Michael, J., Perez, E., & Bowman, S. R. (2023). Language Models Don't Always Say What They Think: Unfaithful Explanations in Chain-of-Thought Prompting. *NeurIPS*.
- Wang, X., Dong, X. L., & Meliou, A. (2015). Data X-Ray: A Diagnostic Tool for Data Errors. *ACM SIGMOD*, 1231–1245.
- Xue, B., & Zou, L. (2023). Knowledge Graph Quality Management: A Comprehensive Survey. *IEEE Transactions on Knowledge and Data Engineering*, 35(5), 4969–4988.

- Yuan, J., et al. (2026). Optimizing knowledge bias: An adaptive correction method for open knowledge graph construction (*KG-OBS*). *Neurocomputing*, 667, 132262.

---

## 4. Acceptance Criteria

### Phase A (Horizon 1 Core)
- [ ] `StrictExactTripleEvaluator` reports exact-match `T-F1`, `G-F1`, and strict span NER/RE $F_1$; `TokenOverlapTripleScorer` reports deterministic zero-embedding full and $\ge 50\%$ partial token-overlap $F_1$; `SemanticTripleAlignScorer` assigns Soft $F_1 = 0.0$ when `(Kant, refutes, Hume)` is compared against `(Newton, refutes, Descartes)` despite identical predicate labels, reports both unthresholded continuous Soft $F_1$ ($\max(0, S_{ij})$) and topic-disjoint ROC-AUC-calibrated thresholded Soft $F_1$, and `LiteratureGBSEvaluator` (`[bertscore]`) reproduces exact `G-BS`/`GM-GBS`.
- [ ] `GraphEditRateScorer` and `CalibrationEvaluator` support both `exhaustive_cwa` (`SER`) and `core_only_owa` (3-stage Decorrelated Grounding Sieve with external frozen 3-class `NLIVerifier` + functional-predicate-restricted PCA + Clustered Sampling, forbidding pipeline `DecisionEngine`), always report `empty_prediction_rate`, `schema_parse_failure_rate`, and `directionality_inversion_rate`, and exclude `GROUNDED_OWA_SURPLUS` and `SPLIT_PARTITION` items from spurious-error calibration corruption.
- [ ] `GraphHealthCheck` and `SchemaDefaultCollapseCheck` emit `connected_components`, `largest_component_ratio`, `isolated_node_rate`, `self_loop_rate`, `distinct_predicate_count`, `generic_relation_rate`, conclusion/query reachability (`S_used`), and $\ge 95\%$ attribute default saturation flags in Phase A with zero LLM calls.
- [ ] `ArgumentHypergraphEvaluator` stratifies Premise-Undermining, Conclusion-Rebuttal (via gold graph roles, never $G_{\text{pred}}$), and Pass-2b Inference-Undercutting $F_1$, evaluates Enthymeme Recovery, and reports Aligned `D-QBAF` $\tau^*$ Equilibrium Concordance (Spearman $\rho$, MAE, top-claim acceptability $F_1$).
- [ ] `CalibrationEvaluator` produces identical ECE, ACE, and Brier scores when all predicted entity/atom IDs are replaced with random UUIDs, and handles `TheoryAtom` predictions cleanly.
- [ ] `ReferenceFreeVirtueEvaluator` computes deterministic D-QBAF $\tau^*$ stability and $Z_1$ grounding via `epistemetrics` with zero LLM calls, and `StructuralistSubsumptionEvaluator` preserves $\mathcal{M}_p$/$\mathcal{M}$/$\mathcal{M}_{pp}$/$GC$/$I_0$ distinctions without `theory_node_from_atom` collapsing all atoms to `actual_models`.
- [ ] `ClassificationConfusionEvaluator` emits `aligned_recall_coverage`, unconditioned $(K+2) \times (K+2)$ matrices with `OMITTED`/`SPURIOUS` margins, Gorodkin `matthews_corrcoef`, top off-diagonal pairs, and $2 \times 2$ `ReasoningFaithfulnessMatrix` metrics across entity/relation typing, `ACC`/`ARC`, `IntensionalMode`, and Bourbaki classes (with `component_completeness` cleanly separated from `matthews_corrcoef`).
- [ ] `MultiModalGroundingEvaluator` handles $|\hat{V}| \ne |V^*|$ via `GraphAlignment` and flags fabricated `verbatimQuote` strings not present in `L1Chunk.text`.
- [ ] `SubgraphRetrievalEvaluator` raises a clear configuration error if invoked without a real `EmbeddingModel` outside test mocks, resolves runtime `TheoryAtom` IDs via `GraphAlignment`, and uses span containment recall ($\ge 0.8$) rather than raw char-span IoU for chunk-level baselines.

### Phase B (Horizon 2 Deferred)
- [ ] `LiteralMeasurementEvaluator` reconciles unit-equivalent `Measurement`s (`50 mL/min` vs. `0.05 L/min`) and flags dimensional/outlier errors.
- [ ] `ErrorPatternDiagnoser` emits deterministic `ErrorDiagnosisReport` subgroup rules over synthetic chunk-boundary and modality error patterns with zero LLM calls.
