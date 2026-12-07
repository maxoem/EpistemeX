"""Isolation tests proving episteme-eval core imports zero pipeline/LLM/Neo4j modules."""

from __future__ import annotations

import builtins
import importlib
import sys
from typing import Any

import pytest


def test_episteme_eval_core_imports_without_episteme_pipeline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify episteme-eval, contracts projection, and epistemetrics import cleanly if pipeline is absent."""
    real_import = builtins.__import__
    blocked_roots = {"episteme_pipeline", "neo4j", "langfuse", "llama_index"}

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
    contracts_eval = importlib.import_module("episteme_contracts.evaluation")
    contracts_proj = importlib.import_module("episteme_contracts.artifact_projection")
    metrics_sim = importlib.import_module("epistemetrics.core.similarity")
    metrics_grounding = importlib.import_module("epistemetrics.epistemic.grounding")

    assert eval_pkg.__version__ == "0.1.0"
    assert eval_cli.main([]) == 0
    assert contracts_eval.EvaluationDomain.THEORY_NET.value == "theory_net"
    assert hasattr(contracts_proj, "ArtifactStateProjector")
    assert callable(metrics_sim.l2_normalize)
    assert callable(metrics_grounding.compute_theory_graph_z1_grounding)
