"""Store-agnostic, schema-driven graph validation and structural constraints.

Evaluates declarative ontology constraints from :class:`SchemaConfig` against
a unified, layer-separated graph snapshot constructed from public
:class:`EpistemicStateView`, :class:`TheoryNet`, or :class:`GraphReader` ports
(including :class:`InMemoryGraphStore` and Neo4j stores).
"""

from __future__ import annotations

import logging
from collections import defaultdict, deque
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from episteme_contracts.domain import TheoryNet
from episteme_contracts.events import ValidationViolationDetected
from episteme_contracts.protocols.query import GraphReader
from episteme_contracts.schema import (
    DEFAULT_SCHEMA,
    DiagnosticSeverity,
    IntensionalMode,
    IntensionalModeLiteral,
    SchemaConfig,
    SchemaConstraintScope,
)
from episteme_contracts.schema_revisions import compute_schema_fingerprint

from episteme_pipeline.artifacts.execution import EpistemicStateView
from episteme_pipeline.events.context import get_event_emitter

logger = logging.getLogger(__name__)

_DEFAULT_RULE_SEVERITY: dict[str, DiagnosticSeverity] = {
    "direct_disjointness": "error",
    "transitive_disjointness": "warning",
    "type_constraints": "error",
    "functional_cardinality": "error",
    "inverse_symmetry": "warning",
    "domain_range_conformance": "error",
}

_RULE_ITEM_TYPE: dict[str, SchemaConstraintScope] = {
    "direct_disjointness": "arg_relation",
    "transitive_disjointness": "arg_relation",
    "type_constraints": "component",
    "functional_cardinality": "relation",
    "inverse_symmetry": "relation",
    "domain_range_conformance": "relation",
}


def _normalize_relation_token(value: str) -> str:
    """Normalize a relation predicate consistently with ``SchemaConfig``."""
    return value.strip().upper()


@dataclass(frozen=True, slots=True)
class _L2NodeRecord:
    node_id: str
    label: str


@dataclass(frozen=True, slots=True)
class _L2EdgeRecord:
    source_id: str
    target_id: str
    relation_type: str


@dataclass(frozen=True, slots=True)
class _L3NodeRecord:
    node_id: str
    component_type: str
    intensional_mode: IntensionalModeLiteral


@dataclass(frozen=True, slots=True)
class _L3EdgeRecord:
    source_id: str
    target_id: str
    relation_type: str


@dataclass(frozen=True, slots=True)
class _GraphSnapshot:
    """Layer-separated L2/L3 graph snapshot used as the single validation input."""

    l2_nodes: dict[str, _L2NodeRecord]
    l2_edges: list[_L2EdgeRecord]
    l3_nodes: dict[str, _L3NodeRecord]
    l3_edges: list[_L3EdgeRecord]


class GraphValidator:
    """Evaluates declarative ``SchemaConfig`` constraints across graph backends.

    Parameters
    ----------
    schema : SchemaConfig or None, optional
        Active ontology schema configuration. Defaults to :data:`DEFAULT_SCHEMA`.
    graph_reader : GraphReader or None, optional
        Optional read-only graph port for async validation against live stores
        (e.g. ``InMemoryGraphStore`` or ``Neo4jGraphStore``).
    """

    def __init__(
        self,
        schema: SchemaConfig | None = None,
        *,
        graph_reader: GraphReader | None = None,
    ) -> None:
        self.schema: SchemaConfig = schema if schema is not None else DEFAULT_SCHEMA
        self.graph_reader: GraphReader | None = graph_reader
        self.schema_fingerprint: str = compute_schema_fingerprint(self.schema)

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic fingerprint payload for component discovery.

        Returns
        -------
        dict of str to Any
            JSON-serializable representation of validator configuration.
        """
        return {
            "class": self.__class__.__name__,
            "schema_fingerprint": self.schema_fingerprint,
        }

    def _is_rule_enabled(self, rule_id: str) -> bool:
        """Return whether ``rule_id`` is enabled under ``self.schema.validation_policies``."""
        policy = self.schema.get_validation_policy(rule_id)
        if policy is None:
            return True
        return policy.enabled

    def _rule_severity(self, rule_id: str) -> DiagnosticSeverity:
        """Return configured severity for ``rule_id``."""
        policy = self.schema.get_validation_policy(rule_id)
        if policy is not None:
            return policy.severity
        return _DEFAULT_RULE_SEVERITY.get(rule_id, "error")

    def _make_violation(
        self,
        *,
        rule_name: str,
        source_id: str,
        target_id: str,
        description: str,
        item_type: SchemaConstraintScope | None = None,
    ) -> ValidationViolationDetected:
        """Build a ``ValidationViolationDetected`` event bound to this schema."""
        return ValidationViolationDetected(
            rule_name=rule_name,
            source_id=source_id,
            target_id=target_id,
            description=description,
            severity=self._rule_severity(rule_name),
            item_type=item_type or _RULE_ITEM_TYPE.get(rule_name, "global"),
            schema_fingerprint=self.schema_fingerprint,
        )

    @staticmethod
    def _snapshot_from_theory_net(net: TheoryNet) -> _GraphSnapshot:
        """Build a layer-separated snapshot from an L3 ``TheoryNet``."""
        l3_nodes = {
            atom.id: _L3NodeRecord(
                node_id=atom.id,
                component_type=atom.component_type,
                intensional_mode=IntensionalMode.normalize_literal(
                    atom.intensional_mode
                ),
            )
            for atom in net.atoms
        }
        l3_edges = [
            _L3EdgeRecord(
                source_id=rel.source_id,
                target_id=rel.target_id,
                relation_type=rel.relation_type,
            )
            for rel in net.relations
        ]
        return _GraphSnapshot(
            l2_nodes={},
            l2_edges=[],
            l3_nodes=l3_nodes,
            l3_edges=l3_edges,
        )

    @staticmethod
    def _snapshot_from_state_view(view: EpistemicStateView) -> _GraphSnapshot:
        """Build a layer-separated snapshot from an ``EpistemicStateView``."""
        l2_nodes = {
            ent.id: _L2NodeRecord(node_id=ent.id, label=ent.label)
            for ent in view.entities
        }
        l2_edges = [
            _L2EdgeRecord(
                source_id=triple.subject_id,
                target_id=triple.object_id,
                relation_type=triple.predicate,
            )
            for triple in (*view.local_triples, *view.global_triples)
        ]
        atoms, relations = view.resolved_l3_graph()
        l3_nodes = {
            atom.id: _L3NodeRecord(
                node_id=atom.id,
                component_type=atom.component_type,
                intensional_mode=IntensionalMode.normalize_literal(
                    atom.intensional_mode
                ),
            )
            for atom in atoms
        }
        l3_edges = [
            _L3EdgeRecord(
                source_id=rel.source_id,
                target_id=rel.target_id,
                relation_type=rel.relation_type,
            )
            for rel in relations
        ]
        return _GraphSnapshot(
            l2_nodes=l2_nodes,
            l2_edges=l2_edges,
            l3_nodes=l3_nodes,
            l3_edges=l3_edges,
        )

    @staticmethod
    async def _snapshot_from_graph_reader(reader: GraphReader) -> _GraphSnapshot:
        """Load a layer-separated snapshot via the public ``GraphReader`` port."""
        entities = await reader.get_entities()
        triples = await reader.get_all_entity_triples()
        atoms = await reader.get_theory_atoms()
        relations = await reader.get_all_theory_relations()
        return _GraphSnapshot(
            l2_nodes={
                ent.id: _L2NodeRecord(node_id=ent.id, label=ent.label)
                for ent in entities
            },
            l2_edges=[
                _L2EdgeRecord(
                    source_id=triple.subject_id,
                    target_id=triple.object_id,
                    relation_type=triple.predicate,
                )
                for triple in triples
            ],
            l3_nodes={
                atom.id: _L3NodeRecord(
                    node_id=atom.id,
                    component_type=atom.component_type,
                    intensional_mode=IntensionalMode.normalize_literal(
                        atom.intensional_mode
                    ),
                )
                for atom in atoms
            },
            l3_edges=[
                _L3EdgeRecord(
                    source_id=rel.source_id,
                    target_id=rel.target_id,
                    relation_type=rel.relation_type,
                )
                for rel in relations
            ],
        )

    def _is_asserted_l3_pair(
        self, l3_nodes: dict[str, _L3NodeRecord], source_id: str, target_id: str
    ) -> bool:
        """Return whether both L3 endpoints belong to the author's ``asserted`` scope."""
        src_node = l3_nodes.get(source_id)
        tgt_node = l3_nodes.get(target_id)
        src_mode = src_node.intensional_mode if src_node is not None else "asserted"
        tgt_mode = tgt_node.intensional_mode if tgt_node is not None else "asserted"
        return src_mode == "asserted" and tgt_mode == "asserted"

    def _evaluate_direct_disjointness_layer(
        self,
        *,
        edges: Sequence[_L2EdgeRecord | _L3EdgeRecord],
        item_type: Literal["relation", "arg_relation"],
        pos_relations: set[str],
        neg_relations: set[str],
        disjoint_pairs: list[tuple[str, str, str, str]],
        l3_nodes: dict[str, _L3NodeRecord] | None = None,
    ) -> list[ValidationViolationDetected]:
        """Evaluate direct polarity & disjointness violations within one layer."""
        violations: list[ValidationViolationDetected] = []
        pair_edges: dict[tuple[str, str], list[_L2EdgeRecord | _L3EdgeRecord]] = (
            defaultdict(list)
        )
        for edge in edges:
            if l3_nodes is not None and not self._is_asserted_l3_pair(
                l3_nodes, edge.source_id, edge.target_id
            ):
                continue
            pair_edges[(edge.source_id, edge.target_id)].append(edge)

        for (src, tgt), edge_group in pair_edges.items():
            pos_found = [
                e
                for e in edge_group
                if _normalize_relation_token(e.relation_type) in pos_relations
            ]
            neg_found = [
                e
                for e in edge_group
                if _normalize_relation_token(e.relation_type) in neg_relations
            ]
            reported_pairs: set[frozenset[str]] = set()
            if pos_found and neg_found:
                violations.append(
                    self._make_violation(
                        rule_name="direct_disjointness",
                        source_id=src,
                        target_id=tgt,
                        description=(
                            f"Entity '{src}' simultaneously supports "
                            f"({pos_found[0].relation_type}) and attacks "
                            f"({neg_found[0].relation_type}) '{tgt}'."
                        ),
                        item_type=item_type,
                    )
                )
                for p_edge in pos_found:
                    for n_edge in neg_found:
                        reported_pairs.add(
                            frozenset(
                                {
                                    _normalize_relation_token(p_edge.relation_type),
                                    _normalize_relation_token(n_edge.relation_type),
                                }
                            )
                        )

            rel_types_upper = {
                _normalize_relation_token(e.relation_type) for e in edge_group
            }
            for raw_a, raw_b, norm_a, norm_b in disjoint_pairs:
                if norm_a in rel_types_upper and norm_b in rel_types_upper:
                    pair_key = frozenset({norm_a, norm_b})
                    if pair_key in reported_pairs:
                        continue
                    reported_pairs.add(pair_key)
                    violations.append(
                        self._make_violation(
                            rule_name="direct_disjointness",
                            source_id=src,
                            target_id=tgt,
                            description=(
                                f"Entity '{src}' violates declared disjoint "
                                f"relations ({raw_a}, {raw_b}) toward '{tgt}'."
                            ),
                            item_type=item_type,
                        )
                    )
        return violations

    def _evaluate_transitive_disjointness_layer(
        self,
        *,
        edges: Sequence[_L2EdgeRecord | _L3EdgeRecord],
        item_type: Literal["relation", "arg_relation"],
        pos_relations: set[str],
        neg_relations: set[str],
        l3_nodes: dict[str, _L3NodeRecord] | None = None,
    ) -> list[ValidationViolationDetected]:
        """Evaluate transitive support-vs-attack contradictions within one layer."""
        violations: list[ValidationViolationDetected] = []
        pos_adj: dict[str, set[str]] = defaultdict(set)
        scoped_edges: list[_L2EdgeRecord | _L3EdgeRecord] = []

        for edge in edges:
            if l3_nodes is not None and not self._is_asserted_l3_pair(
                l3_nodes, edge.source_id, edge.target_id
            ):
                continue
            scoped_edges.append(edge)
            if _normalize_relation_token(edge.relation_type) in pos_relations:
                pos_adj[edge.source_id].add(edge.target_id)

        for edge in scoped_edges:
            if _normalize_relation_token(edge.relation_type) not in neg_relations:
                continue
            depth = self._shortest_support_depth(
                pos_adj, edge.source_id, edge.target_id, min_depth=2, max_depth=4
            )
            if depth is not None:
                violations.append(
                    self._make_violation(
                        rule_name="transitive_disjointness",
                        source_id=edge.source_id,
                        target_id=edge.target_id,
                        description=(
                            f"Transitive support path of length {depth} from "
                            f"'{edge.source_id}' to '{edge.target_id}' conflicts "
                            f"with attack relation '{edge.relation_type}'."
                        ),
                        item_type=item_type,
                    )
                )
        return violations

    def _evaluate_functional_cardinality_layer(
        self,
        *,
        edges: Sequence[_L2EdgeRecord | _L3EdgeRecord],
        item_type: Literal["relation", "arg_relation"],
    ) -> list[ValidationViolationDetected]:
        """Evaluate functional relation cardinality constraints within one layer."""
        violations: list[ValidationViolationDetected] = []
        outgoing_by_rel: dict[tuple[str, str], set[str]] = defaultdict(set)
        display_rel: dict[str, str] = {}
        for edge in edges:
            rel_norm = _normalize_relation_token(edge.relation_type)
            display_rel.setdefault(rel_norm, edge.relation_type)
            outgoing_by_rel[(edge.source_id, rel_norm)].add(edge.target_id)

        for (src, rel_norm), targets in outgoing_by_rel.items():
            if self.schema.is_functional_relation(rel_norm) and len(targets) > 1:
                sorted_targets = sorted(targets)
                rel_label = display_rel.get(rel_norm, rel_norm)
                violations.append(
                    self._make_violation(
                        rule_name="functional_cardinality",
                        source_id=src,
                        target_id=", ".join(sorted_targets),
                        description=(
                            f"Functional relation '{rel_label}' from '{src}' has "
                            f"{len(targets)} distinct targets ({', '.join(sorted_targets)})."
                        ),
                        item_type=item_type,
                    )
                )
        return violations

    def _evaluate_inverse_symmetry_layer(
        self,
        *,
        edges: Sequence[_L2EdgeRecord | _L3EdgeRecord],
        item_type: Literal["relation", "arg_relation"],
        all_declared_upper: set[str],
    ) -> list[ValidationViolationDetected]:
        """Evaluate reciprocal symmetric and inverse edges within one layer."""
        violations: list[ValidationViolationDetected] = []
        edge_set = {
            (e.source_id, _normalize_relation_token(e.relation_type), e.target_id)
            for e in edges
        }
        for edge in edges:
            if edge.source_id == edge.target_id:
                continue
            rel_norm = _normalize_relation_token(edge.relation_type)
            if self.schema.is_symmetric_relation(rel_norm):
                if (edge.target_id, rel_norm, edge.source_id) not in edge_set:
                    violations.append(
                        self._make_violation(
                            rule_name="inverse_symmetry",
                            source_id=edge.source_id,
                            target_id=edge.target_id,
                            description=(
                                f"Symmetric relation '{edge.relation_type}' "
                                f"from '{edge.source_id}' to '{edge.target_id}' "
                                "is missing its reciprocal edge."
                            ),
                            item_type=item_type,
                        )
                    )
            else:
                inv = self.schema.get_inverse_relation(rel_norm)
                if inv is not None:
                    inv_norm = _normalize_relation_token(inv)
                    if (
                        inv_norm in all_declared_upper
                        and (edge.target_id, inv_norm, edge.source_id) not in edge_set
                    ):
                        violations.append(
                            self._make_violation(
                                rule_name="inverse_symmetry",
                                source_id=edge.source_id,
                                target_id=edge.target_id,
                                description=(
                                    f"Relation '{edge.relation_type}' from "
                                    f"'{edge.source_id}' to '{edge.target_id}' is "
                                    f"missing its inverse '{inv}'."
                                ),
                                item_type=item_type,
                            )
                        )
        return violations

    def _evaluate_domain_range_layer(
        self,
        *,
        edges: Sequence[_L2EdgeRecord | _L3EdgeRecord],
        node_types_by_id: dict[str, str],
        item_type: Literal["relation", "arg_relation"],
        constraints_by_upper: dict[str, Any],
    ) -> list[ValidationViolationDetected]:
        """Evaluate domain and range class constraints within one layer."""
        violations: list[ValidationViolationDetected] = []
        for edge in edges:
            constraint = constraints_by_upper.get(
                _normalize_relation_token(edge.relation_type)
            )
            if constraint is None:
                continue
            src_type = node_types_by_id.get(edge.source_id)
            tgt_type = node_types_by_id.get(edge.target_id)
            if (
                constraint.source_types
                and src_type is not None
                and src_type not in constraint.source_types
            ):
                violations.append(
                    self._make_violation(
                        rule_name="domain_range_conformance",
                        source_id=edge.source_id,
                        target_id=edge.target_id,
                        description=(
                            f"Relation '{edge.relation_type}' source "
                            f"'{edge.source_id}' has type '{src_type}', "
                            f"expected one of {constraint.source_types}."
                        ),
                        item_type=item_type,
                    )
                )
            if (
                constraint.target_types
                and tgt_type is not None
                and tgt_type not in constraint.target_types
            ):
                violations.append(
                    self._make_violation(
                        rule_name="domain_range_conformance",
                        source_id=edge.source_id,
                        target_id=edge.target_id,
                        description=(
                            f"Relation '{edge.relation_type}' target "
                            f"'{edge.target_id}' has type '{tgt_type}', "
                            f"expected one of {constraint.target_types}."
                        ),
                        item_type=item_type,
                    )
                )
        return violations

    def _evaluate_snapshot(
        self,
        snapshot: _GraphSnapshot,
        *,
        emit_events: bool = True,
    ) -> list[ValidationViolationDetected]:
        """Evaluate all enabled ``SchemaConfig`` rules over a normalized snapshot."""
        violations: list[ValidationViolationDetected] = []

        pos_relations = {
            _normalize_relation_token(r)
            for r in self.schema.get_relations_with_polarity(1)
        }
        neg_relations = {
            _normalize_relation_token(r)
            for r in self.schema.get_relations_with_polarity(-1)
        }
        valid_node_types = set(self.schema.node_types)
        valid_component_types = set(self.schema.component_types)
        declared_l2_upper = {
            _normalize_relation_token(r) for r in self.schema.relation_types
        }
        declared_l3_upper = {
            _normalize_relation_token(r) for r in self.schema.argument_relation_types
        }
        declared_aliases_upper = {
            _normalize_relation_token(a) for a in self.schema.predicate_aliases
        }
        all_declared_upper = declared_l2_upper | declared_l3_upper
        disjoint_pairs = [
            (
                raw_a,
                raw_b,
                _normalize_relation_token(raw_a),
                _normalize_relation_token(raw_b),
            )
            for raw_a, raw_b in self.schema.disjoint_relations
        ]
        constraints_by_upper = {
            _normalize_relation_token(k): v
            for k, v in self.schema.domain_range_constraints.items()
        }

        # 1. Direct disjointness (per layer, IntensionalMode-scoped on L3)
        if self._is_rule_enabled("direct_disjointness"):
            violations.extend(
                self._evaluate_direct_disjointness_layer(
                    edges=snapshot.l2_edges,
                    item_type="relation",
                    pos_relations=pos_relations,
                    neg_relations=neg_relations,
                    disjoint_pairs=disjoint_pairs,
                )
            )
            violations.extend(
                self._evaluate_direct_disjointness_layer(
                    edges=snapshot.l3_edges,
                    item_type="arg_relation",
                    pos_relations=pos_relations,
                    neg_relations=neg_relations,
                    disjoint_pairs=disjoint_pairs,
                    l3_nodes=snapshot.l3_nodes,
                )
            )

        # 2. Transitive disjointness (per layer, IntensionalMode-scoped on L3)
        if self._is_rule_enabled("transitive_disjointness"):
            violations.extend(
                self._evaluate_transitive_disjointness_layer(
                    edges=snapshot.l2_edges,
                    item_type="relation",
                    pos_relations=pos_relations,
                    neg_relations=neg_relations,
                )
            )
            violations.extend(
                self._evaluate_transitive_disjointness_layer(
                    edges=snapshot.l3_edges,
                    item_type="arg_relation",
                    pos_relations=pos_relations,
                    neg_relations=neg_relations,
                    l3_nodes=snapshot.l3_nodes,
                )
            )

        # 3. Type constraints (L2 node labels, L3 component_type, L2/L3 relations)
        if self._is_rule_enabled("type_constraints"):
            for l2_node in snapshot.l2_nodes.values():
                if l2_node.label not in valid_node_types:
                    violations.append(
                        self._make_violation(
                            rule_name="type_constraints",
                            source_id=l2_node.node_id,
                            target_id=l2_node.node_id,
                            description=(
                                f"L2Entity '{l2_node.node_id}' has invalid "
                                f"label '{l2_node.label}'."
                            ),
                            item_type="node",
                        )
                    )
            for l3_node in snapshot.l3_nodes.values():
                if l3_node.component_type not in valid_component_types:
                    violations.append(
                        self._make_violation(
                            rule_name="type_constraints",
                            source_id=l3_node.node_id,
                            target_id=l3_node.node_id,
                            description=(
                                f"TheoryAtom '{l3_node.node_id}' has invalid "
                                f"component_type '{l3_node.component_type}'."
                            ),
                            item_type="component",
                        )
                    )
            valid_l2_preds = declared_l2_upper | declared_aliases_upper
            for l2_edge in snapshot.l2_edges:
                if (
                    _normalize_relation_token(l2_edge.relation_type)
                    not in valid_l2_preds
                ):
                    violations.append(
                        self._make_violation(
                            rule_name="type_constraints",
                            source_id=l2_edge.source_id,
                            target_id=l2_edge.target_id,
                            description=(
                                f"L2Triple predicate '{l2_edge.relation_type}' "
                                f"between '{l2_edge.source_id}' and "
                                f"'{l2_edge.target_id}' is not declared in schema."
                            ),
                            item_type="relation",
                        )
                    )
            valid_l3_rels = declared_l3_upper | declared_aliases_upper
            for l3_edge in snapshot.l3_edges:
                if (
                    _normalize_relation_token(l3_edge.relation_type)
                    not in valid_l3_rels
                ):
                    violations.append(
                        self._make_violation(
                            rule_name="type_constraints",
                            source_id=l3_edge.source_id,
                            target_id=l3_edge.target_id,
                            description=(
                                f"TheoryRelation type '{l3_edge.relation_type}' "
                                f"between '{l3_edge.source_id}' and "
                                f"'{l3_edge.target_id}' is not declared in schema."
                            ),
                            item_type="arg_relation",
                        )
                    )

        # 4. Functional cardinality (per layer)
        if self._is_rule_enabled("functional_cardinality"):
            violations.extend(
                self._evaluate_functional_cardinality_layer(
                    edges=snapshot.l2_edges,
                    item_type="relation",
                )
            )
            violations.extend(
                self._evaluate_functional_cardinality_layer(
                    edges=snapshot.l3_edges,
                    item_type="arg_relation",
                )
            )

        # 5. Inverse & symmetric axiom conformance (opt-in closed-world rule, per layer)
        if self._is_rule_enabled("inverse_symmetry"):
            violations.extend(
                self._evaluate_inverse_symmetry_layer(
                    edges=snapshot.l2_edges,
                    item_type="relation",
                    all_declared_upper=all_declared_upper,
                )
            )
            violations.extend(
                self._evaluate_inverse_symmetry_layer(
                    edges=snapshot.l3_edges,
                    item_type="arg_relation",
                    all_declared_upper=all_declared_upper,
                )
            )

        # 6. Domain & range conformance (per layer)
        if self._is_rule_enabled("domain_range_conformance") and constraints_by_upper:
            violations.extend(
                self._evaluate_domain_range_layer(
                    edges=snapshot.l2_edges,
                    node_types_by_id={
                        nid: node.label for nid, node in snapshot.l2_nodes.items()
                    },
                    item_type="relation",
                    constraints_by_upper=constraints_by_upper,
                )
            )
            violations.extend(
                self._evaluate_domain_range_layer(
                    edges=snapshot.l3_edges,
                    node_types_by_id={
                        nid: node.component_type
                        for nid, node in snapshot.l3_nodes.items()
                    },
                    item_type="arg_relation",
                    constraints_by_upper=constraints_by_upper,
                )
            )

        if emit_events and violations:
            emitter = get_event_emitter()
            for violation in violations:
                emitter.emit(violation)

        return violations

    def validate_state(
        self,
        target: EpistemicStateView | TheoryNet,
        *,
        emit_events: bool = True,
    ) -> list[ValidationViolationDetected]:
        """Validate all enabled ``SchemaConfig`` constraints against an in-memory view.

        Parameters
        ----------
        target : EpistemicStateView or TheoryNet
            In-memory graph state or Layer-3 theory network to validate.
        emit_events : bool, default True
            Whether to emit ``ValidationViolationDetected`` events on the active
            context event bus.

        Returns
        -------
        list of ValidationViolationDetected
            Detected ontological constraint violations.
        """
        snapshot = (
            self._snapshot_from_theory_net(target)
            if isinstance(target, TheoryNet)
            else self._snapshot_from_state_view(target)
        )
        return self._evaluate_snapshot(snapshot, emit_events=emit_events)

    async def validate_graph(
        self,
        graph_reader: GraphReader | None = None,
        *,
        emit_events: bool = True,
    ) -> list[ValidationViolationDetected]:
        """Load a graph snapshot via ``GraphReader`` and evaluate all enabled rules.

        Parameters
        ----------
        graph_reader : GraphReader or None, optional
            Graph reader port to query. Defaults to ``self.graph_reader``.
        emit_events : bool, default True
            Whether to emit ``ValidationViolationDetected`` events on the active
            context event bus.

        Returns
        -------
        list of ValidationViolationDetected
            Detected ontological constraint violations.
        """
        reader = graph_reader if graph_reader is not None else self.graph_reader
        if reader is None:
            return []
        snapshot = await self._snapshot_from_graph_reader(reader)
        return self._evaluate_snapshot(snapshot, emit_events=emit_events)

    @staticmethod
    def _shortest_support_depth(
        adj: dict[str, set[str]],
        start: str,
        goal: str,
        *,
        min_depth: int = 2,
        max_depth: int = 4,
    ) -> int | None:
        """BFS for a directed support path from ``start`` to ``goal`` within depth bounds."""
        queue: deque[tuple[str, int]] = deque([(start, 0)])
        visited: set[tuple[str, int]] = {(start, 0)}
        while queue:
            node, depth = queue.popleft()
            if depth >= max_depth:
                continue
            for nxt in adj.get(node, ()):
                next_depth = depth + 1
                if nxt == goal and next_depth >= min_depth:
                    return next_depth
                state = (nxt, next_depth)
                if state not in visited:
                    visited.add(state)
                    queue.append(state)
        return None

    async def check_direct_disjointness(
        self, graph_reader: GraphReader | None = None
    ) -> list[dict[str, Any]]:
        """Evaluate ``direct_disjointness`` via the unified ``GraphReader`` path.

        Parameters
        ----------
        graph_reader : GraphReader or None, optional
            Optional override graph reader. Defaults to ``self.graph_reader``.

        Returns
        -------
        list of dict
            Serialized ``ValidationViolationDetected`` records for direct disjointness.
        """
        return [
            v.model_dump(mode="json")
            for v in await self.validate_graph(graph_reader, emit_events=False)
            if v.rule_name == "direct_disjointness"
        ]

    async def check_transitive_disjointness(
        self, graph_reader: GraphReader | None = None
    ) -> list[dict[str, Any]]:
        """Evaluate ``transitive_disjointness`` via the unified ``GraphReader`` path.

        Parameters
        ----------
        graph_reader : GraphReader or None, optional
            Optional override graph reader. Defaults to ``self.graph_reader``.

        Returns
        -------
        list of dict
            Serialized ``ValidationViolationDetected`` records for transitive disjointness.
        """
        return [
            v.model_dump(mode="json")
            for v in await self.validate_graph(graph_reader, emit_events=False)
            if v.rule_name == "transitive_disjointness"
        ]

    async def check_type_constraints(
        self, graph_reader: GraphReader | None = None
    ) -> list[dict[str, Any]]:
        """Evaluate ``type_constraints`` via the unified ``GraphReader`` path.

        Parameters
        ----------
        graph_reader : GraphReader or None, optional
            Optional override graph reader. Defaults to ``self.graph_reader``.

        Returns
        -------
        list of dict
            Serialized ``ValidationViolationDetected`` records for type constraints.
        """
        return [
            v.model_dump(mode="json")
            for v in await self.validate_graph(graph_reader, emit_events=False)
            if v.rule_name == "type_constraints"
        ]


__all__ = ["GraphValidator"]
