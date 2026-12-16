"""Tests for store-agnostic, schema-driven GraphValidator."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from episteme_contracts.domain import (
    L2Entity,
    L2Triple,
    TheoryAtom,
    TheoryNet,
    TheoryRelation,
)
from episteme_contracts.events import ValidationViolationDetected
from episteme_contracts.schema import (
    DomainRangeConstraint,
    SchemaConfig,
    SchemaConstraintPolicy,
)
from episteme_pipeline.artifacts.execution import EpistemicStateView
from episteme_pipeline.events.bus import SimpleEventEmitter
from episteme_pipeline.events.context import use_event_emitter
from episteme_pipeline.events.observers import EventObserver
from episteme_pipeline.graph.in_memory_store import InMemoryGraphStore
from episteme_pipeline.graph.validation import GraphValidator


class _RecordingObserver(EventObserver):
    def __init__(self) -> None:
        self.events: list[object] = []

    def on_event(self, event: object) -> None:
        self.events.append(event)


def _custom_schema() -> SchemaConfig:
    """Custom schema with non-default relation names to prove zero hardcoding."""
    return SchemaConfig(
        node_types=["Claimant", "Artifact"],
        relation_types=["AUTHORED_BY", "ENDORSED", "CONTRADICTED", "LINKED_TO"],
        component_types=["AxiomNode", "EvidenceNode"],
        argument_relation_types=["PRO_LINK", "CON_LINK"],
        relation_polarities={
            "AUTHORED_BY": 0,
            "ENDORSED": 1,
            "CONTRADICTED": -1,
            "LINKED_TO": 0,
            "PRO_LINK": 1,
            "CON_LINK": -1,
        },
        symmetric_relations=frozenset({"LINKED_TO"}),
        functional_relations=frozenset({"AUTHORED_BY"}),
        domain_range_constraints={
            "AUTHORED_BY": DomainRangeConstraint(
                source_types=["Artifact"], target_types=["Claimant"]
            )
        },
        disjoint_relations=[("ENDORSED", "LINKED_TO")],
    )


def test_graph_validator_detects_all_declarative_constraints_on_state_view() -> None:
    """GraphValidator evaluates all 6 rules offline against EpistemicStateView."""
    schema = _custom_schema()
    view = EpistemicStateView(
        entities=[
            L2Entity(id="e_art", name="Paper", label="Artifact"),
            L2Entity(id="e_p1", name="Alice", label="Claimant"),
            L2Entity(id="e_p2", name="Bob", label="Claimant"),
        ],
        local_triples=[
            # Functional cardinality violation (AUTHORED_BY -> 2 targets)
            L2Triple(
                subject_id="e_art",
                predicate="AUTHORED_BY",
                object_id="e_p1",
                confidence=1.0,
                scope="local",
            ),
            L2Triple(
                subject_id="e_art",
                predicate="AUTHORED_BY",
                object_id="e_p2",
                confidence=1.0,
                scope="local",
            ),
            # Domain/range violation (Claimant -> Artifact violates Artifact -> Claimant)
            L2Triple(
                subject_id="e_p1",
                predicate="AUTHORED_BY",
                object_id="e_art",
                confidence=1.0,
                scope="local",
            ),
            # Explicit disjoint_relations + symmetric missing reciprocal
            L2Triple(
                subject_id="e_p1",
                predicate="ENDORSED",
                object_id="e_p2",
                confidence=1.0,
                scope="local",
            ),
            L2Triple(
                subject_id="e_p1",
                predicate="LINKED_TO",
                object_id="e_p2",
                confidence=1.0,
                scope="local",
            ),
        ],
        theory_atoms=[
            TheoryAtom(
                id="a1", text="A1", component_type="AxiomNode", source_chunk_id="c1"
            ),
            TheoryAtom(
                id="a2", text="A2", component_type="AxiomNode", source_chunk_id="c1"
            ),
            TheoryAtom(
                id="a3", text="A3", component_type="BadComponent", source_chunk_id="c1"
            ),
        ],
        theory_relations=[
            # Direct disjointness (PRO_LINK + CON_LINK between a1 and a2)
            TheoryRelation(
                id="r1",
                source_id="a1",
                target_id="a2",
                relation_type="PRO_LINK",
                confidence=1.0,
                scope="local",
            ),
            TheoryRelation(
                id="r2",
                source_id="a1",
                target_id="a2",
                relation_type="CON_LINK",
                confidence=1.0,
                scope="local",
            ),
            # Transitive disjointness (a1 -> a2 -> a3 via PRO_LINK, plus a1 -> a3 CON_LINK)
            TheoryRelation(
                id="r3",
                source_id="a2",
                target_id="a3",
                relation_type="PRO_LINK",
                confidence=1.0,
                scope="local",
            ),
            TheoryRelation(
                id="r4",
                source_id="a1",
                target_id="a3",
                relation_type="CON_LINK",
                confidence=1.0,
                scope="local",
            ),
        ],
    )

    emitter = SimpleEventEmitter()
    observer = _RecordingObserver()
    emitter.register_observer(observer)

    validator = GraphValidator(schema=schema)
    with use_event_emitter(emitter):
        violations = validator.validate_state(view, emit_events=True)

    rules_triggered = {v.rule_name for v in violations}
    assert rules_triggered == {
        "direct_disjointness",
        "transitive_disjointness",
        "type_constraints",
        "functional_cardinality",
        "inverse_symmetry",
        "domain_range_conformance",
    }
    assert all(v.schema_fingerprint == validator.schema_fingerprint for v in violations)
    assert len(observer.events) == len(violations)
    assert all(isinstance(e, ValidationViolationDetected) for e in observer.events)


def test_graph_validator_respects_policy_enablement_and_severity() -> None:
    """Disabled policies are skipped and custom severities propagate to events."""
    schema = _custom_schema().model_copy(
        update={
            "validation_policies": [
                SchemaConstraintPolicy(
                    rule_id="type_constraints",
                    scope="component",
                    severity="info",
                    enabled=True,
                ),
                SchemaConstraintPolicy(
                    rule_id="direct_disjointness",
                    scope="arg_relation",
                    severity="error",
                    enabled=False,
                ),
            ]
        }
    )
    net = TheoryNet(
        atoms=[
            TheoryAtom(
                id="a1", text="A1", component_type="InvalidType", source_chunk_id="c1"
            ),
            TheoryAtom(
                id="a2", text="A2", component_type="AxiomNode", source_chunk_id="c1"
            ),
        ],
        relations=[
            TheoryRelation(
                id="r1",
                source_id="a1",
                target_id="a2",
                relation_type="PRO_LINK",
                confidence=1.0,
                scope="local",
            ),
            TheoryRelation(
                id="r2",
                source_id="a1",
                target_id="a2",
                relation_type="CON_LINK",
                confidence=1.0,
                scope="local",
            ),
        ],
    )
    violations = GraphValidator(schema=schema).validate_state(net, emit_events=False)
    assert len(violations) == 1
    assert violations[0].rule_name == "type_constraints"
    assert violations[0].severity == "info"


@pytest.mark.asyncio
async def test_graph_validator_works_with_in_memory_store_and_persists_run_artifact(
    tmp_path: Path,
) -> None:
    """InMemoryGraphStore works offline with async check_* methods and run persistence."""
    schema = _custom_schema()
    store = InMemoryGraphStore()
    store._theory_atoms["a1"] = TheoryAtom(
        id="a1", text="A1", component_type="AxiomNode", source_chunk_id="c1"
    )
    store._theory_atoms["a2"] = TheoryAtom(
        id="a2", text="A2", component_type="BadType", source_chunk_id="c1"
    )
    store._theory_relations.extend(
        [
            TheoryRelation(
                id="r1",
                source_id="a1",
                target_id="a2",
                relation_type="PRO_LINK",
                confidence=1.0,
                scope="local",
            ),
            TheoryRelation(
                id="r2",
                source_id="a1",
                target_id="a2",
                relation_type="CON_LINK",
                confidence=1.0,
                scope="local",
            ),
        ]
    )

    validator = GraphValidator(store=store, schema=schema)
    direct = await validator.check_direct_disjointness()
    type_errs = await validator.check_type_constraints()
    assert len(direct) == 1
    assert len(type_errs) == 1

    violations = validator.validate_state(emit_events=False)
    out_file = GraphValidator.persist_violations_to_run(tmp_path, "run_1", violations)
    assert out_file.is_file()
    saved = json.loads(out_file.read_text(encoding="utf-8"))
    assert saved["run_id"] == "run_1"
    assert saved["total"] == len(violations)
