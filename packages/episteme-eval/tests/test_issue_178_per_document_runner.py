"""Offline deterministic tests for ISSUE-178.

Covers:
1. ``BenchmarkBundle.slice_document()`` / ``iter_document_bundles()`` across all
   Tier-1 adapters (SciERC, Re-DocRED, Text2KGBench, Arg-Microtexts with ``add``
   hyperedges and ``und`` higher-order undercutters, AbstRCT, and SciFact).
2. ``load_scierc(..., granularity="entity")`` coreference collapse matching
   Re-DocRED ``vertexSet`` semantics vs. ``granularity="mention"``.
3. Text2KGBench ``"Entity"`` sentinel and neutral untyped alignment inside
   ``score_node_pair`` and ``OptimalBipartiteTripleAligner``.
4. Resumable ``PerDocumentBenchmarkRunner`` across ``N = 25`` synthetic docs
   with mid-run interruption/resume, ``ClusterMetricSeries(low_power=False)``,
   paired ``StatisticalComparisonEngine`` report, ``ParetoFrontierReport``,
   ``empty_prediction_rate``, ``schema_parse_failure_rate``, and prompt-regime
   provenance/leakage guards.
5. ``benchmarks/shared/fetch_datasets.py --verify`` failing fast on bad or
   missing SHA-256 checksums.
6. ``YamlBundlePromptProvider`` loading ``benchmarks/shared/prompts_domain_neutral.yaml``.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest
from episteme_contracts.domain import L2Entity, L2Triple
from episteme_contracts.evaluation import (
    BenchmarkRunManifestConfig,
    CostLatencyProfile,
    EvaluationDomain,
    FewShotExemplar,
    PromptLockManifest,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.runs import RunUsageSummary
from episteme_eval.alignment.scoring import score_node_pair
from episteme_eval.alignment.triple_aligner import OptimalBipartiteTripleAligner
from episteme_eval.baselines.base import build_baseline_snapshot
from episteme_eval.benchmarks import (
    SCIERC_SCHEMA,
    BenchmarkBundle,
    load_abstrct,
    load_arg_microtexts,
    load_redocred,
    load_scierc,
    load_scifact,
    load_text2kgbench,
)
from episteme_eval.evaluators import (
    SemanticTripleAlignScorer,
    StrictExactTripleEvaluator,
)
from episteme_eval.hydration.snapshot import RunSnapshot
from episteme_eval.orchestration import (
    BenchmarkSystemSpec,
    DocumentExecutionOutput,
    EvaluationSuiteBuilder,
    PerDocumentBenchmarkRunner,
)
from episteme_eval.statistics import (
    ParetoEfficiencyEvaluator,
    StatisticalComparisonEngine,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


def _load_fetch_datasets_module() -> Any:
    """Import ``benchmarks/shared/fetch_datasets.py`` dynamically for unit tests."""
    script_path = REPO_ROOT / "benchmarks" / "shared" / "fetch_datasets.py"
    spec = importlib.util.spec_from_file_location("fetch_datasets", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_kg_snapshot(
    *,
    run_id: str,
    doc_bundle: BenchmarkBundle,
    entities: tuple[L2Entity, ...],
    triples: tuple[L2Triple, ...],
    cost_usd: float = 0.0,
    wall_clock_seconds: float = 0.01,
) -> tuple[RunSnapshot, CostLatencyProfile]:
    """Construct an immutable minimal KG ``RunSnapshot`` for mock runner tests."""
    local = [t for t in triples if t.scope == "local"]
    glob = [t for t in triples if t.scope == "global"]
    snapshot, _ = build_baseline_snapshot(
        run_id=run_id,
        baseline_name="mock",
        baseline_fingerprint="mock_fp",
        schema=doc_bundle.schema_config,
        documents=doc_bundle.documents,
        chunks=doc_bundle.chunks,
        entities=entities,
        local_triples=local,
        global_triples=glob,
        usage_summary=RunUsageSummary(
            estimated_billed_cost_usd=cost_usd,
            estimated_total_cost_usd=cost_usd,
        ),
        wall_clock_seconds=wall_clock_seconds,
    )
    cost = CostLatencyProfile(
        wall_clock_seconds=wall_clock_seconds,
        estimated_billed_cost_usd=cost_usd,
        estimated_total_cost_usd=cost_usd,
    )
    return snapshot, cost


def _write_synthetic_scierc(path: Path, n_docs: int) -> Path:
    """Write ``n_docs`` synthetic SciERC JSONL rows with coreference clusters."""
    rows = [
        {
            "doc_key": f"doc_{i:02d}",
            "sentences": [
                [f"Model{i}", "improves", f"Task{i}", "."],
                ["It", "reaches", "high", f"Metric{i}", "."],
            ],
            "ner": [
                [[0, 0, "Method"], [2, 2, "Task"]],
                [[4, 4, "Generic"], [7, 7, "Metric"]],
            ],
            "relations": [
                [[0, 0, 2, 2, "USED-FOR"]],
                [[4, 4, 7, 7, "EVALUATE-FOR"]],
            ],
            "clusters": [[[0, 0], [4, 4]]],
        }
        for i in range(n_docs)
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    return path


def _assert_clean_partition(bundle: BenchmarkBundle) -> None:
    """Assert every document slice is disjoint and preserves schema_config."""
    slices = list(bundle.iter_document_bundles())
    expected_ids = tuple(
        dict.fromkeys(bundle.document_ids or tuple(d.id for d in bundle.documents))
    )
    assert tuple(s.document_ids[0] for s in slices) == expected_ids

    seen_chunks: set[str] = set()
    seen_entities: set[str] = set()
    seen_atoms: set[str] = set()
    seen_relations: set[str] = set()

    for s in slices:
        doc_id = s.document_ids[0]
        assert s.schema_config == bundle.schema_config
        assert s.dataset_id == bundle.dataset_id
        assert len(s.document_ids) == 1

        chunk_ids = {c.id for c in s.chunks}
        assert all(c.source_doc_id == doc_id for c in s.chunks)
        assert not (seen_chunks & chunk_ids)
        seen_chunks |= chunk_ids

        ent_ids = {e.id for e in s.entities}
        assert not (seen_entities & ent_ids)
        seen_entities |= ent_ids
        for t in s.triples:
            assert t.subject_id in ent_ids
            assert t.object_id in ent_ids

        atom_ids = {a.id for a in s.atoms}
        assert not (seen_atoms & atom_ids)
        seen_atoms |= atom_ids
        rel_ids = {r.relation_id for r in s.relations}
        assert not (seen_relations & rel_ids)
        seen_relations |= rel_ids
        for r in s.relations:
            assert all(pid in atom_ids for pid in r.effective_premise_ids)
            if r.undercuts_relation_id is not None:
                assert r.undercuts_relation_id in rel_ids
            else:
                assert r.target_id in atom_ids or r.target_id in rel_ids

        raw_clusters = s.metadata.get("coreference_clusters")
        if isinstance(raw_clusters, dict):
            assert set(raw_clusters.keys()) <= {doc_id}

    assert seen_chunks == {c.id for c in bundle.chunks}
    assert seen_entities == {e.id for e in bundle.entities}
    assert seen_atoms == {a.id for a in bundle.atoms}
    assert seen_relations == {r.relation_id for r in bundle.relations}


def test_iter_document_bundles_partitions_all_tier1_adapters(tmp_path: Path) -> None:
    """Verify zero cross-doc leakage across all six Tier-1 benchmark adapters."""
    # 1. SciERC
    scierc_file = _write_synthetic_scierc(tmp_path / "scierc.jsonl", 3)
    scierc_bundle = load_scierc(scierc_file, granularity="entity")
    _assert_clean_partition(scierc_bundle)
    with pytest.raises(KeyError):
        scierc_bundle.slice_document("does_not_exist")

    # 2. Re-DocRED
    redocred_file = tmp_path / "redocred.json"
    rel_info_file = tmp_path / "rel_info.json"
    rel_info_file.write_text(json.dumps({"P17": "country"}), encoding="utf-8")
    redocred_file.write_text(
        json.dumps(
            [
                {
                    "title": f"Wiki_{i}",
                    "sents": [[f"Alice{i}", "lives", "in", f"City{i}", "."]],
                    "vertexSet": [
                        [
                            {
                                "name": f"Alice{i}",
                                "sent_id": 0,
                                "pos": [0, 1],
                                "type": "PER",
                            }
                        ],
                        [
                            {
                                "name": f"City{i}",
                                "sent_id": 0,
                                "pos": [3, 4],
                                "type": "LOC",
                            }
                        ],
                    ],
                    "labels": [{"h": 0, "t": 1, "r": "P17"}],
                }
                for i in range(3)
            ]
        ),
        encoding="utf-8",
    )
    redocred_bundle = load_redocred(redocred_file, rel_info_path=rel_info_file)
    _assert_clean_partition(redocred_bundle)

    # 3. Text2KGBench
    t2kg_file = tmp_path / "t2kg.jsonl"
    t2kg_file.write_text(
        "\n".join(
            json.dumps(
                {
                    "id": f"t2_{i}",
                    "sent": f"Person{i} was born in Place{i}.",
                    "triples": [
                        {"sub": f"Person{i}", "rel": "bornIn", "obj": f"Place{i}"}
                    ],
                }
            )
            for i in range(3)
        ),
        encoding="utf-8",
    )
    t2_bundle = load_text2kgbench(t2kg_file)
    _assert_clean_partition(t2_bundle)
    assert t2_bundle.metadata["untyped_gold_entities"] is True
    assert all(ent.label == "Entity" for ent in t2_bundle.entities)

    # 4. Arg-Microtexts (including `add` hyperedge & `und` higher-order undercutter)
    micro_dir = tmp_path / "micro" / "en"
    micro_dir.mkdir(parents=True)
    for i in range(2):
        (micro_dir / f"m{i}.xml").write_text(
            f"""<?xml version='1.0' encoding='UTF-8'?>
<arggraph id="m{i}">
  <edu id="e1">Claim {i} holds.</edu>
  <edu id="e2">Premise A{i}.</edu>
  <edu id="e3">Premise B{i}.</edu>
  <edu id="e4">Exception {i} undercuts.</edu>
  <adu id="a1" type="pro"/>
  <adu id="a2" type="pro"/>
  <adu id="a3" type="pro"/>
  <adu id="a4" type="opp"/>
  <edge id="s1" src="e1" trg="a1" type="seg"/>
  <edge id="s2" src="e2" trg="a2" type="seg"/>
  <edge id="s3" src="e3" trg="a3" type="seg"/>
  <edge id="s4" src="e4" trg="a4" type="seg"/>
  <edge id="r1" src="a2" trg="a1" type="sup"/>
  <edge id="r2" src="a3" trg="r1" type="add"/>
  <edge id="r3" src="a4" trg="r1" type="und"/>
</arggraph>""",
            encoding="utf-8",
        )
    arg_bundle = load_arg_microtexts(micro_dir)
    _assert_clean_partition(arg_bundle)
    # Confirm higher-order undercutter survived per-document slicing
    for s in arg_bundle.iter_document_bundles():
        assert any(r.undercuts_relation_id is not None for r in s.relations)

    # 5. AbstRCT BRAT pairs
    abs_dir = tmp_path / "abstrct"
    abs_dir.mkdir()
    for i in range(2):
        txt = f"Drug{i} helps. Trial{i} showed recovery."
        (abs_dir / f"abs_{i}.txt").write_text(txt, encoding="utf-8")
        (abs_dir / f"abs_{i}.ann").write_text(
            f"T1\tMajorClaim 0 {len(f'Drug{i} helps.')}\tDrug{i} helps.\n"
            f"T2\tPremise {len(f'Drug{i} helps.') + 1} {len(txt)}\tTrial{i} showed recovery.\n"
            "R1\tSupport Arg1:T2 Arg2:T1\n",
            encoding="utf-8",
        )
    abs_bundle = load_abstrct(abs_dir)
    _assert_clean_partition(abs_bundle)

    # 6. SciFact
    corpus_file = tmp_path / "corpus.jsonl"
    claims_file = tmp_path / "claims.jsonl"
    corpus_file.write_text(
        "\n".join(
            json.dumps(
                {"doc_id": i, "title": f"Paper {i}", "abstract": [f"Sentence {i}."]}
            )
            for i in range(2)
        ),
        encoding="utf-8",
    )
    claims_file.write_text(
        "\n".join(
            json.dumps(
                {
                    "id": i,
                    "claim": f"Claim {i}.",
                    "cited_doc_ids": [i],
                    "evidence": {str(i): [{"sentences": [0], "label": "SUPPORT"}]},
                }
            )
            for i in range(2)
        ),
        encoding="utf-8",
    )
    scifact_bundle = load_scifact(claims_file, corpus_path=corpus_file)
    _assert_clean_partition(scifact_bundle)


def test_scierc_entity_granularity_collapses_coreference_clusters(
    tmp_path: Path,
) -> None:
    """Verify entity mode collapses coreferent mentions matching vertexSet semantics."""
    path = tmp_path / "sci_coref.jsonl"
    row = {
        "doc_key": "coref_doc",
        "sentences": [
            ["BERT", "improves", "NER", "."],
            ["It", "outperforms", "CRF", "on", "NER", "."],
        ],
        "ner": [
            [[0, 0, "Method"], [2, 2, "Task"]],
            [[4, 4, "Generic"], [6, 6, "Method"], [8, 8, "Task"]],
        ],
        "relations": [
            [[0, 0, 2, 2, "USED-FOR"]],
            [[4, 4, 8, 8, "USED-FOR"], [4, 4, 6, 6, "COMPARE"]],
        ],
        "clusters": [
            [[0, 0], [4, 4]],  # BERT (Method) + It (Generic) -> canonical BERT / Method
            [[2, 2], [8, 8]],  # NER + NER -> canonical NER / Task
        ],
    }
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")

    ent_bundle = load_scierc(path, granularity="entity")
    men_bundle = load_scierc(path, granularity="mention")

    assert men_bundle.metadata["granularity"] == "mention"
    assert len(men_bundle.entities) == 5
    assert len(men_bundle.triples) == 3

    assert ent_bundle.metadata["granularity"] == "entity"
    assert len(ent_bundle.entities) == 3
    by_name = {e.name: e for e in ent_bundle.entities}
    assert set(by_name.keys()) == {"BERT", "NER", "CRF"}
    assert by_name["BERT"].label == "Method"
    assert by_name["NER"].label == "Task"
    assert by_name["CRF"].label == "Method"

    # Duplicate USED-FOR triple between BERT and NER collapses to 1 edge
    assert len(ent_bundle.triples) == 2
    by_pred = {t.predicate: t for t in ent_bundle.triples}
    assert set(by_pred.keys()) == {"USED-FOR", "COMPARE"}
    assert by_pred["USED-FOR"].subject_id == by_name["BERT"].id
    assert by_pred["USED-FOR"].object_id == by_name["NER"].id
    # BERT and NER co-occur in sentence 0 -> local scope
    assert by_pred["USED-FOR"].scope == "local"
    assert by_pred["COMPARE"].scope == "local"

    with pytest.raises(ValueError, match="granularity"):
        load_scierc(path, granularity="invalid")  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_untyped_gold_entities_scored_neutrally(tmp_path: Path) -> None:
    """Verify 'Entity' sentinel and ignore_node_types=True stay type-neutral."""
    exact_score, exact_bd = score_node_pair(
        "London", "London", pred_type="City", ref_type="Entity"
    )
    assert exact_score == pytest.approx(1.0)
    assert exact_bd["type_compatibility"] == pytest.approx(1.0)

    # Partial lexical overlap must not be inflated or penalized by type mismatch
    score_entity, bd_entity = score_node_pair(
        "New York City", "New York", pred_type="City", ref_type="Entity"
    )
    score_ignored, bd_ignored = score_node_pair(
        "New York City",
        "New York",
        pred_type="City",
        ref_type="Person",
        ignore_node_types=True,
    )
    score_mismatch, _ = score_node_pair(
        "New York City", "New York", pred_type="City", ref_type="Person"
    )
    assert score_entity == pytest.approx(score_ignored, abs=1e-6)
    assert bd_entity["type_compatibility"] == pytest.approx(1.0)
    assert bd_ignored["type_compatibility"] == pytest.approx(1.0)
    assert score_entity == pytest.approx(2.0 / 3.0, abs=1e-6)
    assert score_entity > score_mismatch

    # OptimalBipartiteTripleAligner forwards ignore_node_types
    t2_path = tmp_path / "t2.jsonl"
    t2_path.write_text(
        json.dumps(
            {
                "id": "item_0",
                "sent": "Ada Lovelace was born in London.",
                "triples": [{"sub": "Ada Lovelace", "rel": "bornIn", "obj": "London"}],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    gold = load_text2kgbench(t2_path)
    pred_ents = tuple(
        e.model_copy(update={"label": "City" if e.name == "London" else "Person"})
        for e in gold.entities
    )
    pred_view = gold.model_copy(
        update={"entities": pred_ents}
    ).to_knowledge_graph_view()
    ref_view = gold.to_knowledge_graph_view()

    aligner = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        schema=gold.schema_config,
        ignore_node_types=True,
    )
    assert aligner.fingerprint()["ignore_node_types"] is True
    alignment = await aligner.align(pred_view, ref_view, run_id="r1", dataset_id="t2")
    assert all(na.similarity == pytest.approx(1.0) for na in alignment.node_alignments)


@pytest.mark.asyncio
async def test_per_document_runner_resume_and_statistics_over_25_docs(
    tmp_path: Path,
) -> None:
    """Verify N=25 run with mid-run interruption, resume, CIs (low_power=False), and parity."""
    scierc_path = _write_synthetic_scierc(tmp_path / "scierc_25.jsonl", 25)
    bundle = load_scierc(scierc_path, granularity="entity")
    assert len(bundle.document_ids) == 25

    # Leakage guard fails fast before running any document
    leaking_manifest = BenchmarkRunManifestConfig(
        benchmark_id="leak_test",
        prompt_regime="dev_adapted_prompt",
        baseline_prompt_fp="bl_fp",
        few_shot_exemplars=(
            FewShotExemplar(
                source_split="dev",
                doc_id="doc_03",
                input_text="Sample.",
                expected_output="{}",
            ),
        ),
        baseline_few_shot_exemplars=(
            FewShotExemplar(
                source_split="dev",
                doc_id="doc_03",
                input_text="Sample.",
                expected_output="{}",
            ),
        ),
    )
    suite = (
        EvaluationSuiteBuilder()
        .with_aligner(
            OptimalBipartiteTripleAligner(
                domain=EvaluationDomain.KNOWLEDGE_GRAPH,
                schema=SCIERC_SCHEMA,
            )
        )
        .with_evaluator(StrictExactTripleEvaluator(schema=SCIERC_SCHEMA))
        .with_evaluator(SemanticTripleAlignScorer())
        .build()
    )
    with pytest.raises(ValueError, match="Test-split leakage"):
        await PerDocumentBenchmarkRunner(
            manifest_config=leaking_manifest, suite=suite
        ).run(
            bundle,
            [
                BenchmarkSystemSpec.from_callable(
                    "sys",
                    lambda b, rid: _unreachable(b, rid),
                )
            ],
        )

    async def _unreachable(b: BenchmarkBundle, rid: str) -> DocumentExecutionOutput:
        raise AssertionError(f"Should not execute {rid} for {b.dataset_id}")

    ep_fp = stable_fingerprint({"profile": "prompts_domain_neutral"})
    bl_fp = stable_fingerprint({"profile": "tier1_baseline"})
    manifest_cfg = BenchmarkRunManifestConfig(
        benchmark_id="scierc_mock_25",
        prompt_regime="zero_tuning_schema_only",
        prompt_profile_name="prompts_domain_neutral",
        episteme_prompt_fp=ep_fp,
        baseline_prompt_fp=bl_fp,
    )
    lock = PromptLockManifest(
        prompt_regime="zero_tuning_schema_only",
        episteme_prompt_fp=ep_fp,
        baseline_prompt_fp=bl_fp,
        prompt_profile_name="prompts_domain_neutral",
    )

    ckpt_dir = tmp_path / "ckpts"
    calls: dict[str, list[str]] = {"baseline": [], "episteme": []}
    crash_enabled = {"active": True}

    async def _run_baseline(
        doc_bundle: BenchmarkBundle, run_id: str
    ) -> DocumentExecutionOutput:
        doc_id = doc_bundle.document_ids[0]
        calls["baseline"].append(doc_id)
        idx = int(doc_id.split("_")[1])
        # Produce partial predictions (missing 1 triple on even docs, empty on doc_00)
        if idx == 0:
            ents: tuple[L2Entity, ...] = ()
            triples: tuple[L2Triple, ...] = ()
            parse_failed = True
        else:
            ents = doc_bundle.entities
            triples = doc_bundle.triples[:1] if idx % 2 == 0 else doc_bundle.triples
            parse_failed = False
        snap, cost = _make_kg_snapshot(
            run_id=run_id,
            doc_bundle=doc_bundle,
            entities=ents,
            triples=triples,
            cost_usd=0.01,
            wall_clock_seconds=0.02,
        )
        return DocumentExecutionOutput(
            snapshot=snap,
            cost_profile=cost,
            schema_parse_failed=parse_failed,
        )

    async def _run_episteme(
        doc_bundle: BenchmarkBundle, run_id: str
    ) -> DocumentExecutionOutput:
        doc_id = doc_bundle.document_ids[0]
        if crash_enabled["active"] and len(calls["episteme"]) >= 12:
            raise RuntimeError("Simulated mid-run interruption after 12 docs")
        calls["episteme"].append(doc_id)
        snap, cost = _make_kg_snapshot(
            run_id=run_id,
            doc_bundle=doc_bundle,
            entities=doc_bundle.entities,
            triples=doc_bundle.triples,
            cost_usd=0.02,
            wall_clock_seconds=0.03,
        )
        return DocumentExecutionOutput(
            snapshot=snap,
            cost_profile=cost,
        )

    systems = [
        BenchmarkSystemSpec.from_callable(
            "baseline",
            _run_baseline,
            label="Tier-1 Baseline",
            kind="tier1_baseline",
            is_baseline=True,
            prompt_fingerprint=bl_fp,
        ),
        BenchmarkSystemSpec.from_callable(
            "episteme",
            _run_episteme,
            label="Episteme",
            kind="pipeline",
            is_baseline=False,
            prompt_fingerprint=ep_fp,
        ),
    ]

    runner = PerDocumentBenchmarkRunner(
        manifest_config=manifest_cfg,
        suite=suite,
        prompt_lock=lock,
        stats_engine=StatisticalComparisonEngine(resamples=300, seed=7),
        pareto_evaluator=ParetoEfficiencyEvaluator(),
        checkpoint_dir=ckpt_dir,
        primary_metric_name="edge_micro_f1",
    )

    with pytest.raises(RuntimeError, match="Simulated mid-run interruption"):
        await runner.run(bundle, systems)
    assert len(calls["baseline"]) == 25
    assert len(calls["episteme"]) == 12

    # Resume from identical checkpoint_dir
    crash_enabled["active"] = False
    report = await runner.run(bundle, systems)

    assert len(calls["baseline"]) == 25  # All 25 resumed
    assert len(calls["episteme"]) == 25  # Remaining 13 executed
    assert report.document_count == 25
    assert report.prompt_regime == "zero_tuning_schema_only"
    assert report.episteme_prompt_fp == ep_fp
    assert report.baseline_prompt_fp == bl_fp
    assert (ckpt_dir / "prompt_lock.json").is_file()

    base_summary = report.systems["baseline"]
    ep_summary = report.systems["episteme"]
    assert base_summary.resumed_doc_count == 25
    assert base_summary.executed_doc_count == 0
    assert ep_summary.resumed_doc_count == 12
    assert ep_summary.executed_doc_count == 13
    assert base_summary.empty_prediction_rate == pytest.approx(1.0 / 25.0, abs=1e-6)
    assert base_summary.schema_parse_failure_rate == pytest.approx(1.0 / 25.0, abs=1e-6)
    assert ep_summary.empty_prediction_rate == pytest.approx(0.0)
    assert ep_summary.schema_parse_failure_rate == pytest.approx(0.0)

    # Provenance records prompt regime and fingerprints
    assert ep_summary.provenance.prompt_regime == "zero_tuning_schema_only"
    assert ep_summary.provenance.episteme_prompt_fp == ep_fp
    assert ep_summary.provenance.baseline_prompt_fp == bl_fp

    # Every aggregated metric has N=25 and low_power=False
    edge_f1 = ep_summary.metric_by_name(
        "edge_micro_f1", domain=EvaluationDomain.KNOWLEDGE_GRAPH
    )
    assert edge_f1 is not None
    assert edge_f1.value == pytest.approx(1.0, abs=1e-6)
    assert edge_f1.sample_size == 25
    assert edge_f1.low_power is False
    assert edge_f1.ci is not None and edge_f1.ci.low_power is False

    # Paired statistical comparison and Pareto frontier emitted
    assert len(report.comparisons) == 1
    assert report.pareto_frontier is not None
    assert set(report.pareto_frontier.frontier_run_ids) == {"baseline", "episteme"}


def test_fetch_datasets_verify_enforces_sha256(tmp_path: Path) -> None:
    """Verify fetch_datasets.py --verify passes on match and fails fast on mismatch."""
    fetch_mod = _load_fetch_datasets_module()
    ds_dir = tmp_path / "data" / "demo"
    ds_dir.mkdir(parents=True)
    payload_file = ds_dir / "test.json"
    good_bytes = b'{"doc_key": "d1"}\n'
    payload_file.write_bytes(good_bytes)
    good_sha = hashlib.sha256(good_bytes).hexdigest()

    manifest_path = tmp_path / "datasets.yaml"
    manifest_path.write_text(
        json.dumps(
            {
                "version": "1.0.0",
                "datasets": {
                    "demo": {
                        "tier": "tier1_external",
                        "destination_dir": "data/demo",
                        "files": [
                            {
                                "filename": "test.json",
                                "url": "https://example.invalid/test.json",
                                "sha256": good_sha,
                                "required": True,
                            }
                        ],
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    assert (
        fetch_mod.main(
            [
                "--manifest",
                str(manifest_path),
                "--base-dir",
                str(tmp_path),
                "--verify",
            ]
        )
        == 0
    )

    # Corrupt the file -> must fail fast
    payload_file.write_bytes(b'{"doc_key": "CORRUPTED"}\n')
    with pytest.raises(fetch_mod.DatasetVerificationError, match="SHA-256 mismatch"):
        fetch_mod.verify_datasets(manifest_path, base_dir=tmp_path)
    assert (
        fetch_mod.main(
            [
                "--manifest",
                str(manifest_path),
                "--base-dir",
                str(tmp_path),
                "--verify",
            ]
        )
        == 1
    )

    # Missing required file -> must fail fast
    payload_file.unlink()
    with pytest.raises(
        fetch_mod.DatasetVerificationError, match="Missing required file"
    ):
        fetch_mod.verify_datasets(manifest_path, base_dir=tmp_path)


def test_fetch_datasets_refuses_unpinned_and_manual_downloads(tmp_path: Path) -> None:
    """Verify --fetch never writes unpinned or manual entries onto target paths."""
    fetch_mod = _load_fetch_datasets_module()
    unpinned_manifest = tmp_path / "unpinned.yaml"
    unpinned_manifest.write_text(
        json.dumps(
            {
                "version": "1.0.0",
                "datasets": {
                    "unpinned": {
                        "tier": "tier1_external",
                        "destination_dir": "data/unpinned",
                        "files": [
                            {
                                "filename": "split.json",
                                "url": "https://example.invalid/split.json",
                                "acquisition": "direct",
                                "sha256": "",
                                "required": True,
                            }
                        ],
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(
        fetch_mod.DatasetVerificationError, match="without a pinned SHA-256"
    ):
        fetch_mod.fetch_datasets(unpinned_manifest, base_dir=tmp_path)
    assert not (tmp_path / "data" / "unpinned" / "split.json").exists()

    manual_manifest = tmp_path / "manual.yaml"
    manual_manifest.write_text(
        json.dumps(
            {
                "version": "1.0.0",
                "datasets": {
                    "manual_ds": {
                        "tier": "tier1_external",
                        "destination_dir": "data/manual_ds",
                        "files": [
                            {
                                "filename": "repo_split.jsonl",
                                "url": "https://github.com/example/repo",
                                "acquisition": "manual",
                                "sha256": "",
                                "required": True,
                            }
                        ],
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(
        fetch_mod.DatasetVerificationError, match="requires manual acquisition"
    ):
        fetch_mod.fetch_datasets(manual_manifest, base_dir=tmp_path)
    assert not (tmp_path / "data" / "manual_ds" / "repo_split.jsonl").exists()


def _load_run_benchmark_module() -> Any:
    """Import ``benchmarks/shared/run_benchmark.py`` dynamically for unit tests."""
    script_path = REPO_ROOT / "benchmarks" / "shared" / "run_benchmark.py"
    spec = importlib.util.spec_from_file_location("run_benchmark", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _InMemoryManifestReader:
    """Minimal ``RunManifestReader`` storing manifests in memory for tests."""

    def __init__(self) -> None:
        self.manifests: dict[str, Any] = {}

    def read_manifest(self, run_id: str) -> Any:
        return self.manifests.get(run_id)


class _InMemoryArtifactReader:
    """Minimal ``ArtifactReader`` storing artifact envelopes in memory for tests."""

    def __init__(self) -> None:
        self.by_run: dict[str, list[Any]] = {}

    async def list_run_artifacts(self, run_id: str) -> list[Any]:
        return list(self.by_run.get(run_id, ()))

    async def get_artifact(self, artifact_id: str) -> Any:
        for envs in self.by_run.values():
            for env in envs:
                if env.artifact_id == artifact_id:
                    return env
        return None

    async def list_conformal_decisions(self, run_id: str) -> list[Any]:
        del run_id
        return []


class _MockSinglePassLLM:
    """Minimal deterministic ``StructuredLLM`` returning valid Tier-1 JSON outputs."""

    model_name = "mock-tier1-llm"

    def fingerprint(self) -> dict[str, Any]:
        return {"class": "_MockSinglePassLLM", "model_name": self.model_name}

    async def predict_text(
        self,
        prompt: Any,
        llm_kwargs: dict[str, Any] | None = None,
        **prompt_args: Any,
    ) -> str:
        del prompt, llm_kwargs, prompt_args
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
        del prompt_bundle, strategy, fallback_behavior, llm_kwargs, prompt_args
        return output_cls(
            entities=[
                {"id": "e1", "name": "Model0", "label": "Method"},
                {"id": "e2", "name": "Task0", "label": "Task"},
            ],
            triples=[
                {
                    "subject_id": "e1",
                    "predicate": "USED-FOR",
                    "object_id": "e2",
                    "confidence": 0.95,
                }
            ],
        )


@pytest.mark.asyncio
async def test_from_pipeline_rebinds_source_doc_id_and_uses_load_snapshot(
    tmp_path: Path,
) -> None:
    """Verify from_pipeline() calls await load_snapshot() and preserves anchor IoU=1.0."""
    from episteme_contracts.artifact_payloads import (
        ChunkPayload,
        DocumentPayload,
        LinkedEntityPayload,
        LocalRelationPayload,
    )
    from episteme_contracts.artifacts import (
        ArtifactEnvelope,
        ArtifactKind,
        ArtifactProvenance,
    )
    from episteme_contracts.domain import TextAnchor
    from episteme_contracts.runs import (
        ArtifactReportEntry,
        ExecutionResult,
        RunManifest,
        RunPhaseRecord,
        RunReport,
        RunStatus,
    )
    from episteme_eval.hydration.loader import RunSnapshotLoader

    scierc_path = _write_synthetic_scierc(tmp_path / "scierc_pipe.jsonl", 1)
    bundle = load_scierc(scierc_path, granularity="entity")
    gold_doc = bundle.documents[0]
    gold_chunk = bundle.chunks[0]
    gold_ent = bundle.entities[0]
    gold_triple = bundle.triples[0]
    assert gold_ent.text_anchor is not None

    manifest_reader = _InMemoryManifestReader()
    artifact_reader = _InMemoryArtifactReader()
    loader = RunSnapshotLoader(
        manifest_reader=manifest_reader,
        artifact_reader=artifact_reader,
        schema=SCIERC_SCHEMA,
    )

    class _FakePipeline:
        async def run(
            self,
            input: Any,
            run_id: str | None = None,
            parent_run_id: str | None = None,
        ) -> ExecutionResult:
            del input, parent_run_id
            rid = run_id or "fake-run"
            # Simulate Phase 1 hashing the staged temp file path into a different doc ID
            staged_doc_id = "doc_deadbeef1234"
            doc_env = ArtifactEnvelope(
                artifact_id=f"{rid}::doc",
                identity_key=f"doc::{staged_doc_id}",
                kind=ArtifactKind.DOCUMENT,
                run_id=rid,
                phase_name="ingestion",
                method="mock",
                provenance=ArtifactProvenance(source_document_id=staged_doc_id),
                payload=DocumentPayload(
                    document_id=staged_doc_id,
                    title="staged",
                    source_path="staged.txt",
                ),
            )
            chunk_env = ArtifactEnvelope(
                artifact_id=f"{rid}::chunk",
                identity_key=f"chunk::{staged_doc_id}::0",
                kind=ArtifactKind.CHUNK,
                run_id=rid,
                phase_name="ingestion",
                method="mock",
                provenance=ArtifactProvenance(source_document_id=staged_doc_id),
                payload=ChunkPayload(
                    chunk_id=f"{staged_doc_id}::c0",
                    document_id=staged_doc_id,
                    text=gold_chunk.text,
                    sequence_index=0,
                    token_count=gold_chunk.token_count,
                    text_anchor=TextAnchor(
                        source_doc_id=staged_doc_id,
                        char_start=0,
                        char_end=len(gold_chunk.text),
                        verbatim_quote=gold_chunk.text,
                    ),
                ),
            )
            ent_env = ArtifactEnvelope(
                artifact_id=f"{rid}::ent0",
                identity_key=f"ent::{staged_doc_id}::0",
                kind=ArtifactKind.LINKED_ENTITY,
                run_id=rid,
                phase_name="entity_discovery",
                method="mock",
                provenance=ArtifactProvenance(source_document_id=staged_doc_id),
                payload=LinkedEntityPayload(
                    entity_id=gold_ent.id,
                    canonical_name=gold_ent.name,
                    entity_type=gold_ent.label,
                    source_chunk_ids=[f"{staged_doc_id}::c0"],
                    is_mature=True,
                    text_anchor=TextAnchor(
                        source_doc_id=staged_doc_id,
                        char_start=gold_ent.text_anchor.char_start,
                        char_end=gold_ent.text_anchor.char_end,
                        verbatim_quote=gold_ent.text_anchor.verbatim_quote,
                    ),
                ),
            )
            rel_env = ArtifactEnvelope(
                artifact_id=f"{rid}::rel0",
                identity_key=f"rel::{staged_doc_id}::0",
                kind=ArtifactKind.LOCAL_RELATION,
                run_id=rid,
                phase_name="entity_discovery",
                method="mock",
                provenance=ArtifactProvenance(source_document_id=staged_doc_id),
                payload=LocalRelationPayload(
                    relation_id=f"{rid}::r0",
                    subject_entity_id=gold_triple.subject_id,
                    predicate=gold_triple.predicate,
                    object_entity_id=gold_triple.object_id,
                    source_chunk_id=f"{staged_doc_id}::c0",
                    confidence=1.0,
                ),
            )
            envs = [doc_env, chunk_env, ent_env, rel_env]
            artifact_reader.by_run[rid] = envs
            manifest = RunManifest(
                run_id=rid,
                schema_version=SCIERC_SCHEMA.version,
                status=RunStatus.COMPLETED,
                phase_records=[
                    RunPhaseRecord(
                        phase_name="ingestion",
                        phase_ordinal=1,
                        phase_key="ingestion",
                        status=RunStatus.COMPLETED,
                        output_artifact_ids=[
                            doc_env.artifact_id,
                            chunk_env.artifact_id,
                        ],
                    ),
                    RunPhaseRecord(
                        phase_name="entity_discovery",
                        phase_ordinal=2,
                        phase_key="entity_discovery",
                        status=RunStatus.COMPLETED,
                        output_artifact_ids=[ent_env.artifact_id, rel_env.artifact_id],
                    ),
                ],
            )
            manifest_reader.manifests[rid] = manifest
            report = RunReport(
                run_id=rid,
                status=RunStatus.COMPLETED,
                artifact_counts_by_kind={
                    ArtifactKind.DOCUMENT.value: 1,
                    ArtifactKind.CHUNK.value: 1,
                    ArtifactKind.LINKED_ENTITY.value: 1,
                    ArtifactKind.LOCAL_RELATION.value: 1,
                },
                artifact_entries=[
                    ArtifactReportEntry(
                        artifact_id=env.artifact_id,
                        identity_key=env.identity_key,
                        kind=env.kind.value,
                        phase_name=env.phase_name,
                        run_id=rid,
                    )
                    for env in envs
                ],
            )
            return ExecutionResult(manifest=manifest, report=report)

        async def run_from_stage(
            self,
            stage_key: str,
            input: Any = None,
            run_id: str | None = None,
            parent_run_id: str | None = None,
        ) -> ExecutionResult:
            del stage_key, parent_run_id
            return await self.run(input=input, run_id=run_id)

    spec = BenchmarkSystemSpec.from_pipeline(
        "fake_pipe",
        lambda _b: _FakePipeline(),
        loader,
        staging_dir=tmp_path / "staging",
    )
    out = await spec.executor(bundle.slice_document(gold_doc.id), "test-run-pipe")
    rebound_ent = next(
        e for e in out.snapshot.knowledge_graph.entities() if e.id == gold_ent.id
    )
    assert rebound_ent.text_anchor is not None
    assert rebound_ent.text_anchor.source_doc_id == gold_doc.id
    assert out.snapshot.grounding.documents()[0].id == gold_doc.id

    aligner = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.KNOWLEDGE_GRAPH, schema=SCIERC_SCHEMA
    )
    alignment = await aligner.align(
        out.snapshot.knowledge_graph,
        bundle.to_knowledge_graph_view(),
        run_id="test-run-pipe",
        dataset_id="scierc",
    )
    matched_ent = next(
        na for na in alignment.node_alignments if na.ref_id == gold_ent.id
    )
    assert matched_ent.component_breakdown["anchor_iou"] == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_from_baseline_and_from_external_predictions_real_adapters(
    tmp_path: Path,
) -> None:
    """Verify from_baseline() handles Tier-0/Tier-1 APIs and from_external_predictions() works."""
    from episteme_eval.baselines.base import EvalModelPorts
    from episteme_eval.baselines.tier0_floors import (
        HeuristicClauseTripleFloor,
        LexicalBM25RetrievalFloor,
    )
    from episteme_eval.baselines.tier1_same_backbone import (
        FlatLLMOpenIEBaseline,
        SinglePassStructuredLLMBaseline,
    )
    from episteme_eval.hydration.loader import RunSnapshotLoader

    scierc_path = _write_synthetic_scierc(tmp_path / "scierc_adapters.jsonl", 1)
    bundle = load_scierc(scierc_path, granularity="entity")
    doc_bundle = bundle.slice_document(bundle.document_ids[0])

    # Tier-0 chunk floor & BM25 document floor
    clause_floor = HeuristicClauseTripleFloor(schema=SCIERC_SCHEMA)
    clause_spec = BenchmarkSystemSpec.from_baseline(
        "clause_floor", clause_floor, kind="tier0_floor"
    )
    clause_out = await clause_spec.executor(doc_bundle, "r-clause")
    assert clause_out.snapshot.run_id == "r-clause"

    bm25_floor = LexicalBM25RetrievalFloor(chunks=doc_bundle.chunks)
    bm25_spec = BenchmarkSystemSpec.from_baseline(
        "bm25_floor", bm25_floor, kind="tier0_floor"
    )
    bm25_out = await bm25_spec.executor(doc_bundle, "r-bm25")
    assert bm25_out.snapshot.run_id == "r-bm25"

    # Tier-1 async baselines (no schema= kwarg mismatch)
    ports = EvalModelPorts(llm=_MockSinglePassLLM())
    sp_baseline = SinglePassStructuredLLMBaseline(models=ports, schema=SCIERC_SCHEMA)
    sp_spec = BenchmarkSystemSpec.from_baseline("single_pass", sp_baseline)
    sp_out = await sp_spec.executor(doc_bundle, "r-sp")
    assert len(sp_out.snapshot.knowledge_graph.entities()) == 2

    openie_baseline = FlatLLMOpenIEBaseline(models=ports, schema=SCIERC_SCHEMA)
    openie_spec = BenchmarkSystemSpec.from_baseline("openie", openie_baseline)
    openie_out = await openie_spec.executor(doc_bundle, "r-openie")
    assert len(openie_out.snapshot.knowledge_graph.entities()) == 2

    # External predictions across episteme, kggen, gt2kg + optional RunSnapshotLoader
    loader = RunSnapshotLoader(
        manifest_reader=_InMemoryManifestReader(),
        artifact_reader=_InMemoryArtifactReader(),
        schema=SCIERC_SCHEMA,
    )
    doc_id = doc_bundle.document_ids[0]
    ep_spec = BenchmarkSystemSpec.from_external_predictions(
        "ext_episteme",
        {
            doc_id: {
                "entities": [
                    {"id": "e1", "name": "Model0", "label": "Method"},
                    {"id": "e2", "name": "Task0", "label": "Task"},
                ],
                "triples": [
                    {
                        "subject_id": "e1",
                        "predicate": "USED-FOR",
                        "object_id": "e2",
                        "confidence": 1.0,
                        "scope": "local",
                    }
                ],
            }
        },
        fmt="episteme",
        loader=loader,
    )
    ep_out = await ep_spec.executor(doc_bundle, "r-ext-ep")
    assert len(ep_out.snapshot.knowledge_graph.triples("all")) == 1

    kggen_spec = BenchmarkSystemSpec.from_external_predictions(
        "ext_kggen",
        {
            doc_id: {
                "entities": ["Model0", "Task0"],
                "relations": [["Model0", "USED-FOR", "Task0"]],
            }
        },
        fmt="kggen",
    )
    kggen_out = await kggen_spec.executor(doc_bundle, "r-ext-kggen")
    assert len(kggen_out.snapshot.knowledge_graph.triples("all")) == 1

    gt2kg_spec = BenchmarkSystemSpec.from_external_predictions(
        "ext_gt2kg",
        {doc_id: {"triples": [{"sub": "Model0", "rel": "USED-FOR", "obj": "Task0"}]}},
        fmt="gt2kg",
    )
    gt2kg_out = await gt2kg_spec.executor(doc_bundle, "r-ext-gt2kg")
    assert len(gt2kg_out.snapshot.knowledge_graph.triples("all")) == 1


@pytest.mark.asyncio
async def test_runner_task_framing_lock_and_per_system_checkpoint_keying(
    tmp_path: Path,
) -> None:
    """Verify dev_adapted_prompt task framing auto-hashes lock and invalidates per-system ckpts."""
    scierc_path = _write_synthetic_scierc(tmp_path / "scierc_framing.jsonl", 2)
    bundle = load_scierc(scierc_path, granularity="entity")
    suite = (
        EvaluationSuiteBuilder()
        .with_aligner(
            OptimalBipartiteTripleAligner(
                domain=EvaluationDomain.KNOWLEDGE_GRAPH, schema=SCIERC_SCHEMA
            )
        )
        .with_evaluator(StrictExactTripleEvaluator(schema=SCIERC_SCHEMA))
        .with_evaluator(SemanticTripleAlignScorer())
        .build()
    )
    manifest_cfg = BenchmarkRunManifestConfig(
        benchmark_id="framing_test",
        prompt_regime="dev_adapted_prompt",
        episteme_task_framing="Extract scientific methods and tasks.",
        baseline_task_framing="Extract scientific methods and tasks.",
    )
    calls: dict[str, int] = {"pipe": 0}

    async def _run_pipe(
        doc_bundle: BenchmarkBundle, run_id: str
    ) -> DocumentExecutionOutput:
        calls["pipe"] += 1
        snap, cost = _make_kg_snapshot(
            run_id=run_id,
            doc_bundle=doc_bundle,
            entities=doc_bundle.entities,
            triples=doc_bundle.triples,
        )
        return DocumentExecutionOutput(snapshot=snap, cost_profile=cost)

    ckpt_dir = tmp_path / "framing_ckpts"
    runner = PerDocumentBenchmarkRunner(
        manifest_config=manifest_cfg, suite=suite, checkpoint_dir=ckpt_dir
    )
    r1 = await runner.run(
        bundle,
        [
            BenchmarkSystemSpec.from_callable(
                "pipe_a", _run_pipe, kind="pipeline", prompt_fingerprint="fp_v1"
            )
        ],
    )
    assert r1.prompt_lock is not None
    assert r1.baseline_prompt_fp is not None
    assert r1.systems["pipe_a"].provenance.episteme_prompt_fp == "fp_v1"
    assert calls["pipe"] == 2

    # Same fingerprint resumes
    r2 = await runner.run(
        bundle,
        [
            BenchmarkSystemSpec.from_callable(
                "pipe_a", _run_pipe, kind="pipeline", prompt_fingerprint="fp_v1"
            )
        ],
    )
    assert r2.systems["pipe_a"].resumed_doc_count == 2
    assert calls["pipe"] == 2

    # Changed per-system prompt_fingerprint invalidates checkpoint even with same manifest
    r3 = await runner.run(
        bundle,
        [
            BenchmarkSystemSpec.from_callable(
                "pipe_a", _run_pipe, kind="pipeline", prompt_fingerprint="fp_v2"
            )
        ],
    )
    assert r3.systems["pipe_a"].executed_doc_count == 2
    assert r3.systems["pipe_a"].provenance.episteme_prompt_fp == "fp_v2"
    assert calls["pipe"] == 4


@pytest.mark.asyncio
async def test_run_benchmark_validate_leakage_and_arg_microtexts_dispatch(
    tmp_path: Path,
) -> None:
    """Verify run_benchmark.py catches leakage in --validate-only and supports arg_microtexts."""
    rb_mod = _load_run_benchmark_module()
    micro_dir = tmp_path / "micro" / "en"
    micro_dir.mkdir(parents=True)
    (micro_dir / "m0.xml").write_text(
        """<?xml version='1.0' encoding='UTF-8'?>
<arggraph id="m0">
  <edu id="e1">Claim holds.</edu>
  <edu id="e2">Premise supports.</edu>
  <adu id="a1" type="pro"/>
  <adu id="a2" type="pro"/>
  <edge id="s1" src="e1" trg="a1" type="seg"/>
  <edge id="s2" src="e2" trg="a2" type="seg"/>
  <edge id="r1" src="a2" trg="a1" type="sup"/>
</arggraph>""",
        encoding="utf-8",
    )

    leak_cfg = tmp_path / "leak_benchmark.yaml"
    leak_cfg.write_text(
        json.dumps(
            {
                "dataset": {"dataset_type": "arg_microtexts", "path": str(micro_dir)},
                "manifest": {
                    "benchmark_id": "micro_leak",
                    "prompt_regime": "dev_adapted_prompt",
                    "baseline_prompt_fp": "bl_fp",
                    "few_shot_exemplars": [
                        {
                            "source_split": "dev",
                            "doc_id": "en::m0",
                            "input_text": "x",
                            "expected_output": "y",
                        }
                    ],
                    "baseline_few_shot_exemplars": [
                        {
                            "source_split": "dev",
                            "doc_id": "en::m0",
                            "input_text": "x",
                            "expected_output": "y",
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )
    assert rb_mod.main([str(leak_cfg), "--validate-only"]) == 1

    ok_cfg = tmp_path / "arg_benchmark.yaml"
    ok_cfg.write_text(
        json.dumps(
            {
                "dataset": {"dataset_type": "arg_microtexts", "path": str(micro_dir)},
                "manifest": {
                    "benchmark_id": "micro_ok",
                    "prompt_regime": "zero_tuning_schema_only",
                },
            }
        ),
        encoding="utf-8",
    )
    arg_bundle = load_arg_microtexts(micro_dir)
    doc_b = arg_bundle.slice_document(arg_bundle.document_ids[0])

    async def _arg_exec(_b: BenchmarkBundle, run_id: str) -> DocumentExecutionOutput:
        snap, cost = build_baseline_snapshot(
            run_id=run_id,
            baseline_name="mock_arg",
            baseline_fingerprint="arg_fp",
            schema=doc_b.schema_config,
            documents=doc_b.documents,
            chunks=doc_b.chunks,
            theory_atoms=doc_b.atoms,
            theory_relations=doc_b.relations,
        )
        return DocumentExecutionOutput(snapshot=snap, cost_profile=cost)

    report = await rb_mod.run_benchmark_from_yaml(
        ok_cfg,
        systems=[BenchmarkSystemSpec.from_callable("mock_arg", _arg_exec)],
    )
    assert report.dataset_id == "arg_microtexts"
    assert report.document_count == 1
