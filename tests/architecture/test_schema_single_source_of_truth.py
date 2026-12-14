"""Architecture fitness tests enforcing a single source of truth for schema definitions."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import get_args

from episteme_contracts import domain as contracts_domain
from episteme_contracts import schema as contracts_schema

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
PACKAGES_DIR = WORKSPACE_ROOT / "packages"


def test_schema_enums_and_lists_are_canonical_in_contracts() -> None:
    """Verify domain.py re-exports schema enums and lists stay aligned with enums/dicts."""
    assert contracts_domain.ScopeType is contracts_schema.ScopeType
    assert contracts_domain.EpistemicStatus is contracts_schema.EpistemicStatus
    assert contracts_domain.IntensionalMode is contracts_schema.IntensionalMode

    assert contracts_schema.SCOPE_TYPES == [m.value for m in contracts_schema.ScopeType]
    assert contracts_schema.EPISTEMIC_STATUSES == [
        m.value for m in contracts_schema.EpistemicStatus
    ]
    assert contracts_schema.INTENSIONAL_MODES == [
        m.value for m in contracts_schema.IntensionalMode
    ]
    assert (
        list(get_args(contracts_schema.IntensionalModeLiteral))
        == contracts_schema.INTENSIONAL_MODES
    )

    assert contracts_schema.L2_NODE_TYPES == list(
        contracts_schema.L2_NODE_DEFINITIONS.keys()
    )
    assert contracts_schema.L2_RELATION_TYPES == list(
        contracts_schema.L2_RELATION_DEFINITIONS.keys()
    )
    assert contracts_schema.L3_COMPONENT_TYPES == list(
        contracts_schema.L3_COMPONENT_DEFINITIONS.keys()
    )
    assert contracts_schema.L3_RELATION_TYPES == list(
        contracts_schema.L3_RELATION_DEFINITIONS.keys()
    )


def test_no_redeclared_schema_enums_outside_contracts_schema() -> None:
    """Ensure schema enums are never redeclared in domain, pipeline, or studio."""
    forbidden_classes = {
        "ScopeType",
        "EpistemicStatus",
        "IntensionalMode",
        "StructuralRelationType",
    }
    search_roots = [
        PACKAGES_DIR / "episteme-contracts" / "src" / "episteme_contracts",
        PACKAGES_DIR / "episteme-pipeline" / "src" / "episteme_pipeline",
        PACKAGES_DIR / "episteme-eval" / "src" / "episteme_eval",
        PACKAGES_DIR / "episteme-studio" / "src" / "episteme_studio",
    ]
    schema_file = (
        PACKAGES_DIR / "episteme-contracts" / "src" / "episteme_contracts" / "schema.py"
    )

    violations: list[str] = []
    for root in search_roots:
        for py_file in sorted(root.rglob("*.py")):
            if py_file == schema_file:
                continue
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef) and node.name in forbidden_classes:
                    violations.append(
                        f"{py_file.relative_to(WORKSPACE_ROOT)}:{node.lineno} redeclares class {node.name}"
                    )

    assert violations == [], f"Redeclared schema enums found: {violations}"


def test_no_duplicated_intensional_mode_literal() -> None:
    """Ensure IntensionalModeLiteral is not duplicated as a raw Literal[...] elsewhere."""
    expected_members = set(contracts_schema.INTENSIONAL_MODES)
    search_roots = [
        PACKAGES_DIR / "episteme-contracts" / "src" / "episteme_contracts",
        PACKAGES_DIR / "episteme-pipeline" / "src" / "episteme_pipeline",
        PACKAGES_DIR / "episteme-eval" / "src" / "episteme_eval",
        PACKAGES_DIR / "episteme-studio" / "src" / "episteme_studio",
    ]
    schema_file = (
        PACKAGES_DIR / "episteme-contracts" / "src" / "episteme_contracts" / "schema.py"
    )

    violations: list[str] = []
    for root in search_roots:
        for py_file in sorted(root.rglob("*.py")):
            if py_file == schema_file:
                continue
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Subscript)
                    and isinstance(node.value, ast.Name)
                    and node.value.id == "Literal"
                    and isinstance(node.slice, ast.Tuple)
                ):
                    elts = [
                        e.value
                        for e in node.slice.elts
                        if isinstance(e, ast.Constant) and isinstance(e.value, str)
                    ]
                    if set(elts) == expected_members:
                        violations.append(
                            f"{py_file.relative_to(WORKSPACE_ROOT)}:{node.lineno} duplicates IntensionalModeLiteral"
                        )

    assert violations == [], f"Duplicated IntensionalMode Literal found: {violations}"


def test_frontend_has_no_static_schema_snapshot_or_hardcoded_default_tables() -> None:
    """Ensure Studio frontend resolves schema at runtime without static schema snapshots or default tables."""
    generated_path = (
        PACKAGES_DIR / "episteme-studio" / "frontend" / "src" / "schema.generated.json"
    )
    assert not generated_path.exists(), (
        "Static schema.generated.json should not exist; Studio frontend must fetch schema at runtime."
    )

    constants_path = (
        PACKAGES_DIR
        / "episteme-studio"
        / "frontend"
        / "src"
        / "panels"
        / "configEditor"
        / "constants.ts"
    )
    constants_src = constants_path.read_text(encoding="utf-8")
    forbidden_symbols = (
        "DEFAULT_L2_NODE_DEFINITIONS",
        "DEFAULT_L2_RELATION_DEFINITIONS",
        "DEFAULT_L3_COMPONENT_DEFINITIONS",
        "DEFAULT_L3_ARGUMENT_RELATION_DEFINITIONS",
        "DEFAULT_COMPONENT_PARTITIONS",
        "DEFAULT_RELATION_POLARITIES",
    )
    present = [sym for sym in forbidden_symbols if sym in constants_src]
    assert present == [], (
        f"Hardcoded default schema tables found in constants.ts: {present}"
    )
