# [ISSUE-180] Hard-Negative & Bilingual (EN/DE) Alignment Threshold Calibration (`paraphrase_calibration_v2.json`)

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-180` |
| **Domain / Category** | `22-Benchmark Execution & Validity` — Phase 0 Alignment Calibration Hardening |
| **Target Package(s)** | `packages/episteme-eval/src/episteme_eval/alignment/` (`fixtures/`, `calibration.py`, `triple_aligner.py`) |
| **Priority** | **High** *(Prevents inflated Soft F1 from overly permissive thresholds calibrated solely on easy English cross-topic negatives)* |
| **Status** | `Open` |
| **Related Issues / Docs** | [`docs/research/evaluation_methodology.md`](../../docs/research/evaluation_methodology.md), [ISSUE-181](ISSUE-181-kg-and-argument-graph-benchmark-execution-protocol.md) |

---

## 1. Problem Statement

1. **Over-permissive thresholds from easy-only negatives:**
   - [`paraphrase_calibration_v1.json`](../../packages/episteme-eval/src/episteme_eval/alignment/fixtures/paraphrase_calibration_v1.json) contains only 24 English node pairs and 24 English edge pairs. Every negative (`label=0`) is a completely unrelated cross-topic pair (e.g., `"RNA polymerase II"` vs. `"DNA helicase complex"`).
   - In [`calibrate_similarity_threshold`](../../packages/episteme-eval/src/episteme_eval/alignment/calibration.py#L149-L214), Youden's $J$ achieves `1.0` across a wide plateau and tie-breaking places $\tau^*$ at `0.5 * (max_neg + min_pos)` ($\approx 0.50\text{--}0.55$). Real extraction errors — swapped subject/object, flipped polarity, sibling concepts, or distinct claims sharing technical vocabulary — have much higher lexical and embedding similarity and falsely pass loose thresholds as `SOFT_MATCH`, inflating Soft F1.
2. **Zero German calibration pairs:**
   - `Arg-Microtexts` DE (`112` documents) and German `STNB` corpora require calibrated thresholds under multilingual embeddings; English-only calibration cannot validate German similarity calibration.

---

## 2. Target Changes & Deliverables

1. **Author `paraphrase_calibration_v2.json` (`alignment/fixtures/`):**
   - Expand to **120–200 topic-disjoint pairs** balanced across **English (`en`)** and **German (`de`)** domains disjoint from `SciERC`, `Re-DocRED`, `Text2KGBench`, `AbstRCT`, `Arg-Microtexts`, and `STNB`.
   - Include explicit `language` (`"en"` | `"de"`) and `negative_kind` metadata covering five stratified hard-negative types:
     1. `direction_inversion` (`A --CAUSES--> B` vs. `B --CAUSES--> A`)
     2. `polarity_flip` (`A --SUPPORTS--> B` vs. `A --REFUTES--> B`)
     3. `sibling_concept` (e.g., `supervised learning` vs. `unsupervised learning`)
     4. `same_context_distinct_claim` (distinct claims sharing domain terminology)
     5. `partial_endpoint_mismatch` (shared subject and predicate, wrong object)
2. **Language-stratified calibration & hard-negative diagnostics (`calibration.py`):**
   - Extend `calibrate_aligner_thresholds(..., language="en" | "de" | "all", fixture_version="v2")` to support language-specific calibration and record `hard_negative_fpr` (per `negative_kind`) alongside `roc_auc` and `youden_j` on `ThresholdCalibrationResult`.
   - Ensure `OptimalBipartiteTripleAligner` logs and fingerprints the active calibration fixture version (`v2`).

---

## 3. Acceptance Criteria

- [ ] `paraphrase_calibration_v2.json` passes automated fixture tests verifying topic disjointness, $\ge 60$ EN + $\ge 60$ DE pairs, and coverage of all five hard-negative categories.
- [ ] On deterministic and embedding test fixtures, `v2`-calibrated thresholds achieve significantly lower FPR on direction-inverted and polarity-flipped hard negatives than `v1` while retaining high recall on true paraphrases.
- [ ] `ThresholdCalibrationResult` exposes `fixture_version`, `language`, and hard-negative FPR breakdown for provenance auditing.
