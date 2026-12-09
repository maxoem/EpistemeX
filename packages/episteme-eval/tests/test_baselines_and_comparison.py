"""Unit and integration tests for Tier-0/Tier-1 baselines, external ingestion, TDGBench, and commensurability."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    SearchResult,
    SubGraph,
    TextAnchor,
)
from episteme_contracts.evaluation import (
    CostLatencyProfile,
    EvaluationDomain,
    EvaluationReport,
    EvaluationSliceResult,
    MetricValue,
    ProvenanceBinding,
)
from episteme_contracts.events import LLMGenerationCompleted
from episteme_contracts.events_bus import get_event_emitter
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig
from episteme_eval import (
    ComparisonCommensurabilityError,
    DenseChunkRAGBaseline,
    EvalModelPorts,
    EvaluationComparator,
    FlatChunkOpenIEOutput,
    FlatLLMOpenIEBaseline,
    HeuristicClauseTripleFloor,
    LexicalBM25RetrievalFloor,
    RetrievalQuerySpec,
    RunSnapshotLoader,
    SinglePassAtomItem,
    SinglePassEntityItem,
    SinglePassExtractionOutput,
    SinglePassRelationItem,
    SinglePassStructuredLLMBaseline,
    SinglePassTripleItem,
    SubgraphRetrievalEvaluator,
    export_tdgbench_graph,
    ingest_external_baseline,
)
from episteme_eval.hydration import (
    SnapshotKnowledgeGraphView,
)
from episteme_pipeline.artifacts.store import InMemoryArtifactStore
from episteme_pipeline.runs.persistence import InMemoryRunManifestStore
from episteme_pipeline.runtime.ports import ModelPorts


class _StubStructuredLLM:
    """Deterministic ``StructuredLLM`` double emitting optional telemetry events."""

    def __init__(
        self,
        *,
        mode: str = "valid",
        emit_events: bool = True,
        model_name: str = "openai/gpt-4o-mini",
    ) -> None:
        self.mode = mode
        self.emit_events = emit_events
        self.model_name = model_name
        self.calls: list[str] = []
        self.received_bundles: list[Any] = []

    def fingerprint(self) -> dict[str, Any]:
        return {
            "class": "_StubStructuredLLM",
            "mode": self.mode,
            "model_name": self.model_name,
        }

    async def predict_text(
        self,
        prompt: Any,
        llm_kwargs: dict[str, Any] | None = None,
        **prompt_args: Any,
    ) -> str:
        del llm_kwargs
        prompt_str = (
            prompt.direct_template.format(**prompt_args)
            if hasattr(prompt, "direct_template") and prompt_args
            else (prompt.format(**prompt_args) if prompt_args else str(prompt))
        )
        self.calls.append(prompt_str)
        return "stub-text-response"

    async def predict_structured(
        self,
        output_cls: type[Any],
        prompt_bundle: Any,
        strategy: Any = "direct_constrained",
        fallback_behavior: Any = "retry_then_omit",
        llm_kwargs: dict[str, Any] | None = None,
        **prompt_args: Any,
    ) -> Any:
        del strategy, fallback_behavior, llm_kwargs
        self.received_bundles.append(prompt_bundle)
        if isinstance(prompt_bundle, str):
            prompt_str = (
                prompt_bundle.format(**prompt_args) if prompt_args else prompt_bundle
            )
        else:
            prompt_str = prompt_bundle.direct_template.format(**prompt_args)
        self.calls.append(prompt_str)

        if self.mode == "raise_on_second" and len(self.calls) == 2:
            raise ValueError("Simulated constrained decoding schema failure")

        if self.emit_events:
            get_event_emitter().emit(
                LLMGenerationCompleted(
                    model_name=self.model_name,
                    prompt=prompt_str,
                    output_text='{"ok": true}',
                    prompt_tokens=40,
                    completion_tokens=15,
                    total_tokens=55,
                    duration_seconds=0.01,
                    operation="structured_predict",
                    cached=(len(self.calls) % 2 == 0),
                )
            )

        if self.mode == "empty":
            return output_cls()

        if output_cls is SinglePassExtractionOutput:
            return SinglePassExtractionOutput(
                entities=[
                    SinglePassEntityItem(id="e1", name="Inertia", label="Concept"),
                    SinglePassEntityItem(id="e2", name="Force", label="Concept"),
                ],
                triples=[
                    SinglePassTripleItem(
                        subject_id="e1", predicate="IMPLIES", object_id="e2"
                    )
                ],
                atoms=[
                    SinglePassAtomItem(
                        id="a1",
                        text="Bodies preserve uniform motion unless acted upon.",
                        component_type="TheoreticalHypothesis",
                        entity_ids=["e1"],
                    ),
                    SinglePassAtomItem(
                        id="a2",
                        text="Net force produces acceleration.",
                        component_type="ObservationUnit",
                        entity_ids=["e2"],
                    ),
                ],
                relations=[
                    SinglePassRelationItem(
                        source_id="a1", target_id="a2", relation_type="SUPPORTS_ARG"
                    )
                ],
            )
        if output_cls is FlatChunkOpenIEOutput:
            return FlatChunkOpenIEOutput(
                entities=[
                    SinglePassEntityItem(id="e1", name="Acceleration", label="Concept"),
                    SinglePassEntityItem(id="e2", name="Force", label="Concept"),
                ],
                triples=[
                    SinglePassTripleItem(
                        subject_id="e1", predicate="IMPLIES", object_id="e2"
                    )
                ],
            )
        return output_cls()


@pytest.mark.asyncio
async def test_tier0_floors_lexical_bm25_and_heuristic_clause_floor(
    mock_embedding_model: Any,
) -> None:
    """Verify Tier-0 floors are deterministic, schema-driven, and honor GraphReader contracts."""
    chunks = [
        L1Chunk(
            id="c1",
            text="Classical mechanics implies conservation of momentum.",
            source_doc_id="doc1",
            sequence_index=0,
            token_count=7,
            text_anchor=TextAnchor(source_doc_id="doc1", char_start=0, char_end=53),
        ),
        L1Chunk(
            id="c2",
            text="Thermodynamics supports entropy increase in closed systems.",
            source_doc_id="doc1",
            sequence_index=1,
            token_count=7,
            text_anchor=TextAnchor(source_doc_id="doc1", char_start=54, char_end=113),
        ),
    ]
    bm25 = LexicalBM25RetrievalFloor(chunks)
    ranked = bm25.rank_chunks("entropy in thermodynamics", top_k=2)
    assert ranked[0][0].id == "c2"
    ctx = await bm25.retrieve_context("entropy in thermodynamics", max_tokens=8)
    assert ctx.token_count <= 8
    assert ctx.retriever_kind == "lexical_bm25_floor"
    bm25_res = bm25.build_result()
    assert bm25_res.tier == "tier0_floor"
    assert bm25_res.empty_prediction_rate == 0.0

    # Verify BM25ChunkGraphReader satisfies SearchResult / SubGraph & SubgraphRetrievalEvaluator
    reader = bm25.to_graph_reader()
    text_hits = reader.search_text("entropy", top_k=2)
    assert text_hits and isinstance(text_hits[0], SearchResult)
    assert text_hits[0].node_id == "c2"
    vec_hits = await reader.vector_search([1.0, 0.0], top_k=2, node_label="Chunk")
    assert vec_hits and isinstance(vec_hits[0], SearchResult)
    assert vec_hits[0].node_label == "Chunk"
    nb = await reader.get_neighborhood("c1", depth=1)
    assert isinstance(nb, SubGraph)
    assert nb.triples == []
    sub_eval = SubgraphRetrievalEvaluator(embedding_model=mock_embedding_model, top_k=2)
    bm25_ir = await sub_eval.evaluate(
        bm25_res.snapshot.retrieval,
        [
            RetrievalQuerySpec(
                query_id="q-bm25",
                query_text="Classical mechanics momentum",
                gold_spans=(
                    TextAnchor(source_doc_id="doc1", char_start=0, char_end=40),
                ),
                node_label="Chunk",
            )
        ],
    )
    assert bm25_ir.metrics[0].value > 0.0

    # Custom schema relation should be picked up dynamically with zero hardcoded regexes.
    custom_schema = SchemaConfig(
        version="custom-tier0-1.0",
        node_types=["Concept"],
        relation_types=["INHIBITS_SIGNAL"],
        argument_relation_types=[],
    )
    floor = HeuristicClauseTripleFloor(schema=custom_schema)
    c_custom = L1Chunk(
        id="c3",
        text="Alpha kinase inhibits signal beta pathway.",
        source_doc_id="doc2",
        sequence_index=0,
        token_count=6,
    )
    res = floor.extract_chunks([c_custom, chunks[0]])
    assert res.tier == "tier0_floor"
    assert res.schema_parse_failure_rate == 0.0
    assert res.empty_prediction_rate == pytest.approx(0.5)
    triples = list(res.snapshot.knowledge_graph.triples("all"))
    assert len(triples) == 1
    assert triples[0].predicate == "INHIBITS_SIGNAL"


@pytest.mark.asyncio
async def test_tier1_same_backbone_baselines_and_telemetry_and_failure_rates(
    mock_embedding_model: Any,
) -> None:
    """Verify Tier-1 baselines accept ModelPorts, capture billed/cached usage, and track failure rates."""
    docs = [
        L1Document(
            id="d1", title="Doc 1", source_path="d1.md", chapter_count=1, chunk_count=1
        ),
        L1Document(
            id="d2", title="Doc 2", source_path="d2.md", chapter_count=1, chunk_count=1
        ),
    ]
    chunks = [
        L1Chunk(
            id="c1",
            text="Inertia preserves uniform motion.",
            source_doc_id="d1",
            sequence_index=0,
            token_count=5,
            text_anchor=TextAnchor(source_doc_id="d1", char_start=0, char_end=33),
            metadata={"anchored_node_id": "gold-cheat-id"},
        ),
        L1Chunk(
            id="c2",
            text="Force induces proportional acceleration.",
            source_doc_id="d2",
            sequence_index=0,
            token_count=4,
            text_anchor=TextAnchor(source_doc_id="d2", char_start=0, char_end=40),
        ),
    ]

    # Accepts real episteme_pipeline.runtime.ports.ModelPorts cleanly without storing unused self.models
    llm = _StubStructuredLLM(mode="valid", emit_events=True)
    pipeline_ports = ModelPorts(llm=llm, embedding_model=mock_embedding_model)
    sp = SinglePassStructuredLLMBaseline(models=pipeline_ports, schema=DEFAULT_SCHEMA)
    assert "models" not in vars(sp)
    sp_res = await sp.run(chunks, documents=docs)
    assert sp_res.tier == "tier1_same_backbone"
    assert sp_res.empty_prediction_rate == 0.0
    assert sp_res.schema_parse_failure_rate == 0.0
    assert sp_res.usage_summary.billed_prompt_tokens == 40
    assert sp_res.usage_summary.cached_prompt_tokens == 40
    assert sp_res.usage_summary.cached_llm_hits == 1
    assert sp_res.usage_summary.estimated_billed_cost_usd > 0.0
    assert sp_res.cost_profile.prompt_tokens == 80
    assert len(sp_res.snapshot.theory_net.theory_net().atoms) == 4
    assert sp_res.snapshot.provenance.authoritative is True

    # Verify PromptBundleLike is preserved unstripped and curly braces in prose don't crash
    class _SlottedBundle:
        __slots__ = ("direct_template",)

        def __init__(self, template: str) -> None:
            self.direct_template = template

        def fingerprint(self) -> dict[str, str]:
            return {"template": self.direct_template}

    class _SlottedLLM:
        __slots__ = ("calls", "model_name", "received_bundles")

        def __init__(self) -> None:
            self.model_name = "openai/gpt-4o-mini"
            self.calls: list[str] = []
            self.received_bundles: list[Any] = []

        def fingerprint(self) -> dict[str, str]:
            return {"model_name": self.model_name}

        async def predict_text(self, prompt: Any, **_: Any) -> str:
            return str(prompt)

        async def predict_structured(
            self, output_cls: type[Any], prompt_bundle: Any, **prompt_args: Any
        ) -> Any:
            self.received_bundles.append(prompt_bundle)
            self.calls.append(prompt_bundle.direct_template.format(**prompt_args))
            return output_cls()

    bundle = _SlottedBundle(
        "Types={node_types}; Rels={relation_types}; Comps={component_types}; "
        "Args={argument_relation_types}; Text={passage}"
    )
    slotted_llm = _SlottedLLM()
    sp_bundle = SinglePassStructuredLLMBaseline(
        models=EvalModelPorts(llm=slotted_llm),
        schema=DEFAULT_SCHEMA,
        prompt_template=bundle,
    )
    curly_chunk = L1Chunk(
        id="c-curly",
        text="Set {x, y} satisfies {llm} notation.",
        source_doc_id="d1",
        sequence_index=0,
        token_count=6,
    )
    bundle_res = await sp_bundle.run([curly_chunk])
    assert slotted_llm.received_bundles == [bundle]
    assert "{x, y}" in slotted_llm.calls[0]
    assert bundle_res.usage_summary.billed_prompt_tokens > 0
    assert bundle_res.usage_summary.estimated_billed_cost_usd > 0.0

    # Fallback tiktoken telemetry + partial parse-failure tracking when LLM emits no events
    failing_llm = _StubStructuredLLM(mode="raise_on_second", emit_events=False)
    eval_ports = EvalModelPorts(llm=failing_llm, embedding_model=mock_embedding_model)
    flat = FlatLLMOpenIEBaseline(models=eval_ports, schema=DEFAULT_SCHEMA)
    assert "models" not in vars(flat)
    flat_res = await flat.run(chunks, documents=docs)
    assert flat_res.schema_parse_failure_rate == pytest.approx(0.5)
    assert flat_res.empty_prediction_rate == pytest.approx(0.5)
    assert flat_res.usage_summary.billed_prompt_tokens > 0
    assert flat_res.usage_summary.estimated_billed_cost_usd > 0.0
    # Chunk-local entities are never consolidated across chunks
    assert all(
        e.id.startswith("chunk_") for e in flat_res.snapshot.knowledge_graph.entities()
    )

    # DenseChunkRAGBaseline strips metadata anchor cheats and uses span containment
    rag = DenseChunkRAGBaseline(models=pipeline_ports, schema=DEFAULT_SCHEMA)
    assert "models" not in vars(rag)
    rag_res = await rag.run(chunks, documents=docs)
    assert rag_res.empty_prediction_rate == 0.0
    assert rag_res.usage_summary.billed_prompt_tokens > 0
    indexed_chunks = rag_res.snapshot.grounding.chunks()
    assert "anchored_node_id" not in indexed_chunks[0].metadata
    retriever = rag.as_context_retriever(rag_res.snapshot)
    ctx = await retriever.retrieve_context("Inertia preserves motion", max_tokens=16)
    assert ctx.token_count <= 16
    assert "c1" in ctx.retrieved_item_ids

    sub_eval = SubgraphRetrievalEvaluator(embedding_model=mock_embedding_model, top_k=5)
    ir_slice = await sub_eval.evaluate(
        rag_res.snapshot.retrieval,
        [
            RetrievalQuerySpec(
                query_id="q1",
                query_text="Inertia preserves uniform motion",
                gold_target_ids=("gold-cheat-id",),
                gold_spans=(TextAnchor(source_doc_id="d1", char_start=0, char_end=25),),
            )
        ],
    )
    # Matched via span containment parity rather than removed metadata cheat
    assert ir_slice.metrics[0].value > 0.0


def test_external_baseline_ingestion_kggen_gt2kg_and_tdgbench(tmp_path: Path) -> None:
    """Verify KGGen/GT2KG ingestion through RunSnapshotLoader and TDGBench export."""
    loader = RunSnapshotLoader(
        manifest_reader=InMemoryRunManifestStore(),
        artifact_reader=InMemoryArtifactStore(),
    )
    kggen_payload = {
        "entities": ["Isaac Newton", "Universal Gravitation", "Kepler's Laws"],
        "relations": [
            ["Isaac Newton", "supports", "Universal Gravitation"],
            ["Universal Gravitation", "implies", "Kepler's Laws"],
        ],
    }
    kggen_res = ingest_external_baseline(
        kggen_payload,
        loader=loader,
        baseline_name="KGGen",
        run_id="ext-kggen-1",
    )
    assert kggen_res.tier == "external"
    assert kggen_res.metadata["detected_format"] == "kggen"
    assert len(kggen_res.snapshot.knowledge_graph.entities()) == 3
    assert len(kggen_res.snapshot.knowledge_graph.triples("all")) == 2
    assert kggen_res.snapshot.provenance.authoritative is False

    gt2kg_path = tmp_path / "gt2kg_pred.json"
    gt2kg_path.write_text(
        json.dumps(
            {
                "predictions": [
                    {"sub": "Alpha", "rel": "PART_OF", "obj": "Beta"},
                    {"sub": "", "rel": "PART_OF", "obj": "Broken"},
                ]
            }
        ),
        encoding="utf-8",
    )
    gt2kg_res = ingest_external_baseline(
        gt2kg_path,
        loader=loader,
        baseline_name="GT2KG",
    )
    assert gt2kg_res.metadata["detected_format"] == "gt2kg"
    assert gt2kg_res.schema_parse_failure_rate == pytest.approx(0.5)
    assert len(gt2kg_res.snapshot.knowledge_graph.triples("all")) == 1

    tdg_out = tmp_path / "tdgbench.json"
    tdg = export_tdgbench_graph(kggen_res.snapshot, output_path=tdg_out)
    assert tdg_out.exists()
    assert tdg["format"] == "tdgbench_v1"
    assert tdg["num_nodes"] == 3
    assert tdg["num_edges"] == 2
    assert len(tdg["edge_index"]) == 2
    assert len(tdg["edge_index"][0]) == 2

    # Direct view export also works
    kg_view = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="n1", name="N1", label="Concept"),
            L2Entity(id="n2", name="N2", label="Concept"),
        ],
        global_triples=[
            L2Triple(
                subject_id="n1",
                predicate="CONTRADICTS",
                object_id="n2",
                confidence=0.9,
                scope="global",
            )
        ],
    )
    tdg_view = export_tdgbench_graph(kg_view, schema=DEFAULT_SCHEMA)
    assert tdg_view["edge_polarities"] == [-1]


def test_evaluation_comparator_rejects_incommensurable_domains_and_metrics() -> None:
    """Verify EvaluationComparator raises ComparisonCommensurabilityError on poset_f1 vs relation_f1."""
    comparator = EvaluationComparator()

    kg_report = EvaluationReport(
        evaluation_id="eval-kg",
        dataset_id="bench",
        provenance=ProvenanceBinding(run_id="run-kg"),
        cost_profile=CostLatencyProfile(
            prompt_tokens=100, estimated_total_cost_usd=0.01
        ),
        slices=(
            EvaluationSliceResult(
                evaluator_name="kg_eval",
                evaluator_fingerprint="fp-kg",
                domain=EvaluationDomain.KNOWLEDGE_GRAPH,
                metrics=(
                    MetricValue(
                        name="relation_f1",
                        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
                        value=0.72,
                    ),
                ),
            ),
        ),
    )
    tn_report = EvaluationReport(
        evaluation_id="eval-tn",
        dataset_id="bench",
        provenance=ProvenanceBinding(run_id="run-tn"),
        slices=(
            EvaluationSliceResult(
                evaluator_name="tn_eval",
                evaluator_fingerprint="fp-tn",
                domain=EvaluationDomain.THEORY_NET,
                metrics=(
                    MetricValue(
                        name="poset_f1",
                        domain=EvaluationDomain.THEORY_NET,
                        value=0.85,
                    ),
                ),
            ),
        ),
    )

    with pytest.raises(ComparisonCommensurabilityError):
        comparator.compare_reports(
            kg_report,
            tn_report,
            metric_pairs=[
                (
                    (EvaluationDomain.KNOWLEDGE_GRAPH, "relation_f1"),
                    (EvaluationDomain.THEORY_NET, "poset_f1"),
                )
            ],
        )

    with pytest.raises(ComparisonCommensurabilityError):
        comparator.compare_reports(kg_report, tn_report)

    # Commensurable same-domain comparison succeeds
    kg_report_2 = EvaluationReport(
        evaluation_id="eval-kg-2",
        dataset_id="bench",
        provenance=ProvenanceBinding(run_id="run-kg-2"),
        slices=(
            EvaluationSliceResult(
                evaluator_name="kg_eval",
                evaluator_fingerprint="fp-kg",
                domain=EvaluationDomain.KNOWLEDGE_GRAPH,
                metrics=(
                    MetricValue(
                        name="relation_f1",
                        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
                        value=0.84,
                    ),
                ),
            ),
        ),
    )
    cmp_res = comparator.compare_reports(kg_report, kg_report_2, axis="csls")
    assert len(cmp_res.deltas) == 1
    assert cmp_res.deltas[0].delta == pytest.approx(0.12)
    assert cmp_res.deltas[0].winner == "candidate"
