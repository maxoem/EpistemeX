"""Deterministic corrupted-edge perturbation helpers for Noise-Transfer evaluation.

Implements controlled synthetic false-edge injection with low calibrated
confidence / :math:`\\tau^*` metadata for ``WP-4B`` (``ISSUE-134`` §2.4).
"""

from __future__ import annotations

import hashlib
from typing import Literal

from episteme_contracts.domain import (
    L2Entity,
    L2Triple,
    TheoryAtom,
    TheoryNet,
    TheoryRelation,
)
from episteme_contracts.protocols.evaluation import (
    KnowledgeGraphView,
    TheoryNetView,
)
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig

from episteme_eval.hydration.views import (
    SnapshotArgumentGraphView,
    SnapshotKnowledgeGraphView,
    SnapshotTheoryNetView,
)


def _det_index(seed: int, key: str, mod: int) -> int:
    """Return a deterministic integer in ``[0, mod)`` from ``(seed, key)``."""
    digest = hashlib.sha256(f"{seed}:{key}".encode()).digest()
    return int.from_bytes(digest[:8], "little") % mod


def corrupt_knowledge_graph_view(
    kg_view: KnowledgeGraphView,
    *,
    corruption_rate: float = 0.10,
    seed: int = 42,
    low_confidence: float = 0.12,
    false_predicates: tuple[str, ...] = (
        "SUPPORTS_FALSELY",
        "CAUSES",
        "REFUTES",
        "DERIVES_FROM",
    ),
) -> tuple[SnapshotKnowledgeGraphView, int]:
    """Inject deterministic synthetic false ``L2Triple``s carrying low confidence.

    Parameters
    ----------
    kg_view : KnowledgeGraphView
        Clean canonical Layer-2 knowledge graph view.
    corruption_rate : float, default 0.10
        Fraction of existing triples (minimum 1 when ``corruption_rate > 0`` and
        at least 2 entities exist) to inject as synthetic false triples.
    seed : int, default 42
        Deterministic SHA-256 perturbation seed.
    low_confidence : float, default 0.12
        Calibrated confidence assigned to injected false triples.
    false_predicates : tuple of str, optional
        Candidate predicates used for synthetic false triples.

    Returns
    -------
    tuple of (SnapshotKnowledgeGraphView, int)
        ``(corrupted_kg_view, injected_triple_count)``.
    """
    entities = sorted(kg_view.entities(), key=lambda ent: ent.id)
    local_triples = list(kg_view.triples("local"))
    global_triples = list(kg_view.triples("global"))
    clusters = kg_view.equivalence_clusters()

    if corruption_rate <= 0.0 or len(entities) < 2:
        return (
            SnapshotKnowledgeGraphView(
                entities=entities,
                local_triples=local_triples,
                global_triples=global_triples,
                equivalence_clusters=clusters,
            ),
            0,
        )

    existing_keys = {
        (t.subject_id, t.predicate.strip().upper(), t.object_id)
        for t in (*local_triples, *global_triples)
    }
    base_count = max(1, len(local_triples) + len(global_triples))
    target_inject = max(1, round(base_count * float(corruption_rate)))

    injected: list[L2Triple] = []
    # Also create deterministic distractor entities if existing pairs are saturated
    all_entities: list[L2Entity] = list(entities)
    attempt = 0
    max_attempts = max(20, target_inject * 10)
    while len(injected) < target_inject and attempt < max_attempts:
        i = _det_index(seed, f"kg_subj:{attempt}", len(entities))
        j = _det_index(seed, f"kg_obj:{attempt}", len(entities))
        if i == j:
            j = (i + 1) % len(entities)
        pred = false_predicates[
            _det_index(seed, f"kg_pred:{attempt}", len(false_predicates))
        ]
        subj = entities[i]
        obj = entities[j]
        key = (subj.id, pred.strip().upper(), obj.id)
        if key not in existing_keys:
            existing_keys.add(key)
            scope_val: Literal["local", "global"] = "global"
            injected.append(
                L2Triple(
                    subject_id=subj.id,
                    predicate=pred,
                    object_id=obj.id,
                    confidence=float(low_confidence),
                    rerank_score=float(low_confidence),
                    scope=scope_val,
                )
            )
        attempt += 1

    while len(injected) < target_inject:
        idx = len(injected)
        anchor = entities[idx % len(entities)]
        fake_id = f"corrupt_entity_{seed}_{idx}"
        fake_ent = L2Entity(
            id=fake_id,
            label=anchor.label,
            name=f"Unverified Claim {idx} ({anchor.name})",
            description="Synthetic low-confidence distractor entity.",
            confidence=float(low_confidence),
        )
        all_entities.append(fake_ent)
        pred = false_predicates[idx % len(false_predicates)]
        injected.append(
            L2Triple(
                subject_id=fake_id,
                predicate=pred,
                object_id=anchor.id,
                confidence=float(low_confidence),
                rerank_score=float(low_confidence),
                scope="global",
            )
        )

    return (
        SnapshotKnowledgeGraphView(
            entities=all_entities,
            local_triples=local_triples,
            global_triples=[*global_triples, *injected],
            equivalence_clusters=clusters,
        ),
        len(injected),
    )


def corrupt_theory_net_view(
    theory_net_view: TheoryNetView,
    *,
    corruption_rate: float = 0.10,
    seed: int = 42,
    low_confidence: float = 0.12,
    low_modal_prior: float = 0.10,
    low_tau_star: float = 0.10,
    schema: SchemaConfig | None = None,
) -> tuple[SnapshotTheoryNetView, SnapshotArgumentGraphView, int]:
    """Inject deterministic synthetic false ``TheoryRelation``s with low calibration & :math:`\\tau^*`.

    Creates low-prior, low-:math:`\\tau^*` synthetic distractor atoms and false
    ``TheoryRelation`` edges carrying ``confidence=low_confidence``,
    ``calibrated_confidence=low_confidence``, and ``active_weight=low_confidence``
    so :class:`TheoryGraphSubgraphRetriever` surfaces explicit calibration and
    equilibrium warnings instead of silently transferring hallucinations.

    Parameters
    ----------
    theory_net_view : TheoryNetView
        Clean canonical Layer-3/4 TheoryNet view.
    corruption_rate : float, default 0.10
        Fraction of existing relations (minimum 1 when ``corruption_rate > 0`` and
        at least 1 atom exists) to inject as synthetic false edges.
    seed : int, default 42
        Deterministic SHA-256 perturbation seed.
    low_confidence : float, default 0.12
        Calibrated confidence assigned to injected false relations.
    low_modal_prior : float, default 0.10
        Modal prior assigned to synthetic distractor atoms.
    low_tau_star : float, default 0.10
        Equilibrium strength marker assigned to synthetic distractor atoms.
    schema : SchemaConfig or None, optional
        Schema governing relation polarity resolution.

    Returns
    -------
    tuple of (SnapshotTheoryNetView, SnapshotArgumentGraphView, int)
        ``(corrupted_theory_net_view, corrupted_argument_view, injected_edge_count)``.
    """
    active_schema = schema or DEFAULT_SCHEMA
    net = theory_net_view.theory_net()
    atoms = list(net.atoms)
    relations = list(net.relations)
    enrichments = list(theory_net_view.enrichments())

    if corruption_rate <= 0.0 or not atoms:
        return (
            SnapshotTheoryNetView(
                theory_net=net,
                enrichments=enrichments,
                schema=active_schema,
            ),
            SnapshotArgumentGraphView(
                atoms=atoms,
                relations=relations,
                schema=active_schema,
            ),
            0,
        )

    base_count = max(1, len(relations))
    target_inject = max(1, round(base_count * float(corruption_rate)))
    asserted_atoms = [a for a in atoms if a.intensional_mode == "asserted"] or atoms

    injected_atoms: list[TheoryAtom] = []
    injected_relations: list[TheoryRelation] = []
    for k in range(target_inject):
        target_atom = asserted_atoms[
            _det_index(seed, f"tn_target:{k}", len(asserted_atoms))
        ]
        rel_type = "ATTACKS" if k % 2 == 0 else "SUPPORTS_ARG"
        fake_atom_id = f"corrupt_atom_{seed}_{k}"
        fake_atom = TheoryAtom(
            id=fake_atom_id,
            text=(
                f"Unverified spurious conjecture {k} contradicting or altering "
                f"evidence for {target_atom.text[:80]}"
            ),
            component_type="TheoreticalHypothesis",
            source_chunk_id=target_atom.source_chunk_id,
            confidence=float(low_confidence),
            modal_prior=float(low_modal_prior),
            local_tenability=float(low_tau_star),
            equilibrium_strength=float(low_tau_star),
            intensional_mode="asserted",
            entity_ids=list(target_atom.entity_ids),
            parameters={"synthetic_corrupted": True},
        )
        injected_atoms.append(fake_atom)
        injected_relations.append(
            TheoryRelation(
                id=f"corrupt_rel_{seed}_{k}",
                source_id=fake_atom_id,
                target_id=target_atom.id,
                premise_ids=(fake_atom_id,),
                relation_type=rel_type,
                confidence=float(low_confidence),
                calibrated_confidence=float(low_confidence),
                active_weight=float(low_confidence),
                weight=float(low_confidence),
                inferential_warrant=float(low_confidence),
                edge_tenability=float(low_tau_star),
                scope="global",
                is_admissible=False,
            )
        )

    corrupted_net = TheoryNet(
        atoms=[*atoms, *injected_atoms],
        relations=[*relations, *injected_relations],
    )
    return (
        SnapshotTheoryNetView(
            theory_net=corrupted_net,
            enrichments=enrichments,
            schema=active_schema,
        ),
        SnapshotArgumentGraphView(
            atoms=corrupted_net.atoms,
            relations=corrupted_net.relations,
            schema=active_schema,
        ),
        len(injected_relations),
    )


__all__ = [
    "corrupt_knowledge_graph_view",
    "corrupt_theory_net_view",
]
