"""Evaluation integration tests verifying ISSUE-176 pipeline TextAnchor span grounding."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from episteme_contracts.artifact_projection import ArtifactStateProjector
from episteme_contracts.domain import L1Chunk, TextAnchor
from episteme_eval.benchmarks.redocred import load_redocred
from episteme_eval.benchmarks.scierc import load_scierc
from episteme_eval.evaluators.grounding import MultiModalGroundingEvaluator
from episteme_eval.evaluators.knowledge_graph import StrictExactTripleEvaluator
from episteme_eval.hydration.views import (
    SnapshotGroundingView,
    SnapshotKnowledgeGraphView,
)
from episteme_pipeline.artifacts.builders import (
    build_argument_component_artifact,
    build_chunk_artifact,
    build_entity_mention_artifact,
    build_linked_entity_artifact,
)
from episteme_pipeline.llm.cache import DiskCachedStructuredLLM
from episteme_pipeline.phases.phase1_foundation.chunker import chunk_document
from episteme_pipeline.phases.phase2_entity_discovery.models import (
    ExtractedEntity,
    ExtractedTriple,
    NERExtractionOutput,
)
from episteme_pipeline.phases.phase2_entity_discovery.ner_extractor import (
    LLMNERExtractor,
)
from episteme_pipeline.phases.phase4_argument_mining.acc_classifier import (
    LLMACCClassifier,
)
from episteme_pipeline.phases.phase4_argument_mining.adu_segmenter import (
    recover_adu_text_anchors,
)
from episteme_pipeline.phases.phase4_argument_mining.models import (
    ACCOutput,
    ExtractedComponent,
)


class _DeterministicLLM:
    """Offline stub returning a fixed structured prediction."""

    def __init__(self, output: Any) -> None:
        self._output = output

    async def predict_structured(
        self, schema: type[Any], prompt: Any, **kwargs: Any
    ) -> Any:
        """Return preconfigured structured output."""
        del schema, prompt, kwargs
        return self._output

    async def predict_text(self, prompt: Any, **kwargs: Any) -> str:
        """Return empty text prediction."""
        del prompt, kwargs
        return ""

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic fingerprint."""
        return {"provider": "stub", "model": "eval-span-test"}


def _metric_map(slice_result: Any) -> dict[str, float]:
    """Index metric values by metric name."""
    return {m.name: float(m.value) for m in slice_result.metrics}


@pytest.mark.asyncio
async def test_scierc_identity_extraction_achieves_perfect_strict_f1(
    tmp_path: Path,
) -> None:
    """Verify LLMNERExtractor + StrictExactTripleEvaluator yields 1.0 strict_ner_f1 and strict_re_f1 on SciERC."""
    scierc_path = tmp_path / "scierc_test.json"
    row = {
        "doc_key": "scierc_doc_0",
        "sentences": [
            ["Transformer", "improves", "machine", "translation", "."],
            ["Attention", "replaces", "recurrence", "."],
        ],
        "ner": [
            [[0, 0, "Method"], [2, 3, "Task"]],
            [[5, 5, "Method"], [7, 7, "Method"]],
        ],
        "relations": [
            [[0, 0, 2, 3, "USED-FOR"]],
            [[5, 5, 7, 7, "COMPARE"]],
        ],
        "clusters": [],
    }
    scierc_path.write_text(json.dumps(row) + "\n", encoding="utf-8")

    gold_bundle = load_scierc(scierc_path)
    gold_chunk = gold_bundle.chunks[0]

    # Build an identity NERExtractionOutput mirroring gold mentions and triples
    ent_by_id = {e.id: e for e in gold_bundle.entities}
    local_ids = {e.id: f"e{idx}" for idx, e in enumerate(gold_bundle.entities)}
    ner_output = NERExtractionOutput(
        entities=[
            ExtractedEntity(
                id=local_ids[e.id],
                label=e.label,
                name=e.name,
                mention_quote=e.text_anchor.verbatim_quote if e.text_anchor else e.name,
                confidence=1.0,
            )
            for e in gold_bundle.entities
        ],
        triples=[
            ExtractedTriple(
                subject_id=local_ids[t.subject_id],
                predicate=t.predicate,
                object_id=local_ids[t.object_id],
                confidence=1.0,
            )
            for t in gold_bundle.triples
        ],
    )

    extractor = LLMNERExtractor(
        llm=DiskCachedStructuredLLM(
            _DeterministicLLM(ner_output), cache_dir=tmp_path / "ner_cache"
        ),
        max_gleanings=0,
    )
    pred_entities, pred_triples, _, _, _ = await extractor.extract(
        chunk_id=gold_chunk.id,
        chunk_text=gold_chunk.text,
        schema=gold_bundle.schema_config,
        chunk_text_anchor=gold_chunk.text_anchor,
        source_doc_id=gold_chunk.source_doc_id,
    )
    # Sanity check: all predicted entities carry exact gold char bounds
    assert all(e.text_anchor is not None for e in pred_entities)
    assert all(ent_by_id[gold_id].text_anchor is not None for gold_id in ent_by_id)

    pred_view = SnapshotKnowledgeGraphView(
        entities=pred_entities,
        local_triples=[t for t in pred_triples if t.scope == "local"],
        global_triples=[t for t in pred_triples if t.scope == "global"],
    )
    gold_view = gold_bundle.to_knowledge_graph_view()

    evaluator = StrictExactTripleEvaluator(schema=gold_bundle.schema_config)
    result = await evaluator.evaluate(pred_view, gold_view)
    metrics = _metric_map(result)

    assert metrics["strict_ner_f1"] == pytest.approx(1.0)
    assert metrics["strict_re_f1"] == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_redocred_identity_extraction_achieves_perfect_strict_f1(
    tmp_path: Path,
) -> None:
    """Verify LLMNERExtractor + StrictExactTripleEvaluator yields 1.0 strict_ner_f1 and strict_re_f1 on Re-DocRED."""
    redocred_path = tmp_path / "redocred_dev.json"
    rel_info_path = tmp_path / "rel_info.json"
    rel_info_path.write_text(json.dumps({"P17": "country"}), encoding="utf-8")

    docs = [
        {
            "title": "Berlin_Doc",
            "sents": [
                ["Berlin", "is", "the", "capital", "of", "Germany", "."],
            ],
            "vertexSet": [
                [{"name": "Berlin", "type": "LOC", "sent_id": 0, "pos": [0, 1]}],
                [{"name": "Germany", "type": "LOC", "sent_id": 0, "pos": [5, 6]}],
            ],
            "labels": [{"h": 0, "t": 1, "r": "P17", "evidence": [0]}],
        }
    ]
    redocred_path.write_text(json.dumps(docs), encoding="utf-8")

    gold_bundle = load_redocred(redocred_path, rel_info_path=rel_info_path)
    gold_chunk = gold_bundle.chunks[0]

    local_ids = {e.id: f"e{idx}" for idx, e in enumerate(gold_bundle.entities)}
    ner_output = NERExtractionOutput(
        entities=[
            ExtractedEntity(
                id=local_ids[e.id],
                label=e.label,
                name=e.name,
                mention_quote=e.text_anchor.verbatim_quote if e.text_anchor else e.name,
                confidence=1.0,
            )
            for e in gold_bundle.entities
        ],
        triples=[
            ExtractedTriple(
                subject_id=local_ids[t.subject_id],
                predicate=t.predicate,
                object_id=local_ids[t.object_id],
                confidence=1.0,
            )
            for t in gold_bundle.triples
        ],
    )

    extractor = LLMNERExtractor(
        llm=DiskCachedStructuredLLM(
            _DeterministicLLM(ner_output), cache_dir=tmp_path / "ner_cache"
        ),
        max_gleanings=0,
    )
    pred_entities, pred_triples, _, _, _ = await extractor.extract(
        chunk_id=gold_chunk.id,
        chunk_text=gold_chunk.text,
        schema=gold_bundle.schema_config,
        chunk_text_anchor=gold_chunk.text_anchor,
        source_doc_id=gold_chunk.source_doc_id,
    )

    pred_view = SnapshotKnowledgeGraphView(
        entities=pred_entities,
        local_triples=[t for t in pred_triples if t.scope == "local"],
        global_triples=[t for t in pred_triples if t.scope == "global"],
    )
    gold_view = gold_bundle.to_knowledge_graph_view()

    evaluator = StrictExactTripleEvaluator(schema=gold_bundle.schema_config)
    result = await evaluator.evaluate(pred_view, gold_view)
    metrics = _metric_map(result)

    assert metrics["strict_ner_f1"] == pytest.approx(1.0)
    assert metrics["strict_re_f1"] == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_multimodal_grounding_evaluator_nonzero_iou_and_verbatim_faithfulness(
    tmp_path: Path,
) -> None:
    """Verify MultiModalGroundingEvaluator reports ag_iou == 1.0 and verbatim_faithfulness == 1.0."""
    doc_id = "doc_ground"
    doc_text = (
        "# Epistemology\n\n"
        "Immanuel Kant proposed synthetic a priori knowledge.\n\n"
        "Empirical observation grounds scientific hypotheses."
    )
    raw_chunks = chunk_document(
        doc_text,
        max_tokens=10,
        overlap_tokens=0,
        token_counter=lambda t: max(1, len(t.split())),
    )
    l1_chunks = [
        L1Chunk(
            id=f"c_{raw.sequence_index}",
            text=raw.text,
            source_doc_id=doc_id,
            sequence_index=raw.sequence_index,
            token_count=raw.token_count,
            text_anchor=TextAnchor(
                source_doc_id=doc_id,
                char_start=raw.char_start,
                char_end=raw.char_end,
                verbatim_quote=raw.text,
            ),
        )
        for raw in raw_chunks
    ]
    assert len(l1_chunks) == 2

    # Stage 2 NER on chunk 0
    ner_out = NERExtractionOutput(
        entities=[
            ExtractedEntity(
                id="e1",
                label="Person",
                name="Immanuel Kant",
                mention_quote="Immanuel Kant",
                confidence=0.95,
            )
        ],
        triples=[],
    )
    ner_extractor = LLMNERExtractor(
        llm=DiskCachedStructuredLLM(
            _DeterministicLLM(ner_out), cache_dir=tmp_path / "ner_cache"
        ),
        max_gleanings=0,
    )
    pred_entities, _, _, _, _ = await ner_extractor.extract(
        chunk_id=l1_chunks[0].id,
        chunk_text=l1_chunks[0].text,
        schema=gold_schema(),
        chunk_text_anchor=l1_chunks[0].text_anchor,
        source_doc_id=doc_id,
    )

    # Stage 6 ADU/ACC on chunk 1
    c1 = l1_chunks[1]
    tagged = f"<AC1>{c1.text}</AC1>"
    assert c1.text_anchor is not None and c1.text_anchor.char_start is not None
    adu_anchors = recover_adu_text_anchors(
        c1.text,
        tagged,
        ["AC1"],
        source_doc_id=doc_id,
        base_char_offset=c1.text_anchor.char_start,
    )
    acc_out = ACCOutput(
        components=[
            ExtractedComponent(
                id="AC1",
                text=c1.text,
                component_type="ObservationUnit",
                confidence=0.9,
            )
        ],
        relations=[],
    )
    acc_classifier = LLMACCClassifier(
        llm=DiskCachedStructuredLLM(
            _DeterministicLLM(acc_out), cache_dir=tmp_path / "acc_cache"
        )
    )
    pred_atoms, _ = await acc_classifier.classify(
        chunk_id=c1.id,
        tagged_text=tagged,
        adu_ids=["AC1"],
        schema=gold_schema(),
        adu_anchors=adu_anchors,
    )

    from episteme_contracts.evaluation import AnchoredAssertion

    # Hydrate predicted grounding view through ArtifactStateProjector from built artifacts
    c0_art = build_chunk_artifact(
        l1_chunks[0], run_id="r_ground", phase_name="P1", method="m1"
    )
    c1_art = build_chunk_artifact(c1, run_id="r_ground", phase_name="P1", method="m1")
    m0_art = build_entity_mention_artifact(
        pred_entities[0],
        l1_chunks[0].id,
        run_id="r_ground",
        phase_name="P2",
        method="m2",
    )
    le0_art = build_linked_entity_artifact(
        pred_entities[0],
        [m0_art.artifact_id],
        run_id="r_ground",
        phase_name="P2",
        method="m2",
    )
    atom_art = build_argument_component_artifact(
        pred_atoms[0], run_id="r_ground", phase_name="P4", method="m4"
    )
    projected_state = ArtifactStateProjector.project_full_state(
        [c0_art, c1_art, m0_art, le0_art, atom_art]
    )
    pred_view = SnapshotGroundingView.from_projected_state(projected_state)

    ref_assertions = [
        AnchoredAssertion(
            assertion_id="gold_ent_1",
            layer="L2",
            text="Immanuel Kant",
            source_chunk_id=l1_chunks[0].id,
            text_anchor=TextAnchor(
                source_doc_id=doc_id,
                char_start=doc_text.index("Immanuel Kant"),
                char_end=doc_text.index("Immanuel Kant") + len("Immanuel Kant"),
                verbatim_quote="Immanuel Kant",
            ),
        ),
        AnchoredAssertion(
            assertion_id="gold_atom_1",
            layer="L3",
            text=c1.text,
            source_chunk_id=c1.id,
            text_anchor=TextAnchor(
                source_doc_id=doc_id,
                char_start=doc_text.index(c1.text),
                char_end=doc_text.index(c1.text) + len(c1.text),
                verbatim_quote=c1.text,
            ),
        ),
    ]

    ref_view = SnapshotGroundingView(chunks=l1_chunks, anchored_spans=ref_assertions)

    evaluator = MultiModalGroundingEvaluator()
    res = await evaluator.evaluate(pred_view, ref_view)
    metrics = _metric_map(res)

    assert metrics["ag_iou"] == pytest.approx(1.0)
    assert metrics["verbatim_quote_faithfulness"] == pytest.approx(1.0)


def gold_schema():
    """Return default ontology schema for grounding integration test."""
    from episteme_contracts.schema import DEFAULT_SCHEMA

    return DEFAULT_SCHEMA
