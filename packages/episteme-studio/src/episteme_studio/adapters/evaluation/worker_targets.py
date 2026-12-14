"""Translate Studio run artifacts into evaluation worker inputs."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

import networkx as nx
from episteme_contracts.domain import (
    L2Entity,
    L2Triple,
    TextAnchor,
    TheoryAtom,
    TheoryNet,
    TheoryRelation,
)

from episteme_studio.ports.read import EvaluationArtifactPort

logger = logging.getLogger(__name__)


def _l2_triples_to_digraph(
    entities: Sequence[L2Entity], triples: Sequence[L2Triple]
) -> nx.DiGraph:
    """Convert L2 entities and triples into a NetworkX ``DiGraph``.

    Parameters
    ----------
    entities : Sequence of L2Entity
        Extracted Layer-2 entities.
    triples : Sequence of L2Triple
        Extracted Layer-2 relation triples.

    Returns
    -------
    nx.DiGraph
        Directed graph carrying entity names, types, and triple predicates.
    """
    graph = nx.DiGraph()
    for ent in entities:
        graph.add_node(
            ent.id,
            label=ent.name,
            name=ent.name,
            node_type=ent.label,
        )
    for tri in triples:
        if tri.subject_id not in graph:
            graph.add_node(tri.subject_id, label=tri.subject_id, name=tri.subject_id)
        if tri.object_id not in graph:
            graph.add_node(tri.object_id, label=tri.object_id, name=tri.object_id)
        graph.add_edge(
            tri.subject_id,
            tri.object_id,
            label=tri.predicate,
            relation=tri.predicate,
            confidence=tri.confidence,
            scope=tri.scope,
        )
    return graph


def _load_run_evaluation_target(run_id: str, reader: EvaluationArtifactPort) -> Any:
    """Extract a pipeline evaluation representation from a Studio run.

    Parameters
    ----------
    run_id : str
        Target run ID.
    reader : EvaluationArtifactPort
        Active artifact reader.

    Returns
    -------
    TheoryNet or nx.DiGraph
        Evaluation target representation.
    """
    envelopes = reader.list_envelopes(run_id)

    atoms: list[TheoryAtom] = []
    relations: list[TheoryRelation] = []
    entities: list[L2Entity] = []
    triples: list[L2Triple] = []

    for data, p in envelopes:
        kind = data.get("kind", "")
        payload = data.get("payload", {})
        art_id = data.get("artifact_id", p.stem)

        if kind in ("theory_atom", "argument_component"):
            comp_id = payload.get("component_id") or payload.get("id") or art_id
            comp_type = payload.get("component_type") or "actual_model"
            text = payload.get("text") or payload.get("formalAxiom") or comp_id
            anchor_data = (
                payload.get("text_anchor")
                or payload.get("anchor")
                or payload.get("textAnchor")
                or payload.get("Episteme:textAnchor")
            )
            text_anchor = None
            if isinstance(anchor_data, dict):
                text_anchor = TextAnchor(
                    source_doc_id=anchor_data.get("sourceDocId")
                    or anchor_data.get("source_doc_id"),
                    char_start=anchor_data.get("charStart")
                    if anchor_data.get("charStart") is not None
                    else anchor_data.get("char_start"),
                    char_end=anchor_data.get("charEnd")
                    if anchor_data.get("charEnd") is not None
                    else anchor_data.get("char_end"),
                    verbatim_quote=anchor_data.get("verbatimQuote")
                    or anchor_data.get("verbatim_quote")
                    or anchor_data.get("quote"),
                )
            atoms.append(
                TheoryAtom(
                    id=comp_id,
                    text=text,
                    component_type=comp_type,
                    source_chunk_id=payload.get("source_chunk_id") or "chunk_0",
                    confidence=payload.get("confidence", 1.0),
                    text_anchor=text_anchor,
                )
            )
        elif kind in ("theory_relation", "argument_relation"):
            rel_type = payload.get("relation_type", "specializes")
            src = payload.get("source_component_id") or payload.get("source_id")
            tgt = payload.get("target_component_id") or payload.get("target_id")
            if src and tgt:
                relations.append(
                    TheoryRelation(
                        source_id=src,
                        target_id=tgt,
                        relation_type=rel_type,
                        confidence=payload.get("confidence", 1.0),
                        scope=payload.get("scope", "global"),
                    )
                )
        elif kind in ("linked_entity", "entity", "mature_entity"):
            ent_id = payload.get("entity_id") or art_id
            name = payload.get("canonical_name") or payload.get("name") or ent_id
            label = payload.get("entity_type") or payload.get("label") or "Entity"
            entities.append(L2Entity(id=ent_id, name=name, label=label))
        elif kind in ("global_relation", "local_relation"):
            src = payload.get("subject_entity_id") or payload.get("source_id")
            tgt = payload.get("object_entity_id") or payload.get("target_id")
            pred = payload.get("predicate", "RELATED_TO")
            if src and tgt:
                triples.append(
                    L2Triple(
                        subject_id=src,
                        predicate=pred,
                        object_id=tgt,
                        confidence=payload.get("confidence", 1.0),
                        scope=payload.get(
                            "scope",
                            "global" if kind == "global_relation" else "local",
                        ),
                    )
                )

    if atoms or relations:
        return TheoryNet(atoms=atoms, relations=relations)
    elif entities or triples:
        return _l2_triples_to_digraph(entities, triples)

    # Fallback: materialize via GraphView and convert to DiGraph
    graph_view = reader.get_graph(run_id)
    g = nx.DiGraph()
    for n in graph_view.nodes:
        g.add_node(n.id, label=n.label, node_type=n.type, layer=n.layer.value)
    for e in graph_view.edges:
        g.add_edge(
            e.source,
            e.target,
            label=e.type,
            polarity=e.polarity,
            confidence=e.confidence,
        )
    return g


def _coerce_theory_net(target: TheoryNet | nx.DiGraph) -> TheoryNet:
    """Normalize a predicted ``TheoryNet`` or ``nx.DiGraph`` into ``TheoryNet``."""
    if isinstance(target, TheoryNet):
        return target
    atoms = [
        TheoryAtom(
            id=str(nid),
            text=str(ndata.get("label") or ndata.get("name") or nid),
            component_type=str(ndata.get("node_type") or "actual_model"),
            source_chunk_id="chunk_0",
        )
        for nid, ndata in target.nodes(data=True)
    ]
    relations = [
        TheoryRelation(
            source_id=str(u),
            target_id=str(v),
            relation_type=str(
                edata.get("label") or edata.get("relation") or "SPECIALIZES"
            ),
            confidence=float(edata.get("confidence", 1.0)),
            scope="global",
        )
        for u, v, edata in target.edges(data=True)
    ]
    return TheoryNet(atoms=atoms, relations=relations)


def _extract_kg_from_target(
    target: TheoryNet | nx.DiGraph,
) -> tuple[list[L2Entity], list[L2Triple]]:
    """Extract Layer-2 entities and triples from a predicted target."""
    if isinstance(target, TheoryNet):
        entities = [
            L2Entity(id=a.id, name=a.text, label=a.component_type) for a in target.atoms
        ]
        triples = [
            L2Triple(
                subject_id=r.source_id,
                predicate=r.relation_type,
                object_id=r.target_id,
                confidence=r.confidence,
                scope="local",
            )
            for r in target.relations
        ]
        return entities, triples
    entities = [
        L2Entity(
            id=str(nid),
            name=str(ndata.get("label") or ndata.get("name") or nid),
            label=str(ndata.get("node_type") or "Concept"),
        )
        for nid, ndata in target.nodes(data=True)
    ]
    triples = [
        L2Triple(
            subject_id=str(u),
            predicate=str(edata.get("label") or edata.get("relation") or "RELATED_TO"),
            object_id=str(v),
            confidence=float(edata.get("confidence", 1.0)),
            scope="local",
        )
        for u, v, edata in target.edges(data=True)
    ]
    return entities, triples
