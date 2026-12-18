# [ISSUE-178] Per-Document `BenchmarkRunner`, SciERC Coreference Projection, Untyped Alignment Mode & Reproducible Dataset Manifests

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-178` |
| **Domain / Category** | `22-Benchmark Execution & Validity` — Phase 0 Execution Harness & Data Hygiene |
| **Target Package(s)** | `packages/episteme-eval/src/episteme_eval/` (`benchmarks/base.py`, `benchmarks/scierc.py`, `benchmarks/text2kgbench.py`, `orchestration/`, `cli.py`), `benchmarks/` |
| **Priority** | **Critical** *(No runner currently consumes `BenchmarkBundle`; running multi-doc bundles in one `Pipeline.run()` causes cross-doc contamination and breaks cluster statistics)* |
| **Status** | `Open` |
| **Related Issues / Docs** | [`docs/research/datasets.md`](../../docs/research/datasets.md), [`docs/research/evaluation_harness.md`](../../docs/research/evaluation_harness.md), [ISSUE-176](ISSUE-176-pipeline-text-anchor-span-grounding.md) |

---

## 1. Problem Statement

1. **`BenchmarkBundle` is disconnected from execution & statistical aggregation:**
   - Adapters in `episteme_eval/benchmarks/` (`scierc.py`, `redocred.py`, `text2kgbench.py`, `abstrct.py`, `arg_microtexts.py`) produce [`BenchmarkBundle`](../../packages/episteme-eval/src/episteme_eval/benchmarks/base.py#L73-L210), yet nothing in `orchestration/`, `pipelines.py`, or `cli.py` consumes a `BenchmarkBundle`.
   - Feeding a multi-document `BenchmarkBundle` into a single `Pipeline.run(...)` causes cross-document entity merging (Stages 2/4), cross-document edges across unrelated papers (Stage 3/7), quadratic candidate blowup, and prevents constructing independent document-level `ClusterMetricSeries` for [`StatisticalComparisonEngine`](../../packages/episteme-eval/src/episteme_eval/statistics/bootstrap.py).
2. **SciERC mention-level vs. entity-level granularity mismatch:**
   - [`load_scierc`](../../packages/episteme-eval/src/episteme_eval/benchmarks/scierc.py#L155-L216) emits **unmerged mention-level** entities (`{doc_id}::ent_{t_start}_{t_end}`) and mention-level triples, storing coreference clusters in `metadata["coreference_clusters"]`. Because Episteme's Stage 2+4 outputs consolidated canonical entities (like Re-DocRED's `vertexSet`), scoring consolidated predictions against unmerged mention-level triples unfairly penalizes consolidation.
3. **Text2KGBench untyped entity distortion:**
   - [`load_text2kgbench`](../../packages/episteme-eval/src/episteme_eval/benchmarks/text2kgbench.py#L200-L231) assigns every entity `default_concept` (`"Entity"` or `schema.node_types[0]`), which interacts with `type_compatibility` weighting inside [`score_node_pair`](../../packages/episteme-eval/src/episteme_eval/alignment/scoring.py#L105-L194).
4. **Missing reproducible dataset manifests and acquisition scripts:**
   - `datasets/` currently stores only STNB corpora, while [`datasets/manifests/eval_scierc.yaml`](../../datasets/manifests/eval_scierc.yaml) points to a missing `datasets/scierc/test.json` with `limit: 3`. External copyrighted/licensed corpora must not be committed directly into Git; instead, pinned URLs/SHA-256 manifests and a fetch/verify script are needed.

---

## 2. Target Changes & Deliverables

1. **Per-document slicing on `BenchmarkBundle` (`benchmarks/base.py`):**
   - Implement `BenchmarkBundle.slice_document(doc_id) -> BenchmarkBundle` and `iter_document_bundles() -> Iterator[BenchmarkBundle]` preserving `schema_config`, document-scoped chunks, entities, triples, atoms, relations, and gold role views.
2. **SciERC canonical entity-collapsed mode & untyped alignment handling (`scierc.py`, `text2kgbench.py`, `scoring.py`):**
   - Support `granularity: Literal["entity", "mention"] = "entity"` in `load_scierc` to optionally collapse `coreference_clusters` into canonical `L2Entity` records and deduplicated entity-level `L2Triple`s (matching Re-DocRED `vertexSet` semantics) while retaining `"mention"` mode for mention-level evaluation.
   - Ensure `score_node_pair` / `OptimalBipartiteTripleAligner` treat untyped gold entities (e.g., `"Entity"` sentinel or configurable `ignore_node_types=True`) neutrally without artificially inflating or penalizing `type_compatibility`.
3. **Resumable `PerDocumentBenchmarkRunner` (`episteme_eval/orchestration/`):**
   - Execute Episteme pipelines, Tier-0 floors, Tier-1 baselines, and per-document hydrated external predictions isolated per `doc_id` (or per multi-doc evaluation unit for corpus-level tasks) with deterministic on-disk per-document checkpointing/resume.
   - Evaluate every unit with the identical `EvaluationSuite`, aggregate per-document sufficient statistics (`PRFClusterStats`, `ConfusionClusterStats`, `macro_scores`) into `ClusterMetricSeries`, and produce paired [`StatisticalComparisonEngine`](../../packages/episteme-eval/src/episteme_eval/statistics/bootstrap.py) reports (95% cluster bootstrap CIs, Yeh 2000 randomization, Holm-Bonferroni) + [`ParetoEfficiencyEvaluator`](../../packages/episteme-eval/src/episteme_eval/statistics/pareto.py) frontiers + `empty_prediction_rate` and `schema_parse_failure_rate`.
4. **Reproducible `benchmarks/` folder & dataset fetcher:**
   - Establish `benchmarks/shared/fetch_datasets.py` (with `--verify` SHA-256 checks) and `benchmarks/shared/run_benchmark.py`, plus `.gitignore` rules so downloaded third-party datasets stay outside Git while `manifest.yaml` and `benchmark.yaml` configs are versioned.

---

## 3. Acceptance Criteria

- [ ] `BenchmarkBundle.iter_document_bundles()` cleanly partitions entities, triples, atoms, and relations across all Tier-1 adapters without cross-doc leakage.
- [ ] `load_scierc(..., granularity="entity")` collapses coreferent mentions identically to `vertexSet` semantics, verified by unit tests against `granularity="mention"`.
- [ ] `PerDocumentBenchmarkRunner` completes an offline deterministic mock run across $N \ge 25$ synthetic documents, resumes cleanly after a simulated mid-run interruption, and emits `ClusterMetricSeries` with `low_power=False`.
- [ ] `fetch_datasets.py --verify` enforces SHA-256 checksums and fails fast on corrupt or mismatched splits.
