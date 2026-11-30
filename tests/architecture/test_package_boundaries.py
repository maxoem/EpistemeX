"""Workspace architecture fitness tests enforcing package boundaries (ISSUE-119)."""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
PACKAGES_DIR = WORKSPACE_ROOT / "packages"

_CONTRACTS_ALLOWED_ROOTS = frozenset(
    {
        "__future__",
        "abc",
        "collections",
        "dataclasses",
        "datetime",
        "enum",
        "hashlib",
        "json",
        "logging",
        "math",
        "pathlib",
        "re",
        "typing",
        "uuid",
        "pydantic",
        "episteme_contracts",
    }
)


def _iter_imported_roots(py_file: Path) -> list[tuple[int, str, str]]:
    """Return ``(lineno, full_module, root_package)`` tuples for all AST imports."""
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    found: list[tuple[int, str, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((node.lineno, alias.name, alias.name.split(".")[0]))
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.append((node.lineno, node.module, node.module.split(".")[0]))
    return found


def test_episteme_contracts_imports_only_stdlib_and_pydantic() -> None:
    """Enforce zero upward or heavyweight runtime imports in ``episteme_contracts``."""
    contracts_src = PACKAGES_DIR / "episteme-contracts" / "src" / "episteme_contracts"
    py_files = sorted(contracts_src.rglob("*.py"))
    assert py_files, "Expected Python modules under episteme_contracts"

    violations: list[str] = []
    for py_file in py_files:
        for lineno, full_mod, root in _iter_imported_roots(py_file):
            if root not in _CONTRACTS_ALLOWED_ROOTS:
                violations.append(
                    f"{py_file.relative_to(WORKSPACE_ROOT)}:{lineno} imports '{full_mod}'"
                )

    assert violations == [], f"Boundary violations in episteme_contracts: {violations}"


def test_episteme_pipeline_never_imports_optional_plugins() -> None:
    """Enforce zero direct imports from opt-in plugin packages in ``episteme_pipeline``."""
    pipeline_src = PACKAGES_DIR / "episteme-pipeline" / "episteme_pipeline"
    py_files = sorted(pipeline_src.rglob("*.py"))
    assert py_files, "Expected Python modules under episteme_pipeline"

    forbidden = {"episteme_formal", "episteme_worldmodel"}
    violations: list[str] = []
    for py_file in py_files:
        for lineno, full_mod, root in _iter_imported_roots(py_file):
            if root in forbidden:
                violations.append(
                    f"{py_file.relative_to(WORKSPACE_ROOT)}:{lineno} imports '{full_mod}'"
                )

    assert violations == [], (
        f"Forbidden plugin imports in episteme_pipeline: {violations}"
    )


def test_epistemetrics_never_imports_pipeline_or_plugins() -> None:
    """Enforce dependency isolation of ``epistemetrics`` from runtime/plugins."""
    metrics_src = PACKAGES_DIR / "epistemetrics" / "src" / "epistemetrics"
    py_files = sorted(metrics_src.rglob("*.py"))
    assert py_files, "Expected Python modules under epistemetrics"

    forbidden = {"episteme_pipeline", "episteme_formal", "episteme_worldmodel"}
    violations: list[str] = []
    for py_file in py_files:
        for lineno, full_mod, root in _iter_imported_roots(py_file):
            if root in forbidden:
                violations.append(
                    f"{py_file.relative_to(WORKSPACE_ROOT)}:{lineno} imports '{full_mod}'"
                )

    assert violations == [], f"Forbidden imports in epistemetrics: {violations}"


def test_workspace_pyproject_python_floor_and_plugin_isolation() -> None:
    """Verify ``requires-python = '>=3.13'`` parity and optional plugin isolation."""
    manifests = [
        WORKSPACE_ROOT / "pyproject.toml",
        PACKAGES_DIR / "episteme-contracts" / "pyproject.toml",
        PACKAGES_DIR / "episteme-pipeline" / "pyproject.toml",
        PACKAGES_DIR / "epistemetrics" / "pyproject.toml",
        PACKAGES_DIR / "episteme-studio" / "pyproject.toml",
    ]
    for manifest_path in manifests:
        data = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
        assert data["project"]["requires-python"] == ">=3.13", (
            f"{manifest_path.relative_to(WORKSPACE_ROOT)} requires-python drift"
        )

    root_data = tomllib.loads(
        (WORKSPACE_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )
    root_deps = set(root_data["project"]["dependencies"])
    assert "episteme-contracts" in root_deps
    assert "episteme-formal" not in root_deps
    assert "episteme-worldmodel" not in root_deps
