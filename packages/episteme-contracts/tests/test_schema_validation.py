"""Unit tests for Layer 1 & 2 declarative ontology validation contracts."""

from __future__ import annotations

from episteme_contracts import (
    DEFAULT_SCHEMA,
    DEFAULT_VALIDATION_POLICIES,
    KNOWN_VALIDATION_RULE_IDS,
    DomainRangeConstraint,
    PredicateAliasSpec,
    SchemaConfig,
    SchemaConstraintPolicy,
    SchemaDiagnostic,
    SchemaFieldDiff,
    SchemaRevision,
    ValidationViolationDetected,
    compute_revision_id,
    compute_schema_fingerprint,
    diff_schema_revisions,
    validate_schema,
)


def _clean_schema() -> SchemaConfig:
    """Build a minimal, fully self-consistent SchemaConfig with zero diagnostics."""
    return SchemaConfig(
        node_types=["Concept", "Person"],
        relation_types=["PART_OF", "HAS_PART", "RELATED_TO"],
        node_definitions={"Concept": "An idea.", "Person": "A thinker."},
        relation_definitions={
            "PART_OF": "Part-whole relation.",
            "HAS_PART": "Whole-part inverse.",
            "RELATED_TO": "Symmetric association.",
        },
        component_types=["Hypothesis", "Observation"],
        argument_relation_types=["SUPPORTS_ARG", "ATTACKS"],
        component_definitions={
            "Hypothesis": "Theoretical claim.",
            "Observation": "Empirical datum.",
        },
        argument_relation_definitions={
            "SUPPORTS_ARG": "Supports target.",
            "ATTACKS": "Attacks target.",
        },
        relation_polarities={
            "PART_OF": 0,
            "HAS_PART": 0,
            "RELATED_TO": 0,
            "SUPPORTS_ARG": 1,
            "ATTACKS": -1,
        },
        component_partitions={"Hypothesis": "A", "Observation": "B"},
        symmetric_relations=frozenset({"RELATED_TO"}),
        inverse_relations={"PART_OF": "HAS_PART", "HAS_PART": "PART_OF"},
        functional_relations=frozenset(),
        domain_range_constraints={
            "PART_OF": DomainRangeConstraint(
                source_types=["Concept"], target_types=["Concept"]
            )
        },
        disjoint_relations=[("SUPPORTS_ARG", "ATTACKS")],
        validation_policies=[p.model_copy() for p in DEFAULT_VALIDATION_POLICIES],
    )


def test_validate_schema_clean_returns_empty_diagnostics() -> None:
    """A fully self-consistent schema produces zero TBox diagnostics."""
    assert validate_schema(_clean_schema()) == []


def test_default_schema_passes_validate_schema_and_disables_inverse_symmetry() -> None:
    """Factory DEFAULT_SCHEMA must be TBox-consistent and opt-out of closed-world inverse_symmetry."""
    assert validate_schema(DEFAULT_SCHEMA) == []
    inv_policy = DEFAULT_SCHEMA.get_validation_policy("inverse_symmetry")
    assert inv_policy is not None
    assert inv_policy.enabled is False
    assert set(KNOWN_VALIDATION_RULE_IDS) == {
        p.rule_id for p in DEFAULT_VALIDATION_POLICIES
    }
    assert all(
        sym is not None
        for sym in (
            SchemaDiagnostic,
            SchemaFieldDiff,
            SchemaRevision,
            compute_revision_id,
            compute_schema_fingerprint,
            diff_schema_revisions,
        )
    )


def test_validate_schema_detects_missing_and_blank_definitions() -> None:
    """Missing or whitespace-only prompt definitions are flagged per item type."""
    schema = _clean_schema().model_copy(
        update={
            "node_definitions": {"Concept": "   "},
            "relation_definitions": {"PART_OF": "ok", "HAS_PART": "ok"},
            "component_definitions": {"Hypothesis": "ok"},
            "argument_relation_definitions": {"SUPPORTS_ARG": "ok"},
        }
    )
    diags = validate_schema(schema)
    missing = [d for d in diags if d.code == "MISSING_DEFINITION"]
    assert {(d.item_type, d.item_id) for d in missing} == {
        ("node", "Concept"),
        ("node", "Person"),
        ("relation", "RELATED_TO"),
        ("component", "Observation"),
        ("arg_relation", "ATTACKS"),
    }


def test_validate_schema_detects_dangling_and_asymmetric_inverses() -> None:
    """Dangling and non-reciprocal inverse_relations emit error diagnostics."""
    schema = _clean_schema().model_copy(
        update={
            "inverse_relations": {
                "PART_OF": "NON_EXISTENT",
                "RELATED_TO": "PART_OF",
            }
        }
    )
    diags = validate_schema(schema)
    codes = {d.code for d in diags}
    assert "DANGLING_INVERSE_RELATION" in codes
    assert "ASYMMETRIC_INVERSE_RELATION" in codes


def test_validate_schema_detects_dangling_predicate_aliases() -> None:
    """Predicate aliases pointing to undeclared canonical relations emit errors."""
    schema = _clean_schema().model_copy(
        update={
            "predicate_aliases": {
                "REFUTES_CLAIM": PredicateAliasSpec(
                    canonical="UNKNOWN_REL", polarity=-1
                )
            }
        }
    )
    diags = validate_schema(schema)
    assert any(
        d.code == "DANGLING_PREDICATE_ALIAS"
        and d.item_type == "alias"
        and d.item_id == "REFUTES_CLAIM"
        for d in diags
    )


def test_validate_schema_detects_missing_component_partition() -> None:
    """Components without an explicit A/B partition assignment are flagged."""
    schema = _clean_schema().model_copy(
        update={"component_partitions": {"Hypothesis": "A"}}
    )
    diags = validate_schema(schema)
    assert any(
        d.code == "MISSING_COMPONENT_PARTITION"
        and d.item_type == "component"
        and d.item_id == "Observation"
        for d in diags
    )


def test_validate_schema_detects_invalid_domain_range_and_disjoint_relations() -> None:
    """Unknown relations/classes in constraints and self-disjoint pairs emit errors."""
    schema = _clean_schema().model_copy(
        update={
            "domain_range_constraints": {
                "MISSING_REL": DomainRangeConstraint(
                    source_types=["GhostNode"], target_types=["GhostTarget"]
                )
            },
            "disjoint_relations": [("PART_OF", "PART_OF"), ("GHOST_A", "PART_OF")],
        }
    )
    diags = validate_schema(schema)
    codes = {d.code for d in diags}
    assert "UNKNOWN_CONSTRAINT_RELATION" in codes
    assert "UNKNOWN_CONSTRAINT_TYPE" in codes
    assert "SELF_DISJOINT_RELATION" in codes
    assert "UNKNOWN_DISJOINT_RELATION" in codes


def test_validation_violation_event_and_policy_lookup() -> None:
    """ValidationViolationDetected carries severity, item_type, and schema_fingerprint."""
    schema = _clean_schema()
    policy = schema.get_validation_policy("direct_disjointness")
    assert isinstance(policy, SchemaConstraintPolicy)
    assert policy.enabled is True

    event = ValidationViolationDetected(
        rule_name="direct_disjointness",
        source_id="a1",
        target_id="a2",
        description="Conflict",
        severity="warning",
        item_type="arg_relation",
        schema_fingerprint="abc123",
    )
    assert event.severity == "warning"
    assert event.item_type == "arg_relation"
    assert event.schema_fingerprint == "abc123"


def test_validate_schema_checks_axioms_polarities_policies_and_case_normalization() -> (
    None
):
    """validate_schema detects dangling axioms, bad polarities, contradictions, and policy errors."""
    schema = _clean_schema().model_copy(
        update={
            "symmetric_relations": frozenset({"RELATED_TO", "GHOST_SYM", "related_to"}),
            "functional_relations": frozenset({"GHOST_FUNC"}),
            "relation_polarities": {
                "PART_OF": 0,
                "HAS_PART": 0,
                "RELATED_TO": 2,
                "SUPPORTS_ARG": True,  # type: ignore[dict-item]
                "GHOST_POL": 1,
            },
            "inverse_relations": {
                "PART_OF": "HAS_PART",
                "HAS_PART": "PART_OF",
                "RELATED_TO": "PART_OF",
                "SUPPORTS_ARG": "SUPPORTS_ARG",
            },
            "validation_policies": [
                SchemaConstraintPolicy(rule_id="direct_disjointness"),
                SchemaConstraintPolicy(rule_id="direct_disjointness"),
                SchemaConstraintPolicy(rule_id="nonexistent_rule"),
            ],
        }
    )
    diags = validate_schema(schema)
    codes = {d.code for d in diags}
    assert {
        "DANGLING_SYMMETRIC_RELATION",
        "DANGLING_FUNCTIONAL_RELATION",
        "DANGLING_RELATION_POLARITY",
        "INVALID_RELATION_POLARITY",
        "SELF_INVERSE_RELATION",
        "CONTRADICTORY_SYMMETRIC_INVERSE",
        "UNKNOWN_VALIDATION_POLICY",
        "DUPLICATE_VALIDATION_POLICY",
    }.issubset(codes)

    # Lowercase reference to declared relation must match SchemaConfig case-insensitivity
    case_schema = _clean_schema().model_copy(
        update={
            "symmetric_relations": frozenset({"related_to"}),
            "relation_polarities": {
                "part_of": 0,
                "has_part": 0,
                "related_to": 0,
                "supports_arg": 1,
                "attacks": -1,
            },
        }
    )
    assert validate_schema(case_schema) == []
