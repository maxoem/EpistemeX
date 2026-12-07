# [ISSUE-134] Schema-Agnostic Downstream Graph-QA & Multi-Hop Reasoning Lift Evaluation

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-134` |
| **Domain / Category** | `15-Scientific Evaluation & Benchmarking` (`WP-4B` — Schema-Agnostic Extrinsic Reasoning & RAG Grounding Triad) |
| **Target Package(s)** | `packages/episteme-contracts/` (`evaluation.py`, `protocols/evaluation.py`), `packages/episteme-eval/` (`evaluators/graph_qa.py`, `retrievers/`) |
| **Priority** | **High** (Proves Downstream Reasoning Lift Over Closed-Book LLM, Flat Chunk RAG, and L2 Knowledge Graphs) |
| **Status** | `Open` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Prerequisites** | [ISSUE-127](ISSUE-127-evaluation-contracts-typed-scopes-and-package-extraction.md), [ISSUE-128](ISSUE-128-run-scope-hydration-bipartite-alignment-ledger-and-caching.md) |
| **Governing ADR & Plan** | [ADR-0027 Proposal](ADR-0027-PROPOSAL-contract-driven-hexagonal-evaluation-and-benchmark-architecture.md) \| [Execution Plan (`WP-4B`)](EXECUTION-PLAN.md) |

---

## 1. Architectural & Scientific Problem Statement

Intrinsic graph metrics (GM-GBS, OEP, MCC, poset $F_1$) and raw retrieval rankings (`SubgraphRetrievalEvaluator` MRR / Hits@k) leave two critical scientific questions unanswered:

1. **Does the Constructed Graph Actually Improve Downstream LLM Reasoning?**
   Retrieving a gold `TheoryAtom` ID in the top 10 does not prove that a reader LLM can synthesize multi-hop argumentative dependencies, distinguish `ASSERTED` claims from `SUPPOSITIONAL` (*reductio*) premises (`IntensionalMode`), resolve cross-document contradictions (`D-QBAF` $\tau^*$), or trace specialization chains (`specializes` / `reducesTo`) better than flat chunk RAG.
2. **How Do We Evaluate Graph Utility Without Ontology/Schema Coupling or Memorization Leakage?**
   Intrinsic graph metrics depend on exact schema alignment (`SchemaConfig`, Bourbaki classes), and evaluating LLMs on canonical texts (Newton's *Principia*, Kant's *Critique of Pure Reason*, Festinger 1959) risks mistaking **pretraining memorization** for genuine graph-grounded reasoning.

Episteme needs a **schema-agnostic**, **memorization-controlled**, **token-budget-matched** evaluator measuring the **net reasoning lift** of reading from a constructed Theory Graph versus (a) zero context (closed-book), (b) dense chunk RAG, (c) flat L2 Knowledge Graphs, and (d) a clean **Upper-Bound Reference Graph / Oracle Evidence** condition ($G_{\text{ref}}$) to decompose extraction noise from reader/formalism ceilings (Kabal et al., 2026), while also auditing **Symbolic-to-Reader Consistency ($S_{\text{con}}$)** (Haurel et al., 2026).

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Narrow `ContextRetriever` Port (`episteme_contracts/protocols/evaluation.py`)

Define a schema-agnostic retrieval port returning serialized context strictly bounded by a shared context token budget $B_{\text{ctx}}$:

```python
class RetrievedContext(BaseModel):
    """Token-budgeted serialized context emitted by a ContextRetriever adapter."""
    model_config = ConfigDict(frozen=True)
    query: str
    serialized_context: str
    token_count: int
    retrieved_item_ids: tuple[str, ...] = ()
    retrieved_text_spans: tuple[str, ...] = ()
    retriever_kind: str


@runtime_checkable
class ContextRetriever(Fingerprintable, Protocol):
    """Schema-agnostic port retrieving serialized evidence under a fixed token cap."""

    def retrieve_context(
        self,
        query: str,
        *,
        max_tokens: int,
    ) -> RetrievedContext: ...
```

### 2.2 Five Controlled `ContextRetriever` Adapters (`episteme_eval/retrievers/`)

Each adapter implements `ContextRetriever` + `Fingerprintable` and respects identical `max_tokens = B_ctx` (using `tiktoken` counting, declared in `episteme-eval` core dependencies in `ISSUE-127`), isolating representation quality from context length:

1. **`ClosedBookZeroContextRetriever` (Memorization Baseline):** Returns `serialized_context = ""` (`token_count = 0`). Quantifies how much of the QA benchmark the frozen Reader LLM already answers from pretraining weights alone.
2. **`DenseChunkContextRetriever` (Flat Text RAG Baseline):** Retrieves top-$k$ `L1Chunk` passages from `GroundingView` / `RetrievalView` using the **exact same `EmbeddingModel`** until `max_tokens` is reached.
3. **`KnowledgeGraphSubgraphRetriever` (L2 Triple Graph):** Retrieves seed `L2Entity` nodes from `KnowledgeGraphView`, expands 1–2 hop canonical `L2Triple` neighborhoods, and linearizes `(subject -[predicate]-> object [evidence])` triples up to `max_tokens`.
4. **`TheoryGraphSubgraphRetriever` (L3/L4 Argument & TheoryNet Graph — Phase A):** Expands `TheorySubgraphQuery` (`poset_ancestors`, `k_hop_cone`, `contrastive_anchors`) across existing `ArgumentGraphView` & `TheoryNetView` contracts, serializing reified multi-premise inferences, `IntensionalMode` / `perspective` tags, `D-QBAF` equilibrium degrees $\tau^*$, and structuralist model links up to `max_tokens` *(with zero dependency on unimplemented Suite 20 `ExtensionPartition`)*.
5. **`GoldGraphOrOracleRetriever` (Condition 5 — Clean Upper-Bound Reference; Kabal et al., 2026):** Feeds the clean expert reference graph $G_{\text{ref}}$ (when gold graphs exist, e.g., STNB or structured multi-hop graphs) or gold supporting evidence passages (on text-only QA like QASPER/MuSiQue) under the exact same `max_tokens = B_ctx` cap, cleanly decomposing downstream errors into **`graph_extraction_loss`** ($\text{Acc}(G_{\text{ref}}) - \text{Acc}(\text{TheoryGraph})$ when $G_{\text{ref}}$ exists) vs. **`oracle_passage_gap`** ($\text{Acc}(\text{GoldPassages}) - \text{Acc}(\text{TheoryGraph})$ on text-only QA, avoiding conflating extraction errors with graph-linearization-vs-prose representation differences) and **Reader/Serialization Ceiling** ($1 - \text{Acc}(\text{UpperBound})$).

### 2.3 `GraphQAReasoningEvaluator` (`episteme_eval/evaluators/graph_qa.py`)

Executes a **frozen, deterministic Reader LLM** (`temperature=0.0`, typed to the pure `StructuredLLM` protocol in `episteme_contracts.protocols.models`, with `DiskCachedStructuredLLM` wrapped at the `episteme-eval[pipeline]` composition root) answering structured multi-hop competency queries (`GraphQAItem(query, gold_answer, supporting_facts, reasoning_hop_count, expected_conclusion_polarity)`) across all five retriever conditions:

1. **Memorization-Ceiling Mitigation (Empirical `ClosedBook` Stratification + Post-Cutoff Corpora):**
   - Canonical philosophical/scientific texts (`Newton`, `Kant`, `Festinger 1959`) and pre-2023 public QA datasets (**QASPER** 2021, **MuSiQue** 2022) reside in modern LLM pretraining weights and must **not** be falsely claimed as unmemorized by default.
   - Therefore `GraphQAReasoningEvaluator`: (a) uses **QASPER** and **MuSiQue** as standard multi-hop benchmarks **empirically stratified by a canonical fixed-reader `ClosedBookZeroContextRetriever` mask** pinned per `(dataset_id, reader_model_fingerprint)` (`unmemorized_subset` where canonical `ClosedBook == 0` vs. `overall`, so retriever comparisons share identical query masks and raising a saturation flag if `ClosedBook` accuracy exceeds `0.50`), and (b) reserves strict zero-memorization claims for **post-cutoff scientific papers (2025–2026) or entity-anonymized counterfactual splits**, reporting STNB queries alongside as an L4 qualitative slice.
2. **Downstream Answer Correctness, Entailment & Symbolic-vs-Reader Consistency ($S_{\text{con}}$):**
   - **Exact Match (EM)**, **Normalized Token $F_1$**, and **Non-Circular NLI Entailment Accuracy** (scored via an injected frozen 3-class `NLIVerifier` from `episteme-eval[nli]` or cross-family verifier against `gold_answer` + `expected_conclusion_polarity`).
   - **Symbolic-to-Reader Consistency ($S_{\text{con}}$; Haurel et al., 2026):** Scoped explicitly to **claim/verdict queries** paired with a target claim atom (resolved via query-to-atom alignment or explicit target atom ID), measuring discrete verdict agreement between the Reader LLM's predicted verdict (`Supported` / `Refuted` / `Insufficient Evidence`) and the retrieved TheoryNet subgraph's `D-QBAF` $\tau^*$ discretized by explicit thresholds $(\theta_-, \theta_+)$ ($\tau^* \ge \theta_+ \Rightarrow \text{Supported}$, $\tau^* \le \theta_- \Rightarrow \text{Refuted}$, otherwise $\text{Insufficient Evidence}$; plus `ExtensionPartition` in Phase B)—exposing cases where the LLM overrides or ignores the graph's formal reasoning.
   - **Confusion Matrix on Binary/Ternary Verdict QA (`Supported` / `Refuted` / `Insufficient Evidence`):** Reports per-class $F_1$ and multiclass `matthews_corrcoef` (`ClassificationConfusionEvaluator`) so imbalanced "yes"-bias is exposed.
3. **Causal Lift & Decomposition Deltas (Paired Across Identical Queries & Token Budget $B_{\text{ctx}}$):**
   - **Net Memorization Lift:** $\Delta_{\text{mem}} = \text{Acc}(\text{TheoryGraph}) - \text{Acc}(\text{ClosedBook})$ (proves the graph adds factual/structural signal beyond LLM parametric memory).
   - **Structural Lift over Flat RAG:** $\Delta_{\text{RAG}} = \text{Acc}(\text{TheoryGraph}) - \text{Acc}(\text{DenseChunkRAG})$ at equal token budget $B_{\text{ctx}}$ (proves the graph beats raw text retrieval; Edge et al., 2024; Gutiérrez et al., 2024).
   - **Theory-vs-KG Lift:** $\Delta_{\text{L3-L2}} = \text{Acc}(\text{TheoryGraph}) - \text{Acc}(\text{KnowledgeGraph})$ (proves L3 argumentation, `IntensionalMode`, and D-QBAF add value over flat L2 entity triples).
   - **Upper-Bound Gap Decomposition:** `graph_extraction_loss` $= \text{Acc}(G_{\text{ref}}) - \text{Acc}(\text{TheoryGraph})$ (when a gold graph $G_{\text{ref}}$ exists) vs. `oracle_passage_gap` $= \text{Acc}(\text{GoldPassages}) - \text{Acc}(\text{TheoryGraph})$ (when Condition 5 feeds gold prose passages on text-only QA).
4. **RAG Grounding Triad (Es et al., 2024; Dalvi et al., 2021):**
   - **Context Supporting-Fact Recall:** Fraction of gold `supporting_facts` present in `RetrievedContext.retrieved_text_spans`.
   - **Signal-to-Token Density:** Supporting facts retrieved per $1{,}000$ context tokens.
   - **Answer Groundedness & Reasoning-Trace Faithfulness:** Fraction of claims in the Reader LLM's explanation entailed *solely* by `serialized_context` using the external frozen `NLIVerifier` (`episteme-eval[nli]`, paired with a $2 \times 2$ `(Answer Correct/Wrong) x (Trace Grounded/Hallucinated)` matrix to detect ungrounded memorized guesses; Turpin et al., 2023).
5. **Statistical Significance (`ISSUE-132` Integration):**
   - Every $\Delta_{\text{mem}}$, $\Delta_{\text{RAG}}$, $\Delta_{\text{L3-L2}}$, and `graph_extraction_loss` / `oracle_passage_gap` is reported with **document/query-level cluster block** paired bootstrap 95% confidence intervals ($B = 10{,}000$) and paired randomization $p$-values (enforcing the `low_power = True` guard when $N < 20$).

### 2.4 Paradigm-Conflict & Noise-Transfer Diagnostic Slices (Phase A) & Deferred Diagnostics (Phase B)
Grounded in Wu et al. (2026 §2.3 & §5.1.5) and Castagna et al. (2024 §5.1):
1. **Dialectical Conflict QA Slice *(Phase A)*:** Multi-source contested queries where competing papers/theories disagree—measuring whether `TheoryGraphSubgraphRetriever` (exposing existing `ATTACKS`, `attributed_to`, and D-QBAF $\tau^*$ scores) enables accurate conflict synthesis rather than flat-RAG flip-flopping.
2. **Corrupted-Edge Perturbation Slice (Noise-Transfer Resistance — *Phase A*):** Injects a controlled fraction (e.g., $10\%$) of synthetic false triples carrying low calibrated confidence / $\tau^*$ into retrieved subgraphs to measure whether surfacing epistemic calibration and equilibrium scores prevents "hallucination transfer" into Reader LLM answers compared to unweighted L2 triple RAG.

### 2.5 Phase B (Horizon 2 Deferred Diagnostics)
1. **Conflict-Free `ExtensionPartition` Serialization (`ISSUE-144` / Suite 20):** Separating `[Uncontested Grounded Core]` from `[Competing Preferred Extensions]` inside `TheoryGraphSubgraphRetriever` once discrete Dung extension solvers land in Suite 20.
2. **Process-Consistency Diagnostic (Bubeck et al., 2023; Castagna et al., 2024 §5.1):** Evaluates whether explanations/verdicts generated over retrieved Theory Graphs remain consistent across paraphrased or structurally isomorphic competency queries (`EQR`-grounded stability).

> [!NOTE]
> **Deferred Neuro-Symbolic Memory Retrievers:** Integrating HippoRAG / HippoRAG 2 or AriGraph-style retrievers into `ContextRetriever` is tracked as an open research investigation in [`ISSUE-143`](../19-knowledge-agents-and-cognitive-memory/ISSUE-143-neuro-symbolic-memory-indexing-hipporag-and-arigraph-investigation.md) (Suite 19).

---

## 3. References

- Bubeck, S., et al. (2023). Sparks of artificial general intelligence: Early experiments with GPT-4. *arXiv:2303.12712*.
- Castagna, F., Kökciyan, N., Sassoon, I., Parsons, S., & Sklar, E. (2024). Computational Argumentation-based Chatbots: a Survey. *JAIR*, 80, 1271–1310 (§5.1).
- Dalvi, B., Jansen, P., Tafjord, O., Xie, Z., Smith, H., Pipatanangkura, L., & Clark, P. (2021). Explaining Answers with Entailment Trees. *EMNLP*, 7358–7370.
- Edge, D., Trinh, H., Cheng, N., Bradley, J., Chao, A., Mody, A., Truitt, S., & Larson, J. (2024). From Local to Global: A Graph RAG Approach to Query-Focused Summarization. *arXiv:2404.16130*.
- Es, S., James, J., Espinosa-Anke, L., & Schockaert, S. (2024). RAGAS: Automated Evaluation of Retrieval Augmented Generation. *EACL System Demonstrations*, 150–158.
- Gutiérrez, B. J., Shu, Y., Gu, Y., Yasunaga, M., & Su, Y. (2024). HippoRAG: Neurobiologically Inspired Long-Term Memory for Large Language Models. *NeurIPS*.
- Haurel, M., Brun, A., & d'Aquin, M. (2026). Towards an Evaluation Framework for Generated Formal Knowledge. *ESWC 2026 Workshop on Evaluation of Language Models in Knowledge Engineering* (CEUR-WS Vol. 4246).
- He, X., Tian, Y., Sun, Y., Chawla, N. V., Laurent, T., LeCun, Y., Bresson, X., & Hooi, B. (2024). G-Retriever: Retrieval-Augmented Generation for Textual Graph Understanding and Question Answering. *NeurIPS*.
- Kabal, O., Harzallah, M., Guillet, F., Takeda, H., & Ichise, R. (2026). A Unified Benchmark for Evaluating Knowledge Graph Construction Methods and Graph Neural Networks. *arXiv:2605.05476*.
- Turpin, M., Michael, J., Perez, E., & Bowman, S. R. (2023). Language Models Don't Always Say What They Think: Unfaithful Explanations in Chain-of-Thought Prompting. *NeurIPS*.
- Wu, J., Zhao, Y., Liao, Z., & Liu, M. (2026). A Survey on Knowledge Graph-Augmented Large Language Model Reasoning: Theoretical Challenges, Technical Pathways, and Evolutionary Logic. *Knowledge and Information Systems*, 68:261.

---

## 4. Acceptance Criteria

### Phase A (Horizon 1 Core)
- [ ] `ContextRetriever` protocol and `RetrievedContext` schema reside in `episteme_contracts` (`episteme_contracts.protocols.evaluation` / `evaluation.py`) with zero ontology/schema coupling.
- [ ] All five `ContextRetriever` adapters (`ClosedBookZeroContextRetriever`, `DenseChunkContextRetriever`, `KnowledgeGraphSubgraphRetriever`, `TheoryGraphSubgraphRetriever` over existing L3/D-QBAF contracts, and `GoldGraphOrOracleRetriever` upper bound) enforce identical `tiktoken` `max_tokens` budgets (`token_count <= max_tokens`) and implement `Fingerprintable`.
- [ ] `GraphQAReasoningEvaluator` injects pure `StructuredLLM` (`episteme_contracts.protocols.models`), computes EM, Token-$F_1$, non-circular `NLIVerifier` entailment, Symbolic-to-Reader Consistency ($S_{\text{con}}$ scoped to claim/verdict queries with explicit $(\theta_-, \theta_+)$ $\tau^*$ bands), Verdict Confusion Matrix, $\Delta_{\text{mem}}$, $\Delta_{\text{RAG}}$, $\Delta_{\text{L3-L2}}$, and `graph_extraction_loss` / `oracle_passage_gap` (with document/query-level cluster bootstrap 95% CIs and `low_power` guard), the RAG Grounding Triad, Dialectical Conflict, and Corrupted-Edge Noise-Transfer slices, with canonical-mask `ClosedBook`-stratified QASPER/MuSiQue plus post-cutoff (2025–2026) / counterfactual splits for true zero-memorization claims.
- [ ] Offline unit tests with a deterministic mock `StructuredLLM` verify strict token-budget compliance, positive $\Delta_{\text{RAG}}$ on multi-hop/suppositional queries requiring L3 `IntensionalMode` & edge topology, noise-transfer resistance under low-confidence edge corruption, and $2 \times 2$ ungrounded-memorization flagging.

### Phase B (Horizon 2 Deferred)
- [ ] `TheoryGraphSubgraphRetriever` integrates `ExtensionPartition` projections (`ISSUE-144`) and `GraphQAReasoningEvaluator` executes the Process-Consistency paraphrase slice.
