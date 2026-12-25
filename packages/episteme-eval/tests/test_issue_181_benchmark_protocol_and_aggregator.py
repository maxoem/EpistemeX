"""Offline deterministic tests for ISSUE-181 benchmark protocol and aggregator.

Covers:
1. ``prompt_governance.py`` canonical digest verification, tamper rejection,
   ``dev_adapted_prompt`` few-shot loading, and pre-flight test-split leakage
   checks.
2. Validation of all six shipped declarative ``benchmark.yaml`` suite specs
   (``redocred``, ``text2kgbench``, ``scierc``, ``arg_microtexts``, ``abstrct``,
   ``scifact``) against ``benchmarks/shared/datasets.yaml``, ``prompt_lock.json``,
   ``aggregate_reports.py --validate-configs``, and ``run_benchmark.py --validate-only``.
3. Academic guardrail fail-fast checks: truncated ``limit`` splits, missing
   Argument Mining dual-regime declarations, supervised-vs-same-regime
   conflation, backbone diversity (``< 2``), multi-seed stability (``k < 3``),
   and low-power (``N < 20``) Tier-3 STNB case-study framing.
4. End-to-end offline multi-benchmark aggregation across synthetic Phase-1 KG
   (``Re-DocRED``, ``SciERC`` with mocked ``LiteratureGBSEvaluator``), Phase-2
   Argument Graph (``Arg-Microtexts``, ``AbstRCT`` End-to-End + Oracle-ADU),
   low-power Tier-3 STNB (``N=4``), ``OracleVsCompoundedResult``,
   ``CrossSchemaTransferReport``, ``PromptArchitectureAblationReport``, and
   isolated ``SupervisedReferenceRow`` entries (``PL-Marker``, ``PURE``).
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from episteme_contracts.ablation import (
    AblationArtifact,
    AblationRunTelemetry,
    OracleVsCompoundedResult,
)
from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.evaluation import (
    BenchmarkRunManifestConfig,
    CostLatencyProfile,
    EvaluationComparison,
    EvaluationDomain,
    EvaluationReport,
    PairedMetricDelta,
    PromptLockManifest,
    ProvenanceBinding,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.runs import RunUsageSummary
from episteme_eval.alignment.triple_aligner import OptimalBipartiteTripleAligner
from episteme_eval.baselines.base import build_baseline_snapshot
from episteme_eval.benchmarks import (
    ABSTRCT_SCHEMA,
    ARG_MICROTEXTS_SCHEMA,
    SCIERC_SCHEMA,
    BenchmarkBundle,
    compute_bundle_fingerprint,
)
from episteme_eval.evaluators import (
    ArgumentHypergraphEvaluator,
    GraphEditRateScorer,
    LiteratureGBSEvaluator,
    SemanticTripleAlignScorer,
    StrictExactTripleEvaluator,
)
from episteme_eval.orchestration import (
    CANONICAL_DOMAIN_NEUTRAL_PROFILE,
    AggregatedBenchmarkReport,
    BackboneSpec,
    BenchmarkReportAggregator,
    BenchmarkSuiteConfig,
    BenchmarkSystemSpec,
    ComparatorSpec,
    CrossSchemaTransferReport,
    DocumentExecutionOutput,
    EvaluationSuiteBuilder,
    ExecutionGridSpec,
    PerDocumentBenchmarkReport,
    PerDocumentBenchmarkRunner,
    PromptArchitectureCellSpec,
    SupervisedReferenceRow,
    load_canonical_domain_neutral_bundle,
    load_few_shots_yaml,
    load_prompt_bundle_yaml,
    load_report_artifact,
    resolve_prompt_governance,
    validate_benchmark_suite_config,
)
from episteme_eval.statistics import (
    ParetoEfficiencyEvaluator,
    StatisticalComparisonEngine,
)
from pydantic import ValidationError

REPO_ROOT = Path(__file__).resolve().parents[3]
BENCHMARKS_DIR = REPO_ROOT / "benchmarks"
DATASETS_MANIFEST = BENCHMARKS_DIR / "shared" / "datasets.yaml"
CANONICAL_FP = "44a3965a7d338a17bb33bd574ee0be0fff94db6cf8158f9dd4ed5502269a26ab"

SHIPPED_SUITES = (
    "redocred",
    "text2kgbench",
    "scierc",
    "arg_microtexts",
    "abstrct",
    "scifact",
)


def _load_script_module(name: str, path: Path) -> Any:
    """Dynamically load a CLI script under ``benchmarks/shared/``."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_kg_bundle(dataset_id: str, n_docs: int) -> BenchmarkBundle:
    """Construct a deterministic synthetic multi-document KG ``BenchmarkBundle``."""
    docs: list[L1Document] = []
    chunks: list[L1Chunk] = []
    entities: list[L2Entity] = []
    triples: list[L2Triple] = []
    doc_ids: list[str] = []
    for idx in range(n_docs):
        did = f"{dataset_id}_d{idx:03d}"
        cid = f"{did}::c0"
        doc_ids.append(did)
        text = f"Method{idx} improves Task{idx} on Dataset{idx}."
        docs.append(
            L1Document(
                id=did,
                title=did,
                source_path=f"{did}.txt",
                chapter_count=1,
                chunk_count=1,
            )
        )
        chunks.append(
            L1Chunk(
                id=cid,
                text=text,
                source_doc_id=did,
                sequence_index=0,
                token_count=len(text.split()),
            )
        )
        e1 = L2Entity(
            id=f"{did}::e1", label="Method", name=f"Method{idx}", source_chunk_ids=[cid]
        )
        e2 = L2Entity(
            id=f"{did}::e2", label="Task", name=f"Task{idx}", source_chunk_ids=[cid]
        )
        e3 = L2Entity(
            id=f"{did}::e3",
            label="Material",
            name=f"Dataset{idx}",
            source_chunk_ids=[cid],
        )
        entities.extend([e1, e2, e3])
        triples.append(
            L2Triple(
                subject_id=e1.id,
                predicate="USED-FOR",
                object_id=e2.id,
                confidence=1.0,
                scope="local",
                source_chunk_id=cid,
            )
        )
        triples.append(
            L2Triple(
                subject_id=e1.id,
                predicate="EVALUATE-FOR",
                object_id=e3.id,
                confidence=1.0,
                scope="global",
                source_chunk_id=cid,
            )
        )
    fp = compute_bundle_fingerprint(
        dataset_id=dataset_id,
        schema_config=SCIERC_SCHEMA,
        documents=docs,
        entities=entities,
        triples=triples,
        atoms=(),
        relations=(),
    )
    return BenchmarkBundle(
        dataset_id=dataset_id,
        tier="tier1_external",
        task_scope="l2_kg_synthetic",
        language="en",
        schema_config=SCIERC_SCHEMA,
        documents=tuple(docs),
        chunks=tuple(chunks),
        entities=tuple(entities),
        triples=tuple(triples),
        evaluation_regime="full_document_haystack",
        document_ids=tuple(doc_ids),
        dataset_fingerprint=fp,
    )


def _make_arg_bundle(dataset_id: str, n_docs: int) -> BenchmarkBundle:
    """Construct a deterministic synthetic multi-document Argument Graph bundle."""
    schema = ARG_MICROTEXTS_SCHEMA if dataset_id == "arg_microtexts" else ABSTRCT_SCHEMA
    comp_a = "Claim" if dataset_id == "arg_microtexts" else "MajorClaim"
    comp_b = "Proponent" if dataset_id == "arg_microtexts" else "Premise"
    docs: list[L1Document] = []
    chunks: list[L1Chunk] = []
    atoms: list[TheoryAtom] = []
    relations: list[TheoryRelation] = []
    doc_ids: list[str] = []
    for idx in range(n_docs):
        did = f"{dataset_id}_d{idx:03d}"
        cid = f"{did}::c0"
        doc_ids.append(did)
        text = f"Claim {idx} holds. Evidence {idx} supports claim {idx}."
        docs.append(
            L1Document(
                id=did,
                title=did,
                source_path=f"{did}.txt",
                chapter_count=1,
                chunk_count=1,
            )
        )
        chunks.append(
            L1Chunk(
                id=cid,
                text=text,
                source_doc_id=did,
                sequence_index=0,
                token_count=len(text.split()),
            )
        )
        a1 = TheoryAtom(
            id=f"{did}::a1",
            text=f"Claim {idx} holds.",
            component_type=comp_a,
            source_chunk_id=cid,
            confidence=1.0,
        )
        a2 = TheoryAtom(
            id=f"{did}::a2",
            text=f"Evidence {idx} supports claim {idx}.",
            component_type=comp_b,
            source_chunk_id=cid,
            confidence=1.0,
        )
        atoms.extend([a1, a2])
        relations.append(
            TheoryRelation(
                id=f"{did}::r1",
                source_id=a2.id,
                target_id=a1.id,
                premise_ids=(a2.id,),
                relation_type="SUPPORTS_ARG",
                confidence=1.0,
                scope="local",
            )
        )
    fp = compute_bundle_fingerprint(
        dataset_id=dataset_id,
        schema_config=schema,
        documents=docs,
        entities=(),
        triples=(),
        atoms=atoms,
        relations=relations,
    )
    return BenchmarkBundle(
        dataset_id=dataset_id,
        tier="tier1_external",
        task_scope="l3_argument_graph_synthetic",
        language="en",
        schema_config=schema,
        documents=tuple(docs),
        chunks=tuple(chunks),
        atoms=tuple(atoms),
        relations=tuple(relations),
        evaluation_regime="full_document_haystack",
        document_ids=tuple(doc_ids),
        dataset_fingerprint=fp,
    )


def _kg_snapshot(
    doc_bundle: BenchmarkBundle,
    run_id: str,
    *,
    drop_second_triple: bool = False,
    cost_usd: float = 0.01,
    latency_s: float = 0.02,
    empty: bool = False,
    parse_failed: bool = False,
) -> DocumentExecutionOutput:
    """Create a deterministic KG ``DocumentExecutionOutput``."""
    ents = () if empty else doc_bundle.entities
    triples = (
        ()
        if empty
        else (doc_bundle.triples[:1] if drop_second_triple else doc_bundle.triples)
    )
    snap, _ = build_baseline_snapshot(
        run_id=run_id,
        baseline_name="mock",
        baseline_fingerprint="mock_fp",
        schema=doc_bundle.schema_config,
        documents=doc_bundle.documents,
        chunks=doc_bundle.chunks,
        entities=ents,
        local_triples=[t for t in triples if t.scope == "local"],
        global_triples=[t for t in triples if t.scope == "global"],
        usage_summary=RunUsageSummary(
            estimated_billed_cost_usd=cost_usd,
            estimated_total_cost_usd=cost_usd,
        ),
        wall_clock_seconds=latency_s,
    )
    cost = CostLatencyProfile(
        wall_clock_seconds=latency_s,
        estimated_billed_cost_usd=cost_usd,
        estimated_total_cost_usd=cost_usd,
    )
    return DocumentExecutionOutput(
        snapshot=snap,
        cost_profile=cost,
        is_empty_prediction=empty,
        schema_parse_failed=parse_failed,
    )


def _arg_snapshot(
    doc_bundle: BenchmarkBundle,
    run_id: str,
    *,
    drop_relations: bool = False,
    cost_usd: float = 0.015,
    latency_s: float = 0.03,
) -> DocumentExecutionOutput:
    """Create a deterministic Argument Graph ``DocumentExecutionOutput``."""
    rels = () if drop_relations else doc_bundle.relations
    snap, _ = build_baseline_snapshot(
        run_id=run_id,
        baseline_name="mock_arg",
        baseline_fingerprint="mock_arg_fp",
        schema=doc_bundle.schema_config,
        documents=doc_bundle.documents,
        chunks=doc_bundle.chunks,
        theory_atoms=doc_bundle.atoms,
        theory_relations=rels,
        usage_summary=RunUsageSummary(
            estimated_billed_cost_usd=cost_usd,
            estimated_total_cost_usd=cost_usd,
        ),
        wall_clock_seconds=latency_s,
    )
    cost = CostLatencyProfile(
        wall_clock_seconds=latency_s,
        estimated_billed_cost_usd=cost_usd,
        estimated_total_cost_usd=cost_usd,
    )
    return DocumentExecutionOutput(snapshot=snap, cost_profile=cost)


def test_prompt_governance_canonical_digest_tamper_and_leakage(tmp_path: Path) -> None:
    """Verify ``prompt_governance.py`` digest parity, tamper rejection, and leakage check."""
    canonical = load_canonical_domain_neutral_bundle()
    assert canonical.profile_name == CANONICAL_DOMAIN_NEUTRAL_PROFILE
    assert canonical.prompt_regime == "zero_tuning_schema_only"
    assert canonical.bundle_fingerprint == CANONICAL_FP

    # Tampered declared bundle_fingerprint must fail fast
    tampered_path = tmp_path / "tampered.yaml"
    tampered_path.write_text(
        yaml.safe_dump(
            {
                "profile_name": "prompts_domain_neutral",
                "version": "1.0.0",
                "prompt_regime": "zero_tuning_schema_only",
                "bundle_fingerprint": "0" * 64,
                "bundles": {"ner_extraction": {"direct_template": "tampered"}},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="bundle_fingerprint"):
        load_prompt_bundle_yaml(tampered_path)

    # dev_adapted_prompt hydrates symmetric few-shots and rejects test-split leakage
    dev_bundle = tmp_path / "prompt_bundle.yaml"
    dev_bundle.write_text(
        yaml.safe_dump(
            {
                "profile_name": "demo_dev_v1",
                "version": "1.0.0",
                "prompt_regime": "dev_adapted_prompt",
                "episteme_task_framing": "Extract entities and relations.",
                "baseline_task_framing": "Extract entities and relations.",
                "bundles": {
                    "ner_extraction": {"direct_template": "Extract {chunk_text}"}
                },
            }
        ),
        encoding="utf-8",
    )
    few_shots_file = tmp_path / "few_shots_dev.yaml"
    few_shots_file.write_text(
        yaml.safe_dump(
            [
                {
                    "source_split": "dev",
                    "doc_id": "dev_doc_001",
                    "input_text": "Alpha uses Beta.",
                    "expected_output": {"triples": [["Alpha", "USED-FOR", "Beta"]]},
                }
            ]
        ),
        encoding="utf-8",
    )
    loaded_shots = load_few_shots_yaml(few_shots_file)
    assert len(loaded_shots) == 1
    assert loaded_shots[0].doc_id == "dev_doc_001"

    manifest_cfg = BenchmarkRunManifestConfig(
        benchmark_id="demo",
        prompt_regime="dev_adapted_prompt",
        prompt_bundle_path="prompt_bundle.yaml",
        few_shots_path="few_shots_dev.yaml",
        baseline_task_framing="Extract entities and relations.",
    )
    gov = resolve_prompt_governance(
        manifest_cfg, base_dir=tmp_path, test_doc_ids=["test_doc_001"]
    )
    assert gov.episteme_prompt_fp != CANONICAL_FP
    assert gov.baseline_prompt_fp is not None
    assert gov.prompt_lock.few_shot_doc_ids == ("dev_doc_001",)

    with pytest.raises(ValueError, match="Test-split leakage detected"):
        resolve_prompt_governance(
            manifest_cfg, base_dir=tmp_path, test_doc_ids=["dev_doc_001"]
        )

    # Shipped ISSUE-182 dev-adapted prompt bundles + few-shots validate cleanly
    for suite_name in ("scierc", "arg_microtexts"):
        suite_dir = BENCHMARKS_DIR / suite_name
        shipped_manifest = BenchmarkRunManifestConfig(
            benchmark_id=suite_name,
            prompt_regime="dev_adapted_prompt",
            prompt_bundle_path="prompt_bundle.yaml",
            baseline_prompt_bundle_path="prompt_bundle.yaml",
            few_shots_path="few_shots_dev.yaml",
        )
        shipped_gov = resolve_prompt_governance(shipped_manifest, base_dir=suite_dir)
        assert shipped_gov.episteme_prompt_fp != CANONICAL_FP
        assert shipped_gov.baseline_prompt_fp is not None
        assert shipped_gov.prompt_lock.few_shot_doc_ids


@pytest.mark.parametrize("suite_name", SHIPPED_SUITES)
def test_all_shipped_benchmark_yaml_configs_validate(suite_name: str) -> None:
    """Every shipped ``benchmarks/<suite>/benchmark.yaml`` validates offline."""
    cfg_path = BENCHMARKS_DIR / suite_name / "benchmark.yaml"
    assert cfg_path.is_file(), f"Missing {cfg_path}"
    res = validate_benchmark_suite_config(
        cfg_path,
        verify_prompt_governance=True,
        datasets_manifest_path=DATASETS_MANIFEST,
    )
    assert res.benchmark_id == suite_name
    assert res.prompt_regime == "zero_tuning_schema_only"
    assert res.episteme_prompt_fp == CANONICAL_FP
    assert res.prompt_lock_verified is True
    assert res.datasets_manifest_verified is True
    assert res.backbone_count >= 2
    assert res.seed_count >= 3
    if suite_name in {"arg_microtexts", "abstrct"}:
        assert res.dual_regime_enabled is True
    if suite_name == "scierc":
        assert "pl_marker" in res.supervised_reference_ids
        assert "pure" in res.supervised_reference_ids
        assert "pl_marker" not in res.same_regime_comparator_ids
        assert "pure" not in res.same_regime_comparator_ids


def test_cli_validators_on_all_shipped_suites() -> None:
    """Verify ``aggregate_reports.py --validate-configs`` and ``run_benchmark.py --validate-only``."""
    agg_mod = _load_script_module(
        "aggregate_reports", BENCHMARKS_DIR / "shared" / "aggregate_reports.py"
    )
    rb_mod = _load_script_module(
        "run_benchmark", BENCHMARKS_DIR / "shared" / "run_benchmark.py"
    )
    cfg_paths = [
        str(BENCHMARKS_DIR / name / "benchmark.yaml") for name in SHIPPED_SUITES
    ]
    assert agg_mod.main(["--validate-configs", *cfg_paths]) == 0
    assert (
        rb_mod.main(
            [
                str(BENCHMARKS_DIR / "redocred" / "benchmark.yaml"),
                "--validate-only",
                "--allow-missing-dataset",
            ]
        )
        == 0
    )


def test_protocol_guardrails_fail_fast_on_violations() -> None:
    """Reject limit truncation, missing dual-regime AM, regime conflation, and low power."""
    base_raw: dict[str, Any] = yaml.safe_load(
        (BENCHMARKS_DIR / "redocred" / "benchmark.yaml").read_text(encoding="utf-8")
    )

    # 1. Truncated limit=3 rejected in publication mode
    trunc_raw = json.loads(json.dumps(base_raw))
    trunc_raw["dataset"]["limit"] = 3
    with pytest.raises(ValidationError, match="forbids dataset.limit truncation"):
        BenchmarkSuiteConfig.model_validate(trunc_raw)

    split_trunc = json.loads(json.dumps(base_raw))
    split_trunc["dataset"]["splits"]["limit"] = 5
    with pytest.raises(
        ValidationError, match="forbids dataset.splits.limit truncation"
    ):
        BenchmarkSuiteConfig.model_validate(split_trunc)

    # 2. Missing dual-regime AM on arg_microtexts rejected
    arg_raw: dict[str, Any] = yaml.safe_load(
        (BENCHMARKS_DIR / "arg_microtexts" / "benchmark.yaml").read_text(
            encoding="utf-8"
        )
    )
    arg_no_dual = json.loads(json.dumps(arg_raw))
    arg_no_dual["dual_regime"] = None
    with pytest.raises(ValidationError, match="dual_regime.enabled=True"):
        BenchmarkSuiteConfig.model_validate(arg_no_dual)

    arg_missing_oracle = json.loads(json.dumps(arg_raw))
    arg_missing_oracle["dual_regime"]["required_regimes"] = ["end_to_end"]
    with pytest.raises(ValidationError, match="both 'end_to_end' and 'oracle_adu'"):
        BenchmarkSuiteConfig.model_validate(arg_missing_oracle)

    # 3. Supervised upper-bound regime conflation rejected
    with pytest.raises(ValidationError, match="regime='supervised_upper_bound'"):
        ComparatorSpec(
            system_id="pl_marker",
            label="PL-Marker",
            kind="supervised_reference",
            regime="same_regime",
            include_in_statistical_winner_table=False,
        )
    with pytest.raises(
        ValidationError, match="cannot set include_in_statistical_winner_table=True"
    ):
        ComparatorSpec(
            system_id="pl_marker",
            label="PL-Marker",
            kind="supervised_reference",
            regime="supervised_upper_bound",
            include_in_statistical_winner_table=True,
        )

    # 4. Backbone diversity (< 2) and multi-seed stability (k < 3) in publication mode
    single_bb = json.loads(json.dumps(base_raw))
    single_bb["execution"]["backbones"] = [single_bb["execution"]["backbones"][0]]
    with pytest.raises(ValidationError, match=">= 2 distinct backbones"):
        BenchmarkSuiteConfig.model_validate(single_bb)

    two_seeds = json.loads(json.dumps(base_raw))
    two_seeds["execution"]["seeds"] = [42, 43]
    with pytest.raises(ValidationError, match=">= 3 distinct seeds"):
        BenchmarkSuiteConfig.model_validate(two_seeds)

    # Non-strict mode allows with warnings
    non_strict = json.loads(json.dumps(single_bb))
    non_strict["execution"]["seeds"] = [42]
    non_strict["execution"]["strict_guardrails"] = False
    res = validate_benchmark_suite_config(
        BenchmarkSuiteConfig.model_validate(non_strict),
        verify_prompt_governance=False,
    )
    warning_codes = {w.code for w in res.warnings}
    assert {"backbone_diversity", "multi_seed_stability"}.issubset(warning_codes)

    # 5. Tier-3 STNB low-power guardrail requires case_study_low_power_framing=True
    with pytest.raises(ValidationError, match="case_study_low_power_framing=True"):
        BenchmarkSuiteConfig(
            phase="phase3_theorynet",
            protocol_mode="publication",
            pipeline={
                "factory_name": "build_theorynet_benchmark_pipeline",
                "final_stage": "theorynet_equilibrium",
                "stages": [1, 2, 3, 4, 5, 6, 7, 8],
            },
            dataset={
                "dataset_type": "stnb",
                "path": "../datasets/stnb_freud_unbewusste_1915_de.jsonld",
                "expected_min_documents": 4,
            },
            manifest={
                "benchmark_id": "stnb_case_study",
                "prompt_regime": "zero_tuning_schema_only",
            },
            execution=ExecutionGridSpec(
                backbones=(
                    BackboneSpec(
                        backbone_id="b1",
                        provider="openai",
                        model_name="m1",
                        family="frontier_api",
                    ),
                    BackboneSpec(
                        backbone_id="b2",
                        provider="vllm",
                        model_name="m2",
                        family="open_weights",
                    ),
                ),
                seeds=(42, 43, 44),
            ),
            case_study_low_power_framing=False,
        )


@pytest.mark.asyncio
async def test_end_to_end_offline_multi_benchmark_aggregation(tmp_path: Path) -> None:
    """Aggregate synthetic Phase-1 KG, Phase-2 AM, STNB, transfer, and 2x2 artifacts."""
    stats_engine = StatisticalComparisonEngine(resamples=200, seed=7)
    pareto_eval = ParetoEfficiencyEvaluator()
    bl_fp = stable_fingerprint("tier1-baseline-neutral")
    lock = PromptLockManifest(
        prompt_regime="zero_tuning_schema_only",
        episteme_prompt_fp=CANONICAL_FP,
        baseline_prompt_fp=bl_fp,
        prompt_profile_name=CANONICAL_DOMAIN_NEUTRAL_PROFILE,
    )

    kg_aligner = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.KNOWLEDGE_GRAPH, schema=SCIERC_SCHEMA
    )
    kg_suite = (
        EvaluationSuiteBuilder()
        .with_aligner(kg_aligner)
        .with_evaluator(StrictExactTripleEvaluator(schema=SCIERC_SCHEMA))
        .with_evaluator(SemanticTripleAlignScorer())
        .with_evaluator(GraphEditRateScorer(schema=SCIERC_SCHEMA))
        .with_evaluator(
            LiteratureGBSEvaluator(
                bertscore_fn=lambda cands, refs: [
                    1.0 if c == r else 0.72 for c, r in zip(cands, refs, strict=True)
                ]
            )
        )
        .build()
    )

    # Phase 1: Re-DocRED (N=22) & SciERC (N=22)
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    redocred_bundle = _make_kg_bundle("redocred", 22)
    scierc_bundle = _make_kg_bundle("scierc", 22)

    async def _run_kg_base(b: BenchmarkBundle, rid: str) -> DocumentExecutionOutput:
        idx = int(b.document_ids[0].split("_d")[-1])
        return _kg_snapshot(
            b,
            rid,
            drop_second_triple=(idx % 2 == 0),
            cost_usd=0.01,
            latency_s=0.02,
            empty=(idx == 0),
            parse_failed=(idx == 1),
        )

    async def _run_kg_ep(b: BenchmarkBundle, rid: str) -> DocumentExecutionOutput:
        return _kg_snapshot(b, rid, cost_usd=0.02, latency_s=0.03)

    kg_systems = [
        BenchmarkSystemSpec.from_callable(
            "single_pass_structured_llm",
            _run_kg_base,
            label="Single-Pass (Tier 1)",
            kind="tier1_baseline",
            is_baseline=True,
            prompt_fingerprint=bl_fp,
        ),
        BenchmarkSystemSpec.from_callable(
            "episteme_kg_stages_1_5",
            _run_kg_ep,
            label="Episteme KG",
            kind="pipeline",
            is_baseline=False,
            prompt_fingerprint=CANONICAL_FP,
        ),
    ]

    redocred_rep = await PerDocumentBenchmarkRunner(
        manifest_config=BenchmarkRunManifestConfig(
            benchmark_id="redocred",
            prompt_regime="zero_tuning_schema_only",
            episteme_prompt_fp=CANONICAL_FP,
            baseline_prompt_fp=bl_fp,
        ),
        suite=kg_suite,
        prompt_lock=lock,
        stats_engine=stats_engine,
        pareto_evaluator=pareto_eval,
        primary_metric_name="edge_micro_f1",
    ).run(redocred_bundle, kg_systems)
    (reports_dir / "redocred.json").write_text(
        redocred_rep.model_dump_json(indent=2), encoding="utf-8"
    )

    scierc_rep = await PerDocumentBenchmarkRunner(
        manifest_config=BenchmarkRunManifestConfig(
            benchmark_id="scierc",
            prompt_regime="zero_tuning_schema_only",
            episteme_prompt_fp=CANONICAL_FP,
            baseline_prompt_fp=bl_fp,
        ),
        suite=kg_suite,
        prompt_lock=lock,
        stats_engine=stats_engine,
        pareto_evaluator=pareto_eval,
        primary_metric_name="edge_micro_f1",
    ).run(scierc_bundle, kg_systems)
    (reports_dir / "scierc.json").write_text(
        scierc_rep.model_dump_json(indent=2), encoding="utf-8"
    )

    # Phase 2: Arg-Microtexts (End-to-End) & AbstRCT (Oracle-ADU)
    arg_bundle = _make_arg_bundle("arg_microtexts", 22)
    abs_bundle = _make_arg_bundle("abstrct", 22)

    async def _run_arg_base(b: BenchmarkBundle, rid: str) -> DocumentExecutionOutput:
        return _arg_snapshot(b, rid, drop_relations=True, cost_usd=0.01, latency_s=0.02)

    async def _run_arg_ep(b: BenchmarkBundle, rid: str) -> DocumentExecutionOutput:
        return _arg_snapshot(b, rid, cost_usd=0.025, latency_s=0.04)

    arg_systems = [
        BenchmarkSystemSpec.from_callable(
            "single_pass_structured_llm",
            _run_arg_base,
            label="Single-Pass Arg (Tier 1)",
            kind="tier1_baseline",
            is_baseline=True,
            prompt_fingerprint=bl_fp,
        ),
        BenchmarkSystemSpec.from_callable(
            "episteme_arg_stages_1_7",
            _run_arg_ep,
            label="Episteme Arg",
            kind="pipeline",
            is_baseline=False,
            prompt_fingerprint=CANONICAL_FP,
        ),
    ]

    arg_suite = (
        EvaluationSuiteBuilder()
        .with_aligner(
            OptimalBipartiteTripleAligner(
                domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
                schema=ARG_MICROTEXTS_SCHEMA,
            )
        )
        .with_evaluator(ArgumentHypergraphEvaluator(schema=ARG_MICROTEXTS_SCHEMA))
        .build()
    )
    arg_rep = await PerDocumentBenchmarkRunner(
        manifest_config=BenchmarkRunManifestConfig(
            benchmark_id="arg_microtexts_end_to_end",
            prompt_regime="zero_tuning_schema_only",
            episteme_prompt_fp=CANONICAL_FP,
            baseline_prompt_fp=bl_fp,
        ),
        suite=arg_suite,
        prompt_lock=lock,
        stats_engine=stats_engine,
        pareto_evaluator=pareto_eval,
        primary_metric_name="arc_overall_f1",
    ).run(arg_bundle, arg_systems)
    (reports_dir / "arg_microtexts_e2e.json").write_text(
        arg_rep.model_dump_json(indent=2), encoding="utf-8"
    )

    abs_suite = (
        EvaluationSuiteBuilder()
        .with_aligner(
            OptimalBipartiteTripleAligner(
                domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
                schema=ABSTRCT_SCHEMA,
            )
        )
        .with_evaluator(ArgumentHypergraphEvaluator(schema=ABSTRCT_SCHEMA))
        .build()
    )
    abs_oracle_rep = await PerDocumentBenchmarkRunner(
        manifest_config=BenchmarkRunManifestConfig(
            benchmark_id="abstrct_oracle_adu",
            prompt_regime="zero_tuning_schema_only",
            episteme_prompt_fp=CANONICAL_FP,
            baseline_prompt_fp=bl_fp,
        ),
        suite=abs_suite,
        prompt_lock=lock,
        stats_engine=stats_engine,
        pareto_evaluator=pareto_eval,
        primary_metric_name="arc_overall_f1",
    ).run(abs_bundle, arg_systems)
    (reports_dir / "abstrct_oracle.json").write_text(
        abs_oracle_rep.model_dump_json(indent=2), encoding="utf-8"
    )

    # Tier-3 STNB low-power suite (N=4 < 20)
    stnb_bundle = _make_kg_bundle("stnb", 4)
    stnb_rep = await PerDocumentBenchmarkRunner(
        manifest_config=BenchmarkRunManifestConfig(
            benchmark_id="stnb_case_study",
            prompt_regime="zero_tuning_schema_only",
            episteme_prompt_fp=CANONICAL_FP,
            baseline_prompt_fp=bl_fp,
        ),
        suite=kg_suite,
        prompt_lock=lock,
        stats_engine=stats_engine,
        pareto_evaluator=pareto_eval,
        primary_metric_name="edge_micro_f1",
    ).run(stnb_bundle, kg_systems)
    (reports_dir / "stnb_case_study.json").write_text(
        stnb_rep.model_dump_json(indent=2), encoding="utf-8"
    )

    # OracleVsCompoundedResult wrapped in AblationArtifact envelope
    ovc_res = OracleVsCompoundedResult(
        study_id="arg-microtexts-dual-regime",
        stage_key="argument_mining",
        dataset_id="arg_microtexts",
        oracle_run_id="oracle_adu_run",
        compounded_run_id="end_to_end_run",
        oracle_report=EvaluationReport(
            evaluation_id="eval-oracle",
            dataset_id="arg_microtexts",
            provenance=ProvenanceBinding(
                run_id="oracle_adu_run",
                prompt_regime="zero_tuning_schema_only",
                episteme_prompt_fp=CANONICAL_FP,
                baseline_prompt_fp=bl_fp,
            ),
            cost_profile=CostLatencyProfile(
                estimated_total_cost_usd=0.05, wall_clock_seconds=1.2
            ),
        ),
        compounded_report=EvaluationReport(
            evaluation_id="eval-e2e",
            dataset_id="arg_microtexts",
            provenance=ProvenanceBinding(
                run_id="end_to_end_run",
                prompt_regime="zero_tuning_schema_only",
                episteme_prompt_fp=CANONICAL_FP,
                baseline_prompt_fp=bl_fp,
            ),
            cost_profile=CostLatencyProfile(
                estimated_total_cost_usd=0.09, wall_clock_seconds=2.5
            ),
        ),
        oracle_telemetry=AblationRunTelemetry(),
        compounded_telemetry=AblationRunTelemetry(),
        comparison=EvaluationComparison(
            comparison_id="cmp-ovc",
            baseline_run_id="oracle_adu_run",
            candidate_run_id="end_to_end_run",
            dataset_id="arg_microtexts",
            axis="oracle_vs_compounded",
            deltas=(
                PairedMetricDelta(
                    metric_name="arc_overall_f1",
                    domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
                    baseline_value=0.84,
                    candidate_value=0.69,
                    delta=-0.15,
                    winner="baseline",
                ),
            ),
        ),
        propagation_loss_by_metric={"argument_hypergraph.arc_overall_f1": 0.15},
    )
    (reports_dir / "ovc_arg.json").write_text(
        AblationArtifact(schema_version=1, result=ovc_res).model_dump_json(indent=2),
        encoding="utf-8",
    )

    # CrossSchemaTransferReport
    transfer_rep = CrossSchemaTransferReport(
        source_dataset_id="text2kgbench",
        target_dataset_id="kelm_sub",
        source_schema_version="t2kg-1.0",
        target_schema_version="kelm-1.0",
        source_schema_fingerprint=stable_fingerprint("s1"),
        target_schema_fingerprint=stable_fingerprint("s2"),
        prompts_frozen_verified=True,
        thresholds_frozen_verified=True,
        prompt_regime="zero_tuning_schema_only",
        episteme_prompt_fp=CANONICAL_FP,
        source_report=ovc_res.oracle_report,
        target_report=ovc_res.compounded_report,
        comparison=ovc_res.comparison,
        primary_metric_name="t_f1",
        source_primary_score=0.80,
        target_primary_score=0.72,
        transfer_retention_ratio=0.90,
        empty_prediction_rate_delta=0.0,
        schema_parse_failure_rate_delta=0.01,
    )
    (reports_dir / "transfer_t2kg.json").write_text(
        transfer_rep.model_dump_json(indent=2), encoding="utf-8"
    )

    # 2x2 PromptArchitectureAblationReport on small synthetic bundle
    da_ep_fp = stable_fingerprint("ep-dev-adapted")
    da_bl_fp = stable_fingerprint("bl-dev-adapted")
    ab_rep = await PerDocumentBenchmarkRunner.run_prompt_architecture_ablation(
        bundle=_make_kg_bundle("scierc_2x2", 4),
        suite=kg_suite,
        zero_tuning_manifest=BenchmarkRunManifestConfig(
            benchmark_id="scierc_2x2",
            prompt_regime="zero_tuning_schema_only",
            episteme_prompt_fp=CANONICAL_FP,
            baseline_prompt_fp=bl_fp,
        ),
        dev_adapted_manifest=BenchmarkRunManifestConfig(
            benchmark_id="scierc_2x2",
            prompt_regime="dev_adapted_prompt",
            episteme_prompt_fp=da_ep_fp,
            baseline_prompt_fp=da_bl_fp,
            baseline_task_framing="Extract CS/AI entities and relations.",
        ),
        cells=PromptArchitectureCellSpec(
            tier1_zero_tuning=BenchmarkSystemSpec.from_callable(
                "t1_zt",
                _run_kg_base,
                kind="tier1_baseline",
                is_baseline=True,
                prompt_fingerprint=bl_fp,
            ),
            tier1_dev_adapted=BenchmarkSystemSpec.from_callable(
                "t1_da",
                _run_kg_base,
                kind="tier1_baseline",
                is_baseline=True,
                prompt_fingerprint=da_bl_fp,
            ),
            episteme_zero_tuning=BenchmarkSystemSpec.from_callable(
                "ep_zt",
                _run_kg_ep,
                kind="pipeline",
                is_baseline=False,
                prompt_fingerprint=CANONICAL_FP,
            ),
            episteme_dev_adapted=BenchmarkSystemSpec.from_callable(
                "ep_da",
                _run_kg_ep,
                kind="pipeline",
                is_baseline=False,
                prompt_fingerprint=da_ep_fp,
            ),
        ),
        stats_engine=stats_engine,
        pareto_evaluator=pareto_eval,
        primary_metric_name="edge_micro_f1",
    )
    (reports_dir / "ablation_2x2.json").write_text(
        ab_rep.model_dump_json(indent=2), encoding="utf-8"
    )

    # Isolated supervised upper-bound references
    sup_refs_path = tmp_path / "supervised_refs.json"
    sup_refs_path.write_text(
        json.dumps(
            [
                {
                    "benchmark_id": "scierc",
                    "dataset_id": "scierc",
                    "system_id": "pl_marker",
                    "label": "PL-Marker",
                    "regime": "supervised_upper_bound",
                    "citation": "Ye et al. (2022), ACL 2022",
                    "granularity": "mention",
                    "metrics": {"strict_ner_f1": 0.699, "strict_re_f1": 0.416},
                },
                {
                    "benchmark_id": "scierc",
                    "dataset_id": "scierc",
                    "system_id": "pure",
                    "label": "PURE",
                    "regime": "supervised_upper_bound",
                    "citation": "Zhong & Chen (2021), NAACL 2021",
                    "granularity": "mention",
                    "metrics": {"strict_ner_f1": 0.689, "strict_re_f1": 0.384},
                },
            ]
        ),
        encoding="utf-8",
    )

    # Run CLI aggregator to emit JSON and Markdown
    agg_mod = _load_script_module(
        "aggregate_reports", BENCHMARKS_DIR / "shared" / "aggregate_reports.py"
    )
    out_json = tmp_path / "aggregated.json"
    out_md = tmp_path / "aggregated.md"
    rc = agg_mod.main(
        [
            "--input",
            str(reports_dir),
            "--supervised-references",
            str(sup_refs_path),
            "--output-json",
            str(out_json),
            "--output-markdown",
            str(out_md),
        ]
    )
    assert rc == 0

    agg = AggregatedBenchmarkReport.model_validate_json(
        out_json.read_text(encoding="utf-8")
    )
    assert len(agg.report_fingerprint) == 64
    assert len(agg.system_rows) == 10  # 5 per-doc reports × 2 systems
    assert len(agg.oracle_vs_compounded_rows) == 1
    assert len(agg.transfer_rows) == 1
    assert len(agg.prompt_ablation_rows) == 4
    assert len(agg.supervised_references) == 2

    # Check exact + Soft + failure + Pareto + provenance fields on every row
    for row in agg.system_rows:
        assert row.benchmark_id
        assert row.system_id
        assert row.prompt_regime == "zero_tuning_schema_only"
        assert row.episteme_prompt_fp == CANONICAL_FP
        assert row.baseline_prompt_fp == bl_fp
        assert row.pareto_front_rank is not None
        if row.benchmark_id == "stnb_case_study":
            assert row.low_power is True
            assert row.primary_winner == "inconclusive (low_power)"
        else:
            assert row.low_power is False

    # Re-DocRED candidate row has exact + Soft + G-BS + GM-GBS + failure rates + p_adj
    rd_ep = next(
        r
        for r in agg.system_rows
        if r.benchmark_id == "redocred" and r.system_id == "episteme_kg_stages_1_5"
    )
    assert rd_ep.t_f1 is not None and rd_ep.t_f1.value == pytest.approx(1.0)
    assert rd_ep.g_bs is not None and rd_ep.g_bs.value == pytest.approx(1.0)
    assert rd_ep.gm_gbs is not None and rd_ep.gm_gbs.value == pytest.approx(1.0)
    assert rd_ep.micro_f1 is not None and rd_ep.micro_f1.ci_lower is not None
    assert rd_ep.soft_f1 is not None and rd_ep.soft_f1.value == pytest.approx(1.0)
    assert rd_ep.ser is not None
    assert rd_ep.omission_rate is not None
    assert rd_ep.directionality_inversion_rate is not None
    assert rd_ep.primary_p_value is not None
    assert rd_ep.primary_adjusted_p_value is not None

    rd_bl = next(
        r
        for r in agg.system_rows
        if r.benchmark_id == "redocred" and r.system_id == "single_pass_structured_llm"
    )
    assert rd_bl.empty_prediction_rate == pytest.approx(1.0 / 22.0, abs=1e-6)
    assert rd_bl.schema_parse_failure_rate == pytest.approx(1.0 / 22.0, abs=1e-6)

    # Markdown contains required columns and isolates supervised upper-bound section
    md = out_md.read_text(encoding="utf-8")
    for required_header in (
        "benchmark_id",
        "system_id",
        "prompt_regime",
        "episteme_prompt_fp",
        "baseline_prompt_fp",
        "T-F1",
        "G-BS",
        "GM-GBS",
        "micro-F1 (95% CI)",
        "Soft F1 (95% CI)",
        "SER",
        "OR",
        "dir_inv",
        "empty_rate",
        "parse_fail",
        "cost_usd",
        "latency_s",
        "pareto",
        "p (Yeh)",
        "p_adj (Holm)",
    ):
        assert required_header in md

    same_regime_section, supervised_section = md.split(
        "## Supervised Upper-Bound References (Non-Comparable Regime)"
    )
    assert "pl_marker" not in same_regime_section
    assert "pure" not in same_regime_section
    assert "pl_marker" in supervised_section
    assert "pure" in supervised_section
    assert "supervised_upper_bound" in supervised_section
    assert "oracle_adu" in md
    assert "end_to_end" in md
    assert "0.1500" in md  # propagation loss

    # Aggregator rejects conflating a supervised reference into PerDocumentBenchmarkReport
    with pytest.raises(ValueError, match="Supervised-vs-same-regime conflation"):
        BenchmarkReportAggregator().aggregate(
            per_document_reports=[scierc_rep],
            supervised_references=[
                SupervisedReferenceRow(
                    benchmark_id="scierc",
                    dataset_id="scierc",
                    system_id="episteme_kg_stages_1_5",
                    label="Bad Conflict",
                    citation="N/A",
                )
            ],
        )

    # load_report_artifact dispatches all 4 report types cleanly
    assert isinstance(
        load_report_artifact(reports_dir / "redocred.json"), PerDocumentBenchmarkReport
    )
    assert isinstance(
        load_report_artifact(reports_dir / "ovc_arg.json"), OracleVsCompoundedResult
    )
    assert isinstance(
        load_report_artifact(reports_dir / "transfer_t2kg.json"),
        CrossSchemaTransferReport,
    )
    assert isinstance(
        load_report_artifact(reports_dir / "ablation_2x2.json"),
        type(ab_rep),
    )
