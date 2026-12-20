"""Offline tests for ISSUE-179: Tier-1 L3 parity and external baselines."""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TextAnchor,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.evaluation import (
    BenchmarkRunManifestConfig,
    EvaluationDomain,
    FewShotExemplar,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.schema import DEFAULT_SCHEMA
from episteme_eval import (
    ARG_MICROTEXTS_SCHEMA,
    ArgumentHypergraphEvaluator,
    BenchmarkBundle,
    BenchmarkSystemSpec,
    EvalModelPorts,
    EvaluationSuiteBuilder,
    FlatChunkOpenIEOutput,
    FlatLLMOpenIEBaseline,
    OptimalBipartiteTripleAligner,
    PerDocumentBenchmarkRunner,
    RunSnapshotLoader,
    SinglePassAtomItem,
    SinglePassEntityItem,
    SinglePassExtractionOutput,
    SinglePassRelationItem,
    SinglePassStructuredLLMBaseline,
    SinglePassTripleItem,
    StatisticalComparisonEngine,
    StrictExactTripleEvaluator,
    ingest_external_baseline,
    ingest_external_baseline_bundle,
    normalize_argument_jsonl_prediction,
    normalize_brat_prediction,
    normalize_grapat_prediction,
)
from episteme_eval.benchmarks.base import compute_bundle_fingerprint
from episteme_pipeline.artifacts.store import InMemoryArtifactStore
from episteme_pipeline.runs.persistence import InMemoryRunManifestStore

REPO_ROOT = Path(__file__).resolve().parents[3]
EXT_BASELINES_DIR = REPO_ROOT / "benchmarks" / "shared" / "external_baselines"


def _load_wrapper_module(module_name: str, file_path: Path) -> Any:
    """Load an external baseline wrapper script cleanly via ``importlib``."""
    spec = importlib.util.spec_from_file_location(module_name, file_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)
    return mod


class _OracleStructuredLLM:
    """Deterministic ``StructuredLLM`` returning caller-supplied outputs."""

    def __init__(
        self,
        *,
        responses: dict[type[Any], Any] | None = None,
        response_fn: Any | None = None,
        model_name: str = "mock/oracle-llm",
    ) -> None:
        self._responses = responses or {}
        self._response_fn = response_fn
        self.model_name = model_name
        self.rendered_prompts: list[str] = []

    def fingerprint(self) -> dict[str, Any]:
        return {"class": "_OracleStructuredLLM", "model_name": self.model_name}

    async def predict_text(
        self,
        prompt: Any,
        llm_kwargs: dict[str, Any] | None = None,
        **prompt_args: Any,
    ) -> str:
        del llm_kwargs
        text = prompt.format(**prompt_args) if prompt_args else str(prompt)
        self.rendered_prompts.append(text)
        return ""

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
        template = (
            prompt_bundle
            if isinstance(prompt_bundle, str)
            else prompt_bundle.direct_template
        )
        rendered = template.format(**prompt_args) if prompt_args else template
        self.rendered_prompts.append(rendered)
        if self._response_fn is not None:
            return self._response_fn(output_cls, prompt_args)
        return self._responses[output_cls]


def _make_arg_microtext_bundle(doc_id: str = "en::micro_001") -> BenchmarkBundle:
    """Build a gold Arg-Microtexts-style bundle with hyperedge, opponent, and undercutter."""
    text = (
        "Higher carbon taxes cut emissions. "
        "Lower demand reinforces this effect. "
        "Opponents argue taxes raise prices. "
        "Rebate schemes neutralize that objection."
    )
    chunk_id = f"{doc_id}::chunk_0"
    doc = L1Document(
        id=doc_id,
        title=doc_id,
        source_path="synthetic",
        chapter_count=1,
        chunk_count=1,
    )
    chunk = L1Chunk(
        id=chunk_id,
        text=text,
        source_doc_id=doc_id,
        sequence_index=0,
        token_count=len(text.split()),
        text_anchor=TextAnchor(
            source_doc_id=doc_id, char_start=0, char_end=len(text), verbatim_quote=text
        ),
    )
    atoms = (
        TheoryAtom(
            id=f"{doc_id}::a1",
            text="Higher carbon taxes cut emissions.",
            component_type="Claim",
            source_chunk_id=chunk_id,
            confidence=1.0,
            intensional_mode="asserted",
        ),
        TheoryAtom(
            id=f"{doc_id}::a2",
            text="Lower demand reinforces this effect.",
            component_type="Proponent",
            source_chunk_id=chunk_id,
            confidence=1.0,
            intensional_mode="asserted",
        ),
        TheoryAtom(
            id=f"{doc_id}::a3",
            text="Carbon pricing shifts investment cleanly.",
            component_type="Proponent",
            source_chunk_id=chunk_id,
            confidence=1.0,
            intensional_mode="asserted",
        ),
        TheoryAtom(
            id=f"{doc_id}::a4",
            text="Opponents argue taxes raise prices.",
            component_type="Opponent",
            source_chunk_id=chunk_id,
            confidence=1.0,
            intensional_mode="attributed",
            attributed_to="opponent",
        ),
        TheoryAtom(
            id=f"{doc_id}::a5",
            text="Rebate schemes neutralize that objection.",
            component_type="Proponent",
            source_chunk_id=chunk_id,
            confidence=1.0,
            intensional_mode="asserted",
        ),
    )
    relations = (
        TheoryRelation(
            id=f"{doc_id}::r_sup",
            source_id=f"{doc_id}::a2",
            target_id=f"{doc_id}::a1",
            premise_ids=(f"{doc_id}::a2", f"{doc_id}::a3"),
            relation_type="SUPPORTS_ARG",
            confidence=1.0,
            scope="local",
        ),
        TheoryRelation(
            id=f"{doc_id}::r_att",
            source_id=f"{doc_id}::a4",
            target_id=f"{doc_id}::a1",
            premise_ids=(f"{doc_id}::a4",),
            relation_type="ATTACKS",
            confidence=1.0,
            scope="local",
        ),
        TheoryRelation(
            id=f"{doc_id}::r_und",
            source_id=f"{doc_id}::a5",
            target_id=f"{doc_id}::r_att",
            premise_ids=(f"{doc_id}::a5",),
            undercuts_relation_id=f"{doc_id}::r_att",
            relation_type="UNDERCUTS",
            confidence=1.0,
            scope="local",
        ),
    )
    return BenchmarkBundle(
        dataset_id="arg_microtexts_synthetic",
        dataset_fingerprint=compute_bundle_fingerprint(
            dataset_id="arg_microtexts_synthetic",
            schema_config=ARG_MICROTEXTS_SCHEMA,
            documents=(doc,),
            entities=(),
            triples=(),
            atoms=atoms,
            relations=relations,
        ),
        tier="tier1_external",
        task_scope="l3_argument_graph_extraction",
        schema_config=ARG_MICROTEXTS_SCHEMA,
        document_ids=(doc_id,),
        documents=(doc,),
        chunks=(chunk,),
        atoms=atoms,
        relations=relations,
    )


def _make_multi_doc_arg_bundle(count: int = 4) -> BenchmarkBundle:
    """Build a multi-document Arg-Microtexts-style bundle for runner/stats tests."""
    docs: list[L1Document] = []
    chunks: list[L1Chunk] = []
    atoms: list[TheoryAtom] = []
    relations: list[TheoryRelation] = []
    doc_ids: list[str] = []
    for idx in range(count):
        single = _make_arg_microtext_bundle(doc_id=f"en::micro_{idx:03d}")
        doc_ids.extend(single.document_ids)
        docs.extend(single.documents)
        chunks.extend(single.chunks)
        atoms.extend(single.atoms)
        relations.extend(single.relations)
    return BenchmarkBundle(
        dataset_id="arg_microtexts_multi",
        dataset_fingerprint=compute_bundle_fingerprint(
            dataset_id="arg_microtexts_multi",
            schema_config=ARG_MICROTEXTS_SCHEMA,
            documents=tuple(docs),
            entities=(),
            triples=(),
            atoms=tuple(atoms),
            relations=tuple(relations),
        ),
        tier="tier1_external",
        task_scope="l3_argument_graph_extraction",
        schema_config=ARG_MICROTEXTS_SCHEMA,
        document_ids=tuple(doc_ids),
        documents=tuple(docs),
        chunks=tuple(chunks),
        atoms=tuple(atoms),
        relations=tuple(relations),
    )


def _make_multi_doc_kg_bundle(count: int = 4) -> BenchmarkBundle:
    """Build a multi-document KG bundle for KGGen/GT2KG ingestion and runner tests."""
    docs: list[L1Document] = []
    chunks: list[L1Chunk] = []
    entities: list[L2Entity] = []
    triples: list[L2Triple] = []
    doc_ids: list[str] = []
    for idx in range(count):
        doc_id = f"kg_doc_{idx}"
        doc_ids.append(doc_id)
        text = f"System {idx} uses Method {idx} to improve Metric {idx}."
        docs.append(
            L1Document(
                id=doc_id,
                title=doc_id,
                source_path="synthetic",
                chapter_count=1,
                chunk_count=1,
            )
        )
        chunks.append(
            L1Chunk(
                id=f"{doc_id}::c0",
                text=text,
                source_doc_id=doc_id,
                sequence_index=0,
                token_count=len(text.split()),
            )
        )
        e_sys = L2Entity(
            id=f"{doc_id}::sys",
            name=f"System {idx}",
            label="Concept",
            source_chunk_ids=[f"{doc_id}::c0"],
        )
        e_met = L2Entity(
            id=f"{doc_id}::met",
            name=f"Method {idx}",
            label="Concept",
            source_chunk_ids=[f"{doc_id}::c0"],
        )
        entities.extend([e_sys, e_met])
        triples.append(
            L2Triple(
                subject_id=e_sys.id,
                predicate="IMPLIES",
                object_id=e_met.id,
                confidence=1.0,
                scope="global",
                source_chunk_id=f"{doc_id}::c0",
            )
        )
    return BenchmarkBundle(
        dataset_id="kg_multi_synthetic",
        dataset_fingerprint=compute_bundle_fingerprint(
            dataset_id="kg_multi_synthetic",
            schema_config=DEFAULT_SCHEMA,
            documents=tuple(docs),
            entities=tuple(entities),
            triples=tuple(triples),
            atoms=(),
            relations=(),
        ),
        tier="tier1_external",
        task_scope="l2_kg_extraction",
        schema_config=DEFAULT_SCHEMA,
        document_ids=tuple(doc_ids),
        documents=tuple(docs),
        chunks=tuple(chunks),
        entities=tuple(entities),
        triples=tuple(triples),
    )


@pytest.mark.asyncio
async def test_single_pass_baseline_l3_schema_parity_scores_one_with_oracle() -> None:
    """Oracle SinglePass outputs with out-of-order undercutters score 1.0 on ArgHypergraphEvaluator."""
    bundle = _make_arg_microtext_bundle()
    # Deliberately place the second-order undercutter BEFORE r_att to test fixed-point resolution.
    oracle_output = SinglePassExtractionOutput(
        atoms=[
            SinglePassAtomItem(
                id="a1",
                text="Higher carbon taxes cut emissions.",
                component_type="Claim",
                confidence=1.0,
                intensional_mode="asserted",
            ),
            SinglePassAtomItem(
                id="a2",
                text="Lower demand reinforces this effect.",
                component_type="Proponent",
                confidence=1.0,
                intensional_mode="asserted",
            ),
            SinglePassAtomItem(
                id="a3",
                text="Carbon pricing shifts investment cleanly.",
                component_type="Proponent",
                confidence=1.0,
                intensional_mode="asserted",
            ),
            SinglePassAtomItem(
                id="a4",
                text="Opponents argue taxes raise prices.",
                component_type="Opponent",
                confidence=1.0,
                intensional_mode="attributed",
                attributed_to="opponent",
            ),
            SinglePassAtomItem(
                id="a5",
                text="Rebate schemes neutralize that objection.",
                component_type="Proponent",
                confidence=1.0,
                intensional_mode="asserted",
            ),
        ],
        relations=[
            SinglePassRelationItem(
                id="r_und",
                source_id="a5",
                target_id="",
                undercuts_relation_id="r_att",
                relation_type="UNDERCUTS",
                confidence=1.0,
            ),
            SinglePassRelationItem(
                id="r_sup",
                premise_ids=["a2", "a3"],
                target_id="a1",
                relation_type="SUPPORTS_ARG",
                confidence=1.0,
            ),
            SinglePassRelationItem(
                id="r_att",
                source_id="a4",
                target_id="a1",
                relation_type="ATTACKS",
                confidence=1.0,
            ),
        ],
    )
    llm = _OracleStructuredLLM(responses={SinglePassExtractionOutput: oracle_output})
    baseline = SinglePassStructuredLLMBaseline(
        models=EvalModelPorts(llm=llm),
        schema=ARG_MICROTEXTS_SCHEMA,
        target_mode="theory_net",
    )

    result = await baseline.run(bundle.chunks, documents=bundle.documents)
    pred_atoms = result.snapshot.argument_graph.atoms()
    pred_rels = result.snapshot.argument_graph.relations()

    assert len(pred_atoms) == 5
    assert len(pred_rels) == 3

    opp_atom = next(a for a in pred_atoms if a.component_type == "Opponent")
    assert opp_atom.intensional_mode == "attributed"
    assert opp_atom.attributed_to == "opponent"

    sup_rel = next(r for r in pred_rels if r.relation_type == "SUPPORTS_ARG")
    assert len(sup_rel.premise_ids) == 2

    att_rel = next(r for r in pred_rels if r.relation_type == "ATTACKS")
    und_rel = next(r for r in pred_rels if r.relation_type == "UNDERCUTS")
    assert und_rel.undercuts_relation_id == att_rel.relation_id
    assert und_rel.target_id == att_rel.relation_id

    # Verify prompt explicitly documents all optional L3 fields
    assert "intensional_mode" in llm.rendered_prompts[0]
    assert "attributed_to" in llm.rendered_prompts[0]
    assert "premise_ids" in llm.rendered_prompts[0]
    assert "undercuts_relation_id" in llm.rendered_prompts[0]

    aligner = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
        schema=ARG_MICROTEXTS_SCHEMA,
    )
    evaluator = ArgumentHypergraphEvaluator(
        schema=ARG_MICROTEXTS_SCHEMA,
        aligner=aligner,
    )
    slice_res = await evaluator.evaluate(
        result.snapshot.argument_graph,
        bundle.to_argument_graph_view(),
    )
    metrics = {m.name: m.value for m in slice_res.metrics}
    assert metrics["adu_exact_f1"] == pytest.approx(1.0)
    assert metrics["arc_overall_f1"] == pytest.approx(1.0)
    assert metrics["aspic_undercutting_f1"] == pytest.approx(1.0)
    assert metrics["linked_hyperedge_jaccard_f1"] == pytest.approx(1.0)
    assert metrics["intensional_mode_accuracy"] == pytest.approx(1.0)
    assert metrics["attribution_accuracy"] == pytest.approx(1.0)
    assert metrics["qbaf_top_claim_acceptability_f1"] == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_tier1_prompt_framing_and_few_shot_injection_fingerprint_sensitivity() -> (
    None
):
    """Verify task_framing and few_shot_examples inject safely and alter fingerprints."""
    chunk = L1Chunk(
        id="c0",
        text="Taxes cut emissions.",
        source_doc_id="d0",
        sequence_index=0,
        token_count=3,
    )
    exemplars_a = [{"input": "A implies B", "output": {"relations": [["A", "B"]]}}]
    exemplars_b = [{"input": "C attacks D", "output": {"relations": [["C", "D"]]}}]

    sp_llm_base = _OracleStructuredLLM(
        responses={SinglePassExtractionOutput: SinglePassExtractionOutput()}
    )
    sp_llm_adapted = _OracleStructuredLLM(
        responses={SinglePassExtractionOutput: SinglePassExtractionOutput()}
    )
    sp_base = SinglePassStructuredLLMBaseline(
        models=EvalModelPorts(llm=sp_llm_base),
        schema=ARG_MICROTEXTS_SCHEMA,
    )
    sp_adapted_a = SinglePassStructuredLLMBaseline(
        models=EvalModelPorts(llm=sp_llm_adapted),
        schema=ARG_MICROTEXTS_SCHEMA,
        task_framing="Extract debate structure using {strict} rules.",
        few_shot_examples=exemplars_a,
    )
    sp_adapted_b = SinglePassStructuredLLMBaseline(
        models=EvalModelPorts(llm=sp_llm_adapted),
        schema=ARG_MICROTEXTS_SCHEMA,
        task_framing="Extract debate structure using {strict} rules.",
        few_shot_examples=exemplars_b,
    )

    assert sp_base.prompt_fingerprint != sp_adapted_a.prompt_fingerprint
    assert sp_adapted_a.prompt_fingerprint != sp_adapted_b.prompt_fingerprint
    assert stable_fingerprint(sp_base.fingerprint()) != stable_fingerprint(
        sp_adapted_a.fingerprint()
    )
    assert stable_fingerprint(sp_adapted_a.fingerprint()) != stable_fingerprint(
        sp_adapted_b.fingerprint()
    )

    await sp_adapted_a.run([chunk])
    assert (
        "Extract debate structure using {strict} rules."
        in sp_llm_adapted.rendered_prompts[0]
    )
    assert "A implies B" in sp_llm_adapted.rendered_prompts[0]

    flat_llm = _OracleStructuredLLM(
        responses={
            FlatChunkOpenIEOutput: FlatChunkOpenIEOutput(
                entities=[SinglePassEntityItem(id="e1", name="Taxes", label="Concept")],
                triples=[
                    SinglePassTripleItem(
                        subject_id="e1", predicate="IMPLIES", object_id="e1"
                    )
                ],
            )
        }
    )
    flat_base = FlatLLMOpenIEBaseline(models=EvalModelPorts(llm=flat_llm))
    flat_adapted = FlatLLMOpenIEBaseline(
        models=EvalModelPorts(llm=flat_llm),
        task_framing="Focus strictly on causal triples.",
        few_shot_examples=exemplars_a,
    )
    assert flat_base.prompt_fingerprint != flat_adapted.prompt_fingerprint
    assert stable_fingerprint(flat_base.fingerprint()) != stable_fingerprint(
        flat_adapted.fingerprint()
    )
    await flat_adapted.run([chunk])
    assert "Focus strictly on causal triples." in flat_llm.rendered_prompts[0]
    assert "A implies B" in flat_llm.rendered_prompts[0]


@pytest.mark.asyncio
async def test_external_arg_normalizers_and_per_document_bundle_ingestion(
    tmp_path: Path,
) -> None:
    """Verify BRAT, GraPat XML, arg_jsonl, and KG bundles hydrate through runner & stats."""
    loader = RunSnapshotLoader(
        manifest_reader=InMemoryRunManifestStore(),
        artifact_reader=InMemoryArtifactStore(),
    )

    # 1. BRAT normalizer (with attributes and out-of-order second-order relation)
    brat_txt = "Claim text. Premise text. Objection text. Undercut text."
    brat_ann = (
        "T1\tClaim 0 11\tClaim text.\n"
        "T2\tProponent 12 25\tPremise text.\n"
        "T3\tOpponent 26 41\tObjection text.\n"
        "T4\tProponent 42 56\tUndercut text.\n"
        "A1\tIntensionalMode T3 attributed\n"
        "A2\tAttributedTo T3 opponent\n"
        "R2\tUNDERCUTS Arg1:T4 Arg2:R1\n"
        "R1\tATTACKS Arg1:T3 Arg2:T1\n"
        "R3\tSUPPORTS_ARG Arg1:T2 Arg2:T1"
    )
    brat_norm, brat_total, brat_fail = normalize_brat_prediction(
        brat_ann, text=brat_txt, doc_id="doc_brat", schema=ARG_MICROTEXTS_SCHEMA
    )
    assert brat_fail == 0
    assert brat_total == 9
    assert len(brat_norm["atoms"]) == 4
    assert len(brat_norm["relations"]) == 3
    opp = next(a for a in brat_norm["atoms"] if a["component_type"] == "Opponent")
    assert opp["intensional_mode"] == "attributed"
    assert opp["attributed_to"] == "opponent"
    und = next(r for r in brat_norm["relations"] if r["relation_type"] == "UNDERCUTS")
    assert und["undercuts_relation_id"] == "doc_brat::R1"

    # 2. GraPat XML normalizer (add hyperedge + opp + und)
    grapat_xml = """<arggraph id="micro_010">
      <edu id="e1">Main thesis.</edu>
      <edu id="e2">First premise.</edu>
      <edu id="e3">Second premise.</edu>
      <edu id="e4">Opponent objection.</edu>
      <edu id="e5">Undercutting point.</edu>
      <adu id="a1" type="pro"/>
      <adu id="a2" type="pro"/>
      <adu id="a3" type="pro"/>
      <adu id="a4" type="opp"/>
      <adu id="a5" type="pro"/>
      <edge id="s1" src="e1" trg="a1" type="seg"/>
      <edge id="s2" src="e2" trg="a2" type="seg"/>
      <edge id="s3" src="e3" trg="a3" type="seg"/>
      <edge id="s4" src="e4" trg="a4" type="seg"/>
      <edge id="s5" src="e5" trg="a5" type="seg"/>
      <edge id="c_und" src="a5" trg="c_reb" type="und"/>
      <edge id="c_sup" src="a2" trg="a1" type="sup"/>
      <edge id="c_add" src="a3" trg="c_sup" type="add"/>
      <edge id="c_reb" src="a4" trg="a1" type="reb"/>
    </arggraph>"""
    grapat_norm, _, grapat_fail = normalize_grapat_prediction(
        grapat_xml, doc_id="en::micro_010", schema=ARG_MICROTEXTS_SCHEMA
    )
    assert grapat_fail == 0
    assert len(grapat_norm["atoms"]) == 5
    g_sup = next(
        r for r in grapat_norm["relations"] if r["relation_type"] == "SUPPORTS_ARG"
    )
    assert len(g_sup["premise_ids"]) == 2
    g_und = next(
        r for r in grapat_norm["relations"] if r["relation_type"] == "UNDERCUTS"
    )
    assert g_und["undercuts_relation_id"] == "en::micro_010::c_reb"

    # 3. Argument JSONL normalizer
    jsonl_line = json.dumps(
        {
            "doc_id": "en::micro_020",
            "text": "Claim. Support. Objection. Undercut.",
            "components": [
                {"id": "c1", "text": "Claim.", "component_type": "Claim"},
                {"id": "c2", "text": "Support.", "component_type": "Proponent"},
                {
                    "id": "c3",
                    "text": "Objection.",
                    "component_type": "Opponent",
                    "intensional_mode": "attributed",
                    "attributed_to": "critic",
                },
                {"id": "c4", "text": "Undercut.", "component_type": "Proponent"},
            ],
            "relations": [
                {
                    "id": "r_und",
                    "source_id": "c4",
                    "undercuts_relation_id": "r_att",
                    "relation_type": "UNDERCUTS",
                },
                {
                    "id": "r_sup",
                    "premise_ids": ["c2", "c4"],
                    "target_id": "c1",
                    "relation_type": "SUPPORTS_ARG",
                },
                {
                    "id": "r_att",
                    "source_id": "c3",
                    "target_id": "c1",
                    "relation_type": "ATTACKS",
                },
            ],
        }
    )
    j_norm, _, j_fail = normalize_argument_jsonl_prediction(
        jsonl_line, schema=ARG_MICROTEXTS_SCHEMA
    )
    assert j_fail == 0
    assert len(j_norm["atoms"]) == 4
    j_und = next(r for r in j_norm["relations"] if r["relation_type"] == "UNDERCUTS")
    assert j_und["undercuts_relation_id"] == "en::micro_020::r_att"

    # Direct single-file BRAT + GraPat ingestion via RunSnapshotLoader
    brat_dir = tmp_path / "brat"
    brat_dir.mkdir()
    (brat_dir / "doc_brat.txt").write_text(brat_txt, encoding="utf-8")
    (brat_dir / "doc_brat.ann").write_text(brat_ann, encoding="utf-8")
    single_brat = ingest_external_baseline(
        brat_dir / "doc_brat.ann",
        loader=loader,
        schema=ARG_MICROTEXTS_SCHEMA,
        baseline_name="brat_sys",
    )
    assert single_brat.metadata["detected_format"] == "brat"
    assert len(single_brat.snapshot.argument_graph.atoms()) == 4

    grapat_dir = tmp_path / "grapat" / "en"
    grapat_dir.mkdir(parents=True)
    (grapat_dir / "micro_010.xml").write_text(grapat_xml, encoding="utf-8")
    grapat_bundle = ingest_external_baseline_bundle(
        tmp_path / "grapat",
        loader=loader,
        format="grapat",
        schema=ARG_MICROTEXTS_SCHEMA,
        baseline_name="grapat_sys",
    )
    assert "en::micro_010" in grapat_bundle
    assert len(grapat_bundle["en::micro_010"].snapshot.argument_graph.atoms()) == 5

    # 4. Feed per-document KG bundles through PerDocumentBenchmarkRunner + StatisticalComparisonEngine
    kg_bundle = _make_multi_doc_kg_bundle(count=4)
    kggen_sys_a = {
        doc_id: {
            "entities": [f"System {i}", f"Method {i}"],
            "relations": [[f"System {i}", "IMPLIES", f"Method {i}"]],
        }
        for i, doc_id in enumerate(kg_bundle.document_ids)
    }
    gt2kg_sys_b = {
        doc_id: {
            "predictions": (
                [{"sub": f"System {i}", "rel": "IMPLIES", "obj": f"Method {i}"}]
                if i % 2 == 0
                else []
            )
        }
        for i, doc_id in enumerate(kg_bundle.document_ids)
    }
    sys_a_path = tmp_path / "kggen_bundle.json"
    sys_b_path = tmp_path / "gt2kg_bundle.json"
    sys_a_path.write_text(json.dumps(kggen_sys_a), encoding="utf-8")
    sys_b_path.write_text(json.dumps(gt2kg_sys_b), encoding="utf-8")

    kg_suite = (
        EvaluationSuiteBuilder()
        .with_aligner(
            OptimalBipartiteTripleAligner(domain=EvaluationDomain.KNOWLEDGE_GRAPH)
        )
        .with_evaluator(StrictExactTripleEvaluator())
        .build()
    )
    kg_runner = PerDocumentBenchmarkRunner(
        manifest_config=BenchmarkRunManifestConfig(
            benchmark_id="kg_ext_test",
            prompt_regime="zero_tuning_schema_only",
        ),
        suite=kg_suite,
        checkpoint_dir=tmp_path / "ckpt_kg",
        stats_engine=StatisticalComparisonEngine(resamples=100, seed=42),
    )
    kg_report = await kg_runner.run(
        kg_bundle,
        [
            BenchmarkSystemSpec.from_external_bundle(
                "kggen_ext", sys_a_path, fmt="kggen", loader=loader, is_baseline=False
            ),
            BenchmarkSystemSpec.from_external_bundle(
                "gt2kg_ext", sys_b_path, fmt="gt2kg", loader=loader, is_baseline=True
            ),
        ],
    )
    assert len(kg_report.systems) == 2
    assert kg_report.comparisons
    assert kg_report.systems["kggen_ext"].cluster_series


def _assert_no_pipeline_import(py_path: Path) -> None:
    """Assert via AST that ``py_path`` never imports ``episteme_pipeline``."""
    tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("episteme_pipeline"), (
                    f"Forbidden episteme_pipeline import in {py_path}: {alias.name}"
                )
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith("episteme_pipeline"), (
                f"Forbidden episteme_pipeline import in {py_path}: {node.module}"
            )


@pytest.mark.asyncio
async def test_external_kggen_and_arg_mining_wrappers_end_to_end(
    tmp_path: Path,
) -> None:
    """Run both external wrappers end-to-end against offline mock LLMs and runner."""
    kggen_path = EXT_BASELINES_DIR / "kggen_wrapper.py"
    arg_path = EXT_BASELINES_DIR / "arg_mining_wrapper.py"
    _assert_no_pipeline_import(kggen_path)
    _assert_no_pipeline_import(arg_path)

    kggen_mod = _load_wrapper_module("test_ext_kggen_wrapper", kggen_path)
    arg_mod = _load_wrapper_module("test_ext_arg_mining_wrapper", arg_path)

    # 1. KGGen wrapper end-to-end
    kg_bundle = _make_multi_doc_kg_bundle(count=3)

    def _kg_mock_fn(output_cls: type[Any], prompt_args: dict[str, Any]) -> Any:
        passage = str(prompt_args.get("passage", ""))
        idx = next(i for i in range(3) if f"System {i}" in passage)
        if output_cls is kggen_mod.KGGenEntityListOutput:
            return kggen_mod.KGGenEntityListOutput(
                entities=[f"System {idx}", f"Method {idx}"]
            )
        return kggen_mod.KGGenRelationListOutput(
            relations=[[f"System {idx}", "IMPLIES", f"Method {idx}"]]
        )

    kg_out = tmp_path / "kggen_preds.json"
    kg_preds = await kggen_mod.run_kggen_wrapper_on_bundle(
        kg_bundle,
        _OracleStructuredLLM(response_fn=_kg_mock_fn),
        output_path=kg_out,
    )
    assert len(kg_preds) == 3
    assert kg_out.exists()

    kg_suite = (
        EvaluationSuiteBuilder()
        .with_aligner(
            OptimalBipartiteTripleAligner(domain=EvaluationDomain.KNOWLEDGE_GRAPH)
        )
        .with_evaluator(StrictExactTripleEvaluator())
        .build()
    )
    kg_runner = PerDocumentBenchmarkRunner(
        manifest_config=BenchmarkRunManifestConfig(
            benchmark_id="kg_wrapper_test",
            prompt_regime="zero_tuning_schema_only",
        ),
        suite=kg_suite,
        checkpoint_dir=tmp_path / "ckpt_wrap_kg",
    )
    kg_rep = await kg_runner.run(
        kg_bundle,
        [
            BenchmarkSystemSpec.from_external_bundle(
                "kggen_wrapper", kg_out, fmt="kggen", is_baseline=True
            )
        ],
    )
    kg_summary = kg_rep.systems["kggen_wrapper"]
    assert kg_summary.empty_prediction_rate == 0.0
    assert kg_summary.schema_parse_failure_rate == 0.0

    # 2. External Argument Mining wrapper end-to-end (JSONL + BRAT + GraPat)
    arg_bundle = _make_multi_doc_arg_bundle(count=3)
    oracle_arg = arg_mod.ExternalArgMiningOutput(
        components=[
            arg_mod.ExternalArgComponent(
                id="a1",
                text="Higher carbon taxes cut emissions.",
                component_type="Claim",
                intensional_mode="asserted",
            ),
            arg_mod.ExternalArgComponent(
                id="a2",
                text="Lower demand reinforces this effect.",
                component_type="Proponent",
                intensional_mode="asserted",
            ),
            arg_mod.ExternalArgComponent(
                id="a3",
                text="Carbon pricing shifts investment cleanly.",
                component_type="Proponent",
                intensional_mode="asserted",
            ),
            arg_mod.ExternalArgComponent(
                id="a4",
                text="Opponents argue taxes raise prices.",
                component_type="Opponent",
                intensional_mode="attributed",
                attributed_to="opponent",
            ),
            arg_mod.ExternalArgComponent(
                id="a5",
                text="Rebate schemes neutralize that objection.",
                component_type="Proponent",
                intensional_mode="asserted",
            ),
        ],
        relations=[
            arg_mod.ExternalArgRelation(
                id="r_sup",
                premise_ids=["a2", "a3"],
                target_id="a1",
                relation_type="SUPPORTS_ARG",
            ),
            arg_mod.ExternalArgRelation(
                id="r_att",
                source_id="a4",
                target_id="a1",
                relation_type="ATTACKS",
            ),
            arg_mod.ExternalArgRelation(
                id="r_und",
                source_id="a5",
                undercuts_relation_id="r_att",
                relation_type="UNDERCUTS",
            ),
        ],
    )
    arg_llm = _OracleStructuredLLM(
        responses={arg_mod.ExternalArgMiningOutput: oracle_arg}
    )

    arg_jsonl_out = tmp_path / "arg_preds.jsonl"
    await arg_mod.run_arg_mining_wrapper_on_bundle(
        arg_bundle, arg_llm, output_path=arg_jsonl_out, output_format="arg_jsonl"
    )
    assert arg_jsonl_out.exists()

    arg_grapat_out = tmp_path / "arg_grapat"
    await arg_mod.run_arg_mining_wrapper_on_bundle(
        arg_bundle, arg_llm, output_path=arg_grapat_out, output_format="grapat"
    )
    arg_brat_out = tmp_path / "arg_brat"
    await arg_mod.run_arg_mining_wrapper_on_bundle(
        arg_bundle, arg_llm, output_path=arg_brat_out, output_format="brat"
    )
    assert list(arg_grapat_out.rglob("*.xml"))
    assert list(arg_brat_out.rglob("*.ann"))

    aligner = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH, schema=ARG_MICROTEXTS_SCHEMA
    )
    arg_suite = (
        EvaluationSuiteBuilder()
        .with_aligner(aligner)
        .with_evaluator(
            ArgumentHypergraphEvaluator(schema=ARG_MICROTEXTS_SCHEMA, aligner=aligner)
        )
        .build()
    )
    arg_runner = PerDocumentBenchmarkRunner(
        manifest_config=BenchmarkRunManifestConfig(
            benchmark_id="arg_wrapper_test",
            prompt_regime="zero_tuning_schema_only",
        ),
        suite=arg_suite,
        checkpoint_dir=tmp_path / "ckpt_wrap_arg",
        stats_engine=StatisticalComparisonEngine(resamples=100, seed=7),
    )
    arg_report = await arg_runner.run(
        arg_bundle,
        [
            BenchmarkSystemSpec.from_external_bundle(
                "ext_arg_jsonl",
                arg_jsonl_out,
                fmt="arg_jsonl",
                schema=ARG_MICROTEXTS_SCHEMA,
                is_baseline=False,
            ),
            BenchmarkSystemSpec.from_external_bundle(
                "ext_arg_grapat",
                arg_grapat_out,
                fmt="grapat",
                schema=ARG_MICROTEXTS_SCHEMA,
                is_baseline=True,
            ),
            BenchmarkSystemSpec.from_external_bundle(
                "ext_arg_brat",
                arg_brat_out,
                fmt="brat",
                is_baseline=True,
            ),
        ],
    )
    assert arg_report.comparisons
    for sys_id in ("ext_arg_jsonl", "ext_arg_grapat", "ext_arg_brat"):
        summary = arg_report.systems[sys_id]
        assert summary.empty_prediction_rate == 0.0
        assert summary.schema_parse_failure_rate == 0.0


@pytest.mark.asyncio
async def test_few_shot_exemplar_and_type_validation_across_baselines() -> None:
    """FewShotExemplar models serialize cleanly and unsupported types raise TypeError."""
    chunk = L1Chunk(
        id="c0",
        text="Taxes cut emissions.",
        source_doc_id="d0",
        sequence_index=0,
        token_count=3,
    )
    exemplar = FewShotExemplar(
        source_split="dev",
        doc_id="dev_001",
        input_text="Carbon pricing reduces fuel demand.",
        expected_output={"components": [{"id": "a1", "component_type": "Claim"}]},
    )

    sp_llm = _OracleStructuredLLM(
        responses={SinglePassExtractionOutput: SinglePassExtractionOutput()}
    )
    sp = SinglePassStructuredLLMBaseline(
        models=EvalModelPorts(llm=sp_llm),
        schema=ARG_MICROTEXTS_SCHEMA,
        few_shot_examples=[exemplar],
    )
    await sp.run([chunk])
    assert "Carbon pricing reduces fuel demand." in sp_llm.rendered_prompts[0]
    assert '"component_type": "Claim"' in sp_llm.rendered_prompts[0]
    assert "{{" not in sp_llm.rendered_prompts[0]

    flat_llm = _OracleStructuredLLM(
        responses={FlatChunkOpenIEOutput: FlatChunkOpenIEOutput()}
    )
    flat = FlatLLMOpenIEBaseline(
        models=EvalModelPorts(llm=flat_llm),
        few_shot_examples=[exemplar],
    )
    await flat.run([chunk])
    assert "Carbon pricing reduces fuel demand." in flat_llm.rendered_prompts[0]

    with pytest.raises(TypeError, match="Unsupported few-shot exemplar type"):
        SinglePassStructuredLLMBaseline(
            models=EvalModelPorts(llm=sp_llm),
            few_shot_examples=[12345],  # type: ignore[list-item]
        )

    arg_mod = _load_wrapper_module(
        "test_ext_arg_mining_wrapper_fs", EXT_BASELINES_DIR / "arg_mining_wrapper.py"
    )

    class _SimpleBundle:
        direct_template = (
            "Types: {component_types}\nRels: {argument_relation_types}\n"
            "{few_shot_block}Text: {passage}"
        )

        def fingerprint(self) -> dict[str, str]:
            return {"name": "simple_bundle"}

    arg_llm = _OracleStructuredLLM(
        responses={arg_mod.ExternalArgMiningOutput: arg_mod.ExternalArgMiningOutput()}
    )
    wrapper = arg_mod.ExternalLLMArgMiningWrapper(
        arg_llm,
        schema=ARG_MICROTEXTS_SCHEMA,
        prompt_template=_SimpleBundle(),
        task_framing="Respect {literal} brackets in framing.",
        few_shot_examples=[exemplar],
    )
    await wrapper.extract_document("Taxes cut emissions.", doc_id="en::d0")
    rendered = arg_llm.rendered_prompts[0]
    assert "Respect {literal} brackets in framing." in rendered
    assert "Carbon pricing reduces fuel demand." in rendered
    assert '"component_type": "Claim"' in rendered
    assert (
        json.dumps(
            {
                "input": exemplar.input_text,
                "output": exemplar.expected_output,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        in rendered
    )
    assert "{{" not in rendered
    assert len(wrapper.prompt_fingerprint) == 64

    with pytest.raises(TypeError, match="Unsupported few-shot exemplar type"):
        arg_mod.ExternalLLMArgMiningWrapper(
            arg_llm,
            few_shot_examples=[12345],  # type: ignore[list-item]
        )


@pytest.mark.asyncio
async def test_adapted_prompt_bundle_disk_cache_determinism(tmp_path: Path) -> None:
    """Two fresh adapted baselines wrapping StructuredPromptBundle share disk cache hits."""
    from episteme_pipeline.llm.cache import DiskCachedStructuredLLM
    from episteme_pipeline.prompts.models import StructuredPromptBundle

    chunk = L1Chunk(
        id="c0",
        text="Taxes cut emissions.",
        source_doc_id="d0",
        sequence_index=0,
        token_count=3,
    )
    exemplar = FewShotExemplar(
        source_split="dev",
        doc_id="dev_001",
        input_text="Sample input.",
        expected_output={"atoms": []},
    )
    bundle = StructuredPromptBundle(
        direct_template=(
            "Nodes: {node_types}\nRels: {relation_types}\n"
            "Comps: {component_types}\nArgRels: {argument_relation_types}\n"
            "Passage:\n{passage}\n"
        ),
        name="tier1_test_bundle",
        version="1.0",
    )

    inner_llm = _OracleStructuredLLM(
        responses={SinglePassExtractionOutput: SinglePassExtractionOutput()}
    )
    cached_llm = DiskCachedStructuredLLM(inner_llm, cache_dir=tmp_path / "llm_cache")

    baseline_a = SinglePassStructuredLLMBaseline(
        models=EvalModelPorts(llm=cached_llm),
        schema=ARG_MICROTEXTS_SCHEMA,
        prompt_template=bundle,
        task_framing="Be strict.",
        few_shot_examples=[exemplar],
    )
    baseline_b = SinglePassStructuredLLMBaseline(
        models=EvalModelPorts(llm=cached_llm),
        schema=ARG_MICROTEXTS_SCHEMA,
        prompt_template=bundle,
        task_framing="Be strict.",
        few_shot_examples=[exemplar],
    )

    await baseline_a.run([chunk])
    await baseline_b.run([chunk])

    assert len(inner_llm.rendered_prompts) == 1
    assert "_AdaptedPromptBundle object at 0x" not in inner_llm.rendered_prompts[0]
    assert "Be strict." in inner_llm.rendered_prompts[0]
    assert "Sample input." in inner_llm.rendered_prompts[0]


def test_from_baseline_auto_discovers_prompt_fingerprint() -> None:
    """BenchmarkSystemSpec.from_baseline() populates prompt_fingerprint automatically."""
    llm = _OracleStructuredLLM(
        responses={SinglePassExtractionOutput: SinglePassExtractionOutput()}
    )
    baseline = SinglePassStructuredLLMBaseline(
        models=EvalModelPorts(llm=llm),
        schema=ARG_MICROTEXTS_SCHEMA,
        task_framing="Strict framing.",
    )
    spec = BenchmarkSystemSpec.from_baseline("sp_auto", baseline)
    assert spec.prompt_fingerprint == baseline.prompt_fingerprint


def test_brat_discontinuous_span_uses_outer_bounds() -> None:
    """Discontinuous BRAT spans merge into [min_start, max_end] without truncating."""
    brat_txt = "Alpha beta gamma delta epsilon."
    brat_ann = "T1\tClaim 0 5;17 22\tAlpha delta\n"
    norm, total, fail = normalize_brat_prediction(
        brat_ann, text=brat_txt, doc_id="doc_disc", schema=ARG_MICROTEXTS_SCHEMA
    )
    assert total == 1
    assert fail == 0
    anchor = norm["atoms"][0]["text_anchor"]
    assert anchor["char_start"] == 0
    assert anchor["char_end"] == 22
