"""Offline deterministic tests for ISSUE-182 prompt adaptation governance & parity.

Covers:
1. ``prompt_regime`` manifest validation and rejection of ``dev_adapted_prompt``
   configurations lacking Tier-1 baseline parity prompts or identical few-shots.
2. Pre-flight ``prompt_lock.json`` validation, fingerprint drift detection, and
   fail-fast test-split leakage guards (both ``source_split="test"`` and
   overlapping ``few_shot_doc_id``s).
3. ``zero_tuning_schema_only`` frozen-prompt invariance across benchmarks and
   compatibility between ``episteme_eval`` YAML governance loader and
   ``YamlBundlePromptProvider``.
4. First-class 2x2 ``{Tier-1 Single-Pass, Episteme} × {zero_tuning, dev_adapted}``
   ablation preset on both KG (SciERC) and Argument Graph (Arg-Microtexts)
   benchmarks, including exact lift decompositions and provenance-tagged
   Markdown summary tables.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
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
    EvaluationDomain,
    FewShotExemplar,
    PromptLockManifest,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_eval import (
    ARG_MICROTEXTS_SCHEMA,
    SCIERC_SCHEMA,
    ArgumentHypergraphEvaluator,
    BenchmarkBundle,
    BenchmarkSystemSpec,
    DocumentExecutionOutput,
    EvalModelPorts,
    EvaluationSuiteBuilder,
    FlatChunkOpenIEOutput,
    FlatLLMOpenIEBaseline,
    OptimalBipartiteTripleAligner,
    PerDocumentBenchmarkRunner,
    PromptArchitectureCellSpec,
    SinglePassAtomItem,
    SinglePassEntityItem,
    SinglePassExtractionOutput,
    SinglePassRelationItem,
    SinglePassStructuredLLMBaseline,
    SinglePassTripleItem,
    StageAblationOrchestrator,
    StatisticalComparisonEngine,
    StrictExactTripleEvaluator,
    compute_bundle_fingerprint,
    load_canonical_domain_neutral_bundle,
    load_few_shots_yaml,
    load_prompt_bundle_yaml,
    load_prompt_lock,
    render_benchmark_summary_markdown,
    resolve_prompt_governance,
    validate_prompt_lock_preflight,
    write_prompt_lock,
)
from episteme_eval.baselines.base import build_baseline_snapshot
from pydantic import ValidationError

REPO_ROOT = Path(__file__).resolve().parents[3]


class _DeterministicMockLLM:
    """Offline ``StructuredLLM`` returning caller-supplied outputs and recording prompts."""

    model_name = "mock/issue-182-llm"

    def __init__(self, response_fn: Any) -> None:
        self._response_fn = response_fn
        self.rendered_prompts: list[str] = []

    def fingerprint(self) -> dict[str, Any]:
        return {"class": "_DeterministicMockLLM", "model_name": self.model_name}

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
        return self._response_fn(output_cls, prompt_args)


def _load_run_benchmark_module() -> Any:
    """Import ``benchmarks/shared/run_benchmark.py`` via ``importlib``."""
    script_path = REPO_ROOT / "benchmarks" / "shared" / "run_benchmark.py"
    spec = importlib.util.spec_from_file_location("run_benchmark_182", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_scierc_bundle(n_docs: int = 6) -> BenchmarkBundle:
    """Build a synthetic multi-document SciERC bundle with 2 triples per doc."""
    docs: list[L1Document] = []
    chunks: list[L1Chunk] = []
    entities: list[L2Entity] = []
    triples: list[L2Triple] = []
    doc_ids: list[str] = []
    for i in range(n_docs):
        doc_id = f"scierc_test_{i:03d}"
        chunk_id = f"{doc_id}::c0"
        text = f"Method{i} solves Task{i} evaluated by Metric{i}."
        doc_ids.append(doc_id)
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
                id=chunk_id,
                text=text,
                source_doc_id=doc_id,
                sequence_index=0,
                token_count=len(text.split()),
            )
        )
        m_ent = L2Entity(
            id=f"{doc_id}::m",
            name=f"Method{i}",
            label="Method",
            source_chunk_ids=[chunk_id],
        )
        t_ent = L2Entity(
            id=f"{doc_id}::t",
            name=f"Task{i}",
            label="Task",
            source_chunk_ids=[chunk_id],
        )
        k_ent = L2Entity(
            id=f"{doc_id}::k",
            name=f"Metric{i}",
            label="Metric",
            source_chunk_ids=[chunk_id],
        )
        entities.extend([m_ent, t_ent, k_ent])
        triples.extend(
            [
                L2Triple(
                    subject_id=m_ent.id,
                    predicate="USED-FOR",
                    object_id=t_ent.id,
                    confidence=1.0,
                    scope="global",
                    source_chunk_id=chunk_id,
                ),
                L2Triple(
                    subject_id=k_ent.id,
                    predicate="EVALUATE-FOR",
                    object_id=t_ent.id,
                    confidence=1.0,
                    scope="global",
                    source_chunk_id=chunk_id,
                ),
            ]
        )
    return BenchmarkBundle(
        dataset_id="scierc_synthetic",
        dataset_fingerprint=compute_bundle_fingerprint(
            dataset_id="scierc_synthetic",
            schema_config=SCIERC_SCHEMA,
            documents=tuple(docs),
            entities=tuple(entities),
            triples=tuple(triples),
            atoms=(),
            relations=(),
        ),
        tier="tier1_external",
        task_scope="l2_kg_extraction",
        schema_config=SCIERC_SCHEMA,
        document_ids=tuple(doc_ids),
        documents=tuple(docs),
        chunks=tuple(chunks),
        entities=tuple(entities),
        triples=tuple(triples),
    )


def _make_arg_microtexts_bundle(n_docs: int = 6) -> BenchmarkBundle:
    """Build a synthetic multi-document Arg-Microtexts bundle with 2 atoms/1 relation per doc."""
    docs: list[L1Document] = []
    chunks: list[L1Chunk] = []
    atoms: list[TheoryAtom] = []
    relations: list[TheoryRelation] = []
    doc_ids: list[str] = []
    for i in range(n_docs):
        doc_id = f"en::micro_test_{i:03d}"
        chunk_id = f"{doc_id}::c0"
        text = f"Policy {i} reduces risk. Study {i} supports policy {i}."
        doc_ids.append(doc_id)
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
                id=chunk_id,
                text=text,
                source_doc_id=doc_id,
                sequence_index=0,
                token_count=len(text.split()),
            )
        )
        a1 = TheoryAtom(
            id=f"{doc_id}::a1",
            text=f"Policy {i} reduces risk.",
            component_type="Claim",
            source_chunk_id=chunk_id,
            confidence=1.0,
            intensional_mode="asserted",
        )
        a2 = TheoryAtom(
            id=f"{doc_id}::a2",
            text=f"Study {i} supports policy {i}.",
            component_type="Proponent",
            source_chunk_id=chunk_id,
            confidence=1.0,
            intensional_mode="asserted",
        )
        atoms.extend([a1, a2])
        relations.append(
            TheoryRelation(
                id=f"{doc_id}::r1",
                source_id=a2.id,
                target_id=a1.id,
                premise_ids=(a2.id,),
                relation_type="SUPPORTS_ARG",
                confidence=1.0,
                scope="local",
            )
        )
    return BenchmarkBundle(
        dataset_id="arg_microtexts_synthetic",
        dataset_fingerprint=compute_bundle_fingerprint(
            dataset_id="arg_microtexts_synthetic",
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


def _kg_triple_f1_mock(doc_bundle: BenchmarkBundle, n_correct_triples: int) -> Any:
    """Return a deterministic KG snapshot keeping ``n_correct_triples`` out of gold."""
    return build_baseline_snapshot(
        run_id=f"run::{doc_bundle.document_ids[0]}",
        baseline_name="mock",
        baseline_fingerprint="mock_fp",
        schema=doc_bundle.schema_config,
        documents=doc_bundle.documents,
        chunks=doc_bundle.chunks,
        entities=doc_bundle.entities,
        global_triples=doc_bundle.triples[:n_correct_triples],
    )


@pytest.mark.asyncio
async def test_prompt_regime_manifest_validation_and_baseline_parity_rejection(
    tmp_path: Path,
) -> None:
    """Enforce strict regime purity, Tier-1 baseline parity, and runner rejection."""
    # Missing prompt_regime fails
    with pytest.raises(ValidationError):
        BenchmarkRunManifestConfig(benchmark_id="scierc")  # type: ignore[call-arg]

    # zero_tuning_schema_only rejects non-neutral profile or custom baseline bundle
    with pytest.raises(ValidationError, match="prompts_domain_neutral"):
        BenchmarkRunManifestConfig(
            benchmark_id="scierc",
            prompt_regime="zero_tuning_schema_only",
            prompt_profile_name="custom_profile",
        )
    with pytest.raises(ValidationError, match="baseline_prompt_bundle_path"):
        BenchmarkRunManifestConfig(
            benchmark_id="scierc",
            prompt_regime="zero_tuning_schema_only",
            baseline_prompt_bundle_path="custom_baseline.yaml",
        )
    with pytest.raises(ValidationError, match="prompts_domain_neutral"):
        PromptLockManifest(
            prompt_regime="zero_tuning_schema_only",
            episteme_prompt_fp="a" * 64,
            prompt_profile_name="custom_profile",
        )
    with pytest.raises(ValidationError, match="few_shot_split"):
        PromptLockManifest(
            prompt_regime="zero_tuning_schema_only",
            episteme_prompt_fp="a" * 64,
            few_shot_split="dev",
        )

    # dev_adapted_prompt rejects missing Tier-1 baseline prompt declaration
    with pytest.raises(ValidationError, match="Tier-1 baseline prompt parity"):
        BenchmarkRunManifestConfig(
            benchmark_id="scierc",
            prompt_regime="dev_adapted_prompt",
            episteme_prompt_fp="a" * 64,
        )

    # Content-level few-shot parity rejects same doc_id with modified expected_output
    ex_ep = FewShotExemplar(
        source_split="dev",
        doc_id="scierc_dev_001",
        input_text="Sample input.",
        expected_output={"label": "Method"},
    )
    ex_bl_drift = FewShotExemplar(
        source_split="dev",
        doc_id="scierc_dev_001",
        input_text="Sample input.",
        expected_output={"label": "Task"},
    )
    with pytest.raises(ValidationError, match="identical dev/train few-shot exemplars"):
        BenchmarkRunManifestConfig(
            benchmark_id="scierc",
            prompt_regime="dev_adapted_prompt",
            episteme_prompt_fp="a" * 64,
            baseline_prompt_fp="b" * 64,
            few_shot_exemplars=(ex_ep,),
            baseline_few_shot_exemplars=(ex_bl_drift,),
        )

    # Tier-1 baselines enforce regime invariants directly
    mock_llm = _DeterministicMockLLM(
        lambda output_cls, _args: (
            SinglePassExtractionOutput()
            if output_cls is SinglePassExtractionOutput
            else FlatChunkOpenIEOutput()
        )
    )
    ports = EvalModelPorts(llm=mock_llm)
    with pytest.raises(ValueError, match="forbids task_framing"):
        SinglePassStructuredLLMBaseline(
            models=ports,
            schema=SCIERC_SCHEMA,
            prompt_regime="zero_tuning_schema_only",
            task_framing="Adapted instructions.",
        )
    with pytest.raises(ValueError, match="requires task_framing"):
        SinglePassStructuredLLMBaseline(
            models=ports,
            schema=SCIERC_SCHEMA,
            prompt_regime="dev_adapted_prompt",
        )
    with pytest.raises(ValueError, match="forbids task_framing"):
        FlatLLMOpenIEBaseline(
            models=ports,
            schema=SCIERC_SCHEMA,
            prompt_regime="zero_tuning_schema_only",
            few_shot_examples=[ex_ep],
        )
    with pytest.raises(ValueError, match="requires task_framing"):
        FlatLLMOpenIEBaseline(
            models=ports,
            schema=SCIERC_SCHEMA,
            prompt_regime="dev_adapted_prompt",
        )

    # from_manifest() injects identical framing + dev few-shots into both Tier-1 baselines
    manifest_cfg = BenchmarkRunManifestConfig(
        benchmark_id="scierc",
        prompt_regime="dev_adapted_prompt",
        prompt_bundle_path=str(REPO_ROOT / "benchmarks/scierc/prompt_bundle.yaml"),
        few_shots_path=str(REPO_ROOT / "benchmarks/scierc/few_shots_dev.yaml"),
        baseline_task_framing="Extract SciERC scientific entities and relations.",
    )
    sp = SinglePassStructuredLLMBaseline.from_manifest(
        models=ports, manifest_config=manifest_cfg, schema=SCIERC_SCHEMA
    )
    flat = FlatLLMOpenIEBaseline.from_manifest(
        models=ports, manifest_config=manifest_cfg, schema=SCIERC_SCHEMA
    )
    assert sp.prompt_regime == "dev_adapted_prompt"
    assert flat.prompt_regime == "dev_adapted_prompt"
    assert sp.few_shot_doc_ids == ("scierc_dev_001", "scierc_dev_002")
    assert flat.few_shot_doc_ids == ("scierc_dev_001", "scierc_dev_002")

    chunk = L1Chunk(
        id="c0",
        text="BERT is used for NER.",
        source_doc_id="scierc_test_000",
        sequence_index=0,
        token_count=5,
    )
    sp_res = await sp.run([chunk])
    flat_res = await flat.run([chunk])
    assert sp_res.snapshot.provenance.prompt_regime == "dev_adapted_prompt"
    assert sp_res.snapshot.provenance.baseline_prompt_fp == sp.prompt_fingerprint
    assert sp_res.metadata["prompt_regime"] == "dev_adapted_prompt"
    assert sp_res.metadata["few_shot_doc_ids"] == ["scierc_dev_001", "scierc_dev_002"]
    assert flat_res.snapshot.provenance.baseline_prompt_fp == flat.prompt_fingerprint
    assert "BiLSTM-CRF" in mock_llm.rendered_prompts[0]
    assert "BiLSTM-CRF" in mock_llm.rendered_prompts[1]
    # Few-shot examples MUST precede target Passage/Chunk so LLMs do not extract from exemplars
    assert mock_llm.rendered_prompts[0].index(
        "Few-Shot Examples:"
    ) < mock_llm.rendered_prompts[0].index("Passage:")
    assert mock_llm.rendered_prompts[1].index(
        "Few-Shot Examples:"
    ) < mock_llm.rendered_prompts[1].index("Chunk:")

    # PerDocumentBenchmarkRunner rejects unadapted Tier-1 baseline in dev_adapted_prompt
    bundle = _make_scierc_bundle(n_docs=2)
    suite = (
        EvaluationSuiteBuilder()
        .with_aligner(
            OptimalBipartiteTripleAligner(
                domain=EvaluationDomain.KNOWLEDGE_GRAPH, schema=SCIERC_SCHEMA
            )
        )
        .with_evaluator(StrictExactTripleEvaluator(schema=SCIERC_SCHEMA))
        .build()
    )
    unadapted_sp = SinglePassStructuredLLMBaseline(
        models=ports,
        schema=SCIERC_SCHEMA,
        prompt_regime="zero_tuning_schema_only",
    )
    runner = PerDocumentBenchmarkRunner(
        manifest_config=manifest_cfg,
        suite=suite,
        checkpoint_dir=tmp_path / "ckpt_reject",
    )
    with pytest.raises(ValueError, match="does not match manifest regime"):
        await runner.run(
            bundle,
            [BenchmarkSystemSpec.from_baseline("sp_unadapted", unadapted_sp)],
        )

    # Also reject Tier-1 baseline missing the required dev few-shot doc_ids
    missing_fs_sp = SinglePassStructuredLLMBaseline(
        models=ports,
        schema=SCIERC_SCHEMA,
        prompt_regime="dev_adapted_prompt",
        task_framing="Extract SciERC scientific entities and relations.",
    )
    with pytest.raises(ValueError, match="do not match required manifest"):
        await runner.run(
            bundle,
            [BenchmarkSystemSpec.from_baseline("sp_missing_fs", missing_fs_sp)],
        )

    # Also reject untyped from_callable tier1_baseline with prompt_regime=None missing few_shot_doc_ids
    async def _noop_bl(
        doc_bundle: BenchmarkBundle, _run_id: str
    ) -> DocumentExecutionOutput:
        snap, cost = _kg_triple_f1_mock(doc_bundle, 1)
        return DocumentExecutionOutput(snapshot=snap, cost_profile=cost)

    with pytest.raises(ValueError, match="do not match required manifest"):
        await runner.run(
            bundle,
            [
                BenchmarkSystemSpec.from_callable(
                    "bl_untyped_missing_fs",
                    _noop_bl,
                    kind="tier1_baseline",
                    is_baseline=True,
                )
            ],
        )


@pytest.mark.asyncio
async def test_preflight_prompt_lock_and_test_split_leakage_guard(
    tmp_path: Path,
) -> None:
    """Verify fail-fast checks on test source_split, overlapping doc_ids, and lock drift."""
    # 1. YAML few-shots file with top-level source_split: test
    bad_top = tmp_path / "bad_top.yaml"
    bad_top.write_text(
        yaml.safe_dump(
            {
                "source_split": "test",
                "exemplars": [
                    {
                        "doc_id": "d1",
                        "input_text": "x",
                        "expected_output": {"entities": []},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Test-split leakage detected"):
        load_few_shots_yaml(bad_top)

    # 2. YAML few-shots file with per-exemplar source_split: test
    bad_item = tmp_path / "bad_item.yaml"
    bad_item.write_text(
        yaml.safe_dump(
            {
                "exemplars": [
                    {
                        "source_split": "test",
                        "doc_id": "d1",
                        "input_text": "x",
                        "expected_output": {"entities": []},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Test-split leakage detected"):
        load_few_shots_yaml(bad_item)

    # 3. Dict few-shot with source_split: test rejected by Tier-1 baseline
    mock_llm = _DeterministicMockLLM(lambda cls, _a: cls())
    with pytest.raises(ValueError, match="Test-split leakage detected"):
        SinglePassStructuredLLMBaseline(
            models=EvalModelPorts(llm=mock_llm),
            few_shot_examples=[{"source_split": "test", "doc_id": "t1", "x": "y"}],
        )

    # 4. Overlapping doc_id between few_shots_dev.yaml and test split fails fast
    overlap_fs = tmp_path / "overlap_fs.yaml"
    overlap_fs.write_text(
        yaml.safe_dump(
            {
                "source_split": "dev",
                "exemplars": [
                    {
                        "source_split": "dev",
                        "doc_id": "scierc_test_001",
                        "input_text": "Leaked doc.",
                        "expected_output": {"entities": []},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    leak_manifest = BenchmarkRunManifestConfig(
        benchmark_id="scierc_leak",
        prompt_regime="dev_adapted_prompt",
        prompt_bundle_path=str(REPO_ROOT / "benchmarks/scierc/prompt_bundle.yaml"),
        few_shots_path=str(overlap_fs),
        baseline_task_framing="Frame.",
    )
    bundle = _make_scierc_bundle(n_docs=3)
    with pytest.raises(ValueError, match="Test-split leakage detected"):
        resolve_prompt_governance(leak_manifest, test_doc_ids=bundle.document_ids)

    # 5. Round-trip prompt_lock.json and verify drift checks
    scierc_bundle_yaml = yaml.safe_load(
        (REPO_ROOT / "benchmarks/scierc/prompt_bundle.yaml").read_text(encoding="utf-8")
    )
    good_manifest = BenchmarkRunManifestConfig(
        benchmark_id="scierc_lock_test",
        prompt_regime="dev_adapted_prompt",
        prompt_bundle_path=str(REPO_ROOT / "benchmarks/scierc/prompt_bundle.yaml"),
        few_shots_path=str(REPO_ROOT / "benchmarks/scierc/few_shots_dev.yaml"),
        baseline_task_framing=scierc_bundle_yaml["baseline_task_framing"],
    )
    gov = resolve_prompt_governance(good_manifest, test_doc_ids=bundle.document_ids)
    lock_path = write_prompt_lock(gov.prompt_lock, tmp_path / "prompt_lock.json")
    loaded_lock = load_prompt_lock(lock_path)
    assert loaded_lock == gov.prompt_lock
    assert loaded_lock.few_shot_split == "dev"
    assert loaded_lock.few_shot_doc_ids == ("scierc_dev_001", "scierc_dev_002")

    # Passes when everything matches
    validate_prompt_lock_preflight(
        loaded_lock,
        gov.manifest_config,
        bundle.document_ids,
        expected_episteme_prompt_fp=gov.episteme_prompt_fp,
        expected_baseline_prompt_fp=gov.baseline_prompt_fp,
        system_episteme_fps={"ep": gov.episteme_prompt_fp},
        system_baseline_fps={"bl": gov.baseline_prompt_fp or ""},
    )

    # Fails on episteme_prompt_fp drift
    with pytest.raises(ValueError, match="episteme_prompt_fp mismatch"):
        validate_prompt_lock_preflight(
            loaded_lock,
            gov.manifest_config,
            bundle.document_ids,
            expected_episteme_prompt_fp="0" * 64,
        )

    # Fails on baseline_prompt_fp drift
    with pytest.raises(ValueError, match="baseline_prompt_fp mismatch"):
        validate_prompt_lock_preflight(
            loaded_lock,
            gov.manifest_config,
            bundle.document_ids,
            expected_baseline_prompt_fp="1" * 64,
        )

    # Fails on per-system fingerprint drift
    with pytest.raises(ValueError, match="does not match locked baseline_prompt_fp"):
        validate_prompt_lock_preflight(
            loaded_lock,
            gov.manifest_config,
            bundle.document_ids,
            system_baseline_fps={"bl": "2" * 64},
        )

    # Runner writes both episteme_prompt_fp and baseline_prompt_fp side-by-side to manifest.json
    suite = (
        EvaluationSuiteBuilder()
        .with_aligner(
            OptimalBipartiteTripleAligner(
                domain=EvaluationDomain.KNOWLEDGE_GRAPH, schema=SCIERC_SCHEMA
            )
        )
        .with_evaluator(StrictExactTripleEvaluator(schema=SCIERC_SCHEMA))
        .build()
    )
    ckpt_dir = tmp_path / "ckpt_lock"
    runner = PerDocumentBenchmarkRunner(
        manifest_config=good_manifest,
        suite=suite,
        prompt_lock=loaded_lock,
        checkpoint_dir=ckpt_dir,
    )

    async def _noop_exec(
        doc_bundle: BenchmarkBundle, _run_id: str
    ) -> DocumentExecutionOutput:
        snap, cost = _kg_triple_f1_mock(doc_bundle, 1)
        return DocumentExecutionOutput(snapshot=snap, cost_profile=cost)

    await runner.run(
        bundle,
        [
            BenchmarkSystemSpec.from_callable(
                "ep",
                _noop_exec,
                kind="pipeline",
                prompt_fingerprint=gov.episteme_prompt_fp,
                prompt_regime="dev_adapted_prompt",
            ),
            BenchmarkSystemSpec.from_callable(
                "bl",
                _noop_exec,
                kind="tier1_baseline",
                is_baseline=True,
                prompt_fingerprint=gov.baseline_prompt_fp,
                prompt_regime="dev_adapted_prompt",
                few_shot_doc_ids=loaded_lock.few_shot_doc_ids,
            ),
        ],
    )
    saved_manifest = json.loads(
        (ckpt_dir / "manifest.json").read_text(encoding="utf-8")
    )
    assert saved_manifest["episteme_prompt_fp"] == gov.episteme_prompt_fp
    assert saved_manifest["baseline_prompt_fp"] == gov.baseline_prompt_fp
    saved_lock = json.loads((ckpt_dir / "prompt_lock.json").read_text(encoding="utf-8"))
    assert saved_lock["episteme_prompt_fp"] == gov.episteme_prompt_fp
    assert saved_lock["baseline_prompt_fp"] == gov.baseline_prompt_fp

    # End-to-end: locked runner accepts BOTH real SinglePassStructuredLLMBaseline.from_manifest()
    # AND real FlatLLMOpenIEBaseline.from_manifest() simultaneously, and rejects drift on either.
    mock_llm_both = _DeterministicMockLLM(
        lambda output_cls, _args: (
            SinglePassExtractionOutput()
            if output_cls is SinglePassExtractionOutput
            else FlatChunkOpenIEOutput()
        )
    )
    ports_both = EvalModelPorts(llm=mock_llm_both)
    sp_real = SinglePassStructuredLLMBaseline.from_manifest(
        models=ports_both,
        manifest_config=good_manifest,
        schema=SCIERC_SCHEMA,
        target_mode="knowledge_graph",
    )
    flat_real = FlatLLMOpenIEBaseline.from_manifest(
        models=ports_both,
        manifest_config=good_manifest,
        schema=SCIERC_SCHEMA,
    )
    ckpt_real = tmp_path / "ckpt_lock_real_baselines"
    runner_real = PerDocumentBenchmarkRunner(
        manifest_config=good_manifest,
        suite=suite,
        prompt_lock=loaded_lock,
        checkpoint_dir=ckpt_real,
    )
    await runner_real.run(
        bundle,
        [
            BenchmarkSystemSpec.from_callable(
                "ep",
                _noop_exec,
                kind="pipeline",
                prompt_fingerprint=gov.episteme_prompt_fp,
                prompt_regime="dev_adapted_prompt",
            ),
            BenchmarkSystemSpec.from_baseline("sp_real", sp_real),
            BenchmarkSystemSpec.from_baseline("flat_real", flat_real),
        ],
    )
    saved_real_lock = json.loads(
        (ckpt_real / "prompt_lock.json").read_text(encoding="utf-8")
    )
    assert (
        saved_real_lock["baseline_prompt_fps"]["SinglePassStructuredLLMBaseline"]
        == sp_real.prompt_fingerprint
    )
    assert (
        saved_real_lock["baseline_prompt_fps"]["FlatLLMOpenIEBaseline"]
        == flat_real.prompt_fingerprint
    )

    # Drifting a single baseline's framing still fails fast against the locked manifest
    drifted_sp = SinglePassStructuredLLMBaseline(
        models=ports_both,
        schema=SCIERC_SCHEMA,
        task_framing="Drifted instructions.",
        few_shot_examples=gov.few_shot_exemplars,
        prompt_regime="dev_adapted_prompt",
    )
    with pytest.raises(ValueError, match="Prompt lock drift"):
        await runner_real.run(
            bundle,
            [BenchmarkSystemSpec.from_baseline("sp_drifted", drifted_sp)],
        )

    # Mixed train+dev few-shot provenance is preserved as "train+dev"
    mixed_ex_train = FewShotExemplar(
        source_split="train",
        doc_id="train_001",
        input_text="Train input.",
        expected_output={"entities": []},
    )
    mixed_ex_dev = FewShotExemplar(
        source_split="dev",
        doc_id="dev_001",
        input_text="Dev input.",
        expected_output={"entities": []},
    )
    mixed_manifest = BenchmarkRunManifestConfig(
        benchmark_id="scierc_mixed",
        prompt_regime="dev_adapted_prompt",
        baseline_task_framing="Frame.",
        few_shot_exemplars=(mixed_ex_train, mixed_ex_dev),
        baseline_few_shot_exemplars=(mixed_ex_train, mixed_ex_dev),
    )
    assert (
        mixed_manifest.build_prompt_lock(episteme_prompt_fp="a" * 64).few_shot_split
        == "train+dev"
    )


def test_zero_tuning_frozen_prompt_invariance_across_benchmarks(
    tmp_path: Path,
) -> None:
    """Verify frozen prompts_domain_neutral.yaml invariance and tampered rejection."""
    from episteme_pipeline.prompts.providers import (
        YamlBundlePromptProvider,
        prompts_domain_neutral,
    )

    canonical = load_canonical_domain_neutral_bundle()
    assert canonical.profile_name == "prompts_domain_neutral"
    assert canonical.prompt_regime == "zero_tuning_schema_only"
    assert canonical.bundle_fingerprint == prompts_domain_neutral().bundle_fingerprint()

    neutral_path = REPO_ROOT / "benchmarks/shared/prompts_domain_neutral.yaml"
    scierc_zt = resolve_prompt_governance(
        BenchmarkRunManifestConfig(
            benchmark_id="scierc",
            prompt_regime="zero_tuning_schema_only",
            prompt_bundle_path=str(neutral_path),
        ),
        test_doc_ids=_make_scierc_bundle(2).document_ids,
    )
    arg_zt = resolve_prompt_governance(
        BenchmarkRunManifestConfig(
            benchmark_id="arg_microtexts",
            prompt_regime="zero_tuning_schema_only",
            prompt_bundle_path=str(neutral_path),
        ),
        test_doc_ids=_make_arg_microtexts_bundle(2).document_ids,
    )
    # Identical frozen prompt fingerprint across completely distinct schemas/benchmarks
    assert scierc_zt.episteme_prompt_fp == arg_zt.episteme_prompt_fp
    assert scierc_zt.episteme_prompt_fp == canonical.bundle_fingerprint
    assert scierc_zt.prompt_lock.few_shot_doc_ids == ()
    assert arg_zt.prompt_lock.few_shot_doc_ids == ()

    # Per-suite dev_adapted_prompt bundles match YamlBundlePromptProvider hashes
    for rel in (
        "benchmarks/scierc/prompt_bundle.yaml",
        "benchmarks/arg_microtexts/prompt_bundle.yaml",
    ):
        bundle_path = REPO_ROOT / rel
        loaded = load_prompt_bundle_yaml(bundle_path)
        provider = YamlBundlePromptProvider(bundle_path)
        assert loaded.prompt_regime == "dev_adapted_prompt"
        assert loaded.bundle_fingerprint == provider.bundle_fingerprint()

    # Tampered domain-neutral bundle fails fast in zero_tuning_schema_only
    tampered_raw = yaml.safe_load(neutral_path.read_text(encoding="utf-8"))
    tampered_raw.pop("bundle_fingerprint", None)
    tampered_raw["bundles"]["ner_extraction"]["direct_template"] += "\nExtra hint.\n"
    tampered_path = tmp_path / "tampered_neutral.yaml"
    tampered_path.write_text(yaml.safe_dump(tampered_raw), encoding="utf-8")

    tampered_cfg = BenchmarkRunManifestConfig(
        benchmark_id="scierc",
        prompt_regime="zero_tuning_schema_only",
        prompt_bundle_path=str(tampered_path),
    )
    with pytest.raises(ValueError, match="frozen-prompt violation"):
        resolve_prompt_governance(tampered_cfg)

    # Tampering with top-level framing in prompts_domain_neutral.yaml fails fast in both loaders
    framing_tampered_raw = yaml.safe_load(neutral_path.read_text(encoding="utf-8"))
    framing_tampered_raw["episteme_task_framing"] = "SECRET CHEAT FRAMING"
    framing_tampered_dir = tmp_path / "framing_tampered"
    framing_tampered_dir.mkdir()
    framing_tampered_path = framing_tampered_dir / "prompts_domain_neutral.yaml"
    framing_tampered_path.write_text(
        yaml.safe_dump(framing_tampered_raw), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="bundle_fingerprint"):
        load_canonical_domain_neutral_bundle(explicit_path=framing_tampered_path)
    with pytest.raises(ValueError, match="bundle_fingerprint"):
        YamlBundlePromptProvider(framing_tampered_path)

    # Tampering with baseline_task_framing in a dev_adapted_prompt bundle also fails fast
    scierc_path = REPO_ROOT / "benchmarks/scierc/prompt_bundle.yaml"
    scierc_tampered = yaml.safe_load(scierc_path.read_text(encoding="utf-8"))
    scierc_tampered["baseline_task_framing"] = "Modified baseline framing."
    scierc_tampered_path = tmp_path / "scierc_tampered.yaml"
    scierc_tampered_path.write_text(yaml.safe_dump(scierc_tampered), encoding="utf-8")
    with pytest.raises(ValueError, match="bundle_fingerprint"):
        load_prompt_bundle_yaml(scierc_tampered_path)
    with pytest.raises(ValueError, match="bundle_fingerprint"):
        YamlBundlePromptProvider(scierc_tampered_path)

    # YamlBundlePromptProvider inherits omitted companion templates, preserves
    # decision_criteria: null, injects framing + few-shots BEFORE input sections,
    # and matches gov.episteme_prompt_fp via governance_fingerprint().
    for suite_name, bundle_key, marker in (
        ("scierc", "ner_extraction", "### Input Text"),
        ("arg_microtexts", "acc_classification", "### Input Text"),
    ):
        bpath = REPO_ROOT / f"benchmarks/{suite_name}/prompt_bundle.yaml"
        fpath = REPO_ROOT / f"benchmarks/{suite_name}/few_shots_dev.yaml"
        loaded_b = load_prompt_bundle_yaml(bpath)
        manifest_s = BenchmarkRunManifestConfig(
            benchmark_id=suite_name,
            prompt_regime="dev_adapted_prompt",
            prompt_bundle_path=str(bpath),
            few_shots_path=str(fpath),
            baseline_task_framing=loaded_b.baseline_task_framing,
        )
        gov_s = resolve_prompt_governance(manifest_s, test_doc_ids=["test_doc_999"])
        prov_s = YamlBundlePromptProvider(
            bpath,
            episteme_task_framing=gov_s.manifest_config.episteme_task_framing,
            few_shot_exemplars=gov_s.few_shot_exemplars,
        )
        assert prov_s.governance_fingerprint() == gov_s.episteme_prompt_fp
        eff = prov_s.get_bundle(bundle_key)
        assert eff.reasoning_template is not None
        assert eff.decision_template is not None
        assert eff.decision_criteria is None
        if suite_name == "scierc":
            assert eff.gleaning_template is not None
            assert "Generic" in eff.direct_template
        assert "Task Framing:" in eff.direct_template
        assert "Few-Shot Examples:" in eff.direct_template
        assert eff.direct_template.index(
            "Few-Shot Examples:"
        ) < eff.direct_template.index(marker)

    rb_mod = _load_run_benchmark_module()
    with pytest.raises(ValueError, match="frozen-prompt violation"):
        rb_mod.resolve_prompt_provider(tampered_cfg, tmp_path)


@pytest.mark.asyncio
async def test_2x2_prompt_vs_architecture_ablation_kg_and_argument_benchmarks(
    tmp_path: Path,
) -> None:
    """Verify exact 2x2 lift decomposition and provenance-tagged tables on KG & Arg benchmarks."""
    # --- Part A: SciERC (KG) via PerDocumentBenchmarkRunner.run_prompt_architecture_ablation ---
    scierc_bundle = _make_scierc_bundle(n_docs=6)
    kg_suite = (
        EvaluationSuiteBuilder()
        .with_aligner(
            OptimalBipartiteTripleAligner(
                domain=EvaluationDomain.KNOWLEDGE_GRAPH, schema=SCIERC_SCHEMA
            )
        )
        .with_evaluator(StrictExactTripleEvaluator(schema=SCIERC_SCHEMA))
        .build()
    )
    zt_manifest_kg = BenchmarkRunManifestConfig(
        benchmark_id="scierc_2x2",
        prompt_regime="zero_tuning_schema_only",
        prompt_bundle_path=str(
            REPO_ROOT / "benchmarks/shared/prompts_domain_neutral.yaml"
        ),
    )
    scierc_bundle_yaml = yaml.safe_load(
        (REPO_ROOT / "benchmarks/scierc/prompt_bundle.yaml").read_text(encoding="utf-8")
    )
    da_manifest_kg = BenchmarkRunManifestConfig(
        benchmark_id="scierc_2x2",
        prompt_regime="dev_adapted_prompt",
        prompt_bundle_path=str(REPO_ROOT / "benchmarks/scierc/prompt_bundle.yaml"),
        few_shots_path=str(REPO_ROOT / "benchmarks/scierc/few_shots_dev.yaml"),
        baseline_task_framing=scierc_bundle_yaml["baseline_task_framing"],
    )
    da_gov_kg = resolve_prompt_governance(
        da_manifest_kg, test_doc_ids=scierc_bundle.document_ids
    )
    zt_gov_kg = resolve_prompt_governance(
        zt_manifest_kg, test_doc_ids=scierc_bundle.document_ids
    )

    def _make_sp_kg_llm(keep_triples: int) -> _DeterministicMockLLM:
        def _respond(_output_cls: type[Any], args: dict[str, Any]) -> Any:
            passage = str(args.get("passage", ""))
            idx = next(i for i in range(6) if f"Method{i}" in passage)
            triples = [
                SinglePassTripleItem(
                    subject_id="e1",
                    predicate="USED-FOR",
                    object_id="e2",
                    confidence=1.0,
                ),
                SinglePassTripleItem(
                    subject_id="e3",
                    predicate="EVALUATE-FOR",
                    object_id="e2",
                    confidence=1.0,
                ),
            ][:keep_triples]
            return SinglePassExtractionOutput(
                entities=[
                    SinglePassEntityItem(id="e1", name=f"Method{idx}", label="Method"),
                    SinglePassEntityItem(id="e2", name=f"Task{idx}", label="Task"),
                    SinglePassEntityItem(id="e3", name=f"Metric{idx}", label="Metric"),
                ],
                triples=triples,
            )

        return _DeterministicMockLLM(_respond)

    # Tier-1 zero-tuning: 0/2 triples (edge_micro_f1 = 0.0)
    # Tier-1 dev-adapted: 1/2 triples (edge_micro_f1 = 2/3 = 0.666667)
    # Episteme zero-tuning: 1/2 triples (edge_micro_f1 = 0.666667)
    # Episteme dev-adapted: 2/2 triples (edge_micro_f1 = 1.0)
    t1_zt = SinglePassStructuredLLMBaseline.from_manifest(
        models=EvalModelPorts(llm=_make_sp_kg_llm(0)),
        manifest_config=zt_manifest_kg,
        schema=SCIERC_SCHEMA,
        target_mode="knowledge_graph",
    )
    t1_da = SinglePassStructuredLLMBaseline.from_manifest(
        models=EvalModelPorts(llm=_make_sp_kg_llm(1)),
        manifest_config=da_manifest_kg,
        schema=SCIERC_SCHEMA,
        target_mode="knowledge_graph",
    )

    async def _ep_zt_kg(
        doc_bundle: BenchmarkBundle, _run_id: str
    ) -> DocumentExecutionOutput:
        snap, cost = _kg_triple_f1_mock(doc_bundle, 1)
        return DocumentExecutionOutput(snapshot=snap, cost_profile=cost)

    async def _ep_da_kg(
        doc_bundle: BenchmarkBundle, _run_id: str
    ) -> DocumentExecutionOutput:
        snap, cost = _kg_triple_f1_mock(doc_bundle, 2)
        return DocumentExecutionOutput(snapshot=snap, cost_profile=cost)

    kg_ablation = await PerDocumentBenchmarkRunner.run_prompt_architecture_ablation(
        bundle=scierc_bundle,
        suite=kg_suite,
        zero_tuning_manifest=zt_manifest_kg,
        dev_adapted_manifest=da_manifest_kg,
        zero_tuning_prompt_lock=zt_gov_kg.prompt_lock,
        dev_adapted_prompt_lock=da_gov_kg.prompt_lock,
        cells=PromptArchitectureCellSpec(
            tier1_zero_tuning=BenchmarkSystemSpec.from_baseline(
                "tier1_zt", t1_zt, label="Tier-1 (Zero-Tuning)"
            ),
            tier1_dev_adapted=BenchmarkSystemSpec.from_baseline(
                "tier1_da", t1_da, label="Tier-1 (Dev-Adapted)"
            ),
            episteme_zero_tuning=BenchmarkSystemSpec.from_callable(
                "episteme_zt",
                _ep_zt_kg,
                label="Episteme (Zero-Tuning)",
                kind="pipeline",
                prompt_fingerprint=zt_gov_kg.episteme_prompt_fp,
                prompt_regime="zero_tuning_schema_only",
            ),
            episteme_dev_adapted=BenchmarkSystemSpec.from_callable(
                "episteme_da",
                _ep_da_kg,
                label="Episteme (Dev-Adapted)",
                kind="pipeline",
                prompt_fingerprint=da_gov_kg.episteme_prompt_fp,
                prompt_regime="dev_adapted_prompt",
            ),
        ),
        stats_engine=StatisticalComparisonEngine(resamples=100, seed=42),
        checkpoint_dir=tmp_path / "scierc_2x2_ckpts",
        primary_metric_name="edge_micro_f1",
    )

    assert len(kg_ablation.rows) == 4
    assert {c.axis for c in kg_ablation.comparisons} == {
        "architecture_zero_tuning",
        "architecture_dev_adapted",
        "prompt_adaptation_tier1",
        "prompt_adaptation_episteme",
    }
    lift = kg_ablation.lift_for_metric(
        "edge_micro_f1", domain=EvaluationDomain.KNOWLEDGE_GRAPH
    )
    assert lift is not None
    assert lift.tier1_zero_tuning == pytest.approx(0.0, abs=1e-6)
    assert lift.tier1_dev_adapted == pytest.approx(2.0 / 3.0, abs=1e-5)
    assert lift.episteme_zero_tuning == pytest.approx(2.0 / 3.0, abs=1e-5)
    assert lift.episteme_dev_adapted == pytest.approx(1.0, abs=1e-6)
    assert lift.prompt_lift_tier1 == pytest.approx(2.0 / 3.0, abs=1e-5)
    assert lift.prompt_lift_episteme == pytest.approx(1.0 / 3.0, abs=1e-5)
    assert lift.architecture_lift_zero_tuning == pytest.approx(2.0 / 3.0, abs=1e-5)
    assert lift.architecture_lift_dev_adapted == pytest.approx(1.0 / 3.0, abs=1e-5)
    assert lift.interaction_effect == pytest.approx(-1.0 / 3.0, abs=1e-5)
    assert lift.total_lift == pytest.approx(1.0, abs=1e-6)

    # Every row in 2x2 table & multi-report summary table carries prompt provenance
    md_2x2 = kg_ablation.to_markdown_table()
    assert "prompt_regime" in md_2x2
    assert "episteme_prompt_fp" in md_2x2
    assert "baseline_prompt_fp" in md_2x2
    for row in kg_ablation.rows:
        assert row.episteme_prompt_fp is not None
        assert row.baseline_prompt_fp is not None
        assert row.prompt_regime in md_2x2
        assert row.episteme_prompt_fp in md_2x2
        assert row.baseline_prompt_fp in md_2x2

    combined_md = render_benchmark_summary_markdown(
        [kg_ablation.zero_tuning_report, kg_ablation.dev_adapted_report],
        primary_metric_name="edge_micro_f1",
    )
    assert "zero_tuning_schema_only" in combined_md
    assert "dev_adapted_prompt" in combined_md
    assert zt_gov_kg.episteme_prompt_fp in combined_md
    assert da_gov_kg.episteme_prompt_fp in combined_md

    # --- Part B: Arg-Microtexts via StageAblationOrchestrator.run_prompt_architecture_2x2_preset ---
    arg_bundle = _make_arg_microtexts_bundle(n_docs=6)
    arg_aligner = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH, schema=ARG_MICROTEXTS_SCHEMA
    )
    arg_suite = (
        EvaluationSuiteBuilder()
        .with_aligner(arg_aligner)
        .with_evaluator(
            ArgumentHypergraphEvaluator(
                schema=ARG_MICROTEXTS_SCHEMA, aligner=arg_aligner
            )
        )
        .build()
    )
    zt_manifest_arg = BenchmarkRunManifestConfig(
        benchmark_id="arg_microtexts_2x2",
        prompt_regime="zero_tuning_schema_only",
        prompt_bundle_path=str(
            REPO_ROOT / "benchmarks/shared/prompts_domain_neutral.yaml"
        ),
    )
    arg_bundle_yaml = yaml.safe_load(
        (REPO_ROOT / "benchmarks/arg_microtexts/prompt_bundle.yaml").read_text(
            encoding="utf-8"
        )
    )
    da_manifest_arg = BenchmarkRunManifestConfig(
        benchmark_id="arg_microtexts_2x2",
        prompt_regime="dev_adapted_prompt",
        prompt_bundle_path=str(
            REPO_ROOT / "benchmarks/arg_microtexts/prompt_bundle.yaml"
        ),
        few_shots_path=str(REPO_ROOT / "benchmarks/arg_microtexts/few_shots_dev.yaml"),
        baseline_task_framing=arg_bundle_yaml["baseline_task_framing"],
    )
    zt_gov_arg = resolve_prompt_governance(
        zt_manifest_arg, test_doc_ids=arg_bundle.document_ids
    )
    da_gov_arg = resolve_prompt_governance(
        da_manifest_arg, test_doc_ids=arg_bundle.document_ids
    )

    def _make_sp_arg_llm(include_relation: bool) -> _DeterministicMockLLM:
        def _respond(_output_cls: type[Any], args: dict[str, Any]) -> Any:
            passage = str(args.get("passage", ""))
            idx = next(i for i in range(6) if f"Policy {i}" in passage)
            rels = (
                [
                    SinglePassRelationItem(
                        id="r1",
                        source_id="a2",
                        target_id="a1",
                        relation_type="SUPPORTS_ARG",
                        confidence=1.0,
                    )
                ]
                if include_relation
                else []
            )
            return SinglePassExtractionOutput(
                atoms=[
                    SinglePassAtomItem(
                        id="a1",
                        text=f"Policy {idx} reduces risk.",
                        component_type="Claim",
                        confidence=1.0,
                    ),
                    SinglePassAtomItem(
                        id="a2",
                        text=f"Study {idx} supports policy {idx}.",
                        component_type="Proponent",
                        confidence=1.0,
                    ),
                ],
                relations=rels,
            )

        return _DeterministicMockLLM(_respond)

    t1_arg_zt = SinglePassStructuredLLMBaseline.from_manifest(
        models=EvalModelPorts(llm=_make_sp_arg_llm(False)),
        manifest_config=zt_manifest_arg,
        schema=ARG_MICROTEXTS_SCHEMA,
        target_mode="theory_net",
    )
    t1_arg_da = SinglePassStructuredLLMBaseline.from_manifest(
        models=EvalModelPorts(llm=_make_sp_arg_llm(True)),
        manifest_config=da_manifest_arg,
        schema=ARG_MICROTEXTS_SCHEMA,
        target_mode="theory_net",
    )

    async def _ep_arg_zt(
        doc_bundle: BenchmarkBundle, _run_id: str
    ) -> DocumentExecutionOutput:
        snap, cost = build_baseline_snapshot(
            run_id=f"ep_zt::{doc_bundle.document_ids[0]}",
            baseline_name="ep_zt",
            baseline_fingerprint=stable_fingerprint("ep_zt"),
            schema=doc_bundle.schema_config,
            documents=doc_bundle.documents,
            chunks=doc_bundle.chunks,
            theory_atoms=doc_bundle.atoms,
            theory_relations=(),
        )
        return DocumentExecutionOutput(snapshot=snap, cost_profile=cost)

    async def _ep_arg_da(
        doc_bundle: BenchmarkBundle, _run_id: str
    ) -> DocumentExecutionOutput:
        snap, cost = build_baseline_snapshot(
            run_id=f"ep_da::{doc_bundle.document_ids[0]}",
            baseline_name="ep_da",
            baseline_fingerprint=stable_fingerprint("ep_da"),
            schema=doc_bundle.schema_config,
            documents=doc_bundle.documents,
            chunks=doc_bundle.chunks,
            theory_atoms=doc_bundle.atoms,
            theory_relations=doc_bundle.relations,
        )
        return DocumentExecutionOutput(snapshot=snap, cost_profile=cost)

    orchestrator = StageAblationOrchestrator(
        snapshot_loader=None,  # type: ignore[arg-type]
        suite=arg_suite,
    )
    arg_ablation = await orchestrator.run_prompt_architecture_2x2_preset(
        bundle=arg_bundle,
        zero_tuning_manifest=zt_manifest_arg,
        dev_adapted_manifest=da_manifest_arg,
        cells=PromptArchitectureCellSpec(
            tier1_zero_tuning=BenchmarkSystemSpec.from_baseline(
                "arg_t1_zt", t1_arg_zt, label="Tier-1 (Zero-Tuning)"
            ),
            tier1_dev_adapted=BenchmarkSystemSpec.from_baseline(
                "arg_t1_da", t1_arg_da, label="Tier-1 (Dev-Adapted)"
            ),
            episteme_zero_tuning=BenchmarkSystemSpec.from_callable(
                "arg_ep_zt",
                _ep_arg_zt,
                label="Episteme (Zero-Tuning)",
                kind="pipeline",
                prompt_fingerprint=zt_gov_arg.episteme_prompt_fp,
                prompt_regime="zero_tuning_schema_only",
            ),
            episteme_dev_adapted=BenchmarkSystemSpec.from_callable(
                "arg_ep_da",
                _ep_arg_da,
                label="Episteme (Dev-Adapted)",
                kind="pipeline",
                prompt_fingerprint=da_gov_arg.episteme_prompt_fp,
                prompt_regime="dev_adapted_prompt",
            ),
        ),
        stats_engine=StatisticalComparisonEngine(resamples=100, seed=42),
        primary_metric_name="arc_overall_f1",
    )

    assert arg_ablation.primary_metric_name == "arc_overall_f1"
    arg_lift = arg_ablation.primary_lift
    assert arg_lift is not None
    assert arg_lift.prompt_lift_tier1 == pytest.approx(1.0, abs=1e-6)
    assert arg_lift.prompt_lift_episteme == pytest.approx(1.0, abs=1e-6)
    assert arg_lift.total_lift == pytest.approx(1.0, abs=1e-6)
    assert len(arg_ablation.comparisons) == 4
    arg_md = arg_ablation.to_markdown_table(fingerprint_width=12)
    assert "prompt_regime" in arg_md
    assert "episteme_prompt_fp" in arg_md
    assert "baseline_prompt_fp" in arg_md
    assert zt_gov_arg.episteme_prompt_fp[:12] in arg_md
    assert da_gov_arg.episteme_prompt_fp[:12] in arg_md
