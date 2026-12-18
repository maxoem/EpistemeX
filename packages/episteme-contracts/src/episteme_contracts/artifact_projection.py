"""Pure, stateless artifact state projection and Layer-3 subgraph query engine.

Lifts read-only canonicalization (:math:`\\pi_{L2}`), cross-document argument
fusion (:math:`\\pi_{L3}`), theoretical enrichment overlay, and
:class:`TheorySubgraphQuery` traversal into ``episteme-contracts`` with zero
filesystem I/O or runtime dependencies so ``episteme-pipeline``,
``episteme-eval``, and ``episteme-studio`` share a single source of truth.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

from episteme_contracts.artifact_codecs import (
    ChunkCodec,
    DocumentCodec,
    GlobalRelationCodec,
    LinkedEntityCodec,
    LocalRelationCodec,
    TheoryAtomCodec,
    TheoryRelationCodec,
)
from episteme_contracts.artifact_payloads import (
    CanonicalizationPayload,
    ChunkPayload,
    DocumentPayload,
    EntityMentionPayload,
    EpistemicDeficitPayload,
    FusionDecisionPayload,
    GlobalRelationPayload,
    LinkedEntityPayload,
    LocalRelationPayload,
    TheoreticalEnrichmentPayload,
    TheoryAtomPayload,
    TheoryRelationPayload,
)
from episteme_contracts.artifacts import ArtifactEnvelope, ArtifactKind, MentionId
from episteme_contracts.curation import CURATION_LEDGER_RESOLVER_TYPE
from episteme_contracts.domain import (
    EntityConception,
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TenabilityResult,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig


def strip_artifact_prefix(raw_id: str) -> str:
    """Strip ``artifact::...::`` or ``artifact::`` prefixes from an ID string.

    Parameters
    ----------
    raw_id : str
        Artifact or domain identifier.

    Returns
    -------
    str
        Normalized domain identifier.
    """
    for prefix in (
        "artifact::theory-atom::",
        "artifact::argument_component::",
        "artifact::linked_entity::",
        "artifact::",
    ):
        if raw_id.startswith(prefix):
            return raw_id[len(prefix) :]
    return raw_id


def resolve_alias_chain(node_id: str, alias_map: dict[str, str]) -> str:
    """Follow transitive canonicalization mappings with cycle protection.

    Parameters
    ----------
    node_id : str
        Starting entity or atom identifier.
    alias_map : dict of str to str
        Mapping from merged alias ID to canonical target ID.

    Returns
    -------
    str
        Resolved canonical identifier.
    """
    visited: set[str] = set()
    curr = node_id
    while curr in alias_map and curr not in visited:
        visited.add(curr)
        curr = alias_map[curr]
    return curr


def atom_matches_perspective(atom: TheoryAtom, perspective: str) -> bool:
    """Return whether ``atom`` belongs to the requested intensional ``perspective``.

    Parameters
    ----------
    atom : TheoryAtom
        Candidate Layer-3 theory atom.
    perspective : str
        Perspective identifier (``"all"``, ``"author"``, ``"asserted"``,
        ``"suppositional"``, or an attributed agent/school name).

    Returns
    -------
    bool
        ``True`` if ``atom`` is admissible under ``perspective``.
    """
    active = perspective.strip().lower()
    if active == "all":
        return True
    if atom.intensional_mode == "suppositional":
        return active == "suppositional"
    if active == "suppositional":
        return False

    attr_norm = (atom.attributed_to or "").strip().lower()
    is_unattributed = attr_norm in ("", "author", "self")
    if active in ("author", "asserted"):
        return atom.intensional_mode in ("asserted", "historical") and is_unattributed
    return attr_norm == active or (
        atom.intensional_mode == "historical" and is_unattributed
    )


class ReadOnlyArtifactCollection:
    """Read-only collection of artifact envelopes supporting identity-keyed lookup.

    Parameters
    ----------
    artifacts : Iterable of ArtifactEnvelope, optional
        Initial sequence of artifact envelopes.
    """

    __slots__ = ("history", "latest_by_identity")

    def __init__(self, artifacts: Iterable[ArtifactEnvelope[Any]] = ()) -> None:
        self.history: list[ArtifactEnvelope[Any]] = list(artifacts)
        self.latest_by_identity: dict[str, ArtifactEnvelope[Any]] = {}
        for artifact in self.history:
            key = artifact.identity_key or artifact.artifact_id
            self.latest_by_identity[key] = artifact

    @property
    def artifacts(self) -> list[ArtifactEnvelope[Any]]:
        """Return the append-only history of artifact envelopes.

        Returns
        -------
        list of ArtifactEnvelope
            All envelopes in emission order.
        """
        return self.history

    def __len__(self) -> int:
        """Return the total number of envelopes in ``history``."""
        return len(self.history)

    def __iter__(self) -> Iterator[ArtifactEnvelope[Any]]:
        """Iterate over the artifact envelopes in ``history``."""
        return iter(self.history)

    def __getitem__(self, index: int) -> ArtifactEnvelope[Any]:
        """Return the artifact envelope at ``index``."""
        return self.history[index]

    def of_kind(
        self, *kinds: ArtifactKind, latest_only: bool = True
    ) -> list[ArtifactEnvelope[Any]]:
        """Return artifact envelopes matching ``kinds``.

        Parameters
        ----------
        *kinds : ArtifactKind
            Target artifact kinds to filter by.
        latest_only : bool, default True
            When ``True`` (default), returns only the most recent envelope per
            ``identity_key``. When ``False``, returns all matching envelopes in
            ``history``.

        Returns
        -------
        list of ArtifactEnvelope
            Filtered artifact envelopes.
        """
        allowed = set(kinds)
        source: Iterable[ArtifactEnvelope[Any]] = (
            self.latest_by_identity.values() if latest_only else self.history
        )
        return [artifact for artifact in source if artifact.kind in allowed]


class ProjectedTheorySubgraphQuery:
    """Pure in-memory :class:`TheorySubgraphQuery` over projected L3 atoms and relations.

    Parameters
    ----------
    atoms : Iterable of TheoryAtom
        Active canonical (or fallback raw) Layer-3 theory atoms.
    relations : Iterable of TheoryRelation
        Active canonical (or fallback raw) Layer-3 theory relations.
    """

    __slots__ = ("_atoms", "_relations")

    def __init__(
        self,
        atoms: Iterable[TheoryAtom] = (),
        relations: Iterable[TheoryRelation] = (),
    ) -> None:
        self._atoms = list(atoms)
        self._relations = list(relations)

    def poset_ancestors(self, atom_ids: tuple[str, ...]) -> list[TheoryAtom]:
        """Return root ``T_0`` and intermediate specialization ancestors for ``atom_ids``.

        Parameters
        ----------
        atom_ids : tuple of str
            Seed Layer-3 ``TheoryAtom`` identifiers.

        Returns
        -------
        list of TheoryAtom
            Strict ancestor atoms ordered from deepest root toward immediate parents.
        """
        if not atom_ids:
            return []
        atom_by_id = {atom.id: atom for atom in self._atoms}
        parents_by_child: dict[str, list[str]] = {}
        for rel in self._relations:
            rel_norm = rel.relation_type.strip().upper()
            if rel_norm in {"SPECIALIZES", "SPECIALIZES_TO", "SPECIALIZED_BY"}:
                bucket = parents_by_child.setdefault(rel.target_id, [])
                for parent_id in rel.effective_premise_ids:
                    if parent_id != rel.target_id and parent_id not in bucket:
                        bucket.append(parent_id)

        seed_set = set(atom_ids)
        seen: set[str] = set(seed_set)
        queue: deque[str] = deque(atom_ids)
        while queue:
            current = queue.popleft()
            for parent_id in parents_by_child.get(current, ()):
                if parent_id not in seen:
                    seen.add(parent_id)
                    queue.append(parent_id)

        distances: dict[str, int] = {aid: 0 for aid in seed_set}
        max_iters = len(seen)
        for _ in range(max_iters):
            changed = False
            for child_id in seen:
                if child_id not in distances:
                    continue
                next_dist = distances[child_id] + 1
                for parent_id in parents_by_child.get(child_id, ()):
                    if parent_id in seed_set:
                        continue
                    if next_dist > distances.get(parent_id, 0):
                        distances[parent_id] = next_dist
                        changed = True
            if not changed:
                break

        ancestor_ids = [
            aid for aid in distances if aid not in seed_set and aid in atom_by_id
        ]
        ancestor_ids.sort(key=lambda aid: (-distances[aid], aid))
        return [atom_by_id[aid] for aid in ancestor_ids]

    def k_hop_cone(
        self,
        atom_ids: tuple[str, ...],
        *,
        perspective: str,
        depth: int = 2,
    ) -> tuple[list[TheoryAtom], list[TheoryRelation], tuple[str, ...]]:
        """Return perspective-filtered atoms, relations, and excluded suppositional IDs.

        Parameters
        ----------
        atom_ids : tuple of str
            Seed Layer-3 ``TheoryAtom`` identifiers.
        perspective : str
            Perspective filter (e.g., ``"author"``, ``"all"``, or agent name).
        depth : int, default 2
            Maximum undirected relation hop distance from ``atom_ids``.

        Returns
        -------
        tuple of (list of TheoryAtom, list of TheoryRelation, tuple of str)
            Filtered cone atoms, induced relations, and excluded suppositional IDs.
        """
        atom_by_id = {atom.id: atom for atom in self._atoms}
        adjacency: dict[str, set[str]] = {}
        for rel in self._relations:
            target = rel.target_id
            for premise in rel.effective_premise_ids:
                adjacency.setdefault(premise, set()).add(target)
                adjacency.setdefault(target, set()).add(premise)

        max_depth = max(0, depth)
        visited: set[str] = set()
        included_ids: set[str] = set()
        excluded_suppositional: set[str] = set()
        queue: deque[tuple[str, int]] = deque((aid, 0) for aid in atom_ids)

        while queue:
            aid, dist = queue.popleft()
            if aid in visited:
                continue
            visited.add(aid)
            atom = atom_by_id.get(aid)
            if atom is None:
                continue
            if not atom_matches_perspective(atom, perspective):
                if atom.intensional_mode == "suppositional":
                    excluded_suppositional.add(aid)
                continue
            included_ids.add(aid)
            if dist < max_depth:
                for neighbor in sorted(adjacency.get(aid, ())):
                    if neighbor not in visited:
                        queue.append((neighbor, dist + 1))

        cone_atoms = sorted(
            (atom_by_id[aid] for aid in included_ids),
            key=lambda atom: atom.id,
        )
        cone_relations = sorted(
            (
                rel
                for rel in self._relations
                if rel.target_id in included_ids
                and all(p in included_ids for p in rel.effective_premise_ids)
            ),
            key=lambda rel: rel.relation_id,
        )
        return cone_atoms, cone_relations, tuple(sorted(excluded_suppositional))

    def contrastive_anchors(
        self,
        entity_ids: tuple[str, ...],
        *,
        perspective: str,
    ) -> list[TheoryAtom]:
        """Return polarity-opposed asserted atoms sharing canonical ``L2Entity`` referents.

        Parameters
        ----------
        entity_ids : tuple of str
            Canonical ``L2Entity`` identifiers to anchor contrastive claims.
        perspective : str
            Perspective filter applied alongside ``intensional_mode == "asserted"``.

        Returns
        -------
        list of TheoryAtom
            Contrastive asserted atoms ordered deterministically by ``id``.
        """
        target_entities = set(entity_ids)
        if not target_entities:
            return []

        candidates = [
            atom
            for atom in self._atoms
            if atom.intensional_mode == "asserted"
            and atom_matches_perspective(atom, perspective)
            and bool(set(atom.entity_ids) & target_entities)
        ]
        if not candidates:
            return []

        cand_by_id = {atom.id: atom for atom in candidates}
        matched_ids: set[str] = set()
        pos_incident: set[str] = set()
        neg_incident: set[str] = set()

        for rel in self._relations:
            pol = rel.polarity
            endpoints = (*rel.effective_premise_ids, rel.target_id)
            if pol < 0:
                if rel.target_id in cand_by_id:
                    target_ents = (
                        set(cand_by_id[rel.target_id].entity_ids) & target_entities
                    )
                    for premise_id in rel.effective_premise_ids:
                        if premise_id in cand_by_id and (
                            set(cand_by_id[premise_id].entity_ids) & target_ents
                        ):
                            matched_ids.add(premise_id)
                            matched_ids.add(rel.target_id)
                for aid in endpoints:
                    if aid in cand_by_id:
                        neg_incident.add(aid)
            elif pol > 0:
                for aid in endpoints:
                    if aid in cand_by_id:
                        pos_incident.add(aid)

        for eid in target_entities:
            sharing = [atom.id for atom in candidates if eid in atom.entity_ids]
            neg_sharing = [aid for aid in sharing if aid in neg_incident]
            pos_sharing = [aid for aid in sharing if aid in pos_incident]
            if neg_sharing and pos_sharing:
                matched_ids.update(neg_sharing)
                matched_ids.update(pos_sharing)

        return sorted(
            (cand_by_id[aid] for aid in matched_ids), key=lambda atom: atom.id
        )


@dataclass(slots=True)
class ProjectedL2State:
    """Canonicalized Layer-2 state projected from artifact envelopes."""

    entities: list[L2Entity] = field(default_factory=list)
    local_triples: list[L2Triple] = field(default_factory=list)
    entity_count_by_type: dict[str, int] = field(default_factory=dict)
    entity_envelopes_by_id: dict[str, list[str]] = field(default_factory=dict)
    entity_mentions_by_id: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    alias_map: dict[str, str] = field(default_factory=dict)
    retired_entity_ids: set[str] = field(default_factory=set)
    equivalence_clusters: dict[str, frozenset[str]] = field(default_factory=dict)
    consumed_artifact_ids: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ProjectedEpistemicState:
    """Full cumulative L1-L4 epistemic state projected purely from artifact payloads."""

    documents: list[L1Document] = field(default_factory=list)
    chunks: list[L1Chunk] = field(default_factory=list)
    entities: list[L2Entity] = field(default_factory=list)
    local_triples: list[L2Triple] = field(default_factory=list)
    entity_count_by_type: dict[str, int] = field(default_factory=dict)
    global_triples: list[L2Triple] = field(default_factory=list)
    relation_type_distribution: dict[str, int] = field(default_factory=dict)
    theory_atoms: list[TheoryAtom] = field(default_factory=list)
    theory_relations: list[TheoryRelation] = field(default_factory=list)
    fusion_decisions: list[FusionDecisionPayload] = field(default_factory=list)
    canonical_theory_atoms: list[TheoryAtom] = field(default_factory=list)
    canonical_theory_relations: list[TheoryRelation] = field(default_factory=list)
    entity_envelopes_by_id: dict[str, list[str]] = field(default_factory=dict)
    entity_mentions_by_id: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    theoretical_enrichments: list[TheoreticalEnrichmentPayload] = field(
        default_factory=list
    )
    epistemic_deficits: list[EpistemicDeficitPayload] = field(default_factory=list)
    l2_alias_map: dict[str, str] = field(default_factory=dict)
    l2_equivalence_clusters: dict[str, frozenset[str]] = field(default_factory=dict)
    l3_alias_map: dict[str, str] = field(default_factory=dict)
    l3_fusion_clusters: dict[str, frozenset[str]] = field(default_factory=dict)
    consumed_artifact_ids: list[str] = field(default_factory=list)

    def to_subgraph_query(self) -> ProjectedTheorySubgraphQuery:
        """Build a :class:`ProjectedTheorySubgraphQuery` over canonical L3 state.

        Returns
        -------
        ProjectedTheorySubgraphQuery
            Query engine backed by canonical (or fallback raw) L3 state.
        """
        atoms = self.canonical_theory_atoms or self.theory_atoms
        relations = self.canonical_theory_relations or self.theory_relations
        return ProjectedTheorySubgraphQuery(atoms=atoms, relations=relations)

    def poset_ancestors(self, atom_ids: tuple[str, ...]) -> list[TheoryAtom]:
        """Delegate specialization poset ancestor query to :class:`ProjectedTheorySubgraphQuery`."""
        return self.to_subgraph_query().poset_ancestors(atom_ids)

    def k_hop_cone(
        self,
        atom_ids: tuple[str, ...],
        *,
        perspective: str,
        depth: int = 2,
    ) -> tuple[list[TheoryAtom], list[TheoryRelation], tuple[str, ...]]:
        """Delegate perspective-filtered k-hop cone query to :class:`ProjectedTheorySubgraphQuery`."""
        return self.to_subgraph_query().k_hop_cone(
            atom_ids, perspective=perspective, depth=depth
        )

    def contrastive_anchors(
        self,
        entity_ids: tuple[str, ...],
        *,
        perspective: str,
    ) -> list[TheoryAtom]:
        """Delegate contrastive anchor lookup to :class:`ProjectedTheorySubgraphQuery`."""
        return self.to_subgraph_query().contrastive_anchors(
            entity_ids, perspective=perspective
        )


def _as_collection(
    collection: ReadOnlyArtifactCollection | Iterable[ArtifactEnvelope[Any]],
) -> ReadOnlyArtifactCollection:
    """Normalize an artifact envelope iterable into a :class:`ReadOnlyArtifactCollection`."""
    if isinstance(collection, ReadOnlyArtifactCollection):
        return collection
    return ReadOnlyArtifactCollection(collection)


class ArtifactStateProjector:
    """Stateless projector hydrating canonical L1-L4 domain state from artifact envelopes."""

    @staticmethod
    def project_l1(
        collection: ReadOnlyArtifactCollection | Iterable[ArtifactEnvelope[Any]],
    ) -> tuple[list[L1Document], list[L1Chunk], list[str]]:
        """Hydrate Phase 1 documents and chunks along with consumed artifact IDs.

        Parameters
        ----------
        collection : ReadOnlyArtifactCollection or Iterable of ArtifactEnvelope
            Source artifact collection.

        Returns
        -------
        tuple of (list of L1Document, list of L1Chunk, list of str)
            Hydrated L1 documents, chunks, and consumed artifact IDs.
        """
        coll = _as_collection(collection)
        documents: list[L1Document] = []
        chunks: list[L1Chunk] = []
        consumed_ids: list[str] = []

        for artifact in coll.of_kind(
            ArtifactKind.DOCUMENT, ArtifactKind.CHUNK, latest_only=True
        ):
            consumed_ids.append(artifact.artifact_id)
            payload = artifact.payload
            if artifact.kind == ArtifactKind.DOCUMENT and isinstance(
                payload, DocumentPayload
            ):
                documents.append(DocumentCodec.to_domain(payload))
            elif artifact.kind == ArtifactKind.CHUNK and isinstance(
                payload, ChunkPayload
            ):
                chunks.append(ChunkCodec.to_domain(payload))
        return documents, chunks, consumed_ids

    @staticmethod
    def collect_retired_entity_ids(
        envelopes: Iterable[ArtifactEnvelope[Any]],
        alias_map: dict[str, str],
    ) -> set[str]:
        """Return raw and canonical entity IDs marked retired in ``envelopes``.

        Parameters
        ----------
        envelopes : Iterable of ArtifactEnvelope
            Artifact envelopes to inspect.
        alias_map : dict of str to str
            Stage-4 canonicalization alias mapping.

        Returns
        -------
        set of str
            Retired entity identifiers.
        """
        retired: set[str] = set()
        for artifact in envelopes:
            if (
                artifact.kind == ArtifactKind.LINKED_ENTITY
                and isinstance(artifact.payload, LinkedEntityPayload)
                and artifact.payload.is_retired
            ):
                retired.add(artifact.payload.entity_id)
                retired.add(resolve_alias_chain(artifact.payload.entity_id, alias_map))
        return retired

    @staticmethod
    def canonicalize_triples(
        triples: list[L2Triple],
        alias_map: dict[str, str],
        *,
        retired_entity_ids: set[str] | frozenset[str] = frozenset(),
    ) -> list[L2Triple]:
        """Rewrite triple endpoints via ``alias_map``, drop retired endpoints, and deduplicate.

        Parameters
        ----------
        triples : list of L2Triple
            Raw local or global triples.
        alias_map : dict of str to str
            Stage-4 entity canonicalization mapping.
        retired_entity_ids : set or frozenset of str, optional
            Entity identifiers pruned by consolidation/refinement.

        Returns
        -------
        list of L2Triple
            Canonicalized and deduplicated triples.
        """
        if not alias_map and not retired_entity_ids:
            return list(triples)

        deduped: dict[tuple[str, str, str, str, str | None], L2Triple] = {}
        for triple in triples:
            new_subj = resolve_alias_chain(triple.subject_id, alias_map)
            new_obj = resolve_alias_chain(triple.object_id, alias_map)
            if new_subj in retired_entity_ids or new_obj in retired_entity_ids:
                continue
            if triple.subject_id != triple.object_id and new_subj == new_obj:
                continue
            rewritten = (
                triple.model_copy(update={"subject_id": new_subj, "object_id": new_obj})
                if (new_subj != triple.subject_id or new_obj != triple.object_id)
                else triple
            )
            key = (
                rewritten.subject_id,
                rewritten.predicate,
                rewritten.object_id,
                rewritten.scope,
                rewritten.source_chunk_id if rewritten.scope == "local" else None,
            )
            existing = deduped.get(key)
            if existing is None:
                deduped[key] = rewritten
            else:
                t_confs = [
                    c
                    for c in (existing.confidence, rewritten.confidence)
                    if c is not None
                ]
                best_conf = max(t_confs) if t_confs else existing.confidence
                reranks = [
                    r
                    for r in (existing.rerank_score, rewritten.rerank_score)
                    if r is not None
                ]
                best_rerank = max(reranks) if reranks else None
                deduped[key] = existing.model_copy(
                    update={"confidence": best_conf, "rerank_score": best_rerank}
                )
        return list(deduped.values())

    @classmethod
    def project_l2(
        cls,
        collection: ReadOnlyArtifactCollection | Iterable[ArtifactEnvelope[Any]],
    ) -> ProjectedL2State:
        """Hydrate and canonicalize Stage-2/4/5 L2 entities, mentions, and local triples.

        Parameters
        ----------
        collection : ReadOnlyArtifactCollection or Iterable of ArtifactEnvelope
            Source artifact collection.

        Returns
        -------
        ProjectedL2State
            Canonicalized L2 state with equivalence clusters and consumed artifact IDs.
        """
        coll = _as_collection(collection)
        consumed_ids: list[str] = []
        alias_map: dict[str, str] = {}
        cluster_members: dict[str, set[str]] = {}

        for canon_art in coll.of_kind(ArtifactKind.CANONICALIZATION, latest_only=True):
            consumed_ids.append(canon_art.artifact_id)
            payload = canon_art.payload
            if isinstance(payload, CanonicalizationPayload):
                canon_id = strip_artifact_prefix(payload.canonical_id)
                bucket = cluster_members.setdefault(canon_id, {canon_id})
                for orig_id in payload.original_artifact_ids:
                    clean_orig = strip_artifact_prefix(orig_id)
                    if clean_orig:
                        bucket.add(clean_orig)
                        if clean_orig != canon_id:
                            alias_map[clean_orig] = canon_id

        mention_chunk_ids_by_entity: dict[str, list[str]] = {}
        entity_envelopes_by_id: dict[str, list[str]] = {}
        entity_mentions_by_id: dict[str, list[dict[str, str]]] = {}

        l2_envelopes = coll.of_kind(
            ArtifactKind.ENTITY_MENTION,
            ArtifactKind.LINKED_ENTITY,
            ArtifactKind.LOCAL_RELATION,
            latest_only=True,
        )
        retired_entity_ids = cls.collect_retired_entity_ids(l2_envelopes, alias_map)

        for artifact in l2_envelopes:
            if artifact.kind == ArtifactKind.ENTITY_MENTION and isinstance(
                artifact.payload, EntityMentionPayload
            ):
                consumed_ids.append(artifact.artifact_id)
                payload = artifact.payload
                if payload.is_retired:
                    continue
                raw_eid, parsed_cid = MentionId.parse(payload.mention_id)
                eid = payload.entity_id or raw_eid
                cid = payload.chunk_id or parsed_cid or ""
                canon_eid = resolve_alias_chain(eid, alias_map)
                if eid in retired_entity_ids or canon_eid in retired_entity_ids:
                    continue

                if cid:
                    cids = mention_chunk_ids_by_entity.setdefault(canon_eid, [])
                    if cid not in cids:
                        cids.append(cid)
                if payload.textual_envelope:
                    envs = entity_envelopes_by_id.setdefault(canon_eid, [])
                    if payload.textual_envelope not in envs:
                        envs.append(payload.textual_envelope)
                recs = entity_mentions_by_id.setdefault(canon_eid, [])
                mention_rec = {
                    "mention_id": (
                        f"mention::{canon_eid}::{cid}" if cid else payload.mention_id
                    ),
                    "chunk_id": cid,
                }
                if payload.textual_envelope:
                    mention_rec["textual_envelope"] = payload.textual_envelope
                if mention_rec not in recs:
                    recs.append(mention_rec)

        raw_entities: list[L2Entity] = []
        raw_local_triples: list[L2Triple] = []

        for artifact in l2_envelopes:
            payload = artifact.payload
            if artifact.kind == ArtifactKind.LINKED_ENTITY and isinstance(
                payload, LinkedEntityPayload
            ):
                consumed_ids.append(artifact.artifact_id)
                if not payload.is_retired:
                    raw_entities.append(LinkedEntityCodec.to_domain(payload))
            elif artifact.kind == ArtifactKind.LOCAL_RELATION and isinstance(
                payload, LocalRelationPayload
            ):
                consumed_ids.append(artifact.artifact_id)
                raw_local_triples.append(LocalRelationCodec.to_domain(payload))

        grouped_entities: dict[str, list[L2Entity]] = {}
        for entity in raw_entities:
            canon_id = resolve_alias_chain(entity.id, alias_map)
            grouped_entities.setdefault(canon_id, []).append(entity)

        canonical_entities: list[L2Entity] = []
        entity_count_by_type: dict[str, int] = {}

        for canon_id, group in grouped_entities.items():
            rep = next((e for e in group if e.id == canon_id), group[0])
            merged_chunks: list[str] = []
            for member in group:
                for cid in member.source_chunk_ids:
                    if cid not in merged_chunks:
                        merged_chunks.append(cid)
                if member.textual_envelope:
                    envs = entity_envelopes_by_id.setdefault(canon_id, [])
                    if member.textual_envelope not in envs:
                        envs.append(member.textual_envelope)
            for cid in mention_chunk_ids_by_entity.get(canon_id, []):
                if cid not in merged_chunks:
                    merged_chunks.append(cid)

            description = rep.description or next(
                (m.description for m in group if m.description), None
            )
            textual_envelope = rep.textual_envelope or next(
                (m.textual_envelope for m in group if m.textual_envelope), None
            )
            if not textual_envelope and entity_envelopes_by_id.get(canon_id):
                textual_envelope = entity_envelopes_by_id[canon_id][0]

            is_mature = any(m.is_mature for m in group)
            conf_vals = [m.confidence for m in group if m.confidence is not None]
            max_conf = max(conf_vals) if conf_vals else rep.confidence

            merged_conceptions_by_id: dict[str, EntityConception] = {
                c.id: c for c in rep.conceptions
            }
            for member in group:
                for c in member.conceptions:
                    if c.id not in merged_conceptions_by_id:
                        merged_conceptions_by_id[c.id] = c
            polysemy_variance = (
                rep.polysemy_variance
                if rep.polysemy_variance is not None
                else next(
                    (
                        m.polysemy_variance
                        for m in group
                        if m.polysemy_variance is not None
                    ),
                    None,
                )
            )

            text_anchor = rep.text_anchor or next(
                (m.text_anchor for m in group if m.text_anchor is not None),
                None,
            )

            canon_entity = rep.model_copy(
                update={
                    "id": canon_id,
                    "source_chunk_ids": merged_chunks,
                    "description": description,
                    "textual_envelope": textual_envelope,
                    "text_anchor": text_anchor,
                    "is_mature": is_mature,
                    "confidence": max_conf,
                    "conceptions": list(merged_conceptions_by_id.values()),
                    "polysemy_variance": polysemy_variance,
                }
            )
            canonical_entities.append(canon_entity)
            entity_count_by_type[canon_entity.label] = (
                entity_count_by_type.get(canon_entity.label, 0) + 1
            )

        canonical_local_triples = cls.canonicalize_triples(
            raw_local_triples,
            alias_map,
            retired_entity_ids=retired_entity_ids,
        )
        equivalence_clusters: dict[str, frozenset[str]] = {
            cid: frozenset(members) for cid, members in cluster_members.items()
        }
        return ProjectedL2State(
            entities=canonical_entities,
            local_triples=canonical_local_triples,
            entity_count_by_type=entity_count_by_type,
            entity_envelopes_by_id=entity_envelopes_by_id,
            entity_mentions_by_id=entity_mentions_by_id,
            alias_map=alias_map,
            retired_entity_ids=retired_entity_ids,
            equivalence_clusters=equivalence_clusters,
            consumed_artifact_ids=consumed_ids,
        )

    @staticmethod
    def resolve_l3_atoms_and_relations(
        theory_atoms: list[TheoryAtom],
        theory_relations: list[TheoryRelation],
        fusion_decisions: list[FusionDecisionPayload],
    ) -> tuple[
        list[TheoryAtom],
        list[TheoryRelation],
        dict[str, str],
        dict[str, frozenset[str]],
    ]:
        """Apply Stage-7 ``FusionDecisionPayload`` decisions to produce canonical L3 graph.

        Parameters
        ----------
        theory_atoms : list of TheoryAtom
            Raw theory atoms from Stage 6.
        theory_relations : list of TheoryRelation
            Raw theory relations from Stage 6.
        fusion_decisions : list of FusionDecisionPayload
            Cluster and merge decisions from Stage 7.

        Returns
        -------
        tuple of (list of TheoryAtom, list of TheoryRelation, dict of str to str, dict of str to frozenset of str)
            Canonicalized atoms, canonicalized relations, effective alias map,
            and fusion equivalence clusters keyed by canonical atom ID.
        """
        if not fusion_decisions:
            return list(theory_atoms), list(theory_relations), {}, {}

        atom_alias_map: dict[str, str] = {}
        for decision in fusion_decisions:
            if decision.decision_type not in ("cluster", "merge"):
                continue
            clean_ids = [
                strip_artifact_prefix(aid)
                for aid in decision.artifact_ids
                if strip_artifact_prefix(aid)
            ]
            if len(clean_ids) < 2:
                continue
            canon_id = (
                strip_artifact_prefix(decision.canonical_artifact_id)
                if decision.canonical_artifact_id
                else clean_ids[0]
            )
            for member_id in clean_ids:
                if member_id != canon_id:
                    atom_alias_map[member_id] = canon_id

        if not atom_alias_map:
            return list(theory_atoms), list(theory_relations), {}, {}

        grouped_atoms: dict[str, list[TheoryAtom]] = {}
        for atom in theory_atoms:
            canon_id = resolve_alias_chain(atom.id, atom_alias_map)
            grouped_atoms.setdefault(canon_id, []).append(atom)

        canonical_atoms: list[TheoryAtom] = []
        effective_alias_map: dict[str, str] = {}
        fusion_clusters: dict[str, frozenset[str]] = {}

        for canon_id, group in grouped_atoms.items():
            primary_rep = next((a for a in group if a.id == canon_id), group[0])
            primary_scope = (
                primary_rep.intensional_mode,
                (primary_rep.attributed_to or "").strip().lower(),
            )
            scoped_subgroups: dict[tuple[str, str], list[TheoryAtom]] = {}
            for member in group:
                skey = (
                    member.intensional_mode,
                    (member.attributed_to or "").strip().lower(),
                )
                scoped_subgroups.setdefault(skey, []).append(member)

            for skey, subgroup in scoped_subgroups.items():
                sub_canon_id = canon_id if skey == primary_scope else subgroup[0].id
                rep = next((a for a in subgroup if a.id == sub_canon_id), subgroup[0])
                cluster_ids = {sub_canon_id}
                for member in subgroup:
                    cluster_ids.add(member.id)
                    if member.id != sub_canon_id:
                        effective_alias_map[member.id] = sub_canon_id
                fusion_clusters[sub_canon_id] = frozenset(cluster_ids)

                if len(subgroup) == 1 and rep.id == sub_canon_id:
                    canonical_atoms.append(rep)
                    continue

                merged_entity_ids: list[str] = []
                merged_measurements = list(rep.measurements)
                merged_parameters: dict[str, Any] = dict(rep.parameters)
                for member in subgroup:
                    for eid in member.entity_ids:
                        if eid not in merged_entity_ids:
                            merged_entity_ids.append(eid)
                    for meas in member.measurements:
                        if meas not in merged_measurements:
                            merged_measurements.append(meas)
                    for pk, pv in member.parameters.items():
                        merged_parameters.setdefault(pk, pv)

                conf_vals = [m.confidence for m in subgroup if m.confidence is not None]
                max_conf = max(conf_vals) if conf_vals else rep.confidence
                curated_modals = [
                    m.modal_prior
                    for m in subgroup
                    if m.resolver_type == CURATION_LEDGER_RESOLVER_TYPE
                    and m.modal_prior is not None
                ]
                resolved_members = [
                    m
                    for m in subgroup
                    if (
                        m.resolver_type is not None
                        or m.equilibrium_strength is not None
                    )
                    and m.modal_prior is not None
                ]
                if curated_modals:
                    max_modal = curated_modals[0]
                    resolved_resolver_type = CURATION_LEDGER_RESOLVER_TYPE
                elif resolved_members:
                    chosen = rep if rep in resolved_members else resolved_members[0]
                    max_modal = chosen.modal_prior
                    resolved_resolver_type = chosen.resolver_type
                else:
                    modal_vals = [
                        m.modal_prior for m in subgroup if m.modal_prior is not None
                    ]
                    max_modal = max(modal_vals) if modal_vals else rep.modal_prior
                    resolved_resolver_type = rep.resolver_type
                tenabilities = [
                    m.tenability for m in subgroup if m.tenability is not None
                ]
                tenability = (
                    min(tenabilities, key=lambda t: t.local_score)
                    if tenabilities
                    else rep.tenability
                )
                local_ts_vals = [
                    m.local_tenability
                    for m in subgroup
                    if m.local_tenability is not None
                ]
                if tenabilities:
                    local_ts_vals.extend(t.local_score for t in tenabilities)
                local_ts = min(local_ts_vals) if local_ts_vals else rep.local_tenability

                eq_vals = [
                    m.equilibrium_strength
                    for m in subgroup
                    if m.equilibrium_strength is not None
                ]
                if eq_vals:
                    best_eq = (
                        min(eq_vals)
                        if (local_ts is not None and local_ts < 1.0)
                        else max(eq_vals)
                    )
                else:
                    best_eq = rep.equilibrium_strength

                attributed_to = rep.attributed_to or next(
                    (m.attributed_to for m in subgroup if m.attributed_to),
                    None,
                )
                text_anchor = rep.text_anchor or next(
                    (m.text_anchor for m in subgroup if m.text_anchor is not None),
                    None,
                )
                canonical_atoms.append(
                    rep.model_copy(
                        update={
                            "id": sub_canon_id,
                            "entity_ids": merged_entity_ids,
                            "measurements": merged_measurements,
                            "parameters": merged_parameters,
                            "confidence": max_conf,
                            "equilibrium_strength": best_eq,
                            "modal_prior": max_modal,
                            "resolver_type": resolved_resolver_type,
                            "local_tenability": local_ts,
                            "tenability": tenability,
                            "intensional_mode": rep.intensional_mode,
                            "attributed_to": attributed_to,
                            "text_anchor": text_anchor,
                        }
                    )
                )

        preliminary_relations: list[tuple[TheoryRelation, str]] = []
        rel_id_alias_map: dict[str, str] = {}
        for rel in theory_relations:
            old_rel_id = rel.relation_id
            new_src = resolve_alias_chain(rel.source_id, effective_alias_map)
            new_tgt = resolve_alias_chain(rel.target_id, effective_alias_map)

            new_premises: tuple[str, ...] = ()
            if rel.premise_ids:
                seen_p: set[str] = set()
                cleaned_p: list[str] = []
                for pid in rel.premise_ids:
                    canon_pid = resolve_alias_chain(pid, effective_alias_map)
                    if canon_pid and canon_pid not in seen_p:
                        seen_p.add(canon_pid)
                        cleaned_p.append(canon_pid)
                new_premises = tuple(cleaned_p)
                if new_premises and new_src not in seen_p:
                    new_src = new_premises[0]

            eff_premises = new_premises if new_premises else (new_src,)
            if (
                rel.undercuts_relation_id is None
                and rel.source_id != rel.target_id
                and len(eff_premises) == 1
                and eff_premises[0] == new_tgt
            ):
                continue

            updates: dict[str, Any] = {}
            if new_src != rel.source_id:
                updates["source_id"] = new_src
            if new_tgt != rel.target_id:
                updates["target_id"] = new_tgt
            if new_premises != rel.premise_ids:
                updates["premise_ids"] = new_premises

            rewritten = rel.model_copy(update=updates) if updates else rel
            candidate_new_id = rewritten.relation_id
            if old_rel_id != candidate_new_id:
                rel_id_alias_map[old_rel_id] = candidate_new_id
            if rel.id and rel.id != candidate_new_id:
                rel_id_alias_map[rel.id] = candidate_new_id
            preliminary_relations.append((rewritten, candidate_new_id))

        deduped_relations: dict[
            tuple[tuple[str, ...], str, str, str | None], TheoryRelation
        ] = {}
        for rel, _ in preliminary_relations:
            extra_updates: dict[str, Any] = {}
            if rel.undercuts_relation_id is not None:
                resolved_u = resolve_alias_chain(
                    rel.undercuts_relation_id, rel_id_alias_map
                )
                if resolved_u != rel.undercuts_relation_id:
                    extra_updates["undercuts_relation_id"] = resolved_u
            if rel.target_id in rel_id_alias_map:
                resolved_tgt_rel = resolve_alias_chain(rel.target_id, rel_id_alias_map)
                if resolved_tgt_rel != rel.target_id:
                    extra_updates["target_id"] = resolved_tgt_rel

            final_rel = rel.model_copy(update=extra_updates) if extra_updates else rel
            rkey = (
                final_rel.effective_premise_ids,
                final_rel.relation_type,
                final_rel.target_id,
                final_rel.undercuts_relation_id,
            )
            existing = deduped_relations.get(rkey)
            if existing is None or (final_rel.confidence or 0.0) > (
                existing.confidence or 0.0
            ):
                deduped_relations[rkey] = final_rel

        return (
            canonical_atoms,
            list(deduped_relations.values()),
            effective_alias_map,
            fusion_clusters,
        )

    @staticmethod
    def apply_enrichments(
        atoms: list[TheoryAtom],
        relations: list[TheoryRelation],
        enrichments: list[TheoreticalEnrichmentPayload],
        *,
        schema: SchemaConfig | None = None,
    ) -> tuple[list[TheoryAtom], list[TheoryRelation]]:
        """Overlay theoretical enrichment tenability and equilibrium strengths onto L3 state.

        Parameters
        ----------
        atoms : list of TheoryAtom
            Extracted Layer-3 theory atoms.
        relations : list of TheoryRelation
            Extracted Layer-3 theory relations.
        enrichments : list of TheoreticalEnrichmentPayload
            Theoretical enrichment payloads emitted by enrichment stages.
        schema : SchemaConfig or None, optional
            Active schema configuration; defaults to ``DEFAULT_SCHEMA``.

        Returns
        -------
        tuple of (list of TheoryAtom, list of TheoryRelation)
            Enriched theory atoms and relations.
        """
        if not enrichments:
            return list(atoms), list(relations)

        edge_tenability_map: dict[str, float] = {}
        atom_enrichment_map: dict[str, TheoreticalEnrichmentPayload] = {}
        cluster_enrichment_map: dict[str, TheoreticalEnrichmentPayload] = {}
        equilibrium_map: dict[str, float] = {}

        for enr in enrichments:
            edge_tenability_map.update(enr.edge_tenabilities)
            equilibrium_map.update(enr.equilibrium_strengths)
            cluster_enrichment_map[enr.cluster_id] = enr
            for aid in enr.claimant_atom_ids:
                atom_enrichment_map[aid] = enr

        updated_rels = list(relations)
        if edge_tenability_map:
            updated_rels = []
            for rel in relations:
                rkey = f"{rel.source_id}->{rel.relation_type}->{rel.target_id}"
                if rkey in edge_tenability_map:
                    ts_val = edge_tenability_map[rkey]
                    updated_rels.append(
                        rel.model_copy(update={"edge_tenability": ts_val})
                    )
                else:
                    updated_rels.append(rel)

        active_schema = schema or DEFAULT_SCHEMA
        updated_atoms: list[TheoryAtom] = []
        for atom in atoms:
            enr_match = atom_enrichment_map.get(atom.id)
            if (
                enr_match is None
                and active_schema.resolve_component_partition(atom.component_type)
                != "B"
            ):
                enr_match = cluster_enrichment_map.get(
                    f"cluster-{atom.source_chunk_id}"
                )
            updates: dict[str, Any] = {}
            if enr_match is not None:
                updates["local_tenability"] = enr_match.local_tenability
                if atom.tenability is None:
                    updates["tenability"] = TenabilityResult(
                        local_score=enr_match.local_tenability,
                        edge_scores=dict(enr_match.edge_tenabilities),
                        aggregated_score=enr_match.aggregated_tenability,
                        tightest_blur=enr_match.admissible_blur_delta,
                        is_tenable=enr_match.is_tenable,
                        anomalies=list(enr_match.anomalies),
                    )
                if enr_match.projected_parameters:
                    merged_params = dict(atom.parameters)
                    merged_params.update(enr_match.projected_parameters)
                    updates["parameters"] = merged_params
            if atom.id in equilibrium_map:
                updates["equilibrium_strength"] = equilibrium_map[atom.id]
            if updates:
                updated_atoms.append(atom.model_copy(update=updates))
            else:
                updated_atoms.append(atom)
        return updated_atoms, updated_rels

    @staticmethod
    def project_epistemic_deficits(
        collection: ReadOnlyArtifactCollection | Iterable[ArtifactEnvelope[Any]],
    ) -> tuple[list[EpistemicDeficitPayload], list[str]]:
        """Hydrate latest-by-identity epistemic deficit payloads and artifact IDs.

        Parameters
        ----------
        collection : ReadOnlyArtifactCollection or Iterable of ArtifactEnvelope
            Source artifact collection.

        Returns
        -------
        tuple of (list of EpistemicDeficitPayload, list of str)
            Hydrated epistemic deficit payloads and consumed artifact IDs.
        """
        coll = _as_collection(collection)
        deficits: list[EpistemicDeficitPayload] = []
        consumed_ids: list[str] = []
        for artifact in coll.of_kind(ArtifactKind.EPISTEMIC_DEFICIT, latest_only=True):
            payload = artifact.payload
            if isinstance(payload, EpistemicDeficitPayload):
                consumed_ids.append(artifact.artifact_id)
                deficits.append(payload)
        return deficits, consumed_ids

    @classmethod
    def project_full_state(
        cls,
        collection: ReadOnlyArtifactCollection | Iterable[ArtifactEnvelope[Any]],
        *,
        schema: SchemaConfig | None = None,
    ) -> ProjectedEpistemicState:
        """Project a complete cumulative L1-L4 epistemic state from artifact envelopes.

        Parameters
        ----------
        collection : ReadOnlyArtifactCollection or Iterable of ArtifactEnvelope
            Source artifact collection or envelope iterable.
        schema : SchemaConfig or None, optional
            Active schema configuration; defaults to ``DEFAULT_SCHEMA``.

        Returns
        -------
        ProjectedEpistemicState
            Fully hydrated and canonicalized L1-L4 epistemic state.
        """
        coll = _as_collection(collection)
        documents, chunks, l1_ids = cls.project_l1(coll)
        l2_state = cls.project_l2(coll)

        raw_global_triples: list[L2Triple] = []
        l3_global_ids: list[str] = []
        for artifact in coll.of_kind(ArtifactKind.GLOBAL_RELATION, latest_only=True):
            payload = artifact.payload
            if isinstance(payload, GlobalRelationPayload):
                l3_global_ids.append(artifact.artifact_id)
                raw_global_triples.append(GlobalRelationCodec.to_domain(payload))

        global_triples = cls.canonicalize_triples(
            raw_global_triples,
            l2_state.alias_map,
            retired_entity_ids=l2_state.retired_entity_ids,
        )
        distribution: dict[str, int] = {}
        for triple in global_triples:
            distribution[triple.predicate] = distribution.get(triple.predicate, 0) + 1

        components: list[TheoryAtom] = []
        relations: list[TheoryRelation] = []
        fusion_decisions: list[FusionDecisionPayload] = []
        enrichments: list[TheoreticalEnrichmentPayload] = []
        p4_ids: list[str] = []

        for artifact in coll.of_kind(
            ArtifactKind.THEORY_ATOM,
            ArtifactKind.THEORY_RELATION,
            ArtifactKind.FUSION_DECISION,
            ArtifactKind.THEORETICAL_ENRICHMENT,
            latest_only=True,
        ):
            p4_ids.append(artifact.artifact_id)
            payload = artifact.payload
            if artifact.kind == ArtifactKind.THEORY_ATOM and isinstance(
                payload, TheoryAtomPayload
            ):
                components.append(TheoryAtomCodec.to_domain(payload))
            elif artifact.kind == ArtifactKind.THEORY_RELATION and isinstance(
                payload, TheoryRelationPayload
            ):
                relations.append(TheoryRelationCodec.to_domain(payload))
            elif artifact.kind == ArtifactKind.FUSION_DECISION and isinstance(
                payload, FusionDecisionPayload
            ):
                fusion_decisions.append(payload)
            elif artifact.kind == ArtifactKind.THEORETICAL_ENRICHMENT and isinstance(
                payload, TheoreticalEnrichmentPayload
            ):
                enrichments.append(payload)

        enriched_atoms, enriched_relations = cls.apply_enrichments(
            components, relations, enrichments, schema=schema
        )
        canon_atoms, canon_rels, l3_alias_map, l3_fusion_clusters = (
            cls.resolve_l3_atoms_and_relations(
                enriched_atoms, enriched_relations, fusion_decisions
            )
        )
        deficits, deficit_ids = cls.project_epistemic_deficits(coll)

        return ProjectedEpistemicState(
            documents=documents,
            chunks=chunks,
            entities=l2_state.entities,
            local_triples=l2_state.local_triples,
            entity_count_by_type=l2_state.entity_count_by_type,
            global_triples=global_triples,
            relation_type_distribution=distribution,
            theory_atoms=enriched_atoms,
            theory_relations=enriched_relations,
            fusion_decisions=fusion_decisions,
            canonical_theory_atoms=canon_atoms,
            canonical_theory_relations=canon_rels,
            entity_envelopes_by_id=l2_state.entity_envelopes_by_id,
            entity_mentions_by_id=l2_state.entity_mentions_by_id,
            theoretical_enrichments=enrichments,
            epistemic_deficits=deficits,
            l2_alias_map=l2_state.alias_map,
            l2_equivalence_clusters=l2_state.equivalence_clusters,
            l3_alias_map=l3_alias_map,
            l3_fusion_clusters=l3_fusion_clusters,
            consumed_artifact_ids=[
                *l1_ids,
                *l2_state.consumed_artifact_ids,
                *l3_global_ids,
                *p4_ids,
                *deficit_ids,
            ],
        )


__all__ = [
    "ArtifactStateProjector",
    "ProjectedEpistemicState",
    "ProjectedL2State",
    "ProjectedTheorySubgraphQuery",
    "ReadOnlyArtifactCollection",
    "atom_matches_perspective",
    "resolve_alias_chain",
    "strip_artifact_prefix",
]
