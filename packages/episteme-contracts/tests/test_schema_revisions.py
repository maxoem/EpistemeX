"""Tests for immutable SchemaRevision contracts, fingerprinting, and structural diffs."""

from __future__ import annotations

import pytest
from episteme_contracts.schema import (
    DEFAULT_SCHEMA,
    PredicateAliasSpec,
    SchemaConfig,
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
