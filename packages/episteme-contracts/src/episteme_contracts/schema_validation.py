"""Pure TBox well-formedness diagnostics and validation rules for ``SchemaConfig``."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from episteme_contracts.schema import (
    KNOWN_VALIDATION_RULE_IDS,
    DiagnosticSeverity,
    SchemaConfig,
)

SchemaDiagnosticItemType = Literal[
    "node", "relation", "component", "arg_relation", "alias", "global"
]


class SchemaDiagnostic(BaseModel):
    """Structured TBox well-formedness diagnostic returned by ``validate_schema``.

    Parameters
    ----------
    code : str
        Machine-readable diagnostic code (e.g. ``'MISSING_DEFINITION'``).
    severity : {'error', 'warning', 'info'}
        Severity level of the TBox diagnostic.
    item_type : {'node', 'relation', 'component', 'arg_relation', 'alias', 'global'}
        Ontology element category associated with the diagnostic.
    item_id : str
        Identifier of the offending schema element, or ``'schema'`` for global checks.
    message : str
        Human-readable explanation of the TBox issue.
    """

    code: str
    severity: DiagnosticSeverity
    item_type: SchemaDiagnosticItemType
    item_id: str
    message: str


def _normalize_token(value: str) -> str:
    """Normalize a schema identifier consistently with ``SchemaConfig`` helpers."""
    return value.strip().upper()


def _resolve_relation_item_type(
    rel_name: str, schema: SchemaConfig
) -> Literal["relation", "arg_relation"]:
    """Classify a relation identifier as ``'arg_relation'`` or ``'relation'``."""
    norm = _normalize_token(rel_name)
    l2_upper = {_normalize_token(r) for r in schema.relation_types}
    l3_upper = {_normalize_token(r) for r in schema.argument_relation_types}
    in_l3 = rel_name in schema.argument_relation_types or norm in l3_upper
    in_l2 = rel_name in schema.relation_types or norm in l2_upper
    if in_l3 and not in_l2:
        return "arg_relation"
    return "relation"


def validate_schema(schema: SchemaConfig) -> list[SchemaDiagnostic]:
    """Validate TBox well-formedness and internal consistency of ``schema``.

    Performs pure, deterministic checks over declared types, prompt definitions,
    inverse/symmetric/functional/polarity axioms, predicate aliases, component
    partitions, domain/range constraints, disjoint relation pairs, and
    validation policies without any external dependencies.

    Parameters
    ----------
    schema : SchemaConfig
        Ontology schema configuration to validate.

    Returns
    -------
    list of SchemaDiagnostic
        Ordered list of TBox well-formedness diagnostics.
    """
    diagnostics: list[SchemaDiagnostic] = []

    all_relations_exact = set(schema.relation_types) | set(
        schema.argument_relation_types
    )
    all_relations_upper = {_normalize_token(r) for r in all_relations_exact}
    all_classes_exact = set(schema.node_types) | set(schema.component_types)
    all_classes_upper = {_normalize_token(c) for c in all_classes_exact}

    def _is_declared_relation(rel_name: str) -> bool:
        return (
            rel_name in all_relations_exact
            or _normalize_token(rel_name) in all_relations_upper
        )

    def _is_declared_class(class_name: str) -> bool:
        return (
            class_name in all_classes_exact
            or _normalize_token(class_name) in all_classes_upper
        )

    # 1. Missing or blank prompt definitions
    definition_checks: tuple[
        tuple[
            Literal["node", "relation", "component", "arg_relation"],
            list[str],
            dict[str, str],
        ],
        ...,
    ] = (
        ("node", schema.node_types, schema.node_definitions),
        ("relation", schema.relation_types, schema.relation_definitions),
        ("component", schema.component_types, schema.component_definitions),
        (
            "arg_relation",
            schema.argument_relation_types,
            schema.argument_relation_definitions,
        ),
    )
    for def_item_type, type_list, definitions in definition_checks:
        for item_id in type_list:
            if not definitions.get(item_id, "").strip():
                diagnostics.append(
                    SchemaDiagnostic(
                        code="MISSING_DEFINITION",
                        severity="warning",
                        item_type=def_item_type,
                        item_id=item_id,
                        message=(
                            f"Missing or blank prompt definition for {def_item_type} "
                            f"'{item_id}'."
                        ),
                    )
                )

    # 2. Inverse relations: dangling, self-inverse, asymmetric, or contradicting symmetry
    inverse_by_upper = {
        _normalize_token(src): tgt for src, tgt in schema.inverse_relations.items()
    }
    for source_rel, inverse_rel in schema.inverse_relations.items():
        source_known = _is_declared_relation(source_rel)
        inverse_known = _is_declared_relation(inverse_rel)
        rel_item_type = _resolve_relation_item_type(source_rel, schema)
        if not source_known:
            diagnostics.append(
                SchemaDiagnostic(
                    code="DANGLING_INVERSE_RELATION",
                    severity="error",
                    item_type=rel_item_type,
                    item_id=source_rel,
                    message=(
                        f"Inverse relation key '{source_rel}' is not declared in "
                        "relation_types or argument_relation_types."
                    ),
                )
            )
        if not inverse_known:
            diagnostics.append(
                SchemaDiagnostic(
                    code="DANGLING_INVERSE_RELATION",
                    severity="error",
                    item_type=rel_item_type,
                    item_id=source_rel,
                    message=(
                        f"Inverse target '{inverse_rel}' for '{source_rel}' is not "
                        "declared in relation_types or argument_relation_types."
                    ),
                )
            )

        src_upper = _normalize_token(source_rel)
        inv_upper = _normalize_token(inverse_rel)
        if src_upper == inv_upper:
            diagnostics.append(
                SchemaDiagnostic(
                    code="SELF_INVERSE_RELATION",
                    severity="error",
                    item_type=rel_item_type,
                    item_id=source_rel,
                    message=(
                        f"Relation '{source_rel}' cannot map to itself in "
                        "inverse_relations; declare it in symmetric_relations instead."
                    ),
                )
            )
        else:
            reciprocal = schema.inverse_relations.get(
                inverse_rel, inverse_by_upper.get(inv_upper)
            )
            if reciprocal is None or _normalize_token(reciprocal) != src_upper:
                diagnostics.append(
                    SchemaDiagnostic(
                        code="ASYMMETRIC_INVERSE_RELATION",
                        severity="error",
                        item_type=rel_item_type,
                        item_id=source_rel,
                        message=(
                            f"Inverse mapping '{source_rel}' -> '{inverse_rel}' is "
                            "asymmetric (missing reciprocal entry)."
                        ),
                    )
                )
            if schema.is_symmetric_relation(source_rel):
                diagnostics.append(
                    SchemaDiagnostic(
                        code="CONTRADICTORY_SYMMETRIC_INVERSE",
                        severity="error",
                        item_type=rel_item_type,
                        item_id=source_rel,
                        message=(
                            f"Relation '{source_rel}' is declared symmetric and "
                            f"cannot also map to distinct inverse '{inverse_rel}'."
                        ),
                    )
                )

    # 3. Dangling symmetric_relations
    for sym_rel in sorted(schema.symmetric_relations):
        if not _is_declared_relation(sym_rel):
            diagnostics.append(
                SchemaDiagnostic(
                    code="DANGLING_SYMMETRIC_RELATION",
                    severity="error",
                    item_type=_resolve_relation_item_type(sym_rel, schema),
                    item_id=sym_rel,
                    message=(
                        f"Symmetric relation '{sym_rel}' is not declared in "
                        "relation_types or argument_relation_types."
                    ),
                )
            )

    # 4. Dangling functional_relations
    for func_rel in sorted(schema.functional_relations):
        if not _is_declared_relation(func_rel):
            diagnostics.append(
                SchemaDiagnostic(
                    code="DANGLING_FUNCTIONAL_RELATION",
                    severity="error",
                    item_type=_resolve_relation_item_type(func_rel, schema),
                    item_id=func_rel,
                    message=(
                        f"Functional relation '{func_rel}' is not declared in "
                        "relation_types or argument_relation_types."
                    ),
                )
            )

    # 5. Dangling or out-of-domain relation_polarities
    for rel_name, polarity in schema.relation_polarities.items():
        pol_item_type = _resolve_relation_item_type(rel_name, schema)
        if not _is_declared_relation(rel_name):
            diagnostics.append(
                SchemaDiagnostic(
                    code="DANGLING_RELATION_POLARITY",
                    severity="error",
                    item_type=pol_item_type,
                    item_id=rel_name,
                    message=(
                        f"Polarity entry for '{rel_name}' references an undeclared "
                        "relation."
                    ),
                )
            )
        if isinstance(polarity, bool) or polarity not in (-1, 0, 1):
            diagnostics.append(
                SchemaDiagnostic(
                    code="INVALID_RELATION_POLARITY",
                    severity="error",
                    item_type=pol_item_type,
                    item_id=rel_name,
                    message=(
                        f"Polarity value {polarity!r} for '{rel_name}' must be "
                        "one of {-1, 0, 1}."
                    ),
                )
            )

    # 6. Dangling predicate_aliases
    for alias, spec in schema.predicate_aliases.items():
        if spec.canonical is not None and not _is_declared_relation(spec.canonical):
            diagnostics.append(
                SchemaDiagnostic(
                    code="DANGLING_PREDICATE_ALIAS",
                    severity="error",
                    item_type="alias",
                    item_id=alias,
                    message=(
                        f"Predicate alias '{alias}' points to unknown canonical "
                        f"relation '{spec.canonical}'."
                    ),
                )
            )

    # 7. Components missing explicit component_partitions
    partition_keys_upper = {_normalize_token(k) for k in schema.component_partitions}
    for comp_type in schema.component_types:
        if (
            comp_type not in schema.component_partitions
            and _normalize_token(comp_type) not in partition_keys_upper
        ):
            diagnostics.append(
                SchemaDiagnostic(
                    code="MISSING_COMPONENT_PARTITION",
                    severity="warning",
                    item_type="component",
                    item_id=comp_type,
                    message=(
                        f"Component '{comp_type}' has no explicit partition "
                        "assignment ('A' or 'B') in component_partitions."
                    ),
                )
            )

    # 8. Domain/range constraints referencing unknown relations or classes
    for rel_name, constraint in schema.domain_range_constraints.items():
        rel_item_type = _resolve_relation_item_type(rel_name, schema)
        if not _is_declared_relation(rel_name):
            diagnostics.append(
                SchemaDiagnostic(
                    code="UNKNOWN_CONSTRAINT_RELATION",
                    severity="error",
                    item_type=rel_item_type,
                    item_id=rel_name,
                    message=(
                        f"Domain/range constraint references unknown relation "
                        f"'{rel_name}'."
                    ),
                )
            )
        for src_type in constraint.source_types:
            if not _is_declared_class(src_type):
                diagnostics.append(
                    SchemaDiagnostic(
                        code="UNKNOWN_CONSTRAINT_TYPE",
                        severity="error",
                        item_type=rel_item_type,
                        item_id=rel_name,
                        message=(
                            f"Domain constraint for '{rel_name}' references unknown "
                            f"source type '{src_type}'."
                        ),
                    )
                )
        for tgt_type in constraint.target_types:
            if not _is_declared_class(tgt_type):
                diagnostics.append(
                    SchemaDiagnostic(
                        code="UNKNOWN_CONSTRAINT_TYPE",
                        severity="error",
                        item_type=rel_item_type,
                        item_id=rel_name,
                        message=(
                            f"Range constraint for '{rel_name}' references unknown "
                            f"target type '{tgt_type}'."
                        ),
                    )
                )

    # 9. Disjoint relations referencing unknown or identical relations
    for rel_a, rel_b in schema.disjoint_relations:
        if not _is_declared_relation(rel_a):
            diagnostics.append(
                SchemaDiagnostic(
                    code="UNKNOWN_DISJOINT_RELATION",
                    severity="error",
                    item_type=_resolve_relation_item_type(rel_a, schema),
                    item_id=rel_a,
                    message=(
                        f"Disjoint relation pair ({rel_a}, {rel_b}) references "
                        f"unknown relation '{rel_a}'."
                    ),
                )
            )
        if not _is_declared_relation(rel_b):
            diagnostics.append(
                SchemaDiagnostic(
                    code="UNKNOWN_DISJOINT_RELATION",
                    severity="error",
                    item_type=_resolve_relation_item_type(rel_b, schema),
                    item_id=rel_b,
                    message=(
                        f"Disjoint relation pair ({rel_a}, {rel_b}) references "
                        f"unknown relation '{rel_b}'."
                    ),
                )
            )
        if _normalize_token(rel_a) == _normalize_token(rel_b):
            diagnostics.append(
                SchemaDiagnostic(
                    code="SELF_DISJOINT_RELATION",
                    severity="error",
                    item_type=_resolve_relation_item_type(rel_a, schema),
                    item_id=rel_a,
                    message=(
                        f"Relation '{rel_a}' cannot be declared disjoint with itself."
                    ),
                )
            )

    # 10. Validation policies: unknown rule IDs or duplicates
    seen_rules: set[str] = set()
    for policy in schema.validation_policies:
        if policy.rule_id not in KNOWN_VALIDATION_RULE_IDS:
            diagnostics.append(
                SchemaDiagnostic(
                    code="UNKNOWN_VALIDATION_POLICY",
                    severity="error",
                    item_type="global",
                    item_id=policy.rule_id,
                    message=(
                        f"Validation policy '{policy.rule_id}' is not a recognized "
                        "built-in validation rule."
                    ),
                )
            )
        if policy.rule_id in seen_rules:
            diagnostics.append(
                SchemaDiagnostic(
                    code="DUPLICATE_VALIDATION_POLICY",
                    severity="error",
                    item_type="global",
                    item_id=policy.rule_id,
                    message=(
                        f"Duplicate validation policy configured for rule "
                        f"'{policy.rule_id}'."
                    ),
                )
            )
        seen_rules.add(policy.rule_id)

    return diagnostics


__all__ = [
    "SchemaDiagnostic",
    "SchemaDiagnosticItemType",
    "validate_schema",
]
