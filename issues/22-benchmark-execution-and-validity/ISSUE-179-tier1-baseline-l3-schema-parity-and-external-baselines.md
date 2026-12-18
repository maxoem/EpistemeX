# [ISSUE-179] Tier-1 Baseline L3 Schema/Prompt Parity & External KG / Argument Graph Baseline Wrappers

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-179` |
| **Domain / Category** | `22-Benchmark Execution & Validity` — Phase 0 Baseline Fairness & External Comparators |
| **Target Package(s)** | `packages/episteme-eval/src/episteme_eval/baselines/` (`tier1_same_backbone.py`, `external.py`), `benchmarks/shared/external_baselines/` |
| **Priority** | **High** *(Eliminates L3 strawman baseline asymmetry and enables head-to-head comparison against published external systems)* |
| **Status** | `Open` |
| **Related Issues / Docs** | [`docs/research/evaluation_harness.md`](../../docs/research/evaluation_harness.md), [ISSUE-177](ISSUE-177-benchmark-prompt-regimes-and-schema-driven-rubrics.md), [ISSUE-178](ISSUE-178-per-document-benchmark-runner-and-dataset-manifests.md) |

---

## 1. Problem Statement

1. **L3 schema asymmetry turns `SinglePassStructuredLLMBaseline` into a strawman:**
   - In [`tier1_same_backbone.py`](../../packages/episteme-eval/src/episteme_eval/baselines/tier1_same_backbone.py#L81-L108), `SinglePassAtomItem` omits `intensional_mode` and `attributed_to`, and `SinglePassRelationItem` omits `premise_ids` and `undercuts_relation_id`.
   - Under constrained structured decoding, `SinglePassStructuredLLMBaseline` is **physically unable** to predict conjunctive hyperedges (`linked_hyperedge_jaccard_f1`), second-order undercutters (`aspic_undercutting_f1`), or opponent attribution (`intensional_mode_accuracy`, `attribution_accuracy`) on Arg-Microtexts. Any pipeline gain over this baseline is therefore confounded by schema asymmetry.
2. **External baseline ingestion covers KG only, with no Argument Graph format adapters or runnable wrappers:**
   - [`external.py`](../../packages/episteme-eval/src/episteme_eval/baselines/external.py) normalizes `KGGen` and `GT2KG` JSON payloads for single snapshots, but lacks:
     - per-document multi-unit prediction ingestion for `PerDocumentBenchmarkRunner`,
     - external Argument Graph prediction normalizers (BRAT `.txt`/`.ann`, GraPat XML, JSONL components/relations), and
     - reproducible runner wrappers for published external LLM baselines (`KGGen`, `PiVe`/`GT2KG`/`EDC`-style KG baselines, and published few-shot/CoT LLM Argument Mining baselines) executed on the exact same splits and backbones.

---

## 2. Target Changes & Deliverables

1. **Upgrade `SinglePassStructuredLLMBaseline` to full L3 schema parity (`tier1_same_backbone.py`):**
   - Add optional `intensional_mode` and `attributed_to` to `SinglePassAtomItem`, and optional `id`, `premise_ids`, and `undercuts_relation_id` to `SinglePassRelationItem`.
   - Update `SinglePassStructuredLLMBaseline.run()` with deterministic fixed-point relation ID resolution (matching Stage-6 `LLMACCClassifier`) so higher-order undercutters and multi-premise hyperedges map cleanly onto `TheoryAtom` / `TheoryRelation`.
   - Update `SINGLE_PASS_EXTRACTION_PROMPT` to explain those optional fields clearly, and support injecting dev-split few-shots / task framing cleanly for `dev_adapted_prompt` parity (`FlatLLMOpenIEBaseline` + `SinglePassStructuredLLMBaseline`).
2. **Extend external prediction ingestion (`external.py`):**
   - Support per-document keyed external prediction bundles (`doc_id -> payload`) for both KG and Argument Graph predictions.
   - Add normalizers for external Argument Graph predictions (BRAT `.ann`, GraPat XML, JSONL) hydrated via `RunSnapshotLoader.load_from_external_prediction`.
3. **Reproducible external baseline runner wrappers (`benchmarks/shared/external_baselines/`):**
   - Provide clean, pinned invocation scripts/adapters for running external KG systems (e.g., `KGGen`, `Text2KGBench`/`PiVe` prompting baseline) and an external LLM Argument Mining baseline on the exact same dev/test splits and LLM backbones used by Episteme.

---

## 3. Acceptance Criteria

- [ ] Unit tests prove `SinglePassStructuredLLMBaseline` emits `premise_ids`, `undercuts_relation_id`, `intensional_mode`, and `attributed_to`, scoring `1.0` on `ArgumentHypergraphEvaluator` when supplied oracle structured outputs.
- [ ] `external.py` ingests per-document external KG and Argument Graph prediction sets and feeds them cleanly into `PerDocumentBenchmarkRunner` and `StatisticalComparisonEngine`.
- [ ] At least one external KG wrapper and one external Argument Mining wrapper run end-to-end against synthetic/offline mock LLM outputs without touching `episteme-pipeline` internals.
