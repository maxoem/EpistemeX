"""Deterministic Festinger & Carlsmith (1959) demo ontology revisions and violations."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from episteme_contracts.events import ValidationViolationDetected
from episteme_contracts.schema import (
    DEFAULT_SCHEMA,
    DEFAULT_VALIDATION_POLICIES,
    DomainRangeConstraint,
    PredicateAliasSpec,
    SchemaConfig,
)
from episteme_contracts.schema_revisions import (
    SchemaRevision,
    compute_schema_fingerprint,
)


def build_demo_ontology_revisions() -> list[SchemaRevision]:
    """Build a three-revision Festinger (1959) ontology DAG starting from ``DEFAULT_SCHEMA``.

    Returns
    -------
    list of SchemaRevision
        Chronological immutable revisions from factory default to the active
        Festinger & Carlsmith (1959) schema with constraints, predicate aliases,
        and intentional TBox warnings for Studio diagnostics demonstration.
    """
    rev0 = SchemaRevision(
        schema_name="default",
        created_at="2026-09-02T13:15:00+00:00",
        message="Initialize factory ontology schema",
        source="reset",
        schema_config=DEFAULT_SCHEMA,
    )

    rev1_node_defs = dict(DEFAULT_SCHEMA.node_definitions)
    rev1_node_defs["ExperimentalCondition"] = (
        "Controlled experimental manipulation arm or incentive group (e.g. '$1 condition', '$20 condition', 'Control')."
    )
    rev1_rel_defs = dict(DEFAULT_SCHEMA.relation_definitions)
    rev1_rel_defs["INDUCES_DISSONANCE"] = (
        "Experimental or situational condition that elicits cognitive dissonance."
    )
    rev1_rel_defs["MEASURED_BY"] = (
        "Construct or theoretical variable operationalized via a single empirical indicator."
    )
    rev1_polarities = dict(DEFAULT_SCHEMA.relation_polarities)
    rev1_polarities["INDUCES_DISSONANCE"] = 1
    rev1_polarities["MEASURED_BY"] = 0

    rev1_schema = SchemaConfig(
        version=DEFAULT_SCHEMA.version,
        node_types=[*DEFAULT_SCHEMA.node_types, "ExperimentalCondition"],
        relation_types=[
            *DEFAULT_SCHEMA.relation_types,
            "INDUCES_DISSONANCE",
            "MEASURED_BY",
        ],
        node_definitions=rev1_node_defs,
        relation_definitions=rev1_rel_defs,
        component_types=list(DEFAULT_SCHEMA.component_types),
        argument_relation_types=list(DEFAULT_SCHEMA.argument_relation_types),
        component_definitions=dict(DEFAULT_SCHEMA.component_definitions),
        argument_relation_definitions=dict(
            DEFAULT_SCHEMA.argument_relation_definitions
        ),
        relation_polarities=rev1_polarities,
        component_partitions=dict(DEFAULT_SCHEMA.component_partitions),
        component_partition_aliases=dict(DEFAULT_SCHEMA.component_partition_aliases),
        scope_types=list(DEFAULT_SCHEMA.scope_types),
        epistemic_statuses=list(DEFAULT_SCHEMA.epistemic_statuses),
        symmetric_relations=frozenset(DEFAULT_SCHEMA.symmetric_relations),
        inverse_relations=dict(DEFAULT_SCHEMA.inverse_relations),
        functional_relations=frozenset(
            {*DEFAULT_SCHEMA.functional_relations, "MEASURED_BY"}
        ),
        predicate_aliases={
            "GENERATES_DISSONANCE": PredicateAliasSpec(
                canonical="INDUCES_DISSONANCE",
                polarity=1,
                definition=(
                    "Experimental manipulation eliciting cognitive dissonance under forced compliance."
                ),
            ),
            "REBUTS_ALTERNATIVE": PredicateAliasSpec(
                canonical="ATTACKS",
                polarity=-1,
                definition=(
                    "Empirical control observation refuting a rival explanation (e.g. Janis-King rehearsal)."
                ),
            ),
        },
        domain_range_constraints={
            "INDUCES_DISSONANCE": DomainRangeConstraint(
                source_types=["ExperimentalCondition", "Concept"],
                target_types=["Concept", "Theory"],
            ),
            "PART_OF": DomainRangeConstraint(
                source_types=["Concept", "Theory", "Work"],
                target_types=["Theory", "Work", "Concept"],
            ),
        },
        disjoint_relations=[("SUPPORTS", "REFUTES"), ("SUPPORTS_ARG", "ATTACKS")],
        validation_policies=[p.model_copy() for p in DEFAULT_VALIDATION_POLICIES],
    )
    rev1 = SchemaRevision(
        parent_revision_id=rev0.revision_id,
        schema_name="default",
        created_at="2026-09-02T13:35:00+00:00",
        message="Add Festinger (1959) forced-compliance types, constraints, and predicate aliases",
        source="studio",
        schema_config=rev1_schema,
    )

    rev2_node_defs = dict(rev1_schema.node_definitions)
    rev2_node_defs["Theory"] = (
        "Cohesive conceptual framework, structuralist theory-element, or formal system (e.g. 'Cognitive Dissonance Theory')."
    )
    rev2_rel_defs = dict(rev1_schema.relation_definitions)
    rev2_rel_defs["INDUCES_DISSONANCE"] = (
        "Experimental manipulation or counter-attitudinal advocacy inducing cognitive dissonance."
    )
    rev2_comp_defs = dict(rev1_schema.component_definitions)
    rev2_comp_defs["Hypothesis"] = (
        "Domain-specific competing or auxiliary hypothesis tested against experimental data."
    )

    # Intentionally omit node_definitions['CognitiveState'] and component_partitions['Hypothesis']
    # so Studio's TBox Inspector demonstrates live MISSING_DEFINITION & MISSING_COMPONENT_PARTITION warnings.
    rev2_schema = rev1_schema.model_copy(
        update={
            "node_types": [*rev1_schema.node_types, "CognitiveState"],
            "node_definitions": rev2_node_defs,
            "relation_definitions": rev2_rel_defs,
            "component_types": [*rev1_schema.component_types, "Hypothesis"],
            "component_definitions": rev2_comp_defs,
            "domain_range_constraints": {
                **rev1_schema.domain_range_constraints,
                "INDUCES_DISSONANCE": DomainRangeConstraint(
                    source_types=["ExperimentalCondition", "Concept"],
                    target_types=["CognitiveState", "Concept", "Theory"],
                ),
            },
        }
    )
    rev2 = SchemaRevision(
        parent_revision_id=rev1.revision_id,
        schema_name="default",
        created_at="2026-09-02T13:55:00+00:00",
        message="Add CognitiveState and Hypothesis extensions with Festinger (1959) validation policies",
        source="studio",
        schema_config=rev2_schema,
    )

    return [rev0, rev1, rev2]


def build_festinger_demo_violations(
    head_schema: SchemaConfig,
) -> list[ValidationViolationDetected]:
    """Construct representative ABox violations for ``run-demo-festinger1959``.

    Parameters
    ----------
    head_schema : SchemaConfig
        Active demo schema whose SHA-256 fingerprint binds each violation.

    Returns
    -------
    list of ValidationViolationDetected
        Deterministic violations exercising all five default-enabled rules.
    """
    schema_fp = compute_schema_fingerprint(head_schema)
    ts = datetime(2026, 9, 2, 14, 3, 40, tzinfo=UTC)
    run_id = "run-demo-festinger1959"
    return [
        ValidationViolationDetected(
            timestamp=ts,
            run_id=run_id,
            phase="GraphValidation",
            rule_name="direct_disjointness",
            source_id="str:TE_Alternative_Rehearsal",
            target_id="str:TE_DissF6",
            description=(
                "Entity 'str:TE_Alternative_Rehearsal' simultaneously supports (SUPPORTS_ARG) "
                "and attacks (ATTACKS) 'str:TE_DissF6' across unscoped draft edges."
            ),
            severity="error",
            item_type="arg_relation",
            schema_fingerprint=schema_fp,
        ),
        ValidationViolationDetected(
            timestamp=ts,
            run_id=run_id,
            phase="GraphValidation",
            rule_name="transitive_disjointness",
            source_id="str:EV_Rehearsal_Defeated",
            target_id="str:TE_DissF6",
            description=(
                "Transitive support path of length 2 from 'str:EV_Rehearsal_Defeated' to "
                "'str:TE_DissF6' conflicts with attack relation 'ATTACKS'."
            ),
            severity="warning",
            item_type="arg_relation",
            schema_fingerprint=schema_fp,
        ),
        ValidationViolationDetected(
            timestamp=ts,
            run_id=run_id,
            phase="GraphValidation",
            rule_name="domain_range_conformance",
            source_id="str:I0_Carlsmith1959",
            target_id="str:M_DissF6_InverseRewardLaw",
            description=(
                "Relation 'INDUCES_DISSONANCE' source 'str:I0_Carlsmith1959' has type "
                "'Paradigm', expected one of ['ExperimentalCondition', 'Concept']."
            ),
            severity="error",
            item_type="relation",
            schema_fingerprint=schema_fp,
        ),
        ValidationViolationDetected(
            timestamp=ts,
            run_id=run_id,
            phase="GraphValidation",
            rule_name="type_constraints",
            source_id="str:MP_DissF6",
            target_id="str:MP_DissF6",
            description=(
                "TheoryAtom 'str:MP_DissF6' has invalid component_type 'PotentialModel'."
            ),
            severity="error",
            item_type="component",
            schema_fingerprint=schema_fp,
        ),
        ValidationViolationDetected(
            timestamp=ts,
            run_id=run_id,
            phase="GraphValidation",
            rule_name="functional_cardinality",
            source_id="str:TE_DissF6",
            target_id="str:M_DissF6_RatioLaw, str:M_DissF6_InverseRewardLaw",
            description=(
                "Functional relation 'MEASURED_BY' from 'str:TE_DissF6' has 2 distinct "
                "targets (str:M_DissF6_RatioLaw, str:M_DissF6_InverseRewardLaw)."
            ),
            severity="error",
            item_type="relation",
            schema_fingerprint=schema_fp,
        ),
    ]


def write_demo_ontology_fixtures(base_dir: Path) -> tuple[str, str]:
    """Write demo ontology revision DAG and Festinger ABox violations under ``base_dir``.

    Parameters
    ----------
    base_dir : Path
        Target fixtures root directory (e.g. ``episteme_studio/fixtures``).

    Returns
    -------
    tuple of (str, str)
        ``(head_schema_fingerprint, head_revision_id)``.
    """
    revisions = build_demo_ontology_revisions()
    ontology_dir = base_dir / "ontology"
    revisions_dir = ontology_dir / "revisions"
    heads_dir = ontology_dir / "heads"
    revisions_dir.mkdir(parents=True, exist_ok=True)
    heads_dir.mkdir(parents=True, exist_ok=True)

    for rev in revisions:
        (revisions_dir / f"{rev.revision_id}.json").write_text(
            rev.model_dump_json(indent=2), encoding="utf-8"
        )

    head_rev = revisions[-1]
    head_doc = {
        "schema_name": "default",
        "head_revision_id": head_rev.revision_id,
        "updated_at": head_rev.created_at,
        "history": [rev.revision_id for rev in revisions],
    }
    (heads_dir / "default.json").write_text(
        json.dumps(head_doc, indent=2), encoding="utf-8"
    )

    violations = build_festinger_demo_violations(head_rev.schema_config)
    run_dir = base_dir / "runs" / "run-demo-festinger1959"
    run_dir.mkdir(parents=True, exist_ok=True)
    violations_payload = {
        "run_id": "run-demo-festinger1959",
        "total": len(violations),
        "violations": [v.model_dump(mode="json") for v in violations],
    }
    (run_dir / "validation_violations.json").write_text(
        json.dumps(violations_payload, indent=2), encoding="utf-8"
    )

    head_fp = compute_schema_fingerprint(head_rev.schema_config)
    return head_fp, head_rev.revision_id


__all__ = [
    "build_demo_ontology_revisions",
    "build_festinger_demo_violations",
    "write_demo_ontology_fixtures",
]
