# [ISSUE-181] Phased KG (Stages 1–5) → Argument Graph (Stages 1–7) → Theory-Net (Stages 1–8) Execution Protocol

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-181` |
| **Domain / Category** | `22-Benchmark Execution & Validity` — Phase 1–3 Benchmark Execution & Reporting |
| **Target Package(s)** | `benchmarks/`, `packages/episteme-eval/`, `docs/research/` |
| **Priority** | **High** *(Defines the reproducible experimental protocol, comparator matrices, dual-regime AM rules, and academic guardrails)* |
| **Status** | `Open` |
| **Depends On** | [ISSUE-176](ISSUE-176-pipeline-text-anchor-span-grounding.md), [ISSUE-177](ISSUE-177-benchmark-prompt-regimes-and-schema-driven-rubrics.md), [ISSUE-178](ISSUE-178-per-document-benchmark-runner-and-dataset-manifests.md), [ISSUE-179](ISSUE-179-tier1-baseline-l3-schema-parity-and-external-baselines.md), [ISSUE-180](ISSUE-180-hard-negative-bilingual-alignment-calibration.md) |

---

## 1. Problem Statement

Once Phase-0 validity blockers (`ISSUE-176`..`ISSUE-180`) are resolved, executing benchmarks in an ad-hoc order risks dev/test leakage, unfair cross-regime claims (comparing zero-shot LLM pipelines against fine-tuned supervised span taggers), missing Oracle-ADU vs. End-to-End stratification in Argument Mining, and incomplete Pareto/statistical reporting.

---

## 2. Target Changes & Deliverables

### Phase 1 — Knowledge Graph Benchmark Suite (Stages 1–5 via `build_kg_benchmark_pipeline`)
Configure declarative `benchmark.yaml` suites and run on full splits:
1. **Re-DocRED (Primary document-level KG benchmark):**
   - Evaluates multi-mention `vertexSet` consolidation and cross-sentence RE (`local` vs. `global` F1, `ConsolidationClusterEvaluator` B-Cubed/V-Measure, `T-F1`, `Soft F1`, `SER`/`OR`, `directionality_inversion_rate`).
2. **Text2KGBench / KELM-sub (Ontology conformance & transfer):**
   - Evaluates sentence/paragraph ontology conformance via `T-F1`, `G-F1`, `LiteratureGBSEvaluator` (`G-BS`/`GM-GBS`), `SER`/`OR`, plus zero-tuning transfer via `CrossSchemaTransferRunner`.
3. **SciERC (Scientific CS/AI KG):**
   - Reports both canonical entity-collapsed KG metrics (`granularity="entity"`) and mention-level metrics (`granularity="mention"`), citing supervised span-tagger SOTA (e.g., PL-Marker, PURE) strictly as *supervised upper-bound references*, never same-regime competitors.
- **Required Comparators:** `HeuristicClauseTripleFloor`, `FlatLLMOpenIEBaseline`, `SinglePassStructuredLLMBaseline`, controlled stage ablations (`StageAblationOrchestrator`: Stage-3 CSLS, Stage-4 consolidation, gleaning), and $\ge 1\text{--}2$ external LLM-KG baselines (`KGGen`, `GT2KG`/`PiVe`) on identical splits and backbones.

### Phase 2 — Argument Graph Benchmark Suite (Stages 1–7 via `build_argument_benchmark_pipeline`)
1. **Arg-Microtexts (Full 112 DE + 112 EN):**
   - Evaluates bilingual DE/EN ADU F1, `SUPPORTS_ARG`/`ATTACKS`, conjunctive `add` hyperedges, Pass-2b `UNDERCUTS`, and `Opponent` attribution (`intensional_mode_accuracy`, `attribution_accuracy`).
2. **AbstRCT (Neoplasm test + Glaucoma/Mixed OOD splits):**
   - Evaluates scientific biomedical `MajorClaim`/`Claim`/`Premise` + `Support`/`Attack` and cross-disease OOD generalization.
3. **Optional SciFact Bridge:** Claim verification and rationale grounding (`l3_claim_verification_grounding`).
- **Mandatory Dual-Regime Execution:** Execute and report **both** **End-to-End** (raw text $\to$ ADU $\to$ ACC $\to$ ARC) and **Oracle-ADU** (gold ADU spans injected into Stage 6 via `StageAblationOrchestrator.run_oracle_vs_compounded`) to quantify segmentation error compounding and enable direct ARC comparison with published Argument Mining baselines.

### Phase 3 — Theory-Net Foundation (Stages 1–8 via `build_theorynet_benchmark_pipeline`)
1. **Tier-2 Extrinsic Graph-QA (QASPER / MuSiQue + Post-Cutoff/Counterfactual):**
   - 5-condition equal-`tiktoken`-budget protocol (`ClosedBook` $\le$ `DenseChunkRAG` $<$ `L2 KG` $<$ `L3 TheoryNet` $\le$ `Gold/Oracle`), reporting $\Delta_{\text{mem}}, \Delta_{\text{RAG}}, \Delta_{\text{L3-L2}}$ and `graph_extraction_loss`.
2. **Tier-3 STNB Case Study (`Freud 1915 DE`, `Wundt 1896 DE`, `Newton CPM`, `Festinger & Carlsmith 1959`):**
   - Explicitly framed as a deep structuralist case study honoring the $N < 20$ low-power guardrail (qualitative error analysis + scholar IAA ceilings rather than asymptotic $p$-value claims).

### Mandatory Academic Guardrails (All Phases)
- **Strict dev/test split hygiene:** All prompt tuning (`dev_adapted_prompt`), hyperparameter adjustments, and threshold calibration run strictly on dev splits; freeze SHA-256 fingerprints (`manifest`, `prompts`, `schema`, `aligner`) before test evaluation.
- **Backbone diversity & multi-seed stability:** Evaluate across $\ge 2$ distinct LLM backbones (e.g., 1 frontier API model + 1 open-weights model) and $k \ge 3$ seeds.
- **Full-split & transparent metric reporting:** Zero `limit=3`/`limit=5` truncation in reported runs; always pair Soft F1 with exact/literature metrics (`T-F1`, `G-BS`, micro-F1), report `empty_prediction_rate`, `schema_parse_failure_rate`, `directionality_inversion_rate`, `ParetoEfficiencyEvaluator` accuracy-vs-USD/latency frontiers, and cluster-level 95% CIs + Yeh (2000) randomization + Holm-Bonferroni correction.

---

## 3. Acceptance Criteria

- [ ] Declarative `benchmark.yaml` specs exist for Re-DocRED, Text2KGBench, SciERC, Arg-Microtexts, and AbstRCT with explicit `prompt_regime`, split boundaries, and comparator matrices.
- [ ] Report aggregator generates publication-ready Markdown and JSON summaries containing exact + calibrated Soft metrics, failure rates, Pareto cost/latency profiles, 95% cluster bootstrap CIs, and Holm-Bonferroni-adjusted p-values.
- [ ] Experimental protocol is cross-referenced from [`docs/research/evaluation_harness.md`](../../docs/research/evaluation_harness.md) upon execution.
