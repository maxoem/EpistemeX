"""Canonical bidirectional adapter between ``episteme_contracts`` and ``epistemetrics``.

This module requires the optional ``epistemetrics[contracts]`` extra
(``episteme-contracts``). It is intentionally NOT imported at package
top-level so core ``epistemetrics`` remains installable and importable in
isolated environments with zero workspace sibling dependencies.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from episteme_contracts.domain import TheoryAtom, TheoryNet, TheoryRelation
from episteme_contracts.schema import SchemaConfig

from epistemetrics.core.models import (
    EpistemicStatus,
    NodeType,
    RelationType,
    TheoryEdge,
    TheoryNode,
)
from epistemetrics.epistemic.grounding import (
    Z1GroundingResult,
    compute_z1_grounding_from_partitions,
)
from epistemetrics.graph.theory_graph import TheoryGraph

_NEGATIVE_RELATION_KEYWORDS = (
    "ATTACK",
    "REFUTE",
    "CONTRADICT",
    "UNDERCUT",
    "INHIBIT",
    "REBUT",
)


def theory_node_from_atom(
    atom: TheoryAtom,
    *,
    solver_mode: bool = False,
) -> TheoryNode:
    """Convert an ``episteme_contracts.TheoryAtom`` into an ``epistemetrics.TheoryNode``.

    Parameters
    ----------
    atom : TheoryAtom
        Source domain theory atom.
    solver_mode : bool, default False
        When ``True``, sets ``name=atom.id`` and preserves solver-ready prior
        fields without generating extra visualization attributes. When ``False``,
        populates ``name`` from ``atom.text[:80]``, enriches ``attributes``
        with ``plausibility``, ``layer``, and ``text_anchor``, propagates
        explicit Bourbaki model-class attributes from ``atom.parameters``, and
        populates ``formalAxiom`` only when explicitly provided in
        ``atom.parameters`` or when ``node_type`` is ``ACTUAL_MODEL`` or
        ``AXIOM``.

    Returns
    -------
    TheoryNode
        Strongly-typed epistemetrics node model.
    """
    node_type = NodeType.from_str(atom.component_type)
    epistemic_status = (
        EpistemicStatus.from_str(atom.epistemic_status)
        if atom.epistemic_status
        else (
            EpistemicStatus.HARD_CORE
            if node_type in {NodeType.ACTUAL_MODEL, NodeType.AXIOM}
            else EpistemicStatus.NEUTRAL
        )
    )
    provenance = [atom.source_chunk_id] if atom.source_chunk_id else []
    base_score = atom.effective_base_prior(
        include_suppositional=True,
        perspective="all",
    )
    modal_strength = atom.modal_prior if atom.modal_prior is not None else 0.6

    if solver_mode:
        return TheoryNode(
            id=atom.id,
            name=atom.id,
            node_type=node_type,
            epistemic_status=epistemic_status,
            confidence=atom.confidence if atom.confidence is not None else 1.0,
            base_score=base_score,
            modal_strength=modal_strength,
            intensional_mode=atom.intensional_mode,
            attributed_to=atom.attributed_to,
            description=atom.text,
            provenance=provenance,
        )

    anchor_dict = (
        atom.text_anchor.model_dump()
        if atom.text_anchor
        else (atom.parameters.get("anchor") or atom.parameters.get("text_anchor"))
    )
    attrs: dict[str, Any] = {
        "plausibility": (
            atom.equilibrium_strength
            if atom.equilibrium_strength is not None
            else atom.modal_prior
        ),
        "layer": "L4",
    }
    explicit_axiom = (
        atom.parameters.get("formalAxiom")
        or atom.parameters.get("formal_axiom")
        or atom.parameters.get("str:formalAxiom")
    )
    if explicit_axiom:
        attrs["formalAxiom"] = explicit_axiom
        attrs["formal_axiom"] = explicit_axiom
    elif node_type in {NodeType.ACTUAL_MODEL, NodeType.AXIOM}:
        attrs["formalAxiom"] = atom.text
        attrs["formal_axiom"] = atom.text

    for bourbaki_key in (
        "base_sets",
        "signatures",
        "observational_base",
        "non_theoretical_terms",
        "invariant_property",
        "cross_model_rule",
        "exemplar_system",
    ):
        if bourbaki_key in atom.parameters:
            attrs[bourbaki_key] = atom.parameters[bourbaki_key]

    if anchor_dict:
        attrs["anchor"] = anchor_dict
        attrs["text_anchor"] = anchor_dict
        attrs["Episteme:textAnchor"] = anchor_dict

    return TheoryNode(
        id=atom.id,
        name=atom.text[:80] if atom.text else atom.id,
        node_type=node_type,
        epistemic_status=epistemic_status,
        confidence=atom.confidence if atom.confidence is not None else 1.0,
        base_score=base_score,
        modal_strength=modal_strength,
        intensional_mode=atom.intensional_mode,
        attributed_to=atom.attributed_to,
        description=atom.text,
        provenance=provenance,
        attributes=attrs,
    )


def theory_edge_from_relation(
    rel: TheoryRelation,
    *,
    schema: SchemaConfig | None = None,
    admissibility_mode: Literal["hard", "soft"] = "hard",
) -> TheoryEdge:
    """Convert an ``episteme_contracts.TheoryRelation`` into an ``epistemetrics.TheoryEdge``.

    Parameters
    ----------
    rel : TheoryRelation
        Source dialectical theory relation.
    schema : SchemaConfig or None, optional
        Optional schema supplying ``relation_polarities`` mappings.
    admissibility_mode : Literal["hard", "soft"], default "hard"
        Admissibility gating mode used to compute ``active_weight`` and
        ``effective_weight`` for QBAF solvers.

    Returns
    -------
    TheoryEdge
        Strongly-typed epistemetrics edge model with resolved polarity and weights.
    """
    polarity = schema.relation_polarities.get(rel.relation_type, 0) if schema else 0
    if polarity == 0:
        upper_type = (rel.relation_type or "").upper()
        polarity = (
            -1
            if any(keyword in upper_type for keyword in _NEGATIVE_RELATION_KEYWORDS)
            else 1
        )

    ts_edge = float(rel.edge_tenability) if rel.edge_tenability is not None else 1.0
    if not rel.is_admissible:
        solver_eff_weight = 0.0
    elif admissibility_mode == "soft":
        solver_eff_weight = float(rel.active_weight * ts_edge)
    else:
        p_factor = (
            float(rel.perception_stance_prob)
            if rel.perception_stance_prob is not None
            else 1.0
        )
        unscaled_base = float(rel.inferential_warrant * p_factor)
        solver_eff_weight = float(unscaled_base * ts_edge)

    return TheoryEdge(
        source=rel.source_id,
        target=rel.target_id,
        relation_type=RelationType.from_str(rel.relation_type),
        confidence=rel.confidence if rel.confidence is not None else 1.0,
        weight=rel.weight if rel.weight is not None else 1.0,
        polarity=polarity,
        id=rel.relation_id,
        premise_ids=rel.premise_ids,
        undercuts_relation_id=rel.undercuts_relation_id,
        inferential_force=rel.inferential_warrant,
        stance_probability=rel.perception_stance_prob,
        model_confidence=rel.calibrated_confidence,
        empirical_accuracy=rel.perception_empirical_acc,
        is_admissible=rel.is_admissible,
        active_weight=solver_eff_weight,
        effective_weight=solver_eff_weight,
        attributes={"scope": rel.scope, "layer": "L4"},
    )


def theory_graph_from_theory_net(
    net: TheoryNet,
    *,
    name: str = "TheoryNetGraph",
    schema: SchemaConfig | None = None,
    admissibility_mode: Literal["hard", "soft"] = "hard",
) -> TheoryGraph:
    """Convert an ``episteme_contracts.TheoryNet`` into an ``epistemetrics.TheoryGraph``.

    Parameters
    ----------
    net : TheoryNet
        Domain TheoryNet containing atoms and formal relations.
    name : str, default "TheoryNetGraph"
        Name of the created ``TheoryGraph``.
    schema : SchemaConfig or None, optional
        Optional schema configuration for polarity resolution.
    admissibility_mode : Literal["hard", "soft"], default "hard"
        Admissibility gating mode for relation weight computation.

    Returns
    -------
    TheoryGraph
        Populated ``TheoryGraph`` container.
    """
    tg = TheoryGraph(name=name)

    for atom in net.atoms:
        node = theory_node_from_atom(atom, solver_mode=False)
        tg.add_node(
            node_id=node.id,
            name=node.name,
            node_type=node.node_type,
            epistemic_status=node.epistemic_status,
            confidence=node.confidence,
            description=node.description,
            provenance=node.provenance,
            attributes=node.attributes,
            base_score=node.base_score,
            modal_strength=node.modal_strength,
            intensional_mode=node.intensional_mode,
            attributed_to=node.attributed_to,
        )

    for rel in net.relations:
        edge = theory_edge_from_relation(
            rel,
            schema=schema,
            admissibility_mode=admissibility_mode,
        )
        tg.add_edge(
            source=edge.source,
            target=edge.target,
            relation_type=edge.relation_type,
            confidence=edge.confidence,
            weight=edge.weight,
            polarity=edge.polarity,
            id=edge.id,
            premise_ids=edge.premise_ids,
            undercuts_relation_id=edge.undercuts_relation_id,
            inferential_force=edge.inferential_force,
            empirical_accuracy=edge.empirical_accuracy,
            effective_weight=edge.effective_weight,
            attributes=edge.attributes,
        )

    return tg


def theory_net_from_theory_graph(graph: TheoryGraph) -> TheoryNet:
    """Convert an ``epistemetrics.TheoryGraph`` back into an ``episteme_contracts.TheoryNet``.

    Parameters
    ----------
    graph : TheoryGraph
        Source epistemetrics graph container.

    Returns
    -------
    TheoryNet
        Domain TheoryNet reconstructed from graph nodes and edges.
    """
    atoms: list[TheoryAtom] = []
    for node in graph.nodes.values():
        text = node.description or str(node.attributes.get("formal_axiom") or node.name)
        source_chunk_id = node.provenance[0] if node.provenance else ""
        plausibility = node.attributes.get("plausibility")
        equilibrium_strength = (
            float(plausibility) if isinstance(plausibility, (int, float)) else None
        )
        atoms.append(
            TheoryAtom(
                id=node.id,
                text=text,
                component_type=node.node_type.value,
                source_chunk_id=source_chunk_id,
                confidence=node.confidence,
                modal_prior=node.modal_strength,
                equilibrium_strength=equilibrium_strength,
                intensional_mode=node.intensional_mode,
                attributed_to=node.attributed_to,
                epistemic_status=node.epistemic_status.value,
            )
        )

    relations: list[TheoryRelation] = []
    for edge in graph.edges:
        scope = str(edge.attributes.get("scope", "local"))
        relations.append(
            TheoryRelation(
                id=edge.id,
                source_id=edge.source,
                target_id=edge.target,
                premise_ids=edge.premise_ids,
                undercuts_relation_id=edge.undercuts_relation_id,
                relation_type=edge.relation_type.value,
                confidence=edge.confidence,
                weight=edge.weight,
                scope=scope,
                inferential_warrant=edge.inferential_force,
                perception_stance_prob=edge.stance_probability,
                perception_empirical_acc=edge.empirical_accuracy,
                calibrated_confidence=edge.model_confidence,
                is_admissible=edge.is_admissible,
                active_weight=edge.active_weight,
                effective_weight=edge.effective_weight,
            )
        )

    return TheoryNet(atoms=atoms, relations=relations)


def compute_z1_grounding(
    atoms: Sequence[TheoryAtom],
    relations: Sequence[TheoryRelation],
    schema: SchemaConfig,
    *,
    require_admissible: bool = True,
    non_negative_only: bool = True,
) -> Z1GroundingResult:
    """Compute theoretical-to-empirical :math:`Z_1` reachability over domain contracts.

    Partitions ``atoms`` via ``schema.resolve_component_partition`` into
    theoretical (``A``) and empirical (``B``) sets, resolves relation polarities
    via ``schema.resolve_edge_polarity``, and delegates the BFS reachability
    kernel to :func:`epistemetrics.epistemic.grounding.compute_z1_grounding_from_partitions`.

    Parameters
    ----------
    atoms : Sequence of TheoryAtom
        Active theory atoms in the graph or subnetwork.
    relations : Sequence of TheoryRelation
        Active theory hyperedges connecting atoms.
    schema : SchemaConfig
        Single source of truth for component partitions and relation polarities.
    require_admissible : bool, default True
        When ``True``, ignores inadmissible, zero-weight, or undercut relations.
    non_negative_only : bool, default True
        When ``True``, excludes negative-polarity attack relations from :math:`Z_1`
        grounding paths.

    Returns
    -------
    Z1GroundingResult
        Frozen summary of ``A``/``B`` partitions, grounded ``A`` atoms, incoming
        support counts, and empirical content ratio.
    """
    a_atoms: list[str] = []
    b_atoms: list[str] = []
    for atom in atoms:
        part = schema.resolve_component_partition(atom.component_type)
        if part == "A":
            a_atoms.append(atom.id)
        elif part == "B":
            b_atoms.append(atom.id)

    links: list[tuple[tuple[str, ...], str, int]] = []
    for rel in relations:
        if require_admissible and (
            not rel.is_admissible
            or rel.active_weight <= 0.0
            or rel.undercuts_relation_id is not None
        ):
            continue
        pol = schema.resolve_edge_polarity(
            rel.relation_type,
            weight_support=rel.weight_support,
            weight_attack=rel.weight_attack,
            weight=rel.weight,
        )
        links.append((rel.effective_premise_ids, rel.target_id, pol))

    return compute_z1_grounding_from_partitions(
        a_atoms,
        b_atoms,
        links,
        non_negative_only=non_negative_only,
    )
