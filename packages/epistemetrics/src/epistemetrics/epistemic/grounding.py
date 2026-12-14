"""Schurz-Lakatos :math:`Z_1` empirical-base reachability analysis.

Provides pure mathematical grounding analysis over :class:`TheoryGraph` and
generic partition/hyperedge inputs with zero dependencies on sibling
workspace packages.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from epistemetrics.core.models import NodeType
from epistemetrics.graph.theory_graph import TheoryGraph

DEFAULT_THEORETICAL_NODE_TYPES: frozenset[NodeType] = frozenset(
    {
        NodeType.AXIOM,
        NodeType.HYPOTHESIS,
        NodeType.THEORY_ELEMENT,
        NodeType.ACTUAL_MODEL,
        NodeType.POTENTIAL_MODEL,
        NodeType.CONSTRAINT,
    }
)

DEFAULT_EMPIRICAL_NODE_TYPES: frozenset[NodeType] = frozenset(
    {
        NodeType.EVIDENCE,
        NodeType.PHENOMENON,
        NodeType.PARTIAL_POTENTIAL_MODEL,
        NodeType.PARADIGM,
    }
)


@dataclass(frozen=True, slots=True)
class Z1GroundingResult:
    """Result of Schurz-Lakatos :math:`Z_1` empirical-base reachability analysis.

    Attributes
    ----------
    a_atom_ids : frozenset of str
        Theoretical (partition ``"A"``) atom or node identifiers.
    b_atom_ids : frozenset of str
        Empirical/observational (partition ``"B"``) atom or node identifiers.
    z1_grounded_ids : frozenset of str
        Theoretical identifiers reachable from partition ``"B"`` via eligible
        derivation or corroboration links.
    in_support_degree : dict of str to int
        Count of distinct incoming positive-polarity support hyperedges for
        each theoretical node.
    empirical_content_ratio : float
        Fraction ``|z1_grounded_ids| / |a_atom_ids|`` (``0.0`` when empty).
    """

    a_atom_ids: frozenset[str]
    b_atom_ids: frozenset[str]
    z1_grounded_ids: frozenset[str]
    in_support_degree: dict[str, int]
    empirical_content_ratio: float


def compute_z1_grounding_from_partitions(
    a_node_ids: Iterable[str],
    b_node_ids: Iterable[str],
    links: Sequence[tuple[tuple[str, ...], str, int]],
    *,
    non_negative_only: bool = True,
) -> Z1GroundingResult:
    """Compute :math:`Z_1` reachability from pre-partitioned node sets and signed links.

    Parameters
    ----------
    a_node_ids : Iterable of str
        Theoretical partition (``A``) node identifiers.
    b_node_ids : Iterable of str
        Empirical partition (``B``) node identifiers.
    links : Sequence of tuple of (tuple of str, str, int)
        Eligible hyperedges encoded as ``(premise_ids, target_id, polarity)``.
    non_negative_only : bool, default True
        When ``True``, excludes negative-polarity attack relations from :math:`Z_1`
        grounding paths.

    Returns
    -------
    Z1GroundingResult
        Frozen summary of ``A``/``B`` partitions, grounded ``A`` nodes, incoming
        support counts, and empirical content ratio.
    """
    a_atoms = frozenset(a_node_ids)
    b_atoms = frozenset(b_node_ids)

    in_support_degree: dict[str, int] = {aid: 0 for aid in a_atoms}
    adj: dict[str, set[str]] = {aid: set() for aid in a_atoms}
    z1_seeds: set[str] = set()

    for premises, target_id, polarity in links:
        if (
            polarity > 0
            and target_id in in_support_degree
            and any(pid != target_id for pid in premises)
        ):
            in_support_degree[target_id] += 1

        if non_negative_only and polarity < 0:
            continue

        for p_id in premises:
            if p_id in a_atoms and target_id in b_atoms:
                z1_seeds.add(p_id)
            elif target_id in a_atoms and p_id in b_atoms:
                z1_seeds.add(target_id)
            elif p_id in a_atoms and target_id in a_atoms and p_id != target_id:
                adj[p_id].add(target_id)
                adj[target_id].add(p_id)

    z1_grounded = set(z1_seeds)
    queue: deque[str] = deque(sorted(z1_seeds))
    while queue:
        curr = queue.popleft()
        for neighbor in sorted(adj.get(curr, ())):
            if neighbor not in z1_grounded:
                z1_grounded.add(neighbor)
                queue.append(neighbor)

    empirical_content = len(z1_grounded) / len(a_atoms) if a_atoms else 0.0
    return Z1GroundingResult(
        a_atom_ids=a_atoms,
        b_atom_ids=b_atoms,
        z1_grounded_ids=frozenset(z1_grounded),
        in_support_degree=in_support_degree,
        empirical_content_ratio=empirical_content,
    )


def compute_theory_graph_z1_grounding(
    graph: TheoryGraph,
    *,
    a_node_types: frozenset[NodeType] | None = None,
    b_node_types: frozenset[NodeType] | None = None,
    require_admissible: bool = True,
    non_negative_only: bool = True,
) -> Z1GroundingResult:
    """Compute :math:`Z_1` empirical grounding directly over an epistemetrics :class:`TheoryGraph`.

    Parameters
    ----------
    graph : TheoryGraph
        Target mathematical theory graph.
    a_node_types : frozenset of NodeType or None, optional
        Node types assigned to theoretical partition ``A``. Defaults to
        :data:`DEFAULT_THEORETICAL_NODE_TYPES`.
    b_node_types : frozenset of NodeType or None, optional
        Node types assigned to empirical partition ``B``. Defaults to
        :data:`DEFAULT_EMPIRICAL_NODE_TYPES`.
    require_admissible : bool, default True
        When ``True``, skips inadmissible, zero-weight, or undercut edges.
    non_negative_only : bool, default True
        When ``True``, excludes negative-polarity attack edges from reachability.

    Returns
    -------
    Z1GroundingResult
        Frozen :math:`Z_1` reachability summary for ``graph``.
    """
    a_types = (
        a_node_types if a_node_types is not None else DEFAULT_THEORETICAL_NODE_TYPES
    )
    b_types = b_node_types if b_node_types is not None else DEFAULT_EMPIRICAL_NODE_TYPES

    a_ids: list[str] = []
    b_ids: list[str] = []
    for node_id, node in graph.nodes.items():
        if node.node_type in a_types:
            a_ids.append(node_id)
        elif node.node_type in b_types:
            b_ids.append(node_id)

    links: list[tuple[tuple[str, ...], str, int]] = []
    for edge in graph.edges:
        if require_admissible and (
            not edge.is_admissible
            or edge.active_weight <= 0.0
            or edge.undercuts_relation_id is not None
        ):
            continue
        premises = edge.premise_ids if edge.premise_ids else (edge.source,)
        links.append((premises, edge.target, edge.polarity))

    return compute_z1_grounding_from_partitions(
        a_ids,
        b_ids,
        links,
        non_negative_only=non_negative_only,
    )


__all__ = [
    "DEFAULT_EMPIRICAL_NODE_TYPES",
    "DEFAULT_THEORETICAL_NODE_TYPES",
    "Z1GroundingResult",
    "compute_theory_graph_z1_grounding",
    "compute_z1_grounding_from_partitions",
]
