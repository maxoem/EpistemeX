"""Tests for immutable SchemaRevision contracts, fingerprinting, and structural diffs."""

from __future__ import annotations

import pytest
from episteme_contracts.schema import (
    DEFAULT_SCHEMA,
    DomainRangeConstraint,
    PredicateAliasSpec,
    SchemaConfig,
    SchemaConstraintPolicy,
)
from episteme_contracts.schema_revisions import (
    SchemaRevision,
    compute_revision_id,
    compute_schema_fingerprint,
    diff_schema_revisions,
)
from pydantic import ValidationError


def test_schema_fingerprint_includes_predicate_aliases() -> None:
    """Changing predicate_aliases on SchemaConfig deterministically changes its fingerprint."""
    base = SchemaConfig()
    with_alias = SchemaConfig(
        predicate_aliases={
            "WIDERSPRICHT": PredicateAliasSpec(
                canonical="ATTACKS",
                polarity=-1,
                definition="German attack predicate",
            )
        }
    )

    assert compute_schema_fingerprint(base) != compute_schema_fingerprint(with_alias)
    assert compute_revision_id(base) != compute_revision_id(with_alias)
    assert len(compute_revision_id(with_alias)) == 12


def test_schema_revision_is_immutable_and_content_addressed() -> None:
    """SchemaRevision auto-populates revision_id and forbids in-place mutation."""
    schema = SchemaConfig(node_types=["Concept", "Person"])
    rev = SchemaRevision(
        schema_name="philosophy",
        message="Initial philosophy subset",
        source="sdk",
        schema_config=schema,
    )

    assert rev.revision_id == compute_revision_id(schema)
    assert rev.parent_revision_id is None
    assert rev.schema_name == "philosophy"

    with pytest.raises(ValidationError):
        rev.message = "mutated"  # type: ignore[misc]

    # Mutating the caller's SchemaConfig or the accessed copy cannot mutate the stored snapshot
    schema.node_types.append("ExternalMutation")
    assert "ExternalMutation" not in rev.schema_config.node_types
    accessed = rev.schema_config
    accessed.node_types.append("AccessedMutation")
    assert "AccessedMutation" not in rev.schema_config.node_types
    assert rev.revision_id == compute_revision_id(rev.schema_config)

    # Forged / mismatched explicit revision_id must be rejected
    with pytest.raises(ValidationError, match="does not match content-addressed"):
        SchemaRevision(revision_id="deadbeef0000", schema_config=schema)


def test_diff_schema_revisions_tracks_nodes_relations_and_aliases() -> None:
    """diff_schema_revisions derives accurate item-level diffs between snapshots."""
    before = DEFAULT_SCHEMA
    after_node_defs = dict(before.node_definitions)
    after_node_defs["Person"] = "Updated Person definition"
    after_polarities = dict(before.relation_polarities)
    after_polarities["ATTACKS"] = 0

    after = SchemaConfig(
        node_types=[*before.node_types, "Methodology"],
        node_definitions=after_node_defs,
        relation_polarities=after_polarities,
        symmetric_relations=before.symmetric_relations | frozenset({"SUPPORTS"}),
        predicate_aliases={
            "WIDERSPRICHT": PredicateAliasSpec(
                canonical="ATTACKS",
                polarity=-1,
                definition="German attack relation",
            )
        },
    )

    diffs = diff_schema_revisions(before, after)
    by_key = {(d.field, d.item_type, d.item_id): d for d in diffs}

    assert by_key[("node_types", "node", "Methodology")].change_type == "added"
    assert by_key[("node_definitions", "node", "Person")].change_type == "modified"
    assert by_key[("relation_polarities", "arg_relation", "ATTACKS")].before == -1
    assert by_key[("relation_polarities", "arg_relation", "ATTACKS")].after == 0
    assert (
        by_key[("symmetric_relations", "relation", "SUPPORTS")].change_type == "added"
    )
    assert by_key[("predicate_aliases", "alias", "WIDERSPRICHT")].change_type == "added"

    # Unmodified items must not appear in diffs
    assert all(d.item_id != "Concept" for d in diffs)


def test_diff_schema_revisions_covers_constraints_disjoint_and_policies() -> None:
    """diff_schema_revisions tracks domain_range_constraints, disjoint_relations, and policies."""
    base = DEFAULT_SCHEMA
    updated = base.model_copy(
        update={
            "domain_range_constraints": {
                "PART_OF": DomainRangeConstraint(
                    source_types=["Concept"], target_types=["Theory"]
                )
            },
            "disjoint_relations": [("SUPPORTS", "REFUTES")],
            "validation_policies": [
                SchemaConstraintPolicy(
                    rule_id="direct_disjointness",
                    scope="arg_relation",
                    severity="warning",
                    enabled=False,
                ),
                *[
                    p.model_copy()
                    for p in base.validation_policies
                    if p.rule_id != "direct_disjointness"
                ],
            ],
        }
    )

    diffs = diff_schema_revisions(base, updated)
    fields = {d.field for d in diffs}
    assert {
        "domain_range_constraints",
        "disjoint_relations",
        "validation_policies",
    }.issubset(fields)


def test_every_fingerprint_changing_schema_field_produces_non_empty_diff() -> None:
    """Every SchemaConfig field mutation that alters fingerprint yields >= 1 diff."""
    base = SchemaConfig()
    base_fp = compute_schema_fingerprint(base)

    mutations: dict[str, dict[str, object]] = {
        "version": {"version": "v2"},
        "node_types": {"node_types": [*base.node_types, "Phenomenon"]},
        "relation_types": {"relation_types": [*base.relation_types, "CAUSES"]},
        "node_definitions": {
            "node_definitions": {**base.node_definitions, "Person": "Edited"}
        },
        "relation_definitions": {
            "relation_definitions": {**base.relation_definitions, "SUPPORTS": "Edited"}
        },
        "component_types": {"component_types": [*base.component_types, "Lemma"]},
        "argument_relation_types": {
            "argument_relation_types": [*base.argument_relation_types, "REBUTS"]
        },
        "component_definitions": {
            "component_definitions": {
                **base.component_definitions,
                "ObservationUnit": "Edited",
            }
        },
        "argument_relation_definitions": {
            "argument_relation_definitions": {
                **base.argument_relation_definitions,
                "ATTACKS": "Edited",
            }
        },
        "relation_polarities": {
            "relation_polarities": {**base.relation_polarities, "ATTACKS": 0}
        },
        "component_partitions": {
            "component_partitions": {
                **base.component_partitions,
                "ObservationUnit": "A",
            }
        },
        "component_partition_aliases": {
            "component_partition_aliases": {
                **base.component_partition_aliases,
                "Lemma": "A",
            }
        },
        "scope_types": {"scope_types": [*base.scope_types, "CustomScope"]},
        "epistemic_statuses": {
            "epistemic_statuses": [*base.epistemic_statuses, "Apriori"]
        },
        "symmetric_relations": {
            "symmetric_relations": base.symmetric_relations | frozenset({"SUPPORTS"})
        },
        "inverse_relations": {
            "inverse_relations": {**base.inverse_relations, "SUPPORTS": "REFUTES"}
        },
        "functional_relations": {"functional_relations": frozenset({"INSTANCE_OF"})},
        "predicate_aliases": {
            "predicate_aliases": {
                "WIDERSPRICHT": PredicateAliasSpec(canonical="ATTACKS", polarity=-1)
            }
        },
        "domain_range_constraints": {
            "domain_range_constraints": {
                "PART_OF": DomainRangeConstraint(
                    source_types=["Concept"], target_types=["Concept"]
                )
            }
        },
        "disjoint_relations": {"disjoint_relations": [("SUPPORTS", "REFUTES")]},
        "validation_policies": {
            "validation_policies": [
                SchemaConstraintPolicy(
                    rule_id="inverse_symmetry",
                    scope="relation",
                    severity="error",
                    enabled=True,
                )
            ]
        },
    }

    assert set(mutations) == set(SchemaConfig.model_fields)
    for field_name, update in mutations.items():
        mutated = base.model_copy(update=update)
        assert compute_schema_fingerprint(mutated) != base_fp, field_name
        diffs = diff_schema_revisions(base, mutated)
        assert diffs, f"Expected non-empty diff for field {field_name!r}"
        assert any(d.field == field_name for d in diffs), field_name
