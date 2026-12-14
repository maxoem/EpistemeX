"""Integration tests for the Three-Tiered Benchmark Portfolio (Tier 1, Tier 2, Tier 3 DE/EN)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_eval.alignment.structuralist_aligner import OptimalStructuralistAligner
from episteme_eval.benchmarks import (
    ABSTRCT_SCHEMA,
    ARG_MICROTEXTS_SCHEMA,
    BOURBAKI_STNB_SCHEMA,
    SCIERC_SCHEMA,
    SCIFACT_SCHEMA,
    anonymize_qa_bundle_counterfactual,
    compute_stnb_human_ceiling,
    load_abstrct,
    load_arg_microtexts,
    load_musique,
    load_post_cutoff_or_counterfactual_qa,
    load_qasper,
    load_redocred,
    load_scierc,
    load_scifact,
    load_structuralist_benchmark,
    load_text2kgbench,
)
from episteme_eval.evaluators import (
    GraphQAReasoningEvaluator,
    StrictExactTripleEvaluator,
    StructuralistSubsumptionEvaluator,
)
from episteme_eval.retrievers import (
    ClosedBookZeroContextRetriever,
    DenseChunkContextRetriever,
    GoldGraphOrOracleRetriever,
    GraphQARetrieverSet,
    KnowledgeGraphSubgraphRetriever,
    TheoryGraphSubgraphRetriever,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


class _ConstantEmbeddingModel:
    """Minimal deterministic EmbeddingModel for Tier-2 Graph-QA wiring checks."""

    def fingerprint(self) -> dict[str, Any]:
        return {"class": "_ConstantEmbeddingModel", "dims": 4}

    async def aget_text_embedding(self, text: str) -> list[float]:
        del text
        return [1.0, 0.0, 0.0, 0.0]

    async def aget_text_embedding_batch(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]


class _DeterministicReaderLLM:
    """Minimal deterministic StructuredLLM for Tier-2 Graph-QA wiring checks."""

    def fingerprint(self) -> dict[str, Any]:
        return {"class": "_DeterministicReaderLLM", "model": "mock-reader"}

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
        del prompt_bundle, strategy, fallback_behavior, llm_kwargs
        ctx = str(prompt_args.get("context", ""))
        if "Theorem 1 holds." in ctx:
            return output_cls(
                answer="Yes",
                verdict="Supported",
                reasoning_trace="Theorem 1 holds.",
            )
        return output_cls(
            answer="Insufficient Evidence",
            verdict="Insufficient Evidence",
            reasoning_trace="",
        )


def test_tier1_scierc_redocred_and_text2kgbench_full_splits(tmp_path: Path) -> None:
    """Verify Tier-1 KG adapters load > 5 items by default with closed Schemas and scopes."""
    # 1. SciERC: 8 documents (proving no legacy limit=5 truncation)
    scierc_file = tmp_path / "scierc_test.jsonl"
    scierc_rows = [
        {
            "doc_key": f"sci_{i}",
            "sentences": [
                ["BERT", "improves", "NER", "."],
                ["It", "achieves", "high", "F1", "."],
            ],
            "ner": [
                [[0, 0, "Method"], [2, 2, "Task"]],
                [[4, 4, "Generic"], [7, 7, "Metric"]],
            ],
            "relations": [[[0, 0, 2, 2, "USED-FOR"]], [[4, 4, 7, 7, "EVALUATE-FOR"]]],
            "clusters": [[[0, 0], [4, 4]]],
        }
        for i in range(8)
    ]
    scierc_file.write_text(
        "\n".join(json.dumps(r) for r in scierc_rows), encoding="utf-8"
    )
    sci_bundle = load_scierc(scierc_file)
    assert len(sci_bundle.documents) == 8
    assert sci_bundle.schema_config == SCIERC_SCHEMA
    assert len(sci_bundle.triples) == 16
    assert "sci_0" in sci_bundle.metadata["coreference_clusters"]

    # 2. Re-DocRED: intra-sentence vs. cross-sentence global triples
    redocred_file = tmp_path / "redocred_dev.json"
    rel_info_file = tmp_path / "rel_info.json"
    rel_info_file.write_text(
        json.dumps({"P17": "country", "P571": "inception"}), encoding="utf-8"
    )
    redocred_rows = [
        {
            "title": f"WikiDoc_{i}",
            "sents": [
                ["Alice", "founded", "Acme", "."],
                ["Acme", "operates", "in", "Berlin", "."],
            ],
            "vertexSet": [
                [{"name": "Alice", "sent_id": 0, "pos": [0, 1], "type": "PER"}],
                [
                    {"name": "Acme", "sent_id": 0, "pos": [2, 3], "type": "ORG"},
                    {"name": "Acme", "sent_id": 1, "pos": [0, 1], "type": "ORG"},
                ],
                [{"name": "Berlin", "sent_id": 1, "pos": [3, 4], "type": "LOC"}],
            ],
            "labels": [
                {"h": 1, "t": 2, "r": "P17"},  # shared sentence 1 -> local
                {"h": 0, "t": 2, "r": "P571"},  # sent 0 vs sent 1 -> global!
            ],
        }
        for i in range(7)
    ]
    redocred_file.write_text(json.dumps(redocred_rows), encoding="utf-8")
    re_bundle = load_redocred(redocred_file, rel_info_path=rel_info_file)
    assert len(re_bundle.documents) == 7
    assert re_bundle.metadata["local_triple_count"] == 7
    assert re_bundle.metadata["global_triple_count"] == 7
    assert "country" in re_bundle.schema_config.relation_types
    assert "PER" in re_bundle.schema_config.node_types

    # 3. Text2KGBench / KELM-sub Stage-2 micro-benchmark
    t2kg_file = tmp_path / "t2kg.jsonl"
    ont_file = tmp_path / "ontology.json"
    ont_file.write_text(
        json.dumps(
            {
                "concepts": [{"label": "Person"}, {"label": "City"}],
                "relations": [{"label": "bornIn"}],
            }
        ),
        encoding="utf-8",
    )
    t2kg_rows = [
        {
            "id": f"t2_{i}",
            "sent": "Ada Lovelace was born in London.",
            "triples": [{"sub": "Ada Lovelace", "rel": "bornIn", "obj": "London"}],
        }
        for i in range(6)
    ]
    t2kg_file.write_text("\n".join(json.dumps(r) for r in t2kg_rows), encoding="utf-8")
    t2_bundle = load_text2kgbench(t2kg_file, ontology_path=ont_file)
    assert len(t2_bundle.documents) == 6
    assert t2_bundle.task_scope == "l2_stage2_ontology_conformance"
    assert "bornIn" in t2_bundle.schema_config.relation_types


@pytest.mark.asyncio
async def test_tier1_scierc_scored_in_memory_with_strict_exact_evaluator(
    tmp_path: Path,
) -> None:
    """Verify BenchmarkBundle projects cleanly into StrictExactTripleEvaluator."""
    scierc_file = tmp_path / "sci.jsonl"
    scierc_file.write_text(
        json.dumps(
            {
                "doc_key": "d1",
                "sentences": [["Graph", "uses", "Transformer", "."]],
                "ner": [[[0, 0, "Task"], [2, 2, "Method"]]],
                "relations": [[[2, 2, 0, 0, "USED-FOR"]]],
            }
        ),
        encoding="utf-8",
    )
    bundle = load_scierc(scierc_file)
    view = bundle.to_knowledge_graph_view()
    ev = StrictExactTripleEvaluator(schema=bundle.schema_config)
    res = await ev.evaluate(view, view)
    metrics_map = {m.name: m.value for m in res.metrics}
    assert metrics_map["t_f1"] == pytest.approx(1.0, abs=1e-6)
    assert metrics_map["g_f1"] == pytest.approx(1.0, abs=1e-6)


def test_tier1_arg_microtexts_xml_abstrct_and_scifact_full_splits(
    tmp_path: Path,
) -> None:
    """Verify Peldszus & Stede DE/EN XML (incl. und/add), AbstRCT BRAT, and SciFact."""
    # 1. Bilingual Arg-Microtexts XML (de + en, >5 files, testing add hyperedge & und undercutter)
    micro_dir = tmp_path / "microtexts"
    for lang, text1, text2, text3, text4 in (
        (
            "de",
            "Mieten steigen stark.",
            "Ein Deckel hilft.",
            "Bau sinkt jedoch.",
            "Dies schwaecht das Argument.",
        ),
        (
            "en",
            "Rents rise fast.",
            "A cap helps.",
            "Building drops though.",
            "This weakens the link.",
        ),
    ):
        lang_dir = micro_dir / lang
        lang_dir.mkdir(parents=True)
        for idx in range(4):
            xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<arggraph id="micro_{lang}_{idx}">
  <edu id="e1">{text1}</edu>
  <edu id="e2">{text2}</edu>
  <edu id="e3">{text3}</edu>
  <edu id="e4">{text4}</edu>
  <adu id="a1" type="pro"/>
  <adu id="a2" type="pro"/>
  <adu id="a3" type="opp"/>
  <adu id="a4" type="pro"/>
  <edge id="c1" src="e1" trg="a1" type="seg"/>
  <edge id="c2" src="e2" trg="a2" type="seg"/>
  <edge id="c3" src="e3" trg="a3" type="seg"/>
  <edge id="c4" src="e4" trg="a4" type="seg"/>
  <edge id="r1" src="a1" trg="a2" type="sup"/>
  <edge id="r2" src="a3" trg="a2" type="reb"/>
  <edge id="r3" src="a4" trg="r1" type="add"/>
  <edge id="r4" src="a3" trg="r1" type="und"/>
</arggraph>
"""
            (lang_dir / f"micro_{lang}_{idx}.xml").write_text(xml, encoding="utf-8")

    am_bundle = load_arg_microtexts(micro_dir, language="both")
    assert len(am_bundle.documents) == 8
    assert am_bundle.language == "de+en"
    assert am_bundle.schema_config == ARG_MICROTEXTS_SCHEMA
    assert am_bundle.metadata["undercut_edge_count"] == 8
    assert am_bundle.metadata["multi_premise_edge_count"] == 8
    und_rels = [r for r in am_bundle.relations if r.relation_type == "UNDERCUTS"]
    assert all(r.undercuts_relation_id is not None for r in und_rels)

    # 2. AbstRCT BRAT (.txt + .ann)
    brat_dir = tmp_path / "abstrct"
    brat_dir.mkdir()
    txt_body = "Drug A reduced mortality. Control group showed higher risk."
    (brat_dir / "trial_1.txt").write_text(txt_body, encoding="utf-8")
    (brat_dir / "trial_1.ann").write_text(
        "T1\tMajorClaim 0 24\tDrug A reduced mortality\n"
        "T2\tPremise 26 57\tControl group showed higher risk\n"
        "R1\tSupport Arg1:T2 Arg2:T1\n",
        encoding="utf-8",
    )
    ab_bundle = load_abstrct(brat_dir)
    assert len(ab_bundle.documents) == 1
    assert ab_bundle.schema_config == ABSTRCT_SCHEMA
    assert len(ab_bundle.atoms) == 2
    assert ab_bundle.relations[0].relation_type == "SUPPORTS_ARG"

    # 3. SciFact (>5 claims)
    corpus_file = tmp_path / "corpus.jsonl"
    claims_file = tmp_path / "claims_dev.jsonl"
    corpus_file.write_text(
        json.dumps(
            {
                "doc_id": 101,
                "title": "Cell Study",
                "abstract": ["S0.", "Gene X drives Y."],
            }
        ),
        encoding="utf-8",
    )
    claims_file.write_text(
        "\n".join(
            json.dumps(
                {
                    "id": i,
                    "claim": f"Gene X drives Y in case {i}.",
                    "evidence": {"101": [{"sentences": [1], "label": "SUPPORT"}]},
                }
            )
            for i in range(7)
        ),
        encoding="utf-8",
    )
    sf_bundle = load_scifact(claims_file, corpus_path=corpus_file)
    assert len(sf_bundle.retrieval_queries) == 7
    assert sf_bundle.task_scope == "l3_claim_verification_grounding"
    assert sf_bundle.schema_config == SCIFACT_SCHEMA
    assert sf_bundle.qa_reference is not None
    assert sf_bundle.qa_reference.items[0].expected_conclusion_polarity == "Supported"
    first_span = sf_bundle.retrieval_queries[0].gold_spans[0]
    assert first_span.char_start is not None and first_span.char_end is not None
    assert (
        sf_bundle.chunks[0].text[first_span.char_start : first_span.char_end]
        == "Gene X drives Y."
    )


@pytest.mark.asyncio
async def test_tier2_qasper_musique_post_cutoff_and_counterfactual_graph_qa(
    tmp_path: Path,
) -> None:
    """Verify Tier-2 QA adapters, leakage guards, anonymization, and Condition-5 retriever."""
    qasper_file = tmp_path / "qasper.json"
    qasper_file.write_text(
        json.dumps(
            {
                "paper_1": {
                    "title": "Neuro-Symbolic Verification",
                    "abstract": "We study D-QBAF.",
                    "full_text": [
                        {"section_name": "Method", "paragraphs": ["Theorem 1 holds."]}
                    ],
                    "qas": [
                        {
                            "question_id": "q1",
                            "question": "Does Theorem 1 hold?",
                            "answers": [
                                {
                                    "answer": {
                                        "yes_no": True,
                                        "evidence": ["Theorem 1 holds."],
                                    }
                                }
                            ],
                        }
                    ],
                }
            }
        ),
        encoding="utf-8",
    )
    reader = _DeterministicReaderLLM()
    q_bundle = load_qasper(
        qasper_file,
        canonical_closed_book_mask={"q1": False},
        canonical_mask_reader_fingerprint=stable_fingerprint(reader.fingerprint()),
    )
    assert q_bundle.qa_reference is not None
    assert q_bundle.qa_reference.canonical_closed_book_mask == {"q1": False}

    # Condition-5 upper bound retriever + full GraphQAReasoningEvaluator check over QASPER
    oracle = GoldGraphOrOracleRetriever(
        upper_bound_kind="gold_passages",
        passages_by_query={
            item.query: item.gold_passages for item in q_bundle.qa_reference.items
        },
    )
    ctx = await oracle.retrieve_context("Does Theorem 1 hold?", max_tokens=200)
    assert "Theorem 1 holds." in ctx.serialized_context
    embed = _ConstantEmbeddingModel()
    retriever_set = GraphQARetrieverSet(
        closed_book=ClosedBookZeroContextRetriever(),
        dense_chunk=DenseChunkContextRetriever(
            grounding_view=q_bundle.to_grounding_view(),
            embedding_model=embed,
        ),
        knowledge_graph=KnowledgeGraphSubgraphRetriever(
            kg_view=q_bundle.to_knowledge_graph_view(),
            embedding_model=embed,
        ),
        theory_graph=TheoryGraphSubgraphRetriever(
            theory_net_view=q_bundle.to_theory_net_view(),
            embedding_model=embed,
        ),
        upper_bound=oracle,
    )
    qa_eval = GraphQAReasoningEvaluator(
        reader_llm=reader,
        max_tokens=200,
        bootstrap_resamples=100,
    )
    qa_slice = await qa_eval.evaluate(retriever_set, q_bundle.qa_reference)
    qa_metrics = {m.name: m.value for m in qa_slice.metrics}
    assert qa_metrics["upper_bound_accuracy"] == pytest.approx(1.0, abs=1e-6)
    assert qa_metrics["dense_chunk_accuracy"] == pytest.approx(1.0, abs=1e-6)

    # MuSiQue
    musique_file = tmp_path / "musique.jsonl"
    musique_file.write_text(
        json.dumps(
            {
                "id": "m1",
                "question": "Where did Alice study?",
                "answer": "ETH Zurich",
                "answerable": True,
                "question_decomposition": [{"id": 0}, {"id": 1}],
                "paragraphs": [
                    {
                        "title": "Alice",
                        "paragraph_text": "Alice attended ETH Zurich.",
                        "is_supporting": True,
                    },
                    {
                        "title": "Noise",
                        "paragraph_text": "Unrelated text.",
                        "is_supporting": False,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    m_bundle = load_musique(musique_file)
    assert m_bundle.qa_reference is not None
    assert m_bundle.qa_reference.items[0].reasoning_hop_count == 2

    # Counterfactual anonymization
    cf_bundle = anonymize_qa_bundle_counterfactual(
        m_bundle,
        {"Alice": "Person_Z9", "ETH Zurich": "Inst_Q4"},
    )
    assert cf_bundle.qa_reference is not None
    assert cf_bundle.qa_reference.corpus_regime == "counterfactual"
    assert "Person_Z9" in cf_bundle.qa_reference.items[0].query
    assert cf_bundle.qa_reference.items[0].gold_answer == "Inst_Q4"

    # Post-cutoff date guardrail rejects pre-2025 splits
    bad_post = tmp_path / "bad_post.json"
    bad_post.write_text(
        json.dumps(
            [
                {
                    "document_id": "old_paper",
                    "publication_year": 2022,
                    "query": "Q?",
                    "gold_answer": "A",
                    "passages": ["P"],
                }
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="min_publication_year=2025"):
        load_post_cutoff_or_counterfactual_qa(bad_post, corpus_regime="post_cutoff")


@pytest.mark.asyncio
async def test_tier3_german_stnb_full_document_haystack_and_human_ceiling(
    tmp_path: Path,
) -> None:
    """Verify Freud 1915 DE & Wundt 1896 DE load in haystack mode, score cleanly, and compute IAA ceiling."""
    for jsonld_rel in (
        "datasets/stnb_freud_unbewusste_1915_de.jsonld",
        "datasets/stnb_wundt_grundriss_1896_de.jsonld",
    ):
        jsonld_path = REPO_ROOT / jsonld_rel
        haystack_bundle = load_structuralist_benchmark(jsonld_path)
        assert haystack_bundle.evaluation_regime == "full_document_haystack"
        assert haystack_bundle.language == "de"
        assert haystack_bundle.schema_config == BOURBAKI_STNB_SCHEMA
        assert len(haystack_bundle.chunks) >= 3
        # Unabridged primary German source text (> 15,000 chars)
        total_chunk_chars = sum(len(c.text) for c in haystack_bundle.chunks)
        assert total_chunk_chars > 15_000
        assert (
            "T_0 -> T_1"
            in haystack_bundle.schema_config.argument_relation_definitions[
                "SPECIALIZES"
            ]
        )

        oracle_bundle = load_structuralist_benchmark(jsonld_path, regime="oracle_span")
        assert oracle_bundle.evaluation_regime == "oracle_span"
        assert len(oracle_bundle.atoms) == len(haystack_bundle.atoms)

        # In-memory end-to-end StructuralistSubsumptionEvaluator check
        view = haystack_bundle.to_theory_net_view()
        ev = StructuralistSubsumptionEvaluator(
            schema=haystack_bundle.schema_config,
            aligner=OptimalStructuralistAligner(schema=haystack_bundle.schema_config),
        )
        res = await ev.evaluate(view, view)
        metrics_by_name = {m.name: m.value for m in res.metrics}
        assert metrics_by_name["component_completeness"] == pytest.approx(1.0, abs=1e-6)
        assert metrics_by_name["aor"] == pytest.approx(0.0, abs=1e-6)

    # Full-document haystack raises FileNotFoundError if primary text is absent
    orphan_jsonld = tmp_path / "orphan_stnb.jsonld"
    orphan_jsonld.write_text(json.dumps({"@graph": []}), encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="full_document_haystack"):
        load_structuralist_benchmark(orphan_jsonld, regime="full_document_haystack")

    # Pre-adjudication scholar IAA ceiling over two annotator envelopes
    env_a = {
        "@graph": [
            {
                "@id": "n1",
                "@type": "ActualModel",
                "Episteme:textAnchor": {
                    "sourceDocId": "doc",
                    "charStart": 10,
                    "charEnd": 50,
                },
            },
            {
                "@id": "n2",
                "@type": "PotentialModel",
                "Episteme:textAnchor": {
                    "sourceDocId": "doc",
                    "charStart": 60,
                    "charEnd": 90,
                },
            },
        ]
    }
    env_b = {
        "@graph": [
            {
                "@id": "n1",
                "@type": "ActualModel",
                "Episteme:textAnchor": {
                    "sourceDocId": "doc",
                    "charStart": 10,
                    "charEnd": 50,
                },
            },
            {
                "@id": "n2",
                "@type": "PotentialModel",
                "Episteme:textAnchor": {
                    "sourceDocId": "doc",
                    "charStart": 60,
                    "charEnd": 90,
                },
            },
        ]
    }
    ceiling = compute_stnb_human_ceiling([env_a, env_b], document_lengths={"doc": 200})
    assert ceiling.nominal_alpha == pytest.approx(1.0, abs=1e-6)
    assert ceiling.unitizing_alpha_u == pytest.approx(1.0, abs=1e-6)
    assert ceiling.adjudication_status == "accepted"

    # Distinct @ids matching by overlapping span IoU >= 0.5 with total disagreement -> rejected
    env_c = {
        "@graph": [
            {
                "@id": "scholar_c_1",
                "@type": "Constraint",
                "Episteme:textAnchor": {
                    "sourceDocId": "doc",
                    "charStart": 10,
                    "charEnd": 50,
                },
            },
            {
                "@id": "scholar_c_2",
                "@type": "Paradigm",
                "Episteme:textAnchor": {
                    "sourceDocId": "doc",
                    "charStart": 60,
                    "charEnd": 90,
                },
            },
        ]
    }
    rejected_ceiling = compute_stnb_human_ceiling(
        [env_a, env_c], document_lengths={"doc": 200}
    )
    assert rejected_ceiling.nominal_alpha is not None
    assert rejected_ceiling.nominal_alpha < 0.67
    assert rejected_ceiling.adjudication_status == "rejected"

    # Zero overlapping units across disjoint envelopes -> rejected (not falsely accepted)
    disjoint_env = {
        "@graph": [
            {
                "@id": "other_1",
                "@type": "ActualModel",
                "Episteme:textAnchor": {
                    "sourceDocId": "doc",
                    "charStart": 120,
                    "charEnd": 160,
                },
            }
        ]
    }
    disjoint_ceiling = compute_stnb_human_ceiling(
        [env_a, disjoint_env], document_lengths={"doc": 200}
    )
    assert disjoint_ceiling.adjudication_status == "rejected"
