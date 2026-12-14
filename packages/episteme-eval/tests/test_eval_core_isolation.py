"""Isolation tests proving episteme-eval core imports zero pipeline/LLM/Neo4j modules."""

from __future__ import annotations

import builtins
import importlib
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest


def test_episteme_eval_core_imports_without_episteme_pipeline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify episteme-eval, contracts projection, and epistemetrics import cleanly if pipeline is absent."""
    real_import = builtins.__import__
    blocked_roots = {
        "episteme_pipeline",
        "neo4j",
        "langfuse",
        "llama_index",
        "torch",
        "transformers",
        "bert_score",
    }

    def _guarded_import(
        name: str,
        globals: dict[str, Any] | None = None,
        locals: dict[str, Any] | None = None,
        fromlist: tuple[str, ...] = (),
        level: int = 0,
    ) -> Any:
        root = name.split(".")[0]
        if root in blocked_roots:
            raise ModuleNotFoundError(f"Blocked forbidden import in core test: {name}")
        return real_import(name, globals, locals, fromlist, level)

    for mod_name in list(sys.modules):
        if mod_name.split(".")[0] in (blocked_roots | {"episteme_eval"}):
            monkeypatch.delitem(sys.modules, mod_name, raising=False)

    monkeypatch.setattr(builtins, "__import__", _guarded_import)

    eval_pkg = importlib.import_module("episteme_eval")
    eval_cli = importlib.import_module("episteme_eval.cli")
    eval_hyd = importlib.import_module("episteme_eval.hydration")
    eval_align = importlib.import_module("episteme_eval.alignment")
    eval_evaluators = importlib.import_module("episteme_eval.evaluators")
    eval_retrievers = importlib.import_module("episteme_eval.retrievers")
    eval_obs = importlib.import_module("episteme_eval.observability")
    eval_orch = importlib.import_module("episteme_eval.orchestration")
    eval_base = importlib.import_module("episteme_eval.baselines")
    eval_bench = importlib.import_module("episteme_eval.benchmarks")
    eval_stats = importlib.import_module("episteme_eval.statistics")
    contracts_eval = importlib.import_module("episteme_contracts.evaluation")
    contracts_proj = importlib.import_module("episteme_contracts.artifact_projection")
    metrics_sim = importlib.import_module("epistemetrics.core.similarity")
    metrics_grounding = importlib.import_module("epistemetrics.epistemic.grounding")

    assert eval_pkg.__version__ == "0.1.0"
    assert eval_cli.main([]) == 0
    assert hasattr(eval_hyd, "RunSnapshotLoader")
    assert hasattr(eval_align, "OptimalBipartiteTripleAligner")
    assert hasattr(eval_evaluators, "SemanticTripleAlignScorer")
    assert hasattr(eval_evaluators, "ClassificationConfusionEvaluator")
    assert hasattr(eval_evaluators, "ConformalCascadeEvaluator")
    assert hasattr(eval_evaluators, "GraphQAReasoningEvaluator")
    assert hasattr(eval_retrievers, "ClosedBookZeroContextRetriever")
    assert hasattr(eval_retrievers, "DenseChunkContextRetriever")
    assert hasattr(eval_retrievers, "KnowledgeGraphSubgraphRetriever")
    assert hasattr(eval_retrievers, "TheoryGraphSubgraphRetriever")
    assert hasattr(eval_retrievers, "GoldGraphOrOracleRetriever")
    assert hasattr(eval_obs, "ensure_observable_evaluator")
    assert hasattr(eval_orch, "EvaluationSuiteBuilder")
    assert hasattr(eval_orch, "EvaluationComparator")
    assert hasattr(eval_orch, "StageAblationOrchestrator")
    assert hasattr(eval_orch, "IncrementalIngestionRunner")
    assert hasattr(eval_orch, "CrossSchemaTransferRunner")
    assert hasattr(eval_orch, "EndToEndRobustnessRunner")
    assert hasattr(eval_base, "SinglePassStructuredLLMBaseline")
    assert hasattr(eval_base, "FlatLLMOpenIEBaseline")
    assert hasattr(eval_base, "DenseChunkRAGBaseline")
    assert hasattr(eval_base, "ingest_external_baseline")
    assert hasattr(eval_bench, "export_tdgbench_graph")
    assert hasattr(eval_bench, "load_scierc")
    assert hasattr(eval_bench, "load_redocred")
    assert hasattr(eval_bench, "load_text2kgbench")
    assert hasattr(eval_bench, "load_arg_microtexts")
    assert hasattr(eval_bench, "load_abstrct")
    assert hasattr(eval_bench, "load_scifact")
    assert hasattr(eval_bench, "load_qasper")
    assert hasattr(eval_bench, "load_musique")
    assert hasattr(eval_bench, "load_structuralist_benchmark")
    assert hasattr(eval_stats, "StatisticalComparisonEngine")
    assert hasattr(eval_stats, "InterAnnotatorAgreement")
    assert hasattr(eval_stats, "ParetoEfficiencyEvaluator")
    assert "episteme_eval.pipelines" not in sys.modules
    assert contracts_eval.EvaluationDomain.THEORY_NET.value == "theory_net"
    assert hasattr(contracts_proj, "ArtifactStateProjector")
    assert callable(metrics_sim.l2_normalize)
    assert callable(metrics_grounding.compute_theory_graph_z1_grounding)


def test_episteme_eval_core_subprocess_isolation(tmp_path: Path) -> None:
    """Verify episteme-eval core imports and hydrates persisted runs with pipeline/DB/LLM blocked."""
    eval_pkg = importlib.import_module("episteme_eval")
    eval_src = Path(eval_pkg.__file__).resolve().parents[1]
    runs_dir = tmp_path / "runs"
    artifacts_dir = tmp_path / "artifacts"
    runs_dir.mkdir()
    (artifacts_dir / "iso-run-1").mkdir(parents=True)

    import json

    (runs_dir / "iso-run-1.json").write_text(
        json.dumps(
            {
                "run_id": "iso-run-1",
                "status": "completed",
                "phase_records": [
                    {
                        "phase_name": "Stage 1: Span-Grounded Ingestion",
                        "ordinal": 1,
                        "phase_key": "ingestion",
                        "status": "completed",
                        "output_artifact_ids": ["doc-art-1"],
                    }
                ],
                "usage_summary": {
                    "billed_prompt_tokens": 50,
                    "billed_completion_tokens": 10,
                    "prompt_tokens": 50,
                    "completion_tokens": 10,
                    "estimated_billed_cost_usd": 0.001,
                    "estimated_total_cost_usd": 0.001,
                },
            }
        ),
        encoding="utf-8",
    )
    (artifacts_dir / "iso-run-1" / "doc-art-1.json").write_text(
        json.dumps(
            {
                "artifact_id": "doc-art-1",
                "kind": "document",
                "run_id": "iso-run-1",
                "phase_name": "Stage 1: Span-Grounded Ingestion",
                "method": "test_ingester",
                "payload": {
                    "document_id": "doc-1",
                    "title": "Principia",
                    "source_path": "principia.md",
                },
            }
        ),
        encoding="utf-8",
    )

    script = f"""
import asyncio
import importlib.abc
import sys

FORBIDDEN = {{
    "episteme_pipeline",
    "episteme_studio",
    "neo4j",
    "langfuse",
    "llama_index",
    "torch",
    "transformers",
    "bert_score",
}}

class _Blocker(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        root = fullname.split(".")[0]
        if root in FORBIDDEN:
            raise ImportError(f"Blocked forbidden import: {{fullname}}")
        return None

sys.meta_path.insert(0, _Blocker())
sys.path.insert(0, {str(eval_src)!r})

import episteme_eval
import episteme_eval.cli
import episteme_eval.hydration
import episteme_eval.alignment
import episteme_eval.evaluators
import episteme_eval.retrievers
import episteme_eval.observability
import episteme_eval.orchestration
import episteme_eval.baselines
import episteme_eval.benchmarks
import episteme_eval.statistics
import episteme_contracts.evaluation
import episteme_contracts.protocols.evaluation
import episteme_contracts.events_bus
import episteme_contracts.artifact_projection
import epistemetrics.core.similarity
import epistemetrics.epistemic.grounding

assert hasattr(episteme_eval, "ConformalCascadeEvaluator")
assert hasattr(episteme_eval, "GraphQAReasoningEvaluator")
assert hasattr(episteme_eval, "StageAblationOrchestrator")
assert hasattr(episteme_eval, "SinglePassStructuredLLMBaseline")
assert hasattr(episteme_eval, "export_tdgbench_graph")
assert hasattr(episteme_eval, "StatisticalComparisonEngine")
assert hasattr(episteme_eval, "InterAnnotatorAgreement")
assert hasattr(episteme_eval, "ParetoEfficiencyEvaluator")
assert hasattr(episteme_eval, "load_structuralist_benchmark")
assert "episteme_eval.pipelines" not in sys.modules
assert hasattr(episteme_eval.retrievers, "TheoryGraphSubgraphRetriever")
assert episteme_eval.__version__ == "0.1.0"
assert episteme_eval.cli.main([]) == 0
suite = episteme_eval.EvaluationSuiteBuilder.from_json_dirs(
    runs_dir={str(runs_dir)!r},
    artifacts_dir={str(artifacts_dir)!r},
).build()
snap = asyncio.run(suite.snapshot_loader.load_snapshot("iso-run-1"))
assert snap.provenance.authoritative is True
assert snap.cost_profile.billed_prompt_tokens == 50
assert len(snap.grounding.documents()) == 1
leaked = FORBIDDEN.intersection({{m.split(".")[0] for m in sys.modules}})
assert not leaked, f"Forbidden modules loaded: {{leaked}}"
"""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, (
        f"Subprocess isolation failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
    )
