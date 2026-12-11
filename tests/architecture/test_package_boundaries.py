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
        "contextlib",
        "contextvars",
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
    pipeline_src = PACKAGES_DIR / "episteme-pipeline" / "src" / "episteme_pipeline"
    py_files = sorted(pipeline_src.rglob("*.py"))
    assert py_files, "Expected Python modules under episteme_pipeline"

    forbidden = {"episteme_formal", "episteme_worldmodel", "episteme_eval"}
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

    forbidden = {
        "episteme_pipeline",
        "episteme_eval",
        "episteme_formal",
        "episteme_worldmodel",
    }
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
        PACKAGES_DIR / "episteme-eval" / "pyproject.toml",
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


def test_episteme_studio_read_plane_never_imports_pipeline() -> None:
    """Enforce that ``episteme_studio`` read plane and domain never import worker packages."""
    studio_src = PACKAGES_DIR / "episteme-studio" / "src" / "episteme_studio"
    worker_modules = {
        "adapters/worker.py",
        "runtime/executor.py",
        "adapters/pipeline_config_worker.py",
        "adapters/evaluation/job_worker.py",
        "adapters/evaluation/worker_ablation.py",
        "adapters/evaluation/worker_benchmark_experiment.py",
        "adapters/evaluation/worker_benchmarks.py",
        "adapters/evaluation/worker_comparison.py",
        "adapters/evaluation/worker_curation.py",
        "adapters/evaluation/worker_dynamics.py",
        "adapters/evaluation/worker_manifest.py",
        "adapters/evaluation/worker_reports.py",
        "adapters/evaluation/worker_retrieval.py",
        "adapters/evaluation/worker_robustness.py",
        "adapters/evaluation/worker_scoring.py",
        "adapters/evaluation/worker_targets.py",
    }
    targets = sorted(
        path
        for path in studio_src.rglob("*.py")
        if path.relative_to(studio_src).as_posix() not in worker_modules
    )
    assert targets, "Expected Python modules in episteme_studio read plane"

    forbidden = {
        "episteme_pipeline",
        "episteme_eval",
        "episteme_formal",
        "episteme_worldmodel",
    }
    violations: list[str] = []
    evaluation_workers = {
        "episteme_studio." + path.removesuffix(".py").replace("/", ".")
        for path in worker_modules
        if path.startswith("adapters/evaluation/")
    }
    for py_file in targets:
        for lineno, full_mod, root in _iter_imported_roots(py_file):
            if py_file == studio_src / "lifespan.py" and full_mod in {
                "episteme_studio.adapters.evaluation.job_worker",
            }:
                continue
            if root in forbidden or full_mod in evaluation_workers:
                violations.append(
                    f"{py_file.relative_to(WORKSPACE_ROOT)}:{lineno} imports '{full_mod}'"
                )

    assert violations == [], (
        f"Forbidden worker imports in episteme_studio read plane: {violations}"
    )


def test_optional_extras_and_leaf_package_isolation() -> None:
    """Verify slim extras in pipeline/studio and leaf isolation in epistemetrics."""
    pipeline_data = tomllib.loads(
        (PACKAGES_DIR / "episteme-pipeline" / "pyproject.toml").read_text(
            encoding="utf-8"
        )
    )
    pipeline_deps = {
        d.split(">=")[0].split("==")[0].split("[")[0]
        for d in pipeline_data["project"]["dependencies"]
    }
    for heavy_pkg in (
        "neo4j",
        "langfuse",
        "sentence-transformers",
        "mteb",
        "ogb",
        "pyvis",
        "ipykernel",
    ):
        assert heavy_pkg not in pipeline_deps, (
            f"Heavy optional dependency '{heavy_pkg}' leaked into core episteme-pipeline dependencies"
        )
    pipeline_extras = pipeline_data["project"]["optional-dependencies"]
    assert {"neo4j", "langfuse", "local-rerank", "full"}.issubset(pipeline_extras)
    assert "eval" not in pipeline_extras
    assert not (
        PACKAGES_DIR / "episteme-pipeline" / "src" / "episteme_pipeline" / "evaluation"
    ).exists(), (
        "Legacy episteme_pipeline.evaluation directory must stay deleted after WP-6 cutover"
    )

    studio_data = tomllib.loads(
        (PACKAGES_DIR / "episteme-studio" / "pyproject.toml").read_text(
            encoding="utf-8"
        )
    )
    assert "episteme-pipeline" not in studio_data["project"]["dependencies"]
    assert "episteme-eval" not in studio_data["project"]["dependencies"]
    studio_worker_deps = {
        d.split(">=")[0].split("==")[0].split("[")[0]
        for d in studio_data["project"]["optional-dependencies"]["worker"]
    }
    assert {"episteme-pipeline", "episteme-eval"}.issubset(studio_worker_deps)

    metrics_data = tomllib.loads(
        (PACKAGES_DIR / "epistemetrics" / "pyproject.toml").read_text(encoding="utf-8")
    )
    metrics_deps = {
        d.split(">=")[0].split("==")[0].split("[")[0]
        for d in metrics_data["project"]["dependencies"]
    }
    assert not any(dep.startswith("episteme-") for dep in metrics_deps), (
        f"epistemetrics core dependencies must stay free of workspace siblings: {metrics_deps}"
    )
    assert (
        "episteme-contracts"
        in metrics_data["project"]["optional-dependencies"]["contracts"]
    )


def test_disjoint_protocol_module_names_between_contracts_and_pipeline() -> None:
    """Enforce zero colliding protocol module filenames between contracts and pipeline."""
    contracts_protocols = (
        PACKAGES_DIR / "episteme-contracts" / "src" / "episteme_contracts" / "protocols"
    )
    pipeline_protocols = (
        PACKAGES_DIR / "episteme-pipeline" / "src" / "episteme_pipeline" / "protocols"
    )
    contracts_mods = {
        p.name for p in contracts_protocols.glob("*.py") if p.name != "__init__.py"
    }
    pipeline_mods = {
        p.name for p in pipeline_protocols.glob("*.py") if p.name != "__init__.py"
    }
    overlap = sorted(contracts_mods & pipeline_mods)
    assert overlap == [], f"Colliding protocol module names: {overlap}"
    assert (
        "episteme_contracts" not in (set(contracts_mods) & set(pipeline_mods))
        or overlap == []
    )
    assert "models.py" in contracts_mods
    assert "extractors.py" not in contracts_mods
    assert "extraction_strategies.py" in pipeline_mods
    assert "extractors.py" not in pipeline_mods


def test_episteme_eval_core_isolation() -> None:
    """Enforce zero pipeline/LLM/Neo4j leakage in ``episteme_eval`` core."""
    eval_pyproject = tomllib.loads(
        (PACKAGES_DIR / "episteme-eval" / "pyproject.toml").read_text(encoding="utf-8")
    )
    eval_deps = {
        d.split(">=")[0].split("==")[0].split("[")[0]
        for d in eval_pyproject["project"]["dependencies"]
    }
    for forbidden_core_dep in (
        "episteme-pipeline",
        "neo4j",
        "langfuse",
        "scikit-learn",
        "llama-index-core",
        "llama-index-llms-openai",
    ):
        assert forbidden_core_dep not in eval_deps, (
            f"Forbidden core dependency '{forbidden_core_dep}' in episteme-eval"
        )
    assert {"episteme-contracts", "epistemetrics"}.issubset(eval_deps)

    eval_extras = eval_pyproject["project"]["optional-dependencies"]
    assert {
        "pipeline",
        "nli",
        "bertscore",
        "formal",
        "worldmodel",
        "perf",
        "measurements",
        "external-benchmarks",
    }.issubset(eval_extras)

    eval_src = PACKAGES_DIR / "episteme-eval" / "src" / "episteme_eval"
    py_files = sorted(eval_src.rglob("*.py"))
    assert py_files, "Expected Python modules under episteme_eval"

    pipeline_extra_modules = frozenset({"pipelines.py"})
    violations: list[str] = []
    for py_file in py_files:
        rel_path = py_file.relative_to(eval_src).as_posix()
        is_pipeline_extra = rel_path in pipeline_extra_modules
        for lineno, full_mod, root in _iter_imported_roots(py_file):
            if (
                root in {"episteme_studio", "neo4j", "langfuse"}
                or not is_pipeline_extra
                and (
                    root == "episteme_pipeline"
                    or full_mod == "episteme_eval.pipelines"
                    or full_mod.startswith("episteme_eval.pipelines.")
                )
            ):
                violations.append(
                    f"{py_file.relative_to(WORKSPACE_ROOT)}:{lineno} imports '{full_mod}'"
                )

    assert violations == [], f"Forbidden imports in episteme_eval core: {violations}"
