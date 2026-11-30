"""Architecture fitness tests enforcing zero ``getattr`` dispatch (AGENTS.md §2)."""

from __future__ import annotations

import ast
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
PACKAGES_DIR = WORKSPACE_ROOT / "packages"


def _guarded_files() -> list[Path]:
    """Collect contract and refactored runtime/artifact modules subject to zero-getattr."""
    contracts_src = PACKAGES_DIR / "episteme-contracts" / "src" / "episteme_contracts"
    pipeline_src = PACKAGES_DIR / "episteme-pipeline" / "src" / "episteme_pipeline"

    files = sorted(contracts_src.rglob("*.py"))
    files.extend(sorted((pipeline_src / "runtime").rglob("*.py")))
    files.extend(sorted((pipeline_src / "artifacts").rglob("*.py")))
    files.extend(sorted((pipeline_src / "runs").rglob("*.py")))
    files.extend(
        [
            pipeline_src / "pipeline.py",
            pipeline_src / "protocols" / "post_forward.py",
            pipeline_src / "refinement" / "stage.py",
        ]
    )
    return files


def test_no_getattr_or_hasattr_dispatch_in_contracts_and_runtime() -> None:
    """Enforce zero ``getattr``/``hasattr`` calls across contracts, runtime, and artifacts."""
    files = _guarded_files()
    assert files, "No files collected for zero-getattr AST audit"

    violations: list[str] = []
    for py_file in files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in {"getattr", "hasattr"}
            ):
                violations.append(
                    f"{py_file.relative_to(WORKSPACE_ROOT)}:{node.lineno} calls {node.func.id}()"
                )

    assert violations == [], f"Reflection violations found: {violations}"
