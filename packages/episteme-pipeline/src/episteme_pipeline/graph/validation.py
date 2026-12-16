"""Store-agnostic, schema-driven graph validation and structural constraints.

Evaluates declarative ontology constraints from :class:`SchemaConfig` against
in-memory artifacts (:class:`EpistemicStateView`, :class:`TheoryNet`,
:class:`InMemoryGraphStore`) as well as optional Neo4j property-graph stores.
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from episteme_contracts.domain import TheoryNet
from episteme_contracts.events import ValidationViolationDetected
from episteme_contracts.schema import (
    DEFAULT_SCHEMA,
    DiagnosticSeverity,
    SchemaConfig,
    compute_schema_fingerprint,
)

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

_RULE_ITEM_TYPE: dict[str, str] = {
    "direct_disjointness": "arg_relation",
    "transitive_disjointness": "arg_relation",
    "type_constraints": "component",
    "functional_cardinality": "relation",
    "inverse_symmetry": "relation",
    "domain_range_conformance": "relation",
}


@dataclass(frozen=True, slots=True)
class _NodeRecord:
    node_id: str
    node_type: str
    is_l3: bool = False


@dataclass(frozen=True, slots=True)
class _EdgeRecord:
    source_id: str
    target_id: str
    relation_type: str
    item_type: Literal["relation", "arg_relation"] = "relation"


@runtime_checkable
class _InMemoryGraphLike(Protocol):
    _entities: dict[str, Any]
    _triples: list[Any]
    _theory_atoms: dict[str, Any]
    _theory_relations: list[Any]


@runtime_checkable
class _Neo4jSessionStore(Protocol):
    def _session(self) -> Any: ...


class GraphValidator:
    """Evaluates declarative ``SchemaConfig`` constraints across graph backends.

    Parameters
    ----------
    store : Any, optional
        Optional graph store instance (e.g. ``InMemoryGraphStore`` or a Neo4j
        store providing ``_session()``). If a :class:`SchemaConfig` is passed
        as the first positional argument, it is accepted as ``schema``.
    schema : SchemaConfig or None, optional
        Active ontology schema configuration. Defaults to :data:`DEFAULT_SCHEMA`.
    """

    def __init__(
        self,
        store: Any = None,
        schema: SchemaConfig | None = None,
    ) -> None:
        if isinstance(store, SchemaConfig) and schema is None:
            self.store = None
            self.schema: SchemaConfig = store
        else:
            self.store = store
            self.schema = schema if schema is not None else DEFAULT_SCHEMA
        self.schema_fingerprint: str = compute_schema_fingerprint(self.schema)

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
        item_type: str | None = None,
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

    def _extract_graph_records(
        self,
        target: EpistemicStateView | TheoryNet | Any,
    ) -> tuple[dict[str, _NodeRecord], list[_EdgeRecord]]:
        """Normalize ``EpistemicStateView``, ``TheoryNet``, or ``InMemoryGraphStore``."""
        nodes: dict[str, _NodeRecord] = {}
        edges: list[_EdgeRecord] = []

        if isinstance(target, TheoryNet):
            for atom in target.atoms:
                nodes[atom.id] = _NodeRecord(
                    node_id=atom.id,
                    node_type=atom.component_type,
                    is_l3=True,
                )
            for rel in target.relations:
                edges.append(
                    _EdgeRecord(
                        source_id=rel.source_id,
                        target_id=rel.target_id,
                        relation_type=rel.relation_type,
                        item_type="arg_relation",
                    )
                )
            return nodes, edges

        if isinstance(target, EpistemicStateView):
            for ent in target.entities:
                nodes[ent.id] = _NodeRecord(
                    node_id=ent.id,
                    node_type=ent.label,
                    is_l3=False,
                )
            for triple in (*target.local_triples, *target.global_triples):
                edges.append(
                    _EdgeRecord(
                        source_id=triple.subject_id,
                        target_id=triple.object_id,
                        relation_type=triple.predicate,
                        item_type="relation",
                    )
                )
            atoms, relations = target._l3_atoms_and_relations()
            for atom in atoms:
                nodes[atom.id] = _NodeRecord(
                    node_id=atom.id,
                    node_type=atom.component_type,
                    is_l3=True,
                )
            for rel in relations:
                edges.append(
                    _EdgeRecord(
                        source_id=rel.source_id,
                        target_id=rel.target_id,
                        relation_type=rel.relation_type,
                        item_type="arg_relation",
                    )
                )
            return nodes, edges

        if isinstance(target, _InMemoryGraphLike):
            for ent in target._entities.values():
                nodes[ent.id] = _NodeRecord(
                    node_id=ent.id,
                    node_type=ent.label,
                    is_l3=False,
                )
            for triple in target._triples:
                edges.append(
                    _EdgeRecord(
                        source_id=triple.subject_id,
                        target_id=triple.object_id,
                        relation_type=triple.predicate,
                        item_type="relation",
                    )
                )
            for atom in target._theory_atoms.values():
                nodes[atom.id] = _NodeRecord(
                    node_id=atom.id,
                    node_type=atom.component_type,
                    is_l3=True,
                )
            for rel in target._theory_relations:
                edges.append(
                    _EdgeRecord(
                        source_id=rel.source_id,
                        target_id=rel.target_id,
                        relation_type=rel.relation_type,
                        item_type="arg_relation",
                    )
                )
        return nodes, edges

    def validate_state(
        self,
        target: EpistemicStateView | TheoryNet | Any | None = None,
        *,
        emit_events: bool = True,
    ) -> list[ValidationViolationDetected]:
        """Validate all enabled ``SchemaConfig`` constraints in pure Python.

        Parameters
        ----------
        target : EpistemicStateView, TheoryNet, InMemoryGraphStore, or None
            Graph state to validate. Defaults to ``self.store`` if omitted.
        emit_events : bool, default True
            Whether to emit ``ValidationViolationDetected`` events on the active
            context event bus.

        Returns
        -------
        list of ValidationViolationDetected
            Detected ontological constraint violations.
        """
        subject = target if target is not None else self.store
        if subject is None:
            return []

        nodes, edges = self._extract_graph_records(subject)
        violations: list[ValidationViolationDetected] = []

        pos_relations = set(self.schema.get_relations_with_polarity(1))
        neg_relations = set(self.schema.get_relations_with_polarity(-1))
        valid_component_types = set(self.schema.component_types)
        all_declared_relations = set(self.schema.relation_types) | set(
            self.schema.argument_relation_types
        )

        # Group edges by (source_id, target_id) and outgoing by (source_id, rel)
        pair_edges: dict[tuple[str, str], list[_EdgeRecord]] = defaultdict(list)
        edge_set: set[tuple[str, str, str]] = set()
        outgoing_by_rel: dict[tuple[str, str], set[str]] = defaultdict(set)
        pos_adj: dict[str, set[str]] = defaultdict(set)

        for edge in edges:
            pair_edges[(edge.source_id, edge.target_id)].append(edge)
            edge_set.add((edge.source_id, edge.relation_type, edge.target_id))
            outgoing_by_rel[(edge.source_id, edge.relation_type)].add(edge.target_id)
            if edge.relation_type in pos_relations:
                pos_adj[edge.source_id].add(edge.target_id)

        # 1. Direct disjointness (polarity support vs attack + explicit disjoint_relations)
        if self._is_rule_enabled("direct_disjointness"):
            for (src, tgt), edge_group in pair_edges.items():
                pos_found = [e for e in edge_group if e.relation_type in pos_relations]
                neg_found = [e for e in edge_group if e.relation_type in neg_relations]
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
                            item_type=pos_found[0].item_type,
                        )
                    )
                rel_types_on_pair = {e.relation_type for e in edge_group}
                for rel_a, rel_b in self.schema.disjoint_relations:
                    if rel_a in rel_types_on_pair and rel_b in rel_types_on_pair:
                        violations.append(
                            self._make_violation(
                                rule_name="direct_disjointness",
                                source_id=src,
                                target_id=tgt,
                                description=(
                                    f"Entity '{src}' violates declared disjoint "
                                    f"relations ({rel_a}, {rel_b}) toward '{tgt}'."
                                ),
                                item_type="relation",
                            )
                        )

        # 2. Transitive disjointness (support path 2..4 + direct attack)
        if self._is_rule_enabled("transitive_disjointness"):
            for edge in edges:
                if edge.relation_type not in neg_relations:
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
                            item_type=edge.item_type,
                        )
                    )

        # 3. Type constraints (L3 component_type in schema.component_types)
        if self._is_rule_enabled("type_constraints"):
            for node in nodes.values():
                if node.is_l3 and node.node_type not in valid_component_types:
                    violations.append(
                        self._make_violation(
                            rule_name="type_constraints",
                            source_id=node.node_id,
                            target_id=node.node_id,
                            description=(
                                f"TheoryAtom '{node.node_id}' has invalid "
                                f"component_type '{node.node_type}'."
                            ),
                            item_type="component",
                        )
                    )

        # 4. Functional cardinality
        if self._is_rule_enabled("functional_cardinality"):
            for (src, rel_type), targets in outgoing_by_rel.items():
                if self.schema.is_functional_relation(rel_type) and len(targets) > 1:
                    sorted_targets = sorted(targets)
                    violations.append(
                        self._make_violation(
                            rule_name="functional_cardinality",
                            source_id=src,
                            target_id=sorted_targets[1],
                            description=(
                                f"Functional relation '{rel_type}' from '{src}' has "
                                f"{len(targets)} distinct targets ({', '.join(sorted_targets)})."
                            ),
                            item_type="relation",
                        )
                    )

        # 5. Inverse & symmetric axiom conformance
        if self._is_rule_enabled("inverse_symmetry"):
            for edge in edges:
                if edge.source_id == edge.target_id:
                    continue
                if self.schema.is_symmetric_relation(edge.relation_type):
                    if (
                        edge.target_id,
                        edge.relation_type,
                        edge.source_id,
                    ) not in edge_set:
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
                                item_type=edge.item_type,
                            )
                        )
                else:
                    inv = self.schema.get_inverse_relation(edge.relation_type)
                    if (
                        inv is not None
                        and inv in all_declared_relations
                        and (edge.target_id, inv, edge.source_id) not in edge_set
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
                                item_type=edge.item_type,
                            )
                        )

        # 6. Domain & range conformance
        if (
            self._is_rule_enabled("domain_range_conformance")
            and self.schema.domain_range_constraints
        ):
            for edge in edges:
                constraint = self.schema.domain_range_constraints.get(
                    edge.relation_type
                )
                if constraint is None:
                    continue
                src_node = nodes.get(edge.source_id)
                tgt_node = nodes.get(edge.target_id)
                if (
                    constraint.source_types
                    and src_node is not None
                    and src_node.node_type not in constraint.source_types
                ):
                    violations.append(
                        self._make_violation(
                            rule_name="domain_range_conformance",
                            source_id=edge.source_id,
                            target_id=edge.target_id,
                            description=(
                                f"Relation '{edge.relation_type}' source "
                                f"'{edge.source_id}' has type '{src_node.node_type}', "
                                f"expected one of {constraint.source_types}."
                            ),
                            item_type=edge.item_type,
                        )
                    )
                if (
                    constraint.target_types
                    and tgt_node is not None
                    and tgt_node.node_type not in constraint.target_types
                ):
                    violations.append(
                        self._make_violation(
                            rule_name="domain_range_conformance",
                            source_id=edge.source_id,
                            target_id=edge.target_id,
                            description=(
                                f"Relation '{edge.relation_type}' target "
                                f"'{edge.target_id}' has type '{tgt_node.node_type}', "
                                f"expected one of {constraint.target_types}."
                            ),
                            item_type=edge.item_type,
                        )
                    )

        if emit_events and violations:
            emitter = get_event_emitter()
            for violation in violations:
                emitter.emit(violation)

        return violations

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

    @staticmethod
    def persist_violations_to_run(
        runs_dir: Path | str,
        run_id: str,
        violations: list[ValidationViolationDetected],
    ) -> Path:
        """Persist ``ValidationViolationDetected`` records into a run's artifact directory.

        Parameters
        ----------
        runs_dir : Path or str
            Base directory containing pipeline run folders.
        run_id : str
            Run identifier whose directory receives ``validation_violations.json``.
        violations : list of ValidationViolationDetected
            Violations detected for the run.

        Returns
        -------
        Path
            Path to the written ``validation_violations.json`` summary file.
        """
        run_dir = Path(runs_dir) / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        out_path = run_dir / "validation_violations.json"
        payload = {
            "run_id": run_id,
            "total": len(violations),
            "violations": [v.model_dump(mode="json") for v in violations],
        }
        out_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        return out_path

    async def check_direct_disjointness(self) -> list[dict[str, Any]]:
        """Find instances where an entity simultaneously supports and attacks the same target.

        Supports both Neo4j stores (with ``_session()``) and offline in-memory
        stores / views.

        Returns
        -------
        list of dict
            Dictionary records containing the violating node IDs.
        """
        if isinstance(self.store, _Neo4jSessionStore):
            pos_types = self.schema.get_relations_with_polarity(1)
            neg_types = self.schema.get_relations_with_polarity(-1)
            if not pos_types or not neg_types:
                return []
            pos_cypher = "|".join(pos_types)
            neg_cypher = "|".join(neg_types)
            query = f"""
            MATCH (a)-[r1:{pos_cypher}]->(b)
            MATCH (a)-[r2:{neg_cypher}]->(b)
            RETURN a.id AS source_id, b.id AS target_id, labels(a) AS source_labels, labels(b) AS target_labels, type(r1) AS positive_relation, type(r2) AS negative_relation
            """
            logger.info("Executing direct disjointness check...")
            async with self.store._session() as session:
                result = await session.run(query)
                return await result.data()

        return [
            v.model_dump(mode="json")
            for v in self.validate_state(emit_events=False)
            if v.rule_name == "direct_disjointness"
        ]

    async def check_transitive_disjointness(self) -> list[dict[str, Any]]:
        """Find cyclical support/attack paths resulting in logical contradictions.

        Returns
        -------
        list of dict
            Dictionary records containing the violating paths.
        """
        if isinstance(self.store, _Neo4jSessionStore):
            pos_types = self.schema.get_relations_with_polarity(1)
            neg_types = self.schema.get_relations_with_polarity(-1)
            if not pos_types or not neg_types:
                return []
            pos_cypher = "|".join(pos_types)
            neg_cypher = "|".join(neg_types)
            query = f"""
            MATCH path_support = (a)-[:{pos_cypher}*2..4]->(c)
            MATCH path_attack = (a)-[:{neg_cypher}]->(c)
            RETURN a.id AS source, c.id AS target, length(path_support) AS support_depth
            """
            logger.info("Executing transitive disjointness check...")
            async with self.store._session() as session:
                result = await session.run(query)
                return await result.data()

        return [
            v.model_dump(mode="json")
            for v in self.validate_state(emit_events=False)
            if v.rule_name == "transitive_disjointness"
        ]

    async def check_type_constraints(self) -> list[dict[str, Any]]:
        """Verify that TheoryAtom component_type values are valid under ``self.schema``.

        Returns
        -------
        list of dict
            Dictionary records for nodes with invalid component types.
        """
        if isinstance(self.store, _Neo4jSessionStore):
            query = """
            MATCH (n:TheoryAtom)
            WHERE NOT n.component_type IN $valid_types
            RETURN n.id AS node_id, n.component_type AS invalid_type
            """
            logger.info("Executing type constraint check...")
            async with self.store._session() as session:
                result = await session.run(
                    query, valid_types=list(self.schema.component_types)
                )
                return await result.data()

        return [
            v.model_dump(mode="json")
            for v in self.validate_state(emit_events=False)
            if v.rule_name == "type_constraints"
        ]
