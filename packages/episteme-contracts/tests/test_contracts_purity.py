"""Purity, isolation, and round-trip contract tests for ``episteme_contracts``."""

from __future__ import annotations

import ast
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import episteme_contracts
from episteme_contracts import (
    DEFAULT_SCHEMA,
    EpistemicCurationLedger,
    Fingerprintable,
    FingerprintExcluded,
    FormalSignatureAmendment,
    FormalSignatureEntry,
    FormalSignatureLedger,
    L2Entity,
    NonFingerprintable,
    PipelineInput,
    SchemaConfig,
    TheoryAtom,
    TheoryNet,
    TheoryRelation,
    TheorySubgraphQuery,
    find_components,
    is_component,
    is_fingerprint_excluded,
    is_json_serializable,
    stable_fingerprint,
)

_ALLOWED_IMPORT_ROOTS = frozenset(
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


def test_episteme_contracts_imports_only_stdlib_and_pydantic() -> None:
    """Verify via AST that ``episteme_contracts`` never imports runtime or heavy libs."""
    pkg_dir = Path(episteme_contracts.__file__).parent
    violations: list[str] = []

    for py_file in sorted(pkg_dir.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    if root not in _ALLOWED_IMPORT_ROOTS:
                        violations.append(
                            f"{py_file.relative_to(pkg_dir)}:{node.lineno} imports {alias.name}"
                        )
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                if root not in _ALLOWED_IMPORT_ROOTS:
                    violations.append(
                        f"{py_file.relative_to(pkg_dir)}:{node.lineno} imports {node.module}"
                    )

    assert violations == [], f"Forbidden imports in episteme_contracts: {violations}"


def test_domain_and_curation_contracts_roundtrip() -> None:
    """Verify core L2/L3, schema, curation, and fingerprint determinism."""
    entity = L2Entity(id="e1", label="Concept", name="Entropy", description="Measure")
    atom = TheoryAtom(
        id="a1",
        text="Entropy increases.",
        component_type="Hypothesis",
        source_chunk_id="c1",
    )
    rel = TheoryRelation(
        source_id="a1",
        target_id="a2",
        relation_type="SUPPORTS",
        confidence=0.9,
        scope="local",
    )
    net = TheoryNet(atoms=[atom], relations=[rel])
    assert isinstance(DEFAULT_SCHEMA, SchemaConfig)
    assert rel.polarity == 1
    assert net.atoms[0].id == "a1"

    fp1 = stable_fingerprint({"entity": entity.model_dump(mode="json")})
    fp2 = stable_fingerprint({"entity": entity.model_dump(mode="json")})
    assert fp1 == fp2

    ledger = EpistemicCurationLedger(must_link_entities={("e1", "e2")})
    pipe_in = PipelineInput(source_paths=["doc.md"], curation_ledger=ledger)
    assert pipe_in.resolved_curation_ledger() == ledger


def test_formal_signature_ledger_stub_roundtrip(tmp_path: Path) -> None:
    """Verify Suite-12-compatible formal signature ledger stub models."""
    entry = FormalSignatureEntry(
        entry_id="sig-1",
        entity_id="e1",
        symbol_name="Entropy",
        lean_type="Type -> Prop",
        provenance="human_verified",
    )
    amendment = FormalSignatureAmendment(
        amendment_id="amd-1",
        entry_id="sig-1",
        new_lean_type="Nat -> Prop",
        preserves_reachability=True,
        approved=True,
    )
    ledger = FormalSignatureLedger(version=2, entries=[entry], amendments=[amendment])
    path = tmp_path / "signatures.json"
    path.write_text(ledger.model_dump_json(), encoding="utf-8")

    loaded = FormalSignatureLedger.load_from_path(path)
    assert loaded.version == 2
    assert loaded.entries_for_entity("e1") == [entry]


def test_protocols_are_runtime_checkable() -> None:
    """Verify structural protocols in ``episteme_contracts`` are runtime-checkable."""

    class _StubQuery:
        def poset_ancestors(self, atom_ids: tuple[str, ...]) -> list[TheoryAtom]:
            return []

        def k_hop_cone(
            self,
            atom_ids: tuple[str, ...],
            *,
            perspective: str,
            depth: int = 2,
        ) -> tuple[list[TheoryAtom], list[TheoryRelation], tuple[str, ...]]:
            return ([], [], ())

        def contrastive_anchors(
            self,
            entity_ids: tuple[str, ...],
            *,
            perspective: str,
        ) -> list[TheoryAtom]:
            return []

    class _StubFp:
        def fingerprint(self) -> dict[str, str]:
            return {"kind": "stub"}

    assert isinstance(_StubQuery(), TheorySubgraphQuery)
    assert isinstance(_StubFp(), Fingerprintable)


def test_find_components_traverses_frozen_slotted_dataclasses() -> None:
    """Verify ``find_components`` discovers nested components in ``@dataclass(slots=True)``."""

    class _NestedPrompt:
        def fingerprint(self) -> dict[str, str]:
            return {"template": "v1"}

    class _LLM:
        def fingerprint(self) -> dict[str, str]:
            return {"model": "gpt-test"}

    @dataclass(frozen=True, slots=True)
    class _InnerBundle:
        prompt: _NestedPrompt

    @dataclass(frozen=True, slots=True)
    class _OuterPorts:
        llm: _LLM
        inner: _InnerBundle

    ports = _OuterPorts(llm=_LLM(), inner=_InnerBundle(prompt=_NestedPrompt()))
    discovered = find_components(ports)
    assert "llm" in discovered
    assert "inner.prompt" in discovered


def test_find_components_skips_unset_slots_and_handles_plain_slots() -> None:
    """Verify ``find_components`` skips unset slots and traverses plain ``__slots__``."""

    class _LLM:
        def fingerprint(self) -> dict[str, str]:
            return {"model": "gpt-test"}

    class _Nested:
        __slots__ = ("prompt",)

        def __init__(self, prompt: Any) -> None:
            self.prompt = prompt

    class _PlainSlotted:
        __slots__ = ("llm", "nested", "unset_slot")

        def __init__(self, llm: Any, nested: Any) -> None:
            self.llm = llm
            self.nested = nested

    @dataclass(slots=True)
    class _PartialDataclass:
        llm: _LLM
        optional_extra: Any = None

    class _Prompt:
        def fingerprint(self) -> dict[str, str]:
            return {"id": "p1"}

    partial = _PartialDataclass.__new__(_PartialDataclass)
    partial.llm = _LLM()
    discovered_partial = find_components(partial)
    assert list(discovered_partial.keys()) == ["llm"]

    plain = _PlainSlotted(llm=_LLM(), nested=_Nested(prompt=_Prompt()))
    discovered_plain = find_components(plain)
    assert set(discovered_plain.keys()) == {"llm", "nested.prompt"}


def test_is_json_serializable_validates_constraints() -> None:
    """Verify ``is_json_serializable`` accepts canonical JSON trees and rejects others."""
    assert is_json_serializable({"k": [1, 2.5, True, None, "ok"], "t": ("a", 2)})
    assert not is_json_serializable({1: "non-string-key"})
    assert not is_json_serializable({"bad": {1, 2}})
    assert not is_json_serializable(object())


def test_non_fingerprintable_sinks_are_excluded_from_discovery() -> None:
    """Verify ``NonFingerprintable`` and ``FingerprintExcluded`` opt out of discovery."""

    class _Verifier:
        def fingerprint(self) -> dict[str, str]:
            return {"verifier": "lean4"}

    class _TrajectorySink(FingerprintExcluded):
        def __init__(self) -> None:
            self.records: list[str] = ["mutable"]
            self.nested_verifier = _Verifier()

        def fingerprint(self) -> dict[str, Any]:
            return {"records": list(self.records)}

    class _CustomExcluded:
        def is_fingerprint_excluded(self) -> bool:
            return True

        def fingerprint(self) -> dict[str, str]:
            return {"should_not_appear": "yes"}

    @dataclass(frozen=True, slots=True)
    class _VerificationPorts:
        verifier: _Verifier
        sink: _TrajectorySink
        extra_sinks: list[Any]
        named_sinks: dict[str, Any]

    sink = _TrajectorySink()
    custom_excluded = _CustomExcluded()
    assert isinstance(sink, NonFingerprintable)
    assert isinstance(custom_excluded, NonFingerprintable)
    assert is_fingerprint_excluded(sink) is True
    assert is_component(sink) is False
    assert is_component(custom_excluded) is False
    assert find_components(sink) == {}

    bundle = _VerificationPorts(
        verifier=_Verifier(),
        sink=sink,
        extra_sinks=[sink, _Verifier()],
        named_sinks={"sink": custom_excluded, "active": _Verifier()},
    )
    discovered = find_components(bundle)
    assert set(discovered.keys()) == {
        "verifier",
        "extra_sinks[1]",
        "named_sinks.active",
    }


def test_isolated_subprocess_import_of_episteme_contracts() -> None:
    """Verify ``episteme_contracts`` imports and runs cleanly with heavy deps blocked."""
    contracts_src = Path(episteme_contracts.__file__).resolve().parents[1]
    script = f"""
import importlib.abc
import sys

FORBIDDEN = {{
    "episteme_pipeline",
    "epistemetrics",
    "episteme_studio",
    "neo4j",
    "torch",
    "numpy",
    "llama_index",
    "sentence_transformers",
    "langfuse",
    "unittest",
}}

class _Blocker(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        root = fullname.split(".")[0]
        if root in FORBIDDEN:
            raise ImportError(f"Blocked forbidden import: {{fullname}}")
        return None

sys.meta_path.insert(0, _Blocker())
sys.path.insert(0, {str(contracts_src)!r})

import episteme_contracts
from episteme_contracts import (
    EpistemicCurationLedger,
    L2Entity,
    PipelineInput,
    TheoryAtom,
    TheoryNet,
    TheoryRelation,
    find_components,
    stable_fingerprint,
)

entity = L2Entity(id="e1", label="Concept", name="Entropy", description="Measure")
atom = TheoryAtom(id="a1", text="Entropy increases.", component_type="Hypothesis", source_chunk_id="c1")
rel = TheoryRelation(source_id="a1", target_id="a2", relation_type="SUPPORTS", confidence=0.9, scope="local")
net = TheoryNet(atoms=[atom], relations=[rel])
ledger = EpistemicCurationLedger(must_link_entities={{("e1", "e2")}})
pipe_in = PipelineInput(source_paths=["doc.md"], curation_ledger=ledger)
fp = stable_fingerprint({{"net": net.model_dump(mode="json")}})
assert isinstance(fp, str) and len(fp) == 64
assert find_components(pipe_in) == {{}}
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
        f"Isolated import failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
    )
