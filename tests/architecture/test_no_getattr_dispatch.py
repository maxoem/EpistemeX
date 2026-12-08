"""Architecture fitness tests enforcing zero ``getattr`` dispatch (AGENTS.md §2)."""

from __future__ import annotations

import ast
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
PACKAGES_DIR = WORKSPACE_ROOT / "packages"


PACKAGE_SRC_ROOTS = (
    PACKAGES_DIR / "episteme-contracts" / "src",
    PACKAGES_DIR / "episteme-pipeline" / "src",
    PACKAGES_DIR / "epistemetrics" / "src",
    PACKAGES_DIR / "episteme-eval" / "src",
    PACKAGES_DIR / "episteme-studio" / "src",
)


def _guarded_files() -> list[Path]:
    """Collect every Python source module across all workspace package ``src/`` trees."""
    files: list[Path] = []
    for root in PACKAGE_SRC_ROOTS:
        root_files = sorted(root.rglob("*.py"))
        assert root_files, f"No Python modules discovered under {root}"
        files.extend(root_files)
    return files


def test_no_getattr_or_hasattr_dispatch_in_contracts_and_runtime() -> None:
    """Enforce zero ``getattr``/``hasattr`` calls across all five workspace package trees."""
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
