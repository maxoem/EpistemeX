"""Tests for store-agnostic, schema-driven GraphValidator and runtime integration."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from episteme_contracts.domain import (
    L2Entity,
    L2Triple,
    TheoryAtom,
    TheoryNet,
    TheoryRelation,
)
from episteme_contracts.events import ValidationViolationDetected
from episteme_contracts.fingerprint import Fingerprintable
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.schema import (
    DEFAULT_SCHEMA,
    DEFAULT_VALIDATION_POLICIES,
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
from episteme_pipeline.phases.phase1_foundation import Phase1Runner
from episteme_pipeline.phases.phase2_entity_discovery import Phase2Runner
from episteme_pipeline.phases.phase3_global_relations import Phase3Runner
from episteme_pipeline.phases.phase3_global_relations.tag_extractor import (
    TAGRelationExtractor,
)
from episteme_pipeline.phases.phase3b_consolidation import (
    Phase3bLatentConsolidationRunner,
)
from episteme_pipeline.phases.phase4_argument_mining import Phase4Runner
from episteme_pipeline.phases.phase4_entity_maturation import (
    Phase4EntityMaturationRunner,
)
from episteme_pipeline.phases.phase5_fusion import Phase5ArgumentWebRunner
from episteme_pipeline.pipeline import Pipeline
from episteme_pipeline.runs.persistence import JsonRunManifestStore


class _RecordingObserver(EventObserver):
    def __init__(self) -> None:
        self.events: list[object] = []

    def on_event(self, event: object) -> None:
        self.events.append(event)


def _custom_schema(*, enable_inverse_symmetry: bool = False) -> SchemaConfig:
    """Custom schema with non-default relation names to prove zero hardcoding."""
    policies = [
        p.model_copy(update={"enabled": True})
        if (enable_inverse_symmetry and p.rule_id == "inverse_symmetry")
        else p.model_copy()
        for p in DEFAULT_VALIDATION_POLICIES
    ]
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
        validation_policies=policies,
    )


def test_graph_validator_implements_fingerprintable() -> None:
    """GraphValidator satisfies Fingerprintable with deterministic schema fingerprint."""
    schema = _custom_schema()
    validator = GraphValidator(schema=schema)
    assert isinstance(validator, Fingerprintable)
    fp = validator.fingerprint()
    assert fp["class"] == "GraphValidator"
    assert fp["schema_fingerprint"] == validator.schema_fingerprint


def test_graph_validator_detects_all_declarative_constraints_on_state_view() -> None:
    """GraphValidator evaluates all 6 rules offline when inverse_symmetry is enabled."""
    schema = _custom_schema(enable_inverse_symmetry=True)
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


def test_default_policies_disable_inverse_symmetry_for_open_world_kgs() -> None:
    """Unidirectional RELATED_TO / PART_OF / COHERES_WITH edges do not fail under DEFAULT_SCHEMA."""
    view = EpistemicStateView(
        entities=[
            L2Entity(id="e1", name="Alpha", label="Concept"),
            L2Entity(id="e2", name="Beta", label="Concept"),
        ],
        local_triples=[
            L2Triple(
                subject_id="e1",
                predicate="RELATED_TO",
                object_id="e2",
                confidence=0.9,
                scope="local",
            ),
            L2Triple(
                subject_id="e1",
                predicate="PART_OF",
                object_id="e2",
                confidence=0.9,
                scope="local",
            ),
        ],
        theory_atoms=[
            TheoryAtom(
                id="a1",
                text="H1",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="a2",
                text="H2",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
        ],
        theory_relations=[
            TheoryRelation(
                id="r1",
                source_id="a1",
                target_id="a2",
                relation_type="COHERES_WITH",
                confidence=0.9,
                scope="local",
            )
        ],
    )

    violations = GraphValidator(schema=DEFAULT_SCHEMA).validate_state(
        view, emit_events=False
    )
    assert violations == []


def test_graph_validator_respects_intensional_mode_scoping() -> None:
    """Non-asserted (attributed/suppositional/historical) atoms do not trigger disjointness."""
    schema = _custom_schema()
    net = TheoryNet(
        atoms=[
            TheoryAtom(
                id="a_asserted_1",
                text="Asserted premise",
                component_type="AxiomNode",
                source_chunk_id="c1",
                intensional_mode="asserted",
            ),
            TheoryAtom(
                id="a_asserted_2",
                text="Asserted intermediate",
                component_type="AxiomNode",
                source_chunk_id="c1",
                intensional_mode="asserted",
            ),
            TheoryAtom(
                id="a_target",
                text="Target thesis",
                component_type="AxiomNode",
                source_chunk_id="c1",
                intensional_mode="asserted",
            ),
            TheoryAtom(
                id="a_attributed",
                text="Opponent claim",
                component_type="AxiomNode",
                source_chunk_id="c1",
                intensional_mode="attributed",
            ),
            TheoryAtom(
                id="a_suppositional",
                text="Reductio assumption",
                component_type="AxiomNode",
                source_chunk_id="c1",
                intensional_mode="suppositional",
            ),
        ],
        relations=[
            # Attributed direct attack alongside asserted support -> NO contradiction
            TheoryRelation(
                id="r1",
                source_id="a_attributed",
                target_id="a_target",
                relation_type="PRO_LINK",
                confidence=1.0,
                scope="local",
            ),
            TheoryRelation(
                id="r2",
                source_id="a_attributed",
                target_id="a_target",
                relation_type="CON_LINK",
                confidence=1.0,
                scope="local",
            ),
            # Suppositional transitive attack -> NO contradiction
            TheoryRelation(
                id="r3",
                source_id="a_suppositional",
                target_id="a_asserted_2",
                relation_type="PRO_LINK",
                confidence=1.0,
                scope="local",
            ),
            TheoryRelation(
                id="r4",
                source_id="a_asserted_2",
                target_id="a_target",
                relation_type="PRO_LINK",
                confidence=1.0,
                scope="local",
            ),
            TheoryRelation(
                id="r5",
                source_id="a_suppositional",
                target_id="a_target",
                relation_type="CON_LINK",
                confidence=1.0,
                scope="local",
            ),
            # Asserted support + asserted attack -> SHOULD trigger direct_disjointness
            TheoryRelation(
                id="r6",
                source_id="a_asserted_1",
                target_id="a_target",
                relation_type="PRO_LINK",
                confidence=1.0,
                scope="local",
            ),
            TheoryRelation(
                id="r7",
                source_id="a_asserted_1",
                target_id="a_target",
                relation_type="CON_LINK",
                confidence=1.0,
                scope="local",
            ),
        ],
    )

    violations = GraphValidator(schema=schema).validate_state(net, emit_events=False)
    assert len(violations) == 1
    assert violations[0].rule_name == "direct_disjointness"
    assert violations[0].source_id == "a_asserted_1"


def test_graph_validator_isolates_l2_and_l3_namespaces_and_checks_all_types() -> None:
    """L2 and L3 node/edge spaces never collide or form cross-layer transitive paths."""
    schema = _custom_schema().model_copy(
        update={
            "disjoint_relations": [("PRO_LINK", "CON_LINK")],
        }
    )
    view = EpistemicStateView(
        entities=[
            # Same ID 'shared_1' in L2 and L3; invalid L2 label caught independently
            L2Entity(id="shared_1", name="E1", label="BadEntityLabel"),
            L2Entity(id="shared_2", name="E2", label="Claimant"),
            L2Entity(id="shared_3", name="E3", label="Claimant"),
        ],
        local_triples=[
            # L2 support chain shared_1 -> shared_2 -> shared_3
            L2Triple(
                subject_id="shared_1",
                predicate="endorsed",  # lowercase matches declared ENDORSED
                object_id="shared_2",
                confidence=1.0,
                scope="local",
            ),
            L2Triple(
                subject_id="shared_2",
                predicate="ENDORSED",
                object_id="shared_3",
                confidence=1.0,
                scope="local",
            ),
            # Undeclared L2 predicate
            L2Triple(
                subject_id="shared_2",
                predicate="INVENTED_L2_REL",
                object_id="shared_3",
                confidence=1.0,
                scope="local",
            ),
        ],
        theory_atoms=[
            TheoryAtom(
                id="shared_1",
                text="A1",
                component_type="AxiomNode",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="shared_3",
                text="A3",
                component_type="AxiomNode",
                source_chunk_id="c1",
            ),
        ],
        theory_relations=[
            # L3 attack shared_1 -> shared_3 must NOT combine with L2 support shared_1 -> shared_2 -> shared_3
            TheoryRelation(
                id="r1",
                source_id="shared_1",
                target_id="shared_3",
                relation_type="CON_LINK",
                confidence=1.0,
                scope="local",
            ),
            # Overlapping polarity + disjoint_relations on L3 must deduplicate to 1 direct_disjointness violation
            TheoryRelation(
                id="r2",
                source_id="shared_1",
                target_id="shared_3",
                relation_type="pro_link",
                confidence=1.0,
                scope="local",
            ),
            # Undeclared L3 relation type
            TheoryRelation(
                id="r3",
                source_id="shared_1",
                target_id="shared_3",
                relation_type="BOGUS_ARG_REL",
                confidence=1.0,
                scope="local",
            ),
        ],
    )

    violations = GraphValidator(schema=schema).validate_state(view, emit_events=False)
    assert not any(v.rule_name == "transitive_disjointness" for v in violations)

    direct_violations = [v for v in violations if v.rule_name == "direct_disjointness"]
    assert len(direct_violations) == 1

    type_violations = [v for v in violations if v.rule_name == "type_constraints"]
    assert {(v.item_type, v.source_id, v.target_id) for v in type_violations} == {
        ("node", "shared_1", "shared_1"),
        ("relation", "shared_2", "shared_3"),
        ("arg_relation", "shared_1", "shared_3"),
    }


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
async def test_graph_validator_unifies_graph_reader_and_persists_via_manifest_store(
    tmp_path: Path,
) -> None:
    """InMemoryGraphStore via GraphReader produces identical violations to EpistemicStateView."""
    schema = _custom_schema()
    store = InMemoryGraphStore()
    a1 = TheoryAtom(
        id="a1", text="A1", component_type="AxiomNode", source_chunk_id="c1"
    )
    a2 = TheoryAtom(id="a2", text="A2", component_type="BadType", source_chunk_id="c1")
    r1 = TheoryRelation(
        id="r1",
        source_id="a1",
        target_id="a2",
        relation_type="PRO_LINK",
        confidence=1.0,
        scope="local",
    )
    r2 = TheoryRelation(
        id="r2",
        source_id="a1",
        target_id="a2",
        relation_type="CON_LINK",
        confidence=1.0,
        scope="local",
    )
    await store.upsert_argument_component(a1)
    await store.upsert_argument_component(a2)
    await store.upsert_theory_relation(r1)
    await store.upsert_theory_relation(r2)

    validator = GraphValidator(schema=schema, graph_reader=store)
    direct = await validator.check_direct_disjointness()
    type_errs = await validator.check_type_constraints()
    assert len(direct) == 1
    assert len(type_errs) == 1

    async_violations = await validator.validate_graph(emit_events=False)
    sync_violations = validator.validate_state(
        TheoryNet(atoms=[a1, a2], relations=[r1, r2]), emit_events=False
    )
    assert [v.model_dump(exclude={"timestamp"}) for v in async_violations] == [
        v.model_dump(exclude={"timestamp"}) for v in sync_violations
    ]

    manifest_store = JsonRunManifestStore(tmp_path)
    out_file = manifest_store.write_validation_violations("run_1", async_violations)
    assert out_file.is_file()
    saved = json.loads(out_file.read_text(encoding="utf-8"))
    assert saved["run_id"] == "run_1"
    assert saved["total"] == len(async_violations)
    assert len(manifest_store.read_validation_violations("run_1")) == len(
        async_violations
    )

    with pytest.raises(ValueError, match="Unsafe run_id"):
        manifest_store.write_validation_violations("../escape", async_violations)


@pytest.mark.asyncio
async def test_execution_engine_runs_graph_validator_and_persists_violations(
    tmp_path: Path, config
) -> None:
    """ArtifactExecutionEngine runs GraphValidator after forward/post-forward stages."""
    config.execution.runs_dir = str(tmp_path / "runs")
    config.execution.artifacts_dir = str(tmp_path / "artifacts")
    config.execution.persist_run_manifests = True

    llm = MagicMock()
    llm.model_name = "gpt-4"
    llm.model_name_or_provider = "openai"
    emb = MagicMock()
    emb.model_name = "text-embedding-3-small"
    emb.model_name_or_provider = "openai"

    store = InMemoryGraphStore()
    global_extractor = TAGRelationExtractor(llm, emb, config.phase3)
    phases = [
        Phase1Runner(config.phase1, llm=llm, embedding_model=emb),
        Phase2Runner(
            config.phase2,
            config.graph_schema,
            llm=llm,
            embedding_model=emb,
            checkpoint_store=store,
        ),
        Phase3Runner(
            config.phase3,
            config.graph_schema,
            llm=llm,
            embedding_model=emb,
            checkpoint_store=store,
            global_extractor=global_extractor,
        ),
        Phase3bLatentConsolidationRunner(config.phase3b, embedding_model=emb),
        Phase4EntityMaturationRunner(
            config.phase4_maturation,
            llm=llm,
            checkpoint_store=store,
            embedding_model=emb,
        ),
        Phase4Runner(
            config.phase4,
            config.graph_schema,
            llm=llm,
            embedding_model=emb,
            checkpoint_store=store,
            global_extractor=global_extractor,
        ),
        Phase5ArgumentWebRunner(config.phase5, embedding_model=emb),
    ]
    pipeline = Pipeline(
        phases=phases,
        config=config,
        graph_reader=store,
        projection_graph=store,
        checkpoint_store=store,
    )

    doc_path = tmp_path / "sample.txt"
    doc_path.write_text("", encoding="utf-8")
    result = await pipeline.engine.run(
        PipelineInput(source_paths=[str(doc_path)]),
        run_id="run-validated",
    )
    assert result.manifest.run_id == "run-validated"
    violations_path = (
        Path(config.execution.runs_dir) / "run-validated" / "validation_violations.json"
    )
    assert violations_path.is_file()
    payload = json.loads(violations_path.read_text(encoding="utf-8"))
    assert payload["run_id"] == "run-validated"
    assert payload["total"] == 0
    assert payload["violations"] == []
