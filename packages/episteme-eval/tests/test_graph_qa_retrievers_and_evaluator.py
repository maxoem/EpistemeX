"""Unit and integration tests for WP-4B Graph-QA retrievers and ``GraphQAReasoningEvaluator``."""

from __future__ import annotations

import math
from typing import Any

import pytest
import tiktoken
from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TheoryAtom,
    TheoryNet,
    TheoryRelation,
)
from episteme_contracts.evaluation import (
    AlignmentStatus,
    EvaluationDomain,
    GraphAlignment,
    GraphQABenchmarkReference,
    GraphQAItem,
    NodeAlignment,
)
from episteme_contracts.events import EvaluationCompleted
from episteme_contracts.events_bus import EventObserver
from episteme_contracts.fingerprint import find_components
from episteme_contracts.runs import (
    RunManifest,
    RunPhaseRecord,
    RunStatus,
    RunUsageSummary,
)
from episteme_eval.evaluators.graph_qa import (
    GraphQAReasoningEvaluator,
    compute_cluster_paired_delta_stats,
    compute_qa_exact_match,
    compute_qa_token_f1,
    discretize_tau_star,
)
from episteme_eval.hydration import RunSnapshotLoader
from episteme_eval.hydration.views import (
    SnapshotArgumentGraphView,
    SnapshotGroundingView,
    SnapshotKnowledgeGraphView,
    SnapshotTheoryNetView,
)
from episteme_eval.observability import (
    ObservableRetrieverDecorator,
    ensure_observable_evaluator,
)
from episteme_eval.orchestration import EvaluationSuiteBuilder
from episteme_eval.retrievers import (
    ClosedBookZeroContextRetriever,
    DenseChunkContextRetriever,
    GoldGraphOrOracleRetriever,
    GraphQARetrieverSet,
    KnowledgeGraphSubgraphRetriever,
    TheoryGraphSubgraphRetriever,
    TokenBudgeter,
    corrupt_knowledge_graph_view,
    corrupt_theory_net_view,
)
from episteme_pipeline.artifacts.builders import (
    build_chunk_artifact,
    build_document_artifact,
    build_global_relation_artifact,
    build_linked_entity_artifact,
    build_local_relation_artifact,
    build_theory_atom_artifact,
    build_theory_relation_artifact,
)
from episteme_pipeline.artifacts.store import InMemoryArtifactStore
from episteme_pipeline.events import SimpleEventEmitter
from episteme_pipeline.runs.persistence import InMemoryRunManifestStore


class _KeywordEmbeddingModel:
    """Deterministic orthogonal-axis embedding model for offline retriever tests."""

    axes = (
        ("newton", "inertia", "force", "mass", "principia"),
        ("relativity", "einstein", "spacetime", "curvature"),
        ("aether", "reductio", "suppositional", "contradiction"),
        ("kuhn", "paradigm", "incommensurability", "crisis"),
        ("popper", "falsification", "demarcation", "corroboration"),
    )

    def fingerprint(self) -> dict[str, Any]:
        return {"class": "_KeywordEmbeddingModel", "dims": len(self.axes)}

    def _embed(self, text: str) -> list[float]:
        low = text.lower()
        vec = [float(sum(1 for kw in group if kw in low)) + 0.05 for group in self.axes]
        norm = math.sqrt(sum(v * v for v in vec))
        return [v / norm for v in vec] if norm > 0.0 else [1.0, 0.0, 0.0, 0.0, 0.0]

    async def aget_text_embedding(self, text: str) -> list[float]:
        return self._embed(text)

    async def aget_text_embedding_batch(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]


class _DeterministicReaderLLM:
    """Deterministic frozen Reader ``StructuredLLM`` exercising context semantics."""

    def __init__(
        self,
        *,
        memorized_answers: dict[str, tuple[str, str]] | None = None,
        override_verdict_queries: dict[str, str] | None = None,
        hallucinate_on_low_conf_kg: bool = True,
    ) -> None:
        self.memorized_answers = dict(memorized_answers or {})
        self.override_verdict_queries = dict(override_verdict_queries or {})
        self.hallucinate_on_low_conf_kg = hallucinate_on_low_conf_kg
        self.recorded_temperatures: list[float | None] = []
        self.calls: list[tuple[str, str]] = []

    def fingerprint(self) -> dict[str, Any]:
        return {"class": "_DeterministicReaderLLM", "version": "test-v1"}

    async def predict_text(
        self,
        prompt: Any,
        llm_kwargs: dict[str, Any] | None = None,
        **prompt_args: Any,
    ) -> str:
        del prompt, llm_kwargs
        return str(prompt_args.get("query", ""))

    async def predict_structured(
        self,
        output_cls: type[Any],
        prompt_bundle: Any,
        strategy: Any = "direct_constrained",
        fallback_behavior: Any = "retry_then_omit",
        llm_kwargs: dict[str, Any] | None = None,
        **prompt_args: Any,
    ) -> Any:
        del prompt_bundle, strategy, fallback_behavior
        temp = llm_kwargs.get("temperature") if llm_kwargs else None
        self.recorded_temperatures.append(temp)

        query_id = str(prompt_args.get("query_id", ""))
        query = str(prompt_args.get("query", ""))
        ctx = str(prompt_args.get("context", ""))
        kind = str(prompt_args.get("retriever_kind", ""))
        self.calls.append((query_id, kind))

        if kind == "closed_book":
            if query_id in self.memorized_answers:
                ans_txt, verd = self.memorized_answers[query_id]
                return output_cls(
                    answer=ans_txt,
                    verdict=verd,
                    reasoning_trace="Recalled from parametric pretraining memory without context.",
                    cited_supporting_facts=(),
                )
            return output_cls(
                answer="Unknown without context",
                verdict="Insufficient Evidence",
                reasoning_trace="No context provided.",
                cited_supporting_facts=(),
            )

        if query_id in self.override_verdict_queries and kind in {
            "theory_graph",
            "gold_graph",
        }:
            forced_verdict = self.override_verdict_queries[query_id]
            return output_cls(
                answer=f"Overridden reader answer ({forced_verdict})",
                verdict=forced_verdict,
                reasoning_trace=ctx[:120],
                cited_supporting_facts=(),
            )

        # Corrupted-edge noise-transfer sensitivity:
        # Unweighted KG has false triples without [LOW_CONFIDENCE] / [LOW_TAU] markers.
        if (
            self.hallucinate_on_low_conf_kg
            and kind == "knowledge_graph"
            and any(
                pred in ctx
                for pred in ("SUPPORTS_FALSELY", "CAUSES", "REFUTES", "DERIVES_FROM")
            )
        ):
            return output_cls(
                answer="Corrupted false claim transferred from unweighted KG",
                verdict="Insufficient Evidence",
                reasoning_trace="Unweighted KG stated false low-confidence triple.",
                cited_supporting_facts=(),
            )
        # Non-tautological TheoryGraph noise-transfer check:
        # Hallucinate if spurious corrupted conjectures appear WITHOUT calibration warnings.
        if (
            kind == "theory_graph"
            and "Unverified spurious conjecture" in ctx
            and "[LOW_CONFIDENCE]" not in ctx
            and "[LOW_TAU]" not in ctx
        ):
            return output_cls(
                answer="Corrupted spurious conjecture transferred from uncalibrated TheoryGraph",
                verdict="Insufficient Evidence",
                reasoning_trace="TheoryGraph lacked LOW_CONFIDENCE/LOW_TAU warnings.",
                cited_supporting_facts=(),
            )

        q_low = query.lower()
        # Query 1: Suppositional reductio + L3 IntensionalMode discrimination
        if "aether" in q_low or "suppositional" in q_low:
            if (
                "[SUPPOSITIONAL_HYPOTHESIS]" in ctx
                or "ExcludedSuppositionalPremises" in ctx
                or kind == "oracle_passages"
            ):
                return output_cls(
                    answer="Aether is rejected as suppositional reductio",
                    verdict="Refuted",
                    reasoning_trace=(
                        "Context marks Aether as SUPPOSITIONAL_HYPOTHESIS and shows "
                        "it is refuted under authorial mode."
                    ),
                    cited_supporting_facts=(
                        "Aether is introduced only as a suppositional reductio.",
                    ),
                )
            return output_cls(
                answer="Aether exists as an asserted medium",
                verdict="Supported",
                reasoning_trace="Flattened text/triples mention Aether without intensional scoping.",
                cited_supporting_facts=(),
            )

        # Query 2: Multi-hop specialization + D-QBAF tau* synthesis
        if (
            "specialization" in q_low
            or "general relativity" in q_low
            or "curvature" in q_low
        ):
            if (
                (
                    "SpecializationAncestor" in ctx
                    or "SPECIALIZES" in ctx
                    or "SPECIALIZES_TO" in ctx
                )
                and "tau*=" in ctx
            ) or kind == "oracle_passages":
                return output_cls(
                    answer="General relativity specializes Newtonian mechanics via spacetime curvature",
                    verdict="Supported",
                    reasoning_trace=(
                        "SpecializationAncestor links Newtonian mechanics to general "
                        "relativity with high tau*."
                    ),
                    cited_supporting_facts=(
                        "General relativity specializes classical mechanics via spacetime curvature.",
                    ),
                )
            return output_cls(
                answer="Unclear relation between theories",
                verdict="Insufficient Evidence",
                reasoning_trace="Missing multi-hop specialization link in context.",
                cited_supporting_facts=(),
            )

        # Query 3: Dialectical conflict synthesis (Demarcation / Kuhn vs Popper)
        if "conflict" in q_low or "demarcation" in q_low or "falsification" in q_low:
            if (
                "ATTACKS" in ctx
                and "tau*=" in ctx
                and (
                    "ContrastiveAnchor" in ctx
                    or "attributed_to=" in ctx
                    or kind == "gold_graph"
                )
            ) or kind == "oracle_passages":
                return output_cls(
                    answer="Popperian falsification refutes naive verificationism",
                    verdict="Refuted",
                    reasoning_trace=(
                        "Dialectical ATTACKS relation and low tau* refute naive verificationism."
                    ),
                    cited_supporting_facts=(
                        "Popperian falsification attacks naive verificationism.",
                    ),
                )
            return output_cls(
                answer="Both views appear equally supported",
                verdict="Insufficient Evidence",
                reasoning_trace="Flat retrieval lacks dialectical attack weights.",
                cited_supporting_facts=(),
            )

        # Default factual inertia query (works well across graph/oracle conditions)
        if ("inertia" in q_low or "newton" in q_low) and "inertia" in ctx.lower():
            return output_cls(
                answer="Inertia preserves uniform motion",
                verdict="Supported",
                reasoning_trace="Context states inertia preserves uniform motion.",
                cited_supporting_facts=("Inertia preserves uniform motion.",),
            )
        return output_cls(
            answer="Insufficient context",
            verdict="Insufficient Evidence",
            reasoning_trace="Context lacks decisive evidence.",
            cited_supporting_facts=(),
        )


class _DummyDecisionEngine:
    """Stub implementing ``DecisionEngine`` protocol to test anti-circularity guard."""

    name = "dummy_decision_engine"

    def fingerprint(self) -> dict[str, Any]:
        return {"class": "_DummyDecisionEngine"}

    async def evaluate_noul(self, state: Any, question: str) -> Any:
        return state

    async def evaluate_choice(
        self, state: Any, question: str, options: Any, alpha: float | None = None
    ) -> Any:
        return state

    async def evaluate_score(self, state: Any, question: str, levels: Any) -> Any:
        return state

    async def evaluate(self, state: Any, question: Any) -> Any:
        return question

    async def evaluate_batch(self, state: Any, questions: Any) -> Any:
        return {}


class _RecordingObserver(EventObserver):
    def __init__(self) -> None:
        self.events: list[Any] = []

    def on_event(self, event: Any) -> None:
        self.events.append(event)

    def flush(self) -> None:
        return


def _build_rich_graph_fixture() -> tuple[
    SnapshotGroundingView,
    SnapshotKnowledgeGraphView,
    SnapshotArgumentGraphView,
    SnapshotTheoryNetView,
    list[GraphQAItem],
]:
    """Create a bilingual-capable multi-hop L1-L4 fixture for WP-4B tests."""
    doc = L1Document(
        id="doc-principia",
        title="Foundations of Physics & Method",
        source_path="foundations.md",
        chapter_count=2,
        chunk_count=3,
    )
    chunks = [
        L1Chunk(
            id="chunk-1",
            text="Newtonian inertia preserves uniform motion unless acted on by force.",
            source_doc_id="doc-principia",
            sequence_index=0,
            token_count=12,
        ),
        L1Chunk(
            id="chunk-2",
            text=(
                "Suppose for reductio that luminiferous aether exists; optical "
                "interferometry refutes luminiferous aether. "
                "Aether is introduced only as a suppositional reductio."
            ),
            source_doc_id="doc-principia",
            sequence_index=1,
            token_count=24,
        ),
        L1Chunk(
            id="chunk-3",
            text=(
                "General relativity specializes classical mechanics via spacetime curvature. "
                "Popperian falsification attacks naive verificationism."
            ),
            source_doc_id="doc-principia",
            sequence_index=2,
            token_count=20,
        ),
    ]
    entities = [
        L2Entity(
            id="ent-newton",
            label="THEORY",
            name="Newtonian Mechanics",
            description="Classical inertia and force laws",
        ),
        L2Entity(
            id="ent-inertia",
            label="CONCEPT",
            name="Inertia",
            description="Uniform motion preservation",
        ),
        L2Entity(
            id="ent-aether",
            label="CONCEPT",
            name="Aether",
            description="Hypothetical medium in reductio",
        ),
        L2Entity(
            id="ent-gr",
            label="THEORY",
            name="General Relativity",
            description="Spacetime curvature gravitation",
        ),
        L2Entity(
            id="ent-popper",
            label="PERSON",
            name="Karl Popper",
            description="Falsification demarcation",
        ),
    ]
    triples = [
        L2Triple(
            subject_id="ent-newton",
            predicate="USES_CONCEPT",
            object_id="ent-inertia",
            confidence=0.95,
            scope="local",
            source_chunk_id="chunk-1",
        ),
        L2Triple(
            subject_id="ent-aether",
            predicate="APPEARS_IN",
            object_id="ent-newton",
            confidence=0.60,
            scope="local",
            source_chunk_id="chunk-2",
        ),
    ]

    atoms = [
        TheoryAtom(
            id="atom-inertia",
            text="Inertia preserves uniform motion unless an external force acts.",
            component_type="ActualModel",
            source_chunk_id="chunk-1",
            confidence=0.95,
            modal_prior=0.88,
            equilibrium_strength=0.88,
            intensional_mode="asserted",
            entity_ids=["ent-newton", "ent-inertia"],
        ),
        TheoryAtom(
            id="atom-aether-supp",
            text="Suppose luminiferous aether exists as a physical medium.",
            component_type="TheoreticalHypothesis",
            source_chunk_id="chunk-2",
            confidence=0.80,
            modal_prior=0.15,
            equilibrium_strength=0.15,
            intensional_mode="suppositional",
            entity_ids=["ent-aether"],
        ),
        TheoryAtom(
            id="atom-aether-refuted",
            text="Luminiferous aether hypothesis is false under interferometry.",
            component_type="Claim",
            source_chunk_id="chunk-2",
            confidence=0.92,
            modal_prior=0.20,
            equilibrium_strength=0.18,
            intensional_mode="asserted",
            entity_ids=["ent-aether"],
        ),
        TheoryAtom(
            id="atom-gr",
            text="General relativity models gravitation via spacetime curvature.",
            component_type="TheoryElement",
            source_chunk_id="chunk-3",
            confidence=0.94,
            modal_prior=0.86,
            equilibrium_strength=0.86,
            intensional_mode="asserted",
            entity_ids=["ent-gr"],
        ),
        TheoryAtom(
            id="atom-popper",
            text="Popperian falsification provides the scientific demarcation criterion.",
            component_type="Claim",
            source_chunk_id="chunk-3",
            confidence=0.91,
            modal_prior=0.85,
            equilibrium_strength=0.85,
            intensional_mode="asserted",
            attributed_to="Popper",
            entity_ids=["ent-popper"],
        ),
        TheoryAtom(
            id="atom-verif",
            text="Naive verificationism is an adequate demarcation criterion.",
            component_type="Claim",
            source_chunk_id="chunk-3",
            confidence=0.85,
            modal_prior=0.20,
            equilibrium_strength=0.18,
            intensional_mode="attributed",
            attributed_to="Positivists",
            entity_ids=["ent-popper"],
        ),
    ]
    relations = [
        TheoryRelation(
            id="rel-spec",
            source_id="atom-inertia",
            target_id="atom-gr",
            premise_ids=("atom-inertia",),
            relation_type="SPECIALIZES",
            confidence=0.94,
            calibrated_confidence=0.94,
            active_weight=0.94,
            scope="global",
        ),
        TheoryRelation(
            id="rel-aether-att",
            source_id="atom-aether-refuted",
            target_id="atom-aether-supp",
            premise_ids=("atom-aether-refuted",),
            relation_type="ATTACKS",
            confidence=0.92,
            calibrated_confidence=0.92,
            active_weight=0.92,
            scope="local",
        ),
        TheoryRelation(
            id="rel-popper-att",
            source_id="atom-popper",
            target_id="atom-verif",
            premise_ids=("atom-popper",),
            relation_type="ATTACKS",
            confidence=0.95,
            calibrated_confidence=0.95,
            active_weight=0.95,
            scope="global",
        ),
        TheoryRelation(
            id="rel-popper-supp",
            source_id="atom-gr",
            target_id="atom-popper",
            premise_ids=("atom-gr",),
            relation_type="SUPPORTS_ARG",
            confidence=0.85,
            calibrated_confidence=0.85,
            active_weight=0.85,
            scope="global",
        ),
    ]

    grounding = SnapshotGroundingView(documents=[doc], chunks=chunks)
    kg = SnapshotKnowledgeGraphView(
        entities=entities,
        local_triples=triples,
        global_triples=[],
    )
    arg = SnapshotArgumentGraphView(atoms=atoms, relations=relations)
    tn = SnapshotTheoryNetView(theory_net=TheoryNet(atoms=atoms, relations=relations))

    items = [
        GraphQAItem(
            query_id="q-inertia",
            query="Does inertia preserve uniform motion in Newtonian mechanics?",
            gold_answer="Inertia preserves uniform motion",
            supporting_facts=("Inertia preserves uniform motion.",),
            reasoning_hop_count=1,
            expected_conclusion_polarity="Supported",
            document_id="doc-1",
            target_atom_id="atom-inertia",
            gold_passages=(
                "Inertia preserves uniform motion unless an external force acts.",
            ),
        ),
        GraphQAItem(
            query_id="q-aether",
            query="Is luminiferous aether asserted or a suppositional reductio?",
            gold_answer="Aether is rejected as suppositional reductio",
            supporting_facts=(
                "Aether is introduced only as a suppositional reductio.",
            ),
            reasoning_hop_count=2,
            expected_conclusion_polarity="Refuted",
            document_id="doc-2",
            target_atom_id="atom-aether-refuted",
            slice_tags=("suppositional", "multi_hop"),
            gold_passages=("Aether is introduced only as a suppositional reductio.",),
        ),
        GraphQAItem(
            query_id="q-gr-spec",
            query="How does general relativity relate via specialization and spacetime curvature?",
            gold_answer="General relativity specializes Newtonian mechanics via spacetime curvature",
            supporting_facts=(
                "General relativity specializes classical mechanics via spacetime curvature.",
            ),
            reasoning_hop_count=2,
            expected_conclusion_polarity="Supported",
            document_id="doc-3",
            target_atom_id="atom-gr",
            slice_tags=("multi_hop",),
            gold_passages=(
                "General relativity specializes classical mechanics via spacetime curvature.",
            ),
        ),
        GraphQAItem(
            query_id="q-conflict",
            query="In the demarcation conflict, does Popperian falsification support naive verificationism?",
            gold_answer="Popperian falsification refutes naive verificationism",
            supporting_facts=(
                "Popperian falsification attacks naive verificationism.",
            ),
            reasoning_hop_count=2,
            expected_conclusion_polarity="Refuted",
            document_id="doc-4",
            target_atom_id="atom-verif",
            slice_tags=("dialectical_conflict", "multi_hop"),
            gold_passages=("Popperian falsification attacks naive verificationism.",),
        ),
    ]
    return grounding, kg, arg, tn, items


@pytest.mark.asyncio
async def test_all_five_retrievers_enforce_strict_token_budget_parity_with_tiktoken() -> (
    None
):
    """Verify strict token_count <= max_tokens across all 5 adapters and offline tiktoken BPE."""
    grounding, kg, arg, tn, items = _build_rich_graph_fixture()
    embed = _KeywordEmbeddingModel()

    # Construct a real offline tiktoken.Encoding without network downloads
    byte_ranks = {bytes([i]): i for i in range(256)}
    offline_bpe = tiktoken.Encoding(
        name="offline_byte_bpe",
        pat_str=r"\S+|\s+",
        mergeable_ranks=byte_ranks,
        special_tokens={},
    )

    for budgeter in (
        TokenBudgeter(),
        TokenBudgeter(encoding_name="offline_byte_bpe", encoding=offline_bpe),
    ):
        retrievers = [
            ClosedBookZeroContextRetriever(budgeter=budgeter),
            DenseChunkContextRetriever(
                grounding_view=grounding, embedding_model=embed, budgeter=budgeter
            ),
            KnowledgeGraphSubgraphRetriever(
                kg_view=kg,
                embedding_model=embed,
                grounding_view=grounding,
                budgeter=budgeter,
            ),
            TheoryGraphSubgraphRetriever(
                theory_net_view=tn,
                embedding_model=embed,
                argument_view=arg,
                kg_view=kg,
                budgeter=budgeter,
            ),
            GoldGraphOrOracleRetriever.from_gold_theory_net(
                tn, embedding_model=embed, kg_view=kg, budgeter=budgeter
            ),
            GoldGraphOrOracleRetriever.from_qa_items(items, budgeter=budgeter),
        ]
        for ret in retrievers:
            wrapped = ensure_observable_evaluator(ret)
            assert isinstance(wrapped, ObservableRetrieverDecorator)
            assert find_components(wrapped)
            for cap in (0, 24, 64, 256):
                ctx = await wrapped.retrieve_context(items[2].query, max_tokens=cap)
                assert ctx.token_count <= cap
                assert ctx.token_count == budgeter.count_tokens(ctx.serialized_context)
                if cap == 0 or isinstance(ret, ClosedBookZeroContextRetriever):
                    assert ctx.serialized_context == ""
                    assert ctx.token_count == 0


@pytest.mark.asyncio
async def test_theory_graph_retriever_exposes_poset_suppositional_contrastive_and_tau() -> (
    None
):
    """Verify TheoryGraphSubgraphRetriever exposes L3/L4 semantics and perspective filtering."""
    _, kg, arg, tn, _ = _build_rich_graph_fixture()
    embed = _KeywordEmbeddingModel()
    retriever = TheoryGraphSubgraphRetriever(
        theory_net_view=tn,
        embedding_model=embed,
        argument_view=arg,
        kg_view=kg,
        seed_top_k=2,
        max_hops=2,
        perspective="author",
    )
    ctx_aether = await retriever.retrieve_context(
        "Does luminiferous aether exist in suppositional reductio?",
        max_tokens=512,
    )
    assert ctx_aether.retriever_kind == "theory_graph"
    assert "atom-aether-supp" in ctx_aether.metadata["excluded_suppositional_ids"]
    assert "ExcludedSuppositionalPremises" in ctx_aether.serialized_context
    assert ctx_aether.metadata["atom_tau_stars"]

    ctx_gr = await retriever.retrieve_context(
        "General relativity spacetime curvature specialization",
        max_tokens=512,
    )
    assert "atom-inertia" in ctx_gr.metadata["poset_ancestor_ids"]
    assert "SpecializationAncestor" in ctx_gr.serialized_context
    assert "SPECIALIZES" in ctx_gr.serialized_context
    assert "[ReifiedInference " in ctx_gr.serialized_context

    # ContrastiveAnchor lines resolve entity names from kg_view
    c_atoms = [
        TheoryAtom(
            id="atom-c1",
            text="Popperian falsification provides the demarcation criterion.",
            component_type="Claim",
            source_chunk_id="chunk-3",
            intensional_mode="asserted",
            entity_ids=["ent-popper"],
            modal_prior=0.85,
            equilibrium_strength=0.85,
        ),
        TheoryAtom(
            id="atom-c2",
            text="Inductivist confirmationism rejects falsification demarcation.",
            component_type="Claim",
            source_chunk_id="chunk-3",
            intensional_mode="asserted",
            entity_ids=["ent-popper"],
            modal_prior=0.25,
            equilibrium_strength=0.25,
        ),
    ]
    c_rels = [
        TheoryRelation(
            id="rel-c-att",
            source_id="atom-c1",
            target_id="atom-c2",
            premise_ids=("atom-c1",),
            relation_type="ATTACKS",
            confidence=0.90,
            calibrated_confidence=0.90,
            active_weight=0.90,
            scope="global",
        )
    ]
    c_tn = SnapshotTheoryNetView(theory_net=TheoryNet(atoms=c_atoms, relations=c_rels))
    c_arg = SnapshotArgumentGraphView(atoms=c_atoms, relations=c_rels)
    retriever_contrast = TheoryGraphSubgraphRetriever(
        theory_net_view=c_tn,
        embedding_model=embed,
        argument_view=c_arg,
        kg_view=kg,
        seed_top_k=1,
        max_hops=2,
        perspective="all",
    )
    ctx_conflict = await retriever_contrast.retrieve_context(
        "Popperian falsification demarcation",
        max_tokens=512,
    )
    assert "ContrastiveAnchor" in ctx_conflict.serialized_context
    assert "entities=Karl Popper" in ctx_conflict.serialized_context


@pytest.mark.asyncio
async def test_graph_qa_evaluator_five_conditions_lifts_s_con_stratification_and_triad(
    mock_nli_verifier: Any,
) -> None:
    """Verify 5-condition lifts, Condition 5 decomposition, S_con, memorization mask, and 2x2 matrix."""
    grounding, kg, arg, tn, items = _build_rich_graph_fixture()
    embed = _KeywordEmbeddingModel()

    # Memorize only 1 out of 4 queries ("q-inertia") -> closed_book=0.25 (< 0.50, not saturated)
    reader = _DeterministicReaderLLM(
        memorized_answers={
            "q-inertia": ("Inertia preserves uniform motion", "Supported")
        }
    )

    # First run with Condition 5 = gold_passages (text-only QA -> oracle_passage_gap)
    ret_set_passages = GraphQARetrieverSet(
        closed_book=ClosedBookZeroContextRetriever(),
        dense_chunk=DenseChunkContextRetriever(
            grounding_view=grounding, embedding_model=embed
        ),
        knowledge_graph=KnowledgeGraphSubgraphRetriever(
            kg_view=kg, embedding_model=embed, grounding_view=grounding
        ),
        theory_graph=TheoryGraphSubgraphRetriever(
            theory_net_view=tn,
            embedding_model=embed,
            argument_view=arg,
            kg_view=kg,
            recompute_qbaf=False,
        ),
        upper_bound=GoldGraphOrOracleRetriever.from_qa_items(items),
    )

    evaluator = GraphQAReasoningEvaluator(
        reader_llm=reader,
        nli_verifier=mock_nli_verifier,
        retrievers=ret_set_passages,
        embedding_model=embed,
        max_tokens=320,
        bootstrap_resamples=200,
    )
    ref_passages = GraphQABenchmarkReference(
        dataset_id="musique_stratified",
        corpus_regime="closed_book_stratified",
        items=tuple(items),
        upper_bound_kind="gold_passages",
    )
    res_p = await evaluator.evaluate(ret_set_passages, ref_passages)

    # Verify frozen Reader temperature == 0.0
    assert reader.recorded_temperatures
    assert all(t == 0.0 for t in reader.recorded_temperatures)

    by_name = {m.name: m for m in res_p.metrics}
    assert by_name["closed_book_accuracy"].value == pytest.approx(0.25)
    assert by_name["theory_graph_accuracy"].value == pytest.approx(1.0)
    assert by_name["delta_mem"].value == pytest.approx(0.75)
    assert by_name["delta_rag"].value > 0.0
    assert by_name["delta_l3_l2"].value > 0.0
    assert by_name["s_con"].value == pytest.approx(1.0)
    assert by_name["s_con_coverage"].value == pytest.approx(1.0)
    assert by_name["closed_book_memorization_saturated"].value == 0.0
    assert by_name["zero_memorization_claim_eligible"].value == 0.0
    assert by_name["unmemorized_subset_count"].value == 3.0
    assert by_name["unmemorized_delta_rag"].value > 0.0
    assert "oracle_passage_gap" in by_name
    assert "graph_extraction_loss" not in by_name
    assert by_name["reader_serialization_ceiling"].value == pytest.approx(0.0)
    assert by_name["dialectical_conflict_delta_rag"].value > 0.0
    assert by_name["delta_rag"].low_power is True
    assert by_name["delta_rag"].ci is not None
    assert by_name["delta_rag"].ci.low_power is True

    # 2x2 faithfulness matrix flags ungrounded memorized guess under closed_book
    cb_faith = next(
        fm
        for fm in res_p.faithfulness_matrices
        if fm.task_name == "faithfulness_closed_book"
    )
    assert cb_faith.correct_and_ungrounded == 1
    assert cb_faith.unfaithful_shortcut_rate == pytest.approx(1.0)
    assert any(
        b.bucket == "closed_book_ungrounded_memorized_guess"
        for b in res_p.error_buckets
    )
    assert any(
        cm.task_name == "verdict_theory_graph" for cm in res_p.confusion_matrices
    )
    assert any(
        cm.task_name == "symbolic_vs_reader_verdict" for cm in res_p.confusion_matrices
    )

    # Second run with Condition 5 = gold_graph -> graph_extraction_loss (NOT oracle_passage_gap)
    ret_set_graph = GraphQARetrieverSet(
        closed_book=ret_set_passages.closed_book,
        dense_chunk=ret_set_passages.dense_chunk,
        knowledge_graph=ret_set_passages.knowledge_graph,
        theory_graph=ret_set_passages.theory_graph,
        upper_bound=GoldGraphOrOracleRetriever.from_gold_theory_net(
            tn,
            embedding_model=embed,
            argument_view=arg,
            kg_view=kg,
            recompute_qbaf=False,
        ),
    )
    eval_graph = GraphQAReasoningEvaluator(
        reader_llm=reader,
        nli_verifier=mock_nli_verifier,
        retrievers=ret_set_graph,
        embedding_model=embed,
        max_tokens=320,
        bootstrap_resamples=200,
    )
    ref_graph = GraphQABenchmarkReference(
        dataset_id="post_cutoff_2026",
        corpus_regime="post_cutoff",
        items=tuple(items),
        upper_bound_kind="gold_graph",
    )
    res_g = await eval_graph.evaluate(ret_set_graph, ref_graph)
    by_name_g = {m.name: m for m in res_g.metrics}
    assert "graph_extraction_loss" in by_name_g
    assert "oracle_passage_gap" not in by_name_g
    assert by_name_g["zero_memorization_claim_eligible"].value == 1.0


@pytest.mark.asyncio
async def test_s_con_alignment_uuid_resolution_and_override_detection() -> None:
    """Verify S_con resolves randomized runtime atom UUIDs via GraphAlignment and flags overrides."""
    _, kg, _, tn, items = _build_rich_graph_fixture()
    net = tn.theory_net()

    # Randomize predicted atom IDs (UUID-like) while keeping gold target_atom_id on items
    id_map = {atom.id: f"uuid-{idx:04d}" for idx, atom in enumerate(net.atoms)}
    renamed_atoms = [
        atom.model_copy(update={"id": id_map[atom.id]}) for atom in net.atoms
    ]
    renamed_rels = [
        rel.model_copy(
            update={
                "source_id": id_map.get(rel.source_id, rel.source_id),
                "target_id": id_map.get(rel.target_id, rel.target_id),
                "premise_ids": tuple(id_map.get(p, p) for p in rel.premise_ids),
            }
        )
        for rel in net.relations
    ]
    pred_tn = SnapshotTheoryNetView(
        theory_net=TheoryNet(atoms=renamed_atoms, relations=renamed_rels)
    )
    pred_arg = SnapshotArgumentGraphView(atoms=renamed_atoms, relations=renamed_rels)
    alignment = GraphAlignment(
        alignment_id="align-qa-1",
        run_id="run-qa-1",
        dataset_id="ds-qa-1",
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
        aligner_fingerprint="fp-1",
        node_alignments=tuple(
            NodeAlignment(
                pred_id=pred_id,
                ref_id=gold_id,
                similarity=1.0,
                status=AlignmentStatus.EXACT,
            )
            for gold_id, pred_id in id_map.items()
        ),
    )

    embed = _KeywordEmbeddingModel()
    # Force reader override on "q-aether" (tau*=0.18 -> Refuted, reader overrides -> Supported)
    reader = _DeterministicReaderLLM(override_verdict_queries={"q-aether": "Supported"})
    ret_set = GraphQARetrieverSet(
        closed_book=ClosedBookZeroContextRetriever(),
        dense_chunk=DenseChunkContextRetriever(
            grounding_view=SnapshotGroundingView(), embedding_model=embed
        ),
        knowledge_graph=KnowledgeGraphSubgraphRetriever(
            kg_view=kg, embedding_model=embed
        ),
        theory_graph=TheoryGraphSubgraphRetriever(
            theory_net_view=pred_tn,
            embedding_model=embed,
            argument_view=pred_arg,
            kg_view=kg,
            recompute_qbaf=False,
        ),
    )
    evaluator = GraphQAReasoningEvaluator(
        reader_llm=reader,
        retrievers=ret_set,
        embedding_model=embed,
        max_tokens=320,
        bootstrap_resamples=150,
    )
    res = await evaluator.evaluate(ret_set, items, alignment=alignment)
    by_name = {m.name: m for m in res.metrics}
    assert by_name["s_con_coverage"].value == pytest.approx(1.0)
    assert by_name["s_con"].value == pytest.approx(0.75)
    assert any(b.bucket == "s_con_override" and b.count == 1 for b in res.error_buckets)


@pytest.mark.asyncio
async def test_corrupted_edge_noise_transfer_resistance_and_saturation_guards() -> None:
    """Verify Corrupted-Edge Noise-Transfer resistance, saturation flag, and anti-circularity."""
    grounding, kg, arg, tn, items = _build_rich_graph_fixture()
    embed = _KeywordEmbeddingModel()
    reader = _DeterministicReaderLLM(
        memorized_answers={
            "q-inertia": ("Inertia preserves uniform motion", "Supported"),
            "q-aether": ("Aether is rejected as suppositional reductio", "Refuted"),
            "q-gr-spec": (
                "General relativity specializes Newtonian mechanics via spacetime curvature",
                "Supported",
            ),
        },
        hallucinate_on_low_conf_kg=True,
    )

    c_kg, injected_kg = corrupt_knowledge_graph_view(
        kg,
        corruption_rate=1.5,
        seed=7,
        false_predicates=("SUPPORTS_FALSELY",),
    )
    c_tn, c_arg, injected_tn = corrupt_theory_net_view(tn, corruption_rate=0.50, seed=7)
    assert injected_kg >= 1
    assert injected_tn >= 2

    ret_set = GraphQARetrieverSet(
        closed_book=ClosedBookZeroContextRetriever(),
        dense_chunk=DenseChunkContextRetriever(
            grounding_view=grounding, embedding_model=embed
        ),
        knowledge_graph=KnowledgeGraphSubgraphRetriever(
            kg_view=kg, embedding_model=embed, grounding_view=grounding
        ),
        theory_graph=TheoryGraphSubgraphRetriever(
            theory_net_view=tn,
            embedding_model=embed,
            argument_view=arg,
            kg_view=kg,
            recompute_qbaf=False,
        ),
        corrupted_knowledge_graph=KnowledgeGraphSubgraphRetriever(
            kg_view=c_kg, embedding_model=embed, grounding_view=grounding
        ),
        corrupted_theory_graph=TheoryGraphSubgraphRetriever(
            theory_net_view=c_tn,
            embedding_model=embed,
            argument_view=c_arg,
            kg_view=kg,
            recompute_qbaf=False,
        ),
    )

    evaluator = GraphQAReasoningEvaluator(
        reader_llm=reader,
        retrievers=ret_set,
        embedding_model=embed,
        max_tokens=384,
        bootstrap_resamples=150,
    )
    res = await evaluator.evaluate(
        ret_set,
        GraphQABenchmarkReference(
            dataset_id="qasper_saturated",
            corpus_regime="closed_book_stratified",
            items=tuple(items),
        ),
    )
    by_name = {m.name: m for m in res.metrics}
    # 3/4 memorized -> 0.75 > 0.50 saturation threshold
    assert by_name["closed_book_memorization_saturated"].value == 1.0
    assert any(
        b.bucket == "closed_book_memorization_saturation" for b in res.error_buckets
    )
    # Corrupted KG transfers false triple hallucination while TheoryGraph warns via LOW_CONFIDENCE/LOW_TAU
    corr_tn_ctx = await ret_set.corrupted_theory_graph.retrieve_context(  # type: ignore[union-attr]
        items[0].query, max_tokens=512
    )
    assert "Unverified spurious conjecture" in corr_tn_ctx.serialized_context
    assert (
        "[LOW_CONFIDENCE]" in corr_tn_ctx.serialized_context
        or "[LOW_TAU]" in corr_tn_ctx.serialized_context
    )
    assert by_name["kg_noise_transfer_drop"].value > 0.0
    assert by_name["theory_graph_noise_transfer_drop"].value == pytest.approx(0.0)
    assert by_name["noise_transfer_resistance_advantage"].value > 0.0

    # Canonical mask reader-fingerprint mismatch guard
    bad_ref = GraphQABenchmarkReference(
        dataset_id="qasper",
        items=tuple(items),
        canonical_closed_book_mask={"q-inertia": True},
        canonical_mask_reader_fingerprint="different-reader-fp",
    )
    with pytest.raises(ValueError, match="canonical_mask_reader_fingerprint"):
        await evaluator.evaluate(ret_set, bad_ref)

    # Anti-circularity guard forbids DecisionEngine as NLIVerifier
    with pytest.raises(ValueError, match="Circular validation forbidden"):
        GraphQAReasoningEvaluator(
            reader_llm=reader,
            nli_verifier=_DummyDecisionEngine(),  # type: ignore[arg-type]
        )


@pytest.mark.asyncio
async def test_perspective_forwarding_empty_items_and_low_power_winner_suppression() -> (
    None
):
    """Verify decorator/gold-graph perspective forwarding, empty sentinel, and low_power winner guard."""
    grounding, kg, arg, tn, items = _build_rich_graph_fixture()
    embed = _KeywordEmbeddingModel()
    reader = _DeterministicReaderLLM()

    wrapped_tn = ensure_observable_evaluator(
        TheoryGraphSubgraphRetriever(
            theory_net_view=tn,
            embedding_model=embed,
            argument_view=arg,
            kg_view=kg,
            recompute_qbaf=False,
            perspective="all",
        )
    )
    wrapped_gold = ensure_observable_evaluator(
        GoldGraphOrOracleRetriever.from_gold_theory_net(
            tn,
            embedding_model=embed,
            argument_view=arg,
            kg_view=kg,
            recompute_qbaf=False,
            perspective="all",
        )
    )
    assert isinstance(wrapped_tn, ObservableRetrieverDecorator)
    assert isinstance(wrapped_gold, ObservableRetrieverDecorator)

    ret_set = GraphQARetrieverSet(
        closed_book=ClosedBookZeroContextRetriever(),
        dense_chunk=DenseChunkContextRetriever(
            grounding_view=grounding, embedding_model=embed
        ),
        knowledge_graph=KnowledgeGraphSubgraphRetriever(
            kg_view=kg, embedding_model=embed, grounding_view=grounding
        ),
        theory_graph=wrapped_tn,
        upper_bound=wrapped_gold,
    )
    evaluator = GraphQAReasoningEvaluator(
        reader_llm=reader,
        retrievers=ret_set,
        embedding_model=embed,
        max_tokens=384,
        bootstrap_resamples=200,
    )

    # 1. Perspective forwarding across ObservableRetrieverDecorator & Condition 5 gold_graph
    aether_author_item = items[1].model_copy(update={"perspective": "author"})
    tn_ctx = await evaluator._retrieve_with_budget_guard(wrapped_tn, aether_author_item)
    ub_ctx = await evaluator._retrieve_with_budget_guard(
        wrapped_gold, aether_author_item
    )
    assert "atom-aether-supp" in tn_ctx.metadata["excluded_suppositional_ids"]
    assert "atom-aether-supp" in ub_ctx.metadata["excluded_suppositional_ids"]

    # 2. Empty items sentinel returns 0.0 accuracy with low_power=True
    empty_res = await evaluator.evaluate(ret_set, [])
    empty_by_name = {m.name: m for m in empty_res.metrics}
    assert empty_by_name["theory_graph_accuracy"].value == pytest.approx(0.0)
    assert empty_by_name["theory_graph_accuracy"].low_power is True
    assert empty_by_name["delta_rag"].low_power is True

    # 3. N=10 (<20) with p_value < 0.05 still suppresses winner ("tie") due to low_power=True
    n10_items = [
        items[2].model_copy(update={"query_id": f"q10-{i}", "document_id": f"d10-{i}"})
        for i in range(10)
    ]
    res_n10 = await evaluator.evaluate(ret_set, n10_items)
    delta_rag_meta = res_n10.metadata["paired_deltas"]["delta_rag"]
    assert delta_rag_meta["low_power"] is True
    assert delta_rag_meta["p_value"] < 0.05
    assert delta_rag_meta["winner"] == "tie"


def test_pure_qa_helpers_and_cluster_power_guard() -> None:
    """Verify tau* discretization, EM/F1, and N<20 vs N>=20 cluster bootstrap guards."""
    assert discretize_tau_star(0.80) == "Supported"
    assert discretize_tau_star(0.20) == "Refuted"
    assert discretize_tau_star(0.50) == "Insufficient Evidence"

    assert compute_qa_exact_match("The Inertia Law", "inertia law") == 1.0
    assert compute_qa_token_f1(
        "inertia preserves motion", "inertia law"
    ) == pytest.approx(0.4)

    small_clusters = [(1.0, 0.0, 2) for _ in range(5)]
    delta_s, ci_s, p_s, lp_s = compute_cluster_paired_delta_stats(
        small_clusters, resamples=200, low_power_threshold=20
    )
    assert delta_s == pytest.approx(0.5)
    assert lp_s is True
    assert ci_s.low_power is True
    assert 0.0 < p_s <= 1.0

    large_clusters = [(1.0, 0.0, 1) for _ in range(25)]
    delta_l, ci_l, p_l, lp_l = compute_cluster_paired_delta_stats(
        large_clusters, resamples=400, low_power_threshold=20
    )
    assert delta_l == pytest.approx(1.0)
    assert lp_l is False
    assert ci_l.low_power is False
    assert p_l < 0.05


@pytest.mark.asyncio
async def test_in_memory_snapshot_loader_and_evaluation_suite_integration(
    mock_nli_verifier: Any,
) -> None:
    """Full in-memory integration test: InMemory stores -> RunSnapshotLoader -> EvaluationSuite."""
    grounding, kg, arg, _, items = _build_rich_graph_fixture()
    run_id = "run-wp4b-inmem-01"
    manifest_store = InMemoryRunManifestStore()
    artifact_store = InMemoryArtifactStore()

    artifacts = [
        *[
            build_document_artifact(d, run_id=run_id, phase_name="Stage 1", method="m1")
            for d in grounding.documents()
        ],
        *[
            build_chunk_artifact(c, run_id=run_id, phase_name="Stage 1", method="m1")
            for c in grounding.chunks()
        ],
        *[
            build_linked_entity_artifact(
                e, [], run_id=run_id, phase_name="Stage 2", method="m2"
            )
            for e in kg.entities()
        ],
        *[
            build_local_relation_artifact(
                t, run_id=run_id, phase_name="Stage 2", method="m2"
            )
            for t in kg.triples("local")
        ],
        *[
            build_global_relation_artifact(
                t, {}, run_id=run_id, phase_name="Stage 3", method="m3"
            )
            for t in kg.triples("global")
        ],
        *[
            build_theory_atom_artifact(
                a, run_id=run_id, phase_name="Stage 6", method="m6"
            )
            for a in arg.atoms()
        ],
        *[
            build_theory_relation_artifact(
                r, run_id=run_id, phase_name="Stage 6", method="m6"
            )
            for r in arg.relations()
        ],
    ]
    for art in artifacts:
        await artifact_store.write_artifact(art)

    manifest = RunManifest(
        run_id=run_id,
        status=RunStatus.COMPLETED,
        phase_records=[
            RunPhaseRecord(
                phase_name="Stage 6: Argument Mining",
                ordinal=6,
                phase_key="argument_mining",
                status="completed",
                output_artifact_ids=[art.artifact_id for art in artifacts],
            )
        ],
        usage_summary=RunUsageSummary(
            billed_prompt_tokens=120,
            billed_completion_tokens=40,
            prompt_tokens=120,
            completion_tokens=40,
            estimated_billed_cost_usd=0.002,
            estimated_total_cost_usd=0.002,
        ),
    )
    manifest_store.write_manifest(manifest)

    embed = _KeywordEmbeddingModel()
    reader = _DeterministicReaderLLM()
    loader = RunSnapshotLoader(
        manifest_reader=manifest_store,
        artifact_reader=artifact_store,
        embedding_model=embed,
    )

    emitter = SimpleEventEmitter()
    observer = _RecordingObserver()
    emitter.register_observer(observer)

    evaluator = GraphQAReasoningEvaluator(
        reader_llm=reader,
        nli_verifier=mock_nli_verifier,
        embedding_model=embed,
        max_tokens=384,
        bootstrap_resamples=150,
        run_noise_transfer_slice=True,
        noise_corruption_rate=1.0,
    )
    suite = (
        EvaluationSuiteBuilder()
        .with_snapshot_loader(loader)
        .with_event_emitter(emitter)
        .with_retriever(ClosedBookZeroContextRetriever())
        .with_evaluator(evaluator)
        .build()
    )
    assert any(
        "evaluator.graph_qa_reasoning" in key for key in suite.component_fingerprints()
    )

    ref = GraphQABenchmarkReference(
        dataset_id="wp4b_inmemory_suite",
        corpus_regime="post_cutoff",
        items=tuple(items),
        upper_bound_kind="gold_passages",
    )
    report = await suite.evaluate_run(
        run_id,
        references={EvaluationDomain.EXTRINSIC_RETRIEVAL: ref},
        dataset_id="wp4b_inmemory_suite",
    )

    assert report.provenance.run_id == run_id
    assert report.provenance.authoritative is True
    assert report.cost_profile.billed_prompt_tokens == 120
    assert (
        report.metric_by_name(
            "theory_graph_accuracy", domain=EvaluationDomain.EXTRINSIC_RETRIEVAL
        )
        is not None
    )
    assert (
        report.metric_by_name(
            "delta_rag", domain=EvaluationDomain.EXTRINSIC_RETRIEVAL
        ).value
        > 0.0
    )  # type: ignore[union-attr]
    assert (
        report.metric_by_name(
            "oracle_passage_gap", domain=EvaluationDomain.EXTRINSIC_RETRIEVAL
        )
        is not None
    )
    assert (
        report.metric_by_name(
            "noise_transfer_resistance_advantage",
            domain=EvaluationDomain.EXTRINSIC_RETRIEVAL,
        )
        is not None
    )
    assert any(isinstance(ev, EvaluationCompleted) for ev in observer.events)
