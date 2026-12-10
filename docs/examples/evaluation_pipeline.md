# Evaluation Pipeline Example Walkthrough

This guide documents [`evaluation_run.py`](../../packages/episteme-eval/examples/evaluation_run.py), demonstrating how to verify constructed theory graphs and knowledge graphs offline using the standalone `episteme-eval` engine.

---

## 1. Overview & Capabilities

The evaluation script exercises four core pillars of the **Episteme Evaluation Engine (`episteme-eval`)**:

| Scenario | Focus | Key Metrics |
| :--- | :--- | :--- |
| **1. Bourbaki Structuralist Evaluation** | Model component decomposition & Specialization posets (`TheoryNetView`) | `component_completeness`, `aor`, `pfs`, `edge_fidelity`, `poset_f1`, `is_dag` |
| **2. Knowledge Graph & Polarity Scoring** | Exact-match, token-overlap, polarity concordance & edit rates (`KnowledgeGraphView`) | `t_f1`, `g_f1`, `continuous_token_overlap_f1`, `polarity_accuracy`, `ser`, `omission_rate` |
| **3. Extrinsic Downstream Retrieval** | In-memory competency query resolution (`InMemoryEmbeddingGraphReader`) | `mrr`, `ndcg_at_10`, `hit_rate_at_1`, `hit_rate_at_3`, `hit_rate_at_10` |
| **4. Baseline & Cluster Statistics** | Tier-0 floor comparison & $N < 20$ guarded cluster comparison | `paired_delta`, `low_power` flag, Holm-Bonferroni adjusted $p$-values |

---

## 2. Zero-Dependency Offline Execution

In accordance with Hexagonal Architecture and Dependency Inversion (DIP), the walkthrough runs in **pure offline in-memory mode** without importing `episteme-pipeline`:
- **Zero Database Connectivity**: Uses `InMemoryEmbeddingGraphReader` instead of requiring a live Neo4j instance.
- **Zero API Tokens / Credentials**: Uses `DeterministicHashEmbedder` (explicitly injected into `SubgraphRetrievalEvaluator`) for reproducible offline execution.
- **Pure Symbolic & Bipartite Logic**: Structuralist decomposition, specialization posets, and Hungarian bipartite matching rely on `epistemetrics` and `scipy.optimize.linear_sum_assignment`.

---

## 3. Running the Example

### Run All Scenarios (Default)

```bash
rtk uv run python packages/episteme-eval/examples/evaluation_run.py
```

### Run Specific Scenarios

```bash
# Scenario 1: Formal Bourbaki structuralist decomposition & posets
rtk uv run python packages/episteme-eval/examples/evaluation_run.py --mode structuralist

# Scenario 2: Knowledge graph exact, token-overlap, polarity, and edit rates
rtk uv run python packages/episteme-eval/examples/evaluation_run.py --mode kg

# Scenario 3: Extrinsic information retrieval competency benchmarking
rtk uv run python packages/episteme-eval/examples/evaluation_run.py --mode retrieval

# Scenario 4: Tier-0 floor baseline & cluster comparison
rtk uv run python packages/episteme-eval/examples/evaluation_run.py --mode baseline
```

---

## 4. Programmatic In-Memory Evaluation

You can invoke the sovereign evaluators directly in code or tests:

```python
import asyncio
from episteme_eval import (
    OptimalStructuralistAligner,
    StructuralistSubsumptionEvaluator,
    load_structuralist_benchmark,
)

bundle = load_structuralist_benchmark(
    "datasets/stnb_freud_unbewusste_1915_de.jsonld",
    regime="full_document_haystack",
)
gold_view = bundle.to_theory_net_view()
evaluator = StructuralistSubsumptionEvaluator(
    schema=bundle.schema_config,
    aligner=OptimalStructuralistAligner(schema=bundle.schema_config),
)
slice_result = asyncio.run(evaluator.evaluate(gold_view, gold_view))
print(slice_result.metrics)
```

---

## 5. Related Documentation

- [Evaluation Harness Specification](../research/evaluation_harness.md)
- [Structuralist Theory Benchmark (STNB)](../research/structuralist_theory_benchmark.md)
- [Evaluation Methodology](../research/evaluation_methodology.md)
- [Empirical Metrics & Validation](../research/metrics.md)
