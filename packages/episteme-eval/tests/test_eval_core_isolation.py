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


def test_episteme_eval_core_subprocess_isolation() -> None:
    """Verify episteme-eval core imports cleanly in a fresh subprocess with pipeline/DB/LLM blocked."""
    eval_pkg = importlib.import_module("episteme_eval")
    eval_src = Path(eval_pkg.__file__).resolve().parents[1]
    script = f"""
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
import episteme_contracts.evaluation
import episteme_contracts.protocols.evaluation
import episteme_contracts.events_bus
import episteme_contracts.artifact_projection
import epistemetrics.core.similarity
import epistemetrics.epistemic.grounding

assert episteme_eval.__version__ == "0.1.0"
assert episteme_eval.cli.main([]) == 0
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
