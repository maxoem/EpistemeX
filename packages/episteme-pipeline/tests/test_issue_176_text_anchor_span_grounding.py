"""Unit and integration tests for ISSUE-176 TextAnchor span grounding across Phases 1, 2, 4, and projection."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from episteme_contracts.artifact_codecs import (
    ChunkCodec,
    LinkedEntityCodec,
    TheoryAtomCodec,
)
from episteme_contracts.artifact_payloads import (
    FusionDecisionPayload,
)
from episteme_contracts.artifact_projection import ArtifactStateProjector
from episteme_contracts.domain import (
    L1Chunk,
    L2Entity,
    TextAnchor,
    TheoryAtom,
)
from episteme_contracts.protocols.decision import DecisionEngine, DecisionScore
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.runs import RunManifest
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig
from episteme_pipeline.artifacts.builders import (
    build_canonicalization_artifact,
    build_chunk_artifact,
    build_entity_mention_artifact,
    build_linked_entity_artifact,
)
from episteme_pipeline.artifacts.execution import (
    ArtifactCollection,
    ArtifactExecutionContext,
    Phase1ArtifactsView,
    Phase3ArtifactsView,
)
from episteme_pipeline.artifacts.models import ArtifactKind
from episteme_pipeline.config import (
    Phase1Config,
    Phase2Config,
    Phase4Config,
    Phase4EntityMaturationConfig,
)
from episteme_pipeline.llm.cache import DiskCachedStructuredLLM
from episteme_pipeline.phases.phase1_foundation import Phase1Runner
from episteme_pipeline.phases.phase1_foundation.chunker import (
    chunk_document,
    parse_sections,
)
from episteme_pipeline.phases.phase2_entity_discovery import Phase2Runner
from episteme_pipeline.phases.phase2_entity_discovery.mention_context_injector import (
    DefaultMentionContextInjector,
)
from episteme_pipeline.phases.phase2_entity_discovery.models import (
    ExtractedEntity,
    ExtractedTriple,
    NERExtractionOutput,
)
from episteme_pipeline.phases.phase2_entity_discovery.ner_extractor import (
    LLMNERExtractor,
)
from episteme_pipeline.phases.phase4_argument_mining import Phase4Runner
from episteme_pipeline.phases.phase4_argument_mining.acc_classifier import (
    LLMACCClassifier,
)
from episteme_pipeline.phases.phase4_argument_mining.adu_segmenter import (
    LLMADUSegmenter,
    recover_adu_text_anchors,
)
from episteme_pipeline.phases.phase4_argument_mining.classifiers import (
    CascadingACCClassifier,
    JevACCClassifier,
)
from episteme_pipeline.phases.phase4_argument_mining.models import (
    ACCOutput,
    ADUSegmentationOutput,
    ExtractedComponent,
)
from episteme_pipeline.phases.phase4_entity_maturation import (
    EntitySynthesisOutput,
    Phase4EntityMaturationRunner,
)
from episteme_pipeline.utils.text_spans import find_text_span


class _StubStructuredLLM:
    """Deterministic structured LLM stub returning queued outputs without network calls."""

    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: int = 0

    async def predict_structured(
        self, schema: type[Any], prompt: Any, **kwargs: Any
    ) -> Any:
        """Return next queued response."""
        del schema, prompt, kwargs
        resp = self._responses[self.calls]
        self.calls += 1
        return resp

    async def predict_text(self, prompt: Any, **kwargs: Any) -> str:
        """Return empty text prediction."""
        del prompt, kwargs
        return ""

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic fingerprint."""
        return {"provider": "stub", "model": "issue-176-test"}


class _StubDecisionEngine(DecisionEngine):
    """Deterministic DecisionEngine stub for JevACCClassifier tests."""

    def __init__(self, confidence: float = 0.95) -> None:
        self._confidence = confidence

    async def evaluate_choice(
        self,
        state: str,
        question: str,
        options: dict[str, str],
        alpha: float = 0.05,
        **kwargs: Any,
    ) -> DecisionScore:
        """Select first option with configured confidence."""
        del state, question, alpha, kwargs
        first_opt = next(iter(options.keys()))
        return DecisionScore(
            selected_option=first_opt,
            class_probability=self._confidence,
            empirical_accuracy=self._confidence,
            prediction_set=[first_opt],
        )

    async def evaluate_proposition(
        self, proposition: str, context: str = "", **kwargs: Any
    ) -> float:
        """Return fixed proposition score."""
        del proposition, context, kwargs
        return 0.8

    async def predict_text(self, prompt: Any, **kwargs: Any) -> str:
        """Return empty text prediction."""
        del prompt, kwargs
        return ""

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic fingerprint."""
        return {"engine": "stub", "confidence": self._confidence}


def test_phase1_chunk_document_single_and_multi_chunk_offsets() -> None:
    """Verify parse_sections and chunk_document compute exact document-relative offsets."""
    single_doc = "Single paragraph without markdown headings."
    single_chunks = chunk_document(single_doc, max_tokens=200, overlap_tokens=0)
    assert len(single_chunks) == 1
    assert single_chunks[0].char_start == 0
    assert single_chunks[0].char_end == len(single_doc)
    assert (
        single_doc[single_chunks[0].char_start : single_chunks[0].char_end]
        == single_chunks[0].text
    )

    multi_doc = (
        "Preamble text here.\n\n"
        "# Chapter One\n\n"
        "First paragraph in chapter one.\n\n"
        "Second paragraph in chapter one.\n\n"
        "## Section Two\n\n"
        "Third paragraph in section two."
    )
    sections = parse_sections(multi_doc)
    assert len(sections) == 3
    for sec in sections:
        assert multi_doc[sec.char_start : sec.char_end] == sec.text

    # Force multiple chunks per section with overlap
    multi_chunks = chunk_document(
        multi_doc,
        max_tokens=8,
        overlap_tokens=4,
        token_counter=lambda txt: max(1, len(txt.split())),
    )
    assert len(multi_chunks) >= 4
    for chunk in multi_chunks:
        assert multi_doc[chunk.char_start : chunk.char_end] == chunk.text
    # Offsets progress monotonically across chunks
    starts = [c.char_start for c in multi_chunks]
    assert starts == sorted(starts)


@pytest.mark.asyncio
async def test_phase1_runner_populates_l1chunk_text_anchor(tmp_path: Path) -> None:
    """Verify Phase1Runner._process_document populates document-relative L1Chunk.text_anchor."""
    doc_path = tmp_path / "sample.md"
    content = (
        "# Introduction\n\n"
        "Immanuel Kant wrote the Critique of Pure Reason.\n\n"
        "## Transcendental Aesthetic\n\n"
        "Space is a necessary a priori representation."
    )
    doc_path.write_text(content, encoding="utf-8")

    runner = Phase1Runner(Phase1Config(chunk_size=12, chunk_overlap=0))
    doc, chunks = await runner._process_document(doc_path)

    assert doc.chunk_count == len(chunks)
    assert len(chunks) >= 2
    for chunk in chunks:
        assert chunk.text_anchor is not None
        assert chunk.text_anchor.source_doc_id == doc.id
        assert chunk.text_anchor.char_start is not None
        assert chunk.text_anchor.char_end is not None
        assert chunk.text_anchor.verbatim_quote == chunk.text
        assert (
            content[chunk.text_anchor.char_start : chunk.text_anchor.char_end]
            == chunk.text
        )


def test_mention_context_injector_resolve_repeated_and_normalized() -> None:
    """Verify DefaultMentionContextInjector tracks repeated mentions and normalized fallbacks."""
    injector = DefaultMentionContextInjector()
    chunk_text = (
        "Kant argued first. Later, Kant refuted Hume. "
        "Der Begriff „Freiheit“ – im Verstande – gilt."
    )

    used: set[tuple[int, int]] = set()
    first = injector.resolve_and_inject(
        chunk_text=chunk_text,
        mention_name="Kant",
        mention_quote="Kant",
        chunk_id="c1",
        used_spans=used,
    )
    assert first is not None
    assert first.char_start == 0
    assert first.char_end == 4
    assert first.matched_quote == "Kant"
    assert "[ENT] Kant [\\ENT]" in first.envelope
    used.add((first.char_start, first.char_end))

    second = injector.resolve_and_inject(
        chunk_text=chunk_text,
        mention_name="Kant",
        mention_quote="Kant",
        chunk_id="c1",
        used_spans=used,
    )
    assert second is not None
    second_expected_start = chunk_text.index("Kant", 5)
    assert second.char_start == second_expected_start
    assert second.char_end == second_expected_start + 4
    assert second.matched_quote == "Kant"
    used.add((second.char_start, second.char_end))

    # Normalized fallback with ASCII quotes/hyphens and extra whitespace
    norm = injector.resolve_and_inject(
        chunk_text=chunk_text,
        mention_name="Freiheit",
        mention_quote='"Freiheit"  -  im   Verstande -',
        chunk_id="c1",
        used_spans=used,
    )
    assert norm is not None
    assert norm.matched_quote == "„Freiheit“ – im Verstande –"
    assert chunk_text[norm.char_start : norm.char_end] == norm.matched_quote

    # Case-insensitive fallback
    ci = injector.resolve_and_inject(
        chunk_text=chunk_text,
        mention_name="Hume",
        mention_quote="hume",
        chunk_id="c1",
        used_spans=used,
    )
    assert ci is not None
    assert ci.matched_quote == "Hume"
    assert chunk_text[ci.char_start : ci.char_end] == "Hume"


@pytest.mark.asyncio
async def test_llm_ner_extractor_attaches_document_offset_text_anchors(
    tmp_path: Path,
) -> None:
    """Verify LLMNERExtractor sets document-relative TextAnchors without extra LLM calls."""
    full_doc = "Header padding here.\n\nKant criticized Hume, and Kant praised Newton."
    chunk_start = full_doc.index("Kant criticized")
    chunk_text = full_doc[chunk_start:]
    chunk_anchor = TextAnchor(
        source_doc_id="doc_1",
        char_start=chunk_start,
        char_end=len(full_doc),
        verbatim_quote=chunk_text,
    )

    llm_output = NERExtractionOutput(
        entities=[
            ExtractedEntity(
                id="e1",
                label="Person",
                name="Kant",
                mention_quote="Kant",
                confidence=0.9,
            ),
            ExtractedEntity(
                id="e2",
                label="Person",
                name="Hume",
                mention_quote="Hume",
                confidence=0.85,
            ),
            ExtractedEntity(
                id="e3",
                label="Person",
                name="Kant",
                mention_quote="Kant",
                confidence=0.95,
            ),
        ],
        triples=[
            ExtractedTriple(
                subject_id="e1", predicate="CRITIQUES", object_id="e2", confidence=0.9
            )
        ],
    )
    stub_llm = _StubStructuredLLM([llm_output])
    cached_llm = DiskCachedStructuredLLM(stub_llm, cache_dir=tmp_path / "llm_cache")
    extractor = LLMNERExtractor(llm=cached_llm, max_gleanings=0)
    schema = SchemaConfig(node_types=["Person"], relation_types=["CRITIQUES"])

    entities, triples, _, _, _ = await extractor.extract(
        chunk_id="c1",
        chunk_text=chunk_text,
        schema=schema,
        chunk_text_anchor=chunk_anchor,
        source_doc_id="doc_1",
    )

    assert stub_llm.calls == 1
    assert len(entities) == 3
    assert len(triples) == 1

    first_kant, hume, second_kant = entities
    assert first_kant.text_anchor is not None
    assert first_kant.text_anchor.source_doc_id == "doc_1"
    assert first_kant.text_anchor.char_start == chunk_start
    assert first_kant.text_anchor.char_end == chunk_start + 4
    assert (
        full_doc[first_kant.text_anchor.char_start : first_kant.text_anchor.char_end]
        == "Kant"
    )

    assert hume.text_anchor is not None
    hume_start = full_doc.index("Hume")
    assert hume.text_anchor.char_start == hume_start
    assert hume.text_anchor.char_end == hume_start + 4

    assert second_kant.text_anchor is not None
    second_kant_start = full_doc.index("Kant praised")
    assert second_kant.text_anchor.char_start == second_kant_start
    assert second_kant.text_anchor.char_end == second_kant_start + 4


def test_recover_adu_text_anchors_exact_repeated_unclosed_and_whitespace() -> None:
    """Verify recover_adu_text_anchors handles offsets, repeated text, unclosed tags, and whitespace drift."""
    base_offset = 100
    chunk_text = (
        "Experience begins with sense. Experience begins with sense. "
        "Yet reason supplies „a priori“ rules – always."
    )
    # LLM inserted extra spaces, unclosed <AC1>, generic </AC>, and ASCII punctuation in AC3
    tagged_text = (
        "<AC1>Experience begins with sense.<AC2>Experience begins with sense.</AC> "
        '<AC3>Yet reason supplies "a  priori" rules - always.</AC3>'
    )

    anchors = recover_adu_text_anchors(
        chunk_text=chunk_text,
        tagged_text=tagged_text,
        adu_ids=["AC1", "AC2", "AC3"],
        source_doc_id="doc_x",
        base_char_offset=base_offset,
    )

    assert set(anchors.keys()) == {"AC1", "AC2", "AC3"}
    assert anchors["AC1"].source_doc_id == "doc_x"
    assert anchors["AC1"].char_start == base_offset + 0
    assert anchors["AC1"].char_end == base_offset + len("Experience begins with sense.")
    assert anchors["AC1"].verbatim_quote == "Experience begins with sense."

    second_start = chunk_text.index("Experience begins with sense.", 10)
    assert anchors["AC2"].char_start == base_offset + second_start
    assert anchors["AC2"].char_end == base_offset + second_start + len(
        "Experience begins with sense."
    )

    third_start = chunk_text.index("Yet reason")
    assert anchors["AC3"].char_start == base_offset + third_start
    assert anchors["AC3"].char_end == base_offset + len(chunk_text)
    assert anchors["AC3"].verbatim_quote == chunk_text[third_start:]


@pytest.mark.asyncio
async def test_phase4_acc_classifiers_and_runner_attach_text_anchors(
    tmp_path: Path,
) -> None:
    """Verify LLMACCClassifier, JevACCClassifier, CascadingACCClassifier, and Phase4Runner populate TextAnchor."""
    doc_text = "Preamble.\n\nEmpirical data supports the hypothesis. Critics reject it."
    chunk_start = doc_text.index("Empirical data")
    chunk_text = doc_text[chunk_start:]
    chunk_anchor = TextAnchor(
        source_doc_id="doc_p4",
        char_start=chunk_start,
        char_end=len(doc_text),
        verbatim_quote=chunk_text,
    )
    tagged_text = (
        "<AC1>Empirical data supports the hypothesis.</AC1> "
        "<AC2>Critics reject it.</AC2>"
    )
    adu_anchors = recover_adu_text_anchors(
        chunk_text,
        tagged_text,
        ["AC1", "AC2"],
        source_doc_id="doc_p4",
        base_char_offset=chunk_start,
    )

    # 1. LLMACCClassifier
    acc_out = ACCOutput(
        components=[
            ExtractedComponent(
                id="AC1",
                text="Empirical data supports the hypothesis.",
                component_type="ObservationUnit",
                confidence=0.9,
            ),
            ExtractedComponent(
                id="AC2",
                text="Critics reject it.",
                component_type="TheoreticalHypothesis",
                confidence=0.85,
            ),
        ],
        relations=[],
    )
    llm_acc = LLMACCClassifier(
        llm=DiskCachedStructuredLLM(
            _StubStructuredLLM([acc_out]), cache_dir=tmp_path / "acc_cache_1"
        )
    )
    atoms, _ = await llm_acc.classify(
        chunk_id="c_p4",
        tagged_text=tagged_text,
        adu_ids=["AC1", "AC2"],
        schema=DEFAULT_SCHEMA,
        adu_anchors=adu_anchors,
    )
    assert len(atoms) == 2
    assert atoms[0].text_anchor is not None
    assert atoms[0].text_anchor.char_start == chunk_start
    assert (
        doc_text[atoms[0].text_anchor.char_start : atoms[0].text_anchor.char_end]
        == "Empirical data supports the hypothesis."
    )
    assert atoms[1].text_anchor is not None
    assert (
        doc_text[atoms[1].text_anchor.char_start : atoms[1].text_anchor.char_end]
        == "Critics reject it."
    )

    # 2. JevACCClassifier + CascadingACCClassifier
    jev_acc = JevACCClassifier(decision_engine=_StubDecisionEngine(confidence=0.95))
    cascade = CascadingACCClassifier(
        fast_classifier=jev_acc,
        llm_classifier=llm_acc,
        triage_confidence_threshold=0.85,
        stochastic_audit_rate=0.0,
    )
    jev_atoms, _ = await cascade.classify(
        chunk_id="c_p4",
        tagged_text=tagged_text,
        adu_ids=["AC1", "AC2"],
        schema=DEFAULT_SCHEMA,
        adu_anchors=adu_anchors,
    )
    assert len(jev_atoms) == 2
    assert jev_atoms[0].text_anchor == adu_anchors["AC1"]
    assert jev_atoms[1].text_anchor == adu_anchors["AC2"]

    # 3. End-to-end Phase4Runner._process_chunk
    seg_llm = DiskCachedStructuredLLM(
        _StubStructuredLLM(
            [ADUSegmentationOutput(tagged_text=tagged_text, adu_ids=["AC1", "AC2"])]
        ),
        cache_dir=tmp_path / "seg_cache",
    )
    runner = Phase4Runner(
        config=Phase4Config(),
        schema=DEFAULT_SCHEMA,
        llm=seg_llm,
        embedding_model=MagicMock(),
        adu_segmenter=LLMADUSegmenter(llm=seg_llm, prompt_template="{chunk_text}"),
        acc_classifier=LLMACCClassifier(
            llm=DiskCachedStructuredLLM(
                _StubStructuredLLM([acc_out]), cache_dir=tmp_path / "acc_cache_2"
            )
        ),
    )
    runner_atoms, _, _ = await runner._process_chunk(
        chunk_id="c_p4",
        chunk_text=chunk_text,
        chunk_text_anchor=chunk_anchor,
        source_doc_id="doc_p4",
    )
    assert len(runner_atoms) == 2
    assert runner_atoms[0].text_anchor == adu_anchors["AC1"]
    assert runner_atoms[1].text_anchor == adu_anchors["AC2"]


def test_downstream_dedup_and_projection_preserve_text_anchors() -> None:
    """Verify Phase2 deduplication and Stage 4/7 ArtifactStateProjector preserve TextAnchor."""
    anchor_a = TextAnchor(
        source_doc_id="doc_1",
        char_start=12,
        char_end=25,
        verbatim_quote="Immanuel Kant",
    )
    ent_a = L2Entity(
        id="ent_kant_1",
        label="Person",
        name="Immanuel Kant",
        textual_envelope="[ENT] Immanuel Kant [\\ENT]",
        text_anchor=anchor_a,
        confidence=0.9,
        source_chunk_ids=["c1"],
    )
    ent_b = L2Entity(
        id="ent_kant_2",
        label="Person",
        name="Kant",
        textual_envelope="[ENT] Kant [\\ENT]",
        text_anchor=None,
        confidence=0.95,
        source_chunk_ids=["c2"],
    )

    # Phase 2 deduplication preserves non-null anchor even when merged in reverse order
    deduped, _, _ = Phase2Runner._deduplicate_entities(
        [ent_b.model_copy(update={"id": "ent_kant_1"}), ent_a]
    )
    assert len(deduped) == 1
    assert deduped[0].text_anchor == anchor_a

    # Stage 4 ArtifactStateProjector.project_l2 preserves TextAnchor across CanonicalizationPayload
    chunk = L1Chunk(
        id="c1",
        text="Immanuel Kant wrote.",
        source_doc_id="doc_1",
        sequence_index=0,
        token_count=3,
        text_anchor=TextAnchor(
            source_doc_id="doc_1",
            char_start=0,
            char_end=20,
            verbatim_quote="Immanuel Kant wrote.",
        ),
    )
    chunk_art = build_chunk_artifact(chunk, run_id="r1", phase_name="p1", method="m1")
    assert ChunkCodec.to_domain(chunk_art.payload).text_anchor == chunk.text_anchor

    m_art = build_entity_mention_artifact(
        ent_a, "c1", run_id="r1", phase_name="p2", method="m2"
    )
    le_a = build_linked_entity_artifact(
        ent_a, [m_art.artifact_id], run_id="r1", phase_name="p2", method="m2"
    )
    le_b = build_linked_entity_artifact(
        ent_b, [], run_id="r1", phase_name="p2", method="m2"
    )
    canon_art = build_canonicalization_artifact(
        ent_a.id, ent_b.id, run_id="r1", phase_name="p3b", method="m3b"
    )
    l2_state = ArtifactStateProjector.project_l2(
        ArtifactCollection([chunk_art, m_art, le_a, le_b, canon_art])
    )
    assert len(l2_state.entities) == 1
    assert l2_state.entities[0].text_anchor == anchor_a
    assert LinkedEntityCodec.to_domain(le_a.payload).text_anchor == anchor_a

    # Stage 7 resolve_l3_atoms_and_relations preserves TextAnchor across FusionDecisionPayload
    atom_anchor = TextAnchor(
        source_doc_id="doc_1",
        char_start=30,
        char_end=60,
        verbatim_quote="Space is an a priori form.",
    )
    atom_1 = TheoryAtom(
        id="a1",
        text="Space is an a priori form.",
        component_type="TheoreticalHypothesis",
        source_chunk_id="c1",
        text_anchor=None,
    )
    atom_2 = TheoryAtom(
        id="a2",
        text="Space is an a priori form.",
        component_type="TheoreticalHypothesis",
        source_chunk_id="c2",
        text_anchor=atom_anchor,
    )
    fusion = FusionDecisionPayload(
        decision_id="f1",
        artifact_ids=["a1", "a2"],
        decision_type="merge",
        canonical_artifact_id="a1",
    )
    canon_atoms, _, _, _ = ArtifactStateProjector.resolve_l3_atoms_and_relations(
        [atom_1, atom_2], [], [fusion]
    )
    assert len(canon_atoms) == 1
    assert canon_atoms[0].text_anchor == atom_anchor

    atom_payload = TheoryAtomCodec.to_payload(atom_2)
    assert TheoryAtomCodec.to_domain(atom_payload).text_anchor == atom_anchor


@pytest.mark.asyncio
async def test_chunk_document_sentence_split_and_irregular_spacing_preserve_exact_offsets(
    tmp_path: Path,
) -> None:
    """Verify sentence-split paragraphs and irregular spacing keep exact document offsets."""
    sentence_doc = (
        "First sentence opens the discussion. "
        "Second sentence mentions Kant explicitly. "
        "Third sentence closes with Hume."
    )
    chunks = chunk_document(
        sentence_doc,
        max_tokens=6,
        overlap_tokens=0,
        token_counter=lambda txt: max(1, len(txt.split())),
    )
    assert len(chunks) >= 2
    for chunk in chunks:
        assert sentence_doc[chunk.char_start : chunk.char_end] == chunk.text

    # Stage 2 & Stage 6 on chunk 1 must resolve exact document-relative offsets
    c1 = chunks[1]
    c1_anchor = TextAnchor(
        source_doc_id="doc_sent",
        char_start=c1.char_start,
        char_end=c1.char_end,
        verbatim_quote=c1.text,
    )
    ner_out = NERExtractionOutput(
        entities=[
            ExtractedEntity(
                id="e1",
                label="Person",
                name="Kant",
                mention_quote="Kant",
                confidence=0.9,
            )
        ],
        triples=[],
    )
    extractor = LLMNERExtractor(
        llm=DiskCachedStructuredLLM(
            _StubStructuredLLM([ner_out]), cache_dir=tmp_path / "sent_ner_cache"
        ),
        max_gleanings=0,
    )
    ents, _, _, _, _ = await extractor.extract(
        chunk_id="c_sent_1",
        chunk_text=c1.text,
        schema=SchemaConfig(node_types=["Person"], relation_types=[]),
        chunk_text_anchor=c1_anchor,
        source_doc_id="doc_sent",
    )
    assert len(ents) == 1
    assert ents[0].text_anchor is not None
    expected_kant = sentence_doc.index("Kant")
    assert ents[0].text_anchor.char_start == expected_kant
    assert ents[0].text_anchor.char_end == expected_kant + len("Kant")
    assert (
        sentence_doc[ents[0].text_anchor.char_start : ents[0].text_anchor.char_end]
        == "Kant"
    )

    tagged = f"<AC1>{c1.text}</AC1>"
    adu_anchors = recover_adu_text_anchors(
        c1.text,
        tagged,
        ["AC1"],
        source_doc_id="doc_sent",
        base_char_offset=c1.char_start,
    )
    assert adu_anchors["AC1"].char_start == c1.char_start
    assert adu_anchors["AC1"].char_end == c1.char_end
    assert (
        sentence_doc[adu_anchors["AC1"].char_start : adu_anchors["AC1"].char_end]
        == c1.text
    )

    # Irregular paragraph breaks and trailing spaces before newline breaks
    irregular_doc = "Para 1.  \n\n\nPara 2.\n\n\n\nPara 3."
    irr_chunks = chunk_document(
        irregular_doc,
        max_tokens=100,
        overlap_tokens=0,
        token_counter=lambda txt: max(1, len(txt.split())),
    )
    assert len(irr_chunks) == 1
    assert (
        irregular_doc[irr_chunks[0].char_start : irr_chunks[0].char_end]
        == irr_chunks[0].text
    )


def test_span_matching_mixed_case_repeated_mentions_and_ellipses() -> None:
    """Verify mixed-case repeated mentions do not collide and ASCII/Unicode ellipses match."""
    injector = DefaultMentionContextInjector()
    chunk_text = "Kant argued first. Later, kant refuted Hume."
    used: set[tuple[int, int]] = set()

    first = injector.resolve_and_inject(
        chunk_text=chunk_text,
        mention_name="Kant",
        mention_quote="Kant",
        chunk_id="c1",
        used_spans=used,
    )
    assert first is not None
    assert (first.char_start, first.char_end) == (0, 4)
    used.add((first.char_start, first.char_end))

    second = injector.resolve_and_inject(
        chunk_text=chunk_text,
        mention_name="Kant",
        mention_quote="Kant",
        chunk_id="c1",
        used_spans=used,
    )
    assert second is not None
    expected_lower = chunk_text.index("kant")
    assert (second.char_start, second.char_end) == (expected_lower, expected_lower + 4)
    assert second.matched_quote == "kant"

    assert find_text_span("Wait a…b end", "a...b") == (5, 8)
    assert find_text_span("Wait a...b end", "a…b") == (5, 10)


@pytest.mark.asyncio
async def test_phase4_entity_maturation_preserves_text_anchor(tmp_path: Path) -> None:
    """Verify Phase4EntityMaturationRunner preserves L2Entity.text_anchor after maturation."""

    class _ConstEmbedder:
        """Deterministic offline embedding stub."""

        async def aget_text_embedding_batch(
            self, texts: list[str]
        ) -> list[list[float]]:
            """Return identical unit embeddings for all envelopes."""
            return [[1.0, 0.0, 0.0, 0.0] for _ in texts]

    anchor = TextAnchor(
        source_doc_id="doc_mat",
        char_start=15,
        char_end=28,
        verbatim_quote="Immanuel Kant",
    )
    entity = L2Entity(
        id="ent_kant",
        label="Person",
        name="Immanuel Kant",
        textual_envelope="[ENT] Immanuel Kant [\\ENT] proposed critique.",
        text_anchor=anchor,
        is_mature=False,
        source_chunk_ids=["c1"],
    )
    m_art = build_entity_mention_artifact(
        entity, "c1", run_id="r_mat", phase_name="P2", method="m2"
    )
    le_art = build_linked_entity_artifact(
        entity, [m_art.artifact_id], run_id="r_mat", phase_name="P2", method="m2"
    )
    upstream = ArtifactCollection([m_art, le_art])
    p3_view = Phase3ArtifactsView.from_collection(upstream)

    cached_llm = DiskCachedStructuredLLM(
        _StubStructuredLLM([EntitySynthesisOutput(description="Synthesized Kant.")]),
        cache_dir=tmp_path / "mat_cache",
    )
    runner = Phase4EntityMaturationRunner(
        config=Phase4EntityMaturationConfig(enable_conception_stratification=False),
        llm=cached_llm,
        embedding_model=_ConstEmbedder(),
    )
    ctx = ArtifactExecutionContext(
        run_id="r_mat",
        manifest=RunManifest(run_id="r_mat"),
        pipeline_input=PipelineInput(source_paths=[]),
        previous=upstream,
    )

    matured_artifacts = await runner.run(p3_view, ctx)
    downstream_view = Phase3ArtifactsView.from_collection(
        ArtifactCollection(upstream.artifacts + matured_artifacts.artifacts)
    )
    assert len(downstream_view.entities) == 1
    assert downstream_view.entities[0].is_mature is True
    assert downstream_view.entities[0].text_anchor == anchor


@pytest.mark.asyncio
async def test_phase2_runner_stamps_distinct_per_chunk_mention_anchors(
    tmp_path: Path,
) -> None:
    """Verify Phase2Runner writes chunk-specific start_char/end_char on EntityMentionArtifacts."""
    doc_text = "Kant wrote the Critique.\n\nLater, Hume answered Kant in detail."
    c1_start = 0
    c1_text = "Kant wrote the Critique."
    c2_start = doc_text.index("Later,")
    c2_text = doc_text[c2_start:]

    chunks = [
        L1Chunk(
            id="c1",
            text=c1_text,
            source_doc_id="doc_p2",
            sequence_index=0,
            token_count=4,
            text_anchor=TextAnchor(
                source_doc_id="doc_p2",
                char_start=c1_start,
                char_end=len(c1_text),
                verbatim_quote=c1_text,
            ),
        ),
        L1Chunk(
            id="c2",
            text=c2_text,
            source_doc_id="doc_p2",
            sequence_index=1,
            token_count=6,
            text_anchor=TextAnchor(
                source_doc_id="doc_p2",
                char_start=c2_start,
                char_end=len(doc_text),
                verbatim_quote=c2_text,
            ),
        ),
    ]
    p1_view = Phase1ArtifactsView(documents=[], chunks=chunks)

    kant_out = NERExtractionOutput(
        entities=[
            ExtractedEntity(
                id="e1",
                label="Person",
                name="Kant",
                mention_quote="Kant",
                confidence=0.95,
            )
        ],
        triples=[],
    )
    extractor = LLMNERExtractor(
        llm=DiskCachedStructuredLLM(
            _StubStructuredLLM([kant_out, kant_out]),
            cache_dir=tmp_path / "p2_mentions_cache",
        ),
        max_gleanings=0,
    )
    runner = Phase2Runner(
        config=Phase2Config(batch_size=10),
        schema=SchemaConfig(node_types=["Person"], relation_types=[]),
        llm=None,
        ner_extractor=extractor,
    )
    ctx = ArtifactExecutionContext(
        run_id="r_p2_mentions",
        manifest=RunManifest(run_id="r_p2_mentions"),
        pipeline_input=PipelineInput(source_paths=[]),
    )

    artifacts = await runner.run(p1_view, ctx)
    mentions = [
        art.payload
        for art in artifacts.of_kind(ArtifactKind.ENTITY_MENTION)
        if art.payload.chunk_id in {"c1", "c2"}
    ]
    by_chunk = {m.chunk_id: m for m in mentions}
    assert set(by_chunk.keys()) == {"c1", "c2"}

    assert (by_chunk["c1"].start_char, by_chunk["c1"].end_char) == (0, 4)
    expected_c2_kant = doc_text.index("Kant", c2_start)
    assert (by_chunk["c2"].start_char, by_chunk["c2"].end_char) == (
        expected_c2_kant,
        expected_c2_kant + 4,
    )
