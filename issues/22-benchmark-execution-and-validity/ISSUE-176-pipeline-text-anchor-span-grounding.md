# [ISSUE-176] Pipeline `TextAnchor` Character-Offset Span Grounding (Stage 2 NER & Stage 6 ADU/ACC)

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-176` |
| **Domain / Category** | `22-Benchmark Execution & Validity` — Phase 0 Span Grounding Blocker |
| **Target Package(s)** | `packages/episteme-pipeline/src/episteme_pipeline/` (`phases/phase1_foundation/`, `phases/phase2_entity_discovery/mention_context_injector.py`, `phases/phase2_entity_discovery/ner_extractor.py`, `phases/phase4_argument_mining/adu_segmenter.py`, `phases/phase4_argument_mining/acc_classifier.py`) |
| **Priority** | **Critical** *(Silent `0.0` score collapse in `StrictExactTripleEvaluator` strict NER/RE and broken `MultiModalGroundingEvaluator`)* |
| **Status** | `Resolved` |
| **Related Issues / Docs** | [`docs/research/evaluation_harness.md`](../../docs/research/evaluation_harness.md), [ISSUE-178](ISSUE-178-per-document-benchmark-runner-and-dataset-manifests.md) |

---

## 1. Problem Statement

1. **Silent `0.0` score bug on `strict_ner_f1` and `strict_re_f1`:**
   - [`StrictExactTripleEvaluator._entity_key`](../../packages/episteme-eval/src/episteme_eval/evaluators/knowledge_graph.py#L152-L163) keys every entity by `(normalize_text(entity.name), entity.label.strip().lower(), char_start, char_end)` derived from `entity.text_anchor`.
   - External benchmark adapters ([`load_scierc`](../../packages/episteme-eval/src/episteme_eval/benchmarks/scierc.py#L171-L176), [`load_redocred`](../../packages/episteme-eval/src/episteme_eval/benchmarks/redocred.py#L217-L234), [`load_abstrct`](../../packages/episteme-eval/src/episteme_eval/benchmarks/abstrct.py#L126-L133), [`load_arg_microtexts`](../../packages/episteme-eval/src/episteme_eval/benchmarks/arg_microtexts.py#L206-L213)) populate exact document-relative character offsets on `TextAnchor`.
   - By contrast, `episteme-pipeline` **never constructs a `TextAnchor`** anywhere in Stage 2 (`LLMNERExtractor.extract`) or Stage 6 (`LLMADUSegmenter` / `LLMACCClassifier.classify`). Predicted entity keys always carry `(None, None)` while gold keys carry `(char_start, char_end)`, causing `strict_ner_f1` and `strict_re_f1` to collapse to `0.0` even for exact extractions.
2. **Degraded span-level evaluation & alignment:**
   - [`MultiModalGroundingEvaluator`](../../packages/episteme-eval/src/episteme_eval/evaluators/grounding.py) ($AG_{\text{IoU}}$, verbatim quote faithfulness, boundary-split error) and [`OptimalBipartiteTripleAligner`](../../packages/episteme-eval/src/episteme_eval/alignment/triple_aligner.py) (`anchor_iou` and `SPLIT_PARTITION` span containment) depend on character-level `TextAnchor` bounds on both `L2Entity` and `TheoryAtom`.
3. **Span bounds are already computed and discarded in Stage 2:**
   - [`ExtractedEntity.mention_quote`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase2_entity_discovery/models.py#L23-L25) already captures the verbatim quote, and [`DefaultMentionContextInjector.inject`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase2_entity_discovery/mention_context_injector.py#L63-L108) already resolves `start_idx` and `end_idx` within `chunk_text` (including normalized punctuation/whitespace regex fallback) — and then discards those offsets after slicing the `[ENT]...[/ENT]` envelope.

---

## 2. Target Changes & Deliverables

1. **Document-relative chunk `TextAnchor` in Phase 1:**
   - Ensure Phase 1 document ingestion/chunking populates `L1Chunk.text_anchor` (`source_doc_id`, `char_start`, `char_end`, `verbatim_quote`) with accurate document-relative character offsets across both single-chunk and multi-chunk documents.
2. **Deterministic Stage-2 NER `TextAnchor` attachment (`mention_context_injector.py`, `ner_extractor.py`):**
   - Extend `MentionContextInjector` / `DefaultMentionContextInjector` (or introduce a typed span-resolution result helper) to return `(envelope, start_idx, end_idx, matched_quote)` with deterministic occurrence tracking when the same surface form appears multiple times in a chunk.
   - Offset `(start_idx, end_idx)` by `chunk.text_anchor.char_start` (defaulting to `0` when absent) and attach `TextAnchor(source_doc_id=..., char_start=..., char_end=..., verbatim_quote=...)` onto every `L2Entity` in [`LLMNERExtractor.extract`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase2_entity_discovery/ner_extractor.py#L265-L277).
3. **Deterministic Stage-6 ADU/ACC `TextAnchor` recovery (`adu_segmenter.py`, `acc_classifier.py`):**
   - Deterministically strip `<ACn>...</ACn>` tags from `tagged_text` while recording each tag's `(start_idx, end_idx)` relative to `chunk_text` (with punctuation/whitespace-normalized substring fallback if the LLM altered whitespace).
   - Pass the recovered span anchors into `LLMACCClassifier.classify` so every extracted `TheoryAtom` receives a document-accurate `TextAnchor`.
4. **Downstream `TextAnchor` preservation (Stage 4 & projection):**
   - Ensure Stage 4 consolidation / entity maturation and artifact projection preserve primary canonical `TextAnchor`s without stripping offsets.

---

## 3. Acceptance Criteria

- [x] Phase 1 chunking sets valid document-relative `L1Chunk.text_anchor` offsets on single- and multi-chunk inputs.
- [x] Unit tests verify `LLMNERExtractor` and `LLMACCClassifier` populate exact document-relative `TextAnchor` bounds without extra LLM calls, including repeated mentions and whitespace-normalized fallbacks.
- [x] Running `StrictExactTripleEvaluator` on an identity extraction against SciERC / Re-DocRED gold bundles yields `strict_ner_f1 == 1.0` and `strict_re_f1 == 1.0`.
- [x] `MultiModalGroundingEvaluator` reports non-zero $AG_{\text{IoU}}$ and verbatim faithfulness on pipeline outputs.
