"""Content-addressed schema fingerprinting, immutable revisions, and structural diffs."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.schema import SchemaConfig


def compute_schema_fingerprint(schema: SchemaConfig) -> str:
    """Compute the deterministic SHA-256 fingerprint of a ``SchemaConfig``.

    Parameters
    ----------
    schema : SchemaConfig
        Ontology schema configuration to fingerprint.

    Returns
    -------
    str
        64-character lowercase hexadecimal SHA-256 digest.
    """
    return stable_fingerprint(schema.model_dump(mode="json"))


def compute_revision_id(schema: SchemaConfig) -> str:
    """Compute the short 12-character content-addressed revision ID for ``schema``.

    Parameters
    ----------
    schema : SchemaConfig
        Ontology schema configuration to hash.

    Returns
    -------
    str
        12-character hexadecimal prefix of :func:`compute_schema_fingerprint`.
    """
    return compute_schema_fingerprint(schema)[:12]


class SchemaRevision(BaseModel):
    """Immutable content-addressed snapshot of an ontology schema revision.

    Parameters
    ----------
    revision_id : str, optional
        Deterministic 12-character content hash (auto-derived from
        ``schema_config`` if omitted; validated against ``schema_config``
        when explicitly supplied).
    parent_revision_id : str or None, optional
        Preceding revision identifier in the ontology DAG.
    schema_name : str, default 'default'
        Named ontology stream (e.g. ``'default'``, ``'scierc'``).
    created_at : str, optional
        UTC ISO 8601 creation timestamp.
    message : str, default ''
        Concise human or system commit summary.
    source : Literal['studio', 'cli', 'sdk', 'reset'], default 'studio'
        Origin of the schema revision.
    schema_config : SchemaConfig
        Full immutable ontology snapshot.
    """

    model_config = ConfigDict(frozen=True)

    revision_id: str = ""
    parent_revision_id: str | None = None
    schema_name: str = "default"
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    message: str = ""
    source: Literal["studio", "cli", "sdk", "reset"] = "studio"
    schema_config: SchemaConfig

    @model_validator(mode="after")
    def _validate_and_freeze(self) -> SchemaRevision:
        """Isolate ``schema_config`` and verify content-addressed ``revision_id``."""
        snapshot = self.schema_config.model_copy(deep=True)
        object.__setattr__(self, "schema_config", snapshot)
        expected_id = compute_revision_id(snapshot)
        if not self.revision_id:
            object.__setattr__(self, "revision_id", expected_id)
        elif self.revision_id != expected_id:
            raise ValueError(
                f"SchemaRevision.revision_id {self.revision_id!r} does not match "
                f"content-addressed schema hash {expected_id!r}."
            )
        return self

    def __getattribute__(self, name: str) -> Any:
        """Return a defensive deep copy when accessing ``schema_config``."""
        value = super().__getattribute__(name)
        if name == "schema_config" and isinstance(value, SchemaConfig):
            return value.model_copy(deep=True)
        return value


class SchemaFieldDiff(BaseModel):
    """Single item-level or schema-level structural difference between revisions.

    Parameters
    ----------
    field : str
        ``SchemaConfig`` field name where the change occurred.
    item_type : str
        Ontology item category (``'node'``, ``'relation'``, ``'component'``,
        ``'arg_relation'``, ``'alias'``, or ``'schema'``).
    item_id : str
        Identifier of the affected ontology item or scalar field.
    change_type : Literal['added', 'removed', 'modified']
        Nature of the structural change.
    before : Any, optional
        Value prior to the revision (``None`` when added).
    after : Any, optional
        Value after the revision (``None`` when removed).
    """

    model_config = ConfigDict(frozen=True)

    field: str
    item_type: str
    item_id: str
    change_type: Literal["added", "removed", "modified"]
    before: Any = None
    after: Any = None


def _resolve_relation_item_type(
    rel_id: str, before: SchemaConfig, after: SchemaConfig
) -> str:
    """Classify a relation identifier as ``'arg_relation'`` or ``'relation'``."""
    if (
        rel_id in before.argument_relation_types
        or rel_id in after.argument_relation_types
        or rel_id in before.argument_relation_definitions
        or rel_id in after.argument_relation_definitions
    ):
        return "arg_relation"
    return "relation"


def _diff_sequence_fields(
    diffs: list[SchemaFieldDiff],
    descriptors: tuple[tuple[str, str, list[str], list[str]], ...],
) -> None:
    """Append added/removed/reordered diffs for ordered list fields."""
    for field_name, item_type, before_items, after_items in descriptors:
        before_set = set(before_items)
        after_set = set(after_items)
        emitted = False
        for item in after_items:
            if item not in before_set:
                diffs.append(
                    SchemaFieldDiff(
                        field=field_name,
                        item_type=item_type,
                        item_id=item,
                        change_type="added",
                        before=None,
                        after=item,
                    )
                )
                emitted = True
        for item in before_items:
            if item not in after_set:
                diffs.append(
                    SchemaFieldDiff(
                        field=field_name,
                        item_type=item_type,
                        item_id=item,
                        change_type="removed",
                        before=item,
                        after=None,
                    )
                )
                emitted = True
        if not emitted and before_items != after_items:
            diffs.append(
                SchemaFieldDiff(
                    field=field_name,
                    item_type=item_type,
                    item_id=field_name,
                    change_type="modified",
                    before=list(before_items),
                    after=list(after_items),
                )
            )


def _diff_dict_fields(
    diffs: list[SchemaFieldDiff],
    before: SchemaConfig,
    after: SchemaConfig,
    descriptors: tuple[tuple[str, str | None, dict[str, Any], dict[str, Any]], ...],
) -> None:
    """Append added/removed/modified diffs for dictionary fields."""
    for field_name, fixed_item_type, before_map, after_map in descriptors:
        for key in sorted(set(before_map) | set(after_map)):
            in_before = key in before_map
            in_after = key in after_map
            resolved_type = fixed_item_type or _resolve_relation_item_type(
                key, before, after
            )
            if not in_before and in_after:
                diffs.append(
                    SchemaFieldDiff(
                        field=field_name,
                        item_type=resolved_type,
                        item_id=key,
                        change_type="added",
                        before=None,
                        after=after_map[key],
                    )
                )
            elif in_before and not in_after:
                diffs.append(
                    SchemaFieldDiff(
                        field=field_name,
                        item_type=resolved_type,
                        item_id=key,
                        change_type="removed",
                        before=before_map[key],
                        after=None,
                    )
                )
            elif before_map[key] != after_map[key]:
                diffs.append(
                    SchemaFieldDiff(
                        field=field_name,
                        item_type=resolved_type,
                        item_id=key,
                        change_type="modified",
                        before=before_map[key],
                        after=after_map[key],
                    )
                )


def _diff_model_dict_fields(
    diffs: list[SchemaFieldDiff],
    before: SchemaConfig,
    after: SchemaConfig,
    descriptors: tuple[
        tuple[str, str | None, dict[str, BaseModel], dict[str, BaseModel]], ...
    ],
) -> None:
    """Append added/removed/modified diffs for dictionaries of Pydantic models."""
    for field_name, fixed_item_type, before_map, after_map in descriptors:
        for key in sorted(set(before_map) | set(after_map)):
            in_before = key in before_map
            in_after = key in after_map
            resolved_type = fixed_item_type or _resolve_relation_item_type(
                key, before, after
            )
            before_val = before_map[key].model_dump(mode="json") if in_before else None
            after_val = after_map[key].model_dump(mode="json") if in_after else None
            if not in_before and in_after:
                diffs.append(
                    SchemaFieldDiff(
                        field=field_name,
                        item_type=resolved_type,
                        item_id=key,
                        change_type="added",
                        before=None,
                        after=after_val,
                    )
                )
            elif in_before and not in_after:
                diffs.append(
                    SchemaFieldDiff(
                        field=field_name,
                        item_type=resolved_type,
                        item_id=key,
                        change_type="removed",
                        before=before_val,
                        after=None,
                    )
                )
            elif before_val != after_val:
                diffs.append(
                    SchemaFieldDiff(
                        field=field_name,
                        item_type=resolved_type,
                        item_id=key,
                        change_type="modified",
                        before=before_val,
                        after=after_val,
                    )
                )


def _diff_set_fields(
    diffs: list[SchemaFieldDiff],
    before: SchemaConfig,
    after: SchemaConfig,
    descriptors: tuple[tuple[str, frozenset[str], frozenset[str]], ...],
) -> None:
    """Append added/removed diffs for frozenset relation fields."""
    for field_name, before_rel_set, after_rel_set in descriptors:
        for rel in sorted(after_rel_set - before_rel_set):
            diffs.append(
                SchemaFieldDiff(
                    field=field_name,
                    item_type=_resolve_relation_item_type(rel, before, after),
                    item_id=rel,
                    change_type="added",
                    before=False,
                    after=True,
                )
            )
        for rel in sorted(before_rel_set - after_rel_set):
            diffs.append(
                SchemaFieldDiff(
                    field=field_name,
                    item_type=_resolve_relation_item_type(rel, before, after),
                    item_id=rel,
                    change_type="removed",
                    before=True,
                    after=False,
                )
            )


def _diff_disjoint_relations(
    diffs: list[SchemaFieldDiff],
    before: SchemaConfig,
    after: SchemaConfig,
) -> None:
    """Append structural diffs for ``disjoint_relations`` pairs."""
    before_pairs = list(before.disjoint_relations)
    after_pairs = list(after.disjoint_relations)
    before_set = set(before_pairs)
    after_set = set(after_pairs)
    emitted = False

    for pair in after_pairs:
        if pair not in before_set:
            diffs.append(
                SchemaFieldDiff(
                    field="disjoint_relations",
                    item_type=_resolve_relation_item_type(pair[0], before, after),
                    item_id=f"{pair[0]}|{pair[1]}",
                    change_type="added",
                    before=None,
                    after=list(pair),
                )
            )
            emitted = True
    for pair in before_pairs:
        if pair not in after_set:
            diffs.append(
                SchemaFieldDiff(
                    field="disjoint_relations",
                    item_type=_resolve_relation_item_type(pair[0], before, after),
                    item_id=f"{pair[0]}|{pair[1]}",
                    change_type="removed",
                    before=list(pair),
                    after=None,
                )
            )
            emitted = True
    if not emitted and before_pairs != after_pairs:
        diffs.append(
            SchemaFieldDiff(
                field="disjoint_relations",
                item_type="schema",
                item_id="disjoint_relations",
                change_type="modified",
                before=[list(p) for p in before_pairs],
                after=[list(p) for p in after_pairs],
            )
        )


def _diff_validation_policies(
    diffs: list[SchemaFieldDiff],
    before: SchemaConfig,
    after: SchemaConfig,
) -> None:
    """Append structural diffs for ``validation_policies``."""
    before_dump = [p.model_dump(mode="json") for p in before.validation_policies]
    after_dump = [p.model_dump(mode="json") for p in after.validation_policies]
    if before_dump == after_dump:
        return

    before_by_id: dict[str, list[dict[str, Any]]] = {}
    after_by_id: dict[str, list[dict[str, Any]]] = {}
    for entry in before_dump:
        before_by_id.setdefault(str(entry["rule_id"]), []).append(entry)
    for entry in after_dump:
        after_by_id.setdefault(str(entry["rule_id"]), []).append(entry)

    emitted = False
    for rule_id in sorted(set(before_by_id) | set(after_by_id)):
        b_list = before_by_id.get(rule_id)
        a_list = after_by_id.get(rule_id)
        if b_list is None and a_list is not None:
            diffs.append(
                SchemaFieldDiff(
                    field="validation_policies",
                    item_type="schema",
                    item_id=rule_id,
                    change_type="added",
                    before=None,
                    after=a_list[0] if len(a_list) == 1 else a_list,
                )
            )
            emitted = True
        elif b_list is not None and a_list is None:
            diffs.append(
                SchemaFieldDiff(
                    field="validation_policies",
                    item_type="schema",
                    item_id=rule_id,
                    change_type="removed",
                    before=b_list[0] if len(b_list) == 1 else b_list,
                    after=None,
                )
            )
            emitted = True
        elif b_list != a_list:
            diffs.append(
                SchemaFieldDiff(
                    field="validation_policies",
                    item_type="schema",
                    item_id=rule_id,
                    change_type="modified",
                    before=b_list[0] if b_list and len(b_list) == 1 else b_list,
                    after=a_list[0] if a_list and len(a_list) == 1 else a_list,
                )
            )
            emitted = True

    if not emitted:
        diffs.append(
            SchemaFieldDiff(
                field="validation_policies",
                item_type="schema",
                item_id="validation_policies",
                change_type="modified",
                before=before_dump,
                after=after_dump,
            )
        )


def diff_schema_revisions(
    before: SchemaConfig, after: SchemaConfig
) -> list[SchemaFieldDiff]:
    """Compute deterministic structural diffs between two ``SchemaConfig`` snapshots.

    Parameters
    ----------
    before : SchemaConfig
        Baseline schema snapshot.
    after : SchemaConfig
        Target schema snapshot.

    Returns
    -------
    list of SchemaFieldDiff
        Ordered list of structural differences between ``before`` and ``after``.
    """
    diffs: list[SchemaFieldDiff] = []

    if before.version != after.version:
        diffs.append(
            SchemaFieldDiff(
                field="version",
                item_type="schema",
                item_id="version",
                change_type="modified",
                before=before.version,
                after=after.version,
            )
        )

    list_descriptors: tuple[tuple[str, str, list[str], list[str]], ...] = (
        ("node_types", "node", before.node_types, after.node_types),
        ("relation_types", "relation", before.relation_types, after.relation_types),
        ("component_types", "component", before.component_types, after.component_types),
        (
            "argument_relation_types",
            "arg_relation",
            before.argument_relation_types,
            after.argument_relation_types,
        ),
        ("scope_types", "schema", before.scope_types, after.scope_types),
        (
            "epistemic_statuses",
            "schema",
            before.epistemic_statuses,
            after.epistemic_statuses,
        ),
    )
    _diff_sequence_fields(diffs, list_descriptors)

    dict_descriptors: tuple[
        tuple[str, str | None, dict[str, Any], dict[str, Any]], ...
    ] = (
        (
            "node_definitions",
            "node",
            before.node_definitions,
            after.node_definitions,
        ),
        (
            "relation_definitions",
            "relation",
            before.relation_definitions,
            after.relation_definitions,
        ),
        (
            "component_definitions",
            "component",
            before.component_definitions,
            after.component_definitions,
        ),
        (
            "argument_relation_definitions",
            "arg_relation",
            before.argument_relation_definitions,
            after.argument_relation_definitions,
        ),
        (
            "relation_polarities",
            None,
            before.relation_polarities,
            after.relation_polarities,
        ),
        (
            "component_partitions",
            "component",
            before.component_partitions,
            after.component_partitions,
        ),
        (
            "component_partition_aliases",
            "component",
            before.component_partition_aliases,
            after.component_partition_aliases,
        ),
        (
            "inverse_relations",
            None,
            before.inverse_relations,
            after.inverse_relations,
        ),
    )
    _diff_dict_fields(diffs, before, after, dict_descriptors)

    set_descriptors: tuple[tuple[str, frozenset[str], frozenset[str]], ...] = (
        (
            "symmetric_relations",
            before.symmetric_relations,
            after.symmetric_relations,
        ),
        (
            "functional_relations",
            before.functional_relations,
            after.functional_relations,
        ),
    )
    _diff_set_fields(diffs, before, after, set_descriptors)

    before_aliases: dict[str, BaseModel] = dict(before.predicate_aliases)
    after_aliases: dict[str, BaseModel] = dict(after.predicate_aliases)
    before_constraints: dict[str, BaseModel] = dict(before.domain_range_constraints)
    after_constraints: dict[str, BaseModel] = dict(after.domain_range_constraints)
    model_dict_descriptors: tuple[
        tuple[str, str | None, dict[str, BaseModel], dict[str, BaseModel]], ...
    ] = (
        ("predicate_aliases", "alias", before_aliases, after_aliases),
        (
            "domain_range_constraints",
            None,
            before_constraints,
            after_constraints,
        ),
    )
    _diff_model_dict_fields(diffs, before, after, model_dict_descriptors)

    _diff_disjoint_relations(diffs, before, after)
    _diff_validation_policies(diffs, before, after)

    return diffs


__all__ = [
    "SchemaFieldDiff",
    "SchemaRevision",
    "compute_revision_id",
    "compute_schema_fingerprint",
    "diff_schema_revisions",
]
