"""Artifact collection, cumulative epistemic state views, and phase execution context.

Implements:
- Identity-keyed versioning (last-write-wins per ``identity_key``) in
  :class:`ArtifactCollection` while preserving full append-only ``history``.
- Canonical L2 entity and triple resolution from :class:`CanonicalizationArtifact`
  envelopes emitted by Phase 3b.
- Canonical L3 theory atom and relation resolution from :class:`FusionDecisionArtifact`
  envelopes emitted by Phase 5.
- Cumulative :class:`EpistemicStateView` hierarchy (:class:`Phase1ArtifactsView`
  through :class:`Phase4ArtifactsView`) with explicit ``consumed_artifact_ids``
  lineage tracking and :meth:`~EpistemicStateView.to_graph_reader` factory.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, cast

from episteme_contracts.artifact_projection import (
    ArtifactStateProjector,
    ProjectedTheorySubgraphQuery,
    ReadOnlyArtifactCollection,
    atom_matches_perspective,
    resolve_alias_chain,
    strip_artifact_prefix,
)
from episteme_contracts.domain import (
    CandidatePair,
    EpistemicDeficit,
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.runs import RunManifest
from episteme_contracts.schema import SchemaConfig

from episteme_pipeline.artifacts.models import (
    ArtifactEnvelope,
    ArtifactKind,
    ArtifactPayload,
    ChunkArtifact,
    DocumentArtifact,
    EntityMentionArtifact,
    EpistemicDeficitArtifact,
    FusionDecisionArtifact,
    GlobalRelationArtifact,
    LinkedEntityArtifact,
    LocalRelationArtifact,
    TheoreticalEnrichmentArtifact,
    TheoryAtomArtifact,
    TheoryRelationArtifact,
)
from episteme_pipeline.artifacts.subgraph_reader import ArtifactSubgraphReader
from episteme_pipeline.runs.fingerprints import is_phase_unchanged

_strip_artifact_prefix = strip_artifact_prefix
_resolve_alias_chain = resolve_alias_chain
_atom_matches_perspective = atom_matches_perspective


class ArtifactCollection(ReadOnlyArtifactCollection):
    """Mutable-history collection of artifact envelopes maintaining identity-keyed lookup.

    Parameters
    ----------
    artifacts : Iterable of ArtifactEnvelope, optional
        Initial sequence of artifact envelopes.
    """

    def __init__(
        self, artifacts: Iterable[ArtifactEnvelope[ArtifactPayload]] = ()
    ) -> None:
        super().__init__(artifacts)

    @property
    def artifacts(self) -> list[ArtifactEnvelope[ArtifactPayload]]:
        """Return the append-only history of artifact envelopes.

        Returns
        -------
        list of ArtifactEnvelope
            All envelopes added to this collection in emission order.
        """
        return self.history

    @artifacts.setter
    def artifacts(self, value: Iterable[ArtifactEnvelope[ArtifactPayload]]) -> None:
        self.history = list(value)
        self.latest_by_identity = {
            (a.identity_key or a.artifact_id): a for a in self.history
        }

    def __iter__(self) -> Iterator[ArtifactEnvelope[ArtifactPayload]]:
        """Iterate over the artifact envelopes in ``history``."""
        return iter(self.history)

    def __getitem__(self, index: int) -> ArtifactEnvelope[ArtifactPayload]:
        """Return the artifact envelope at ``index``."""
        return self.history[index]

    def of_kind(
        self, *kinds: ArtifactKind, latest_only: bool = True
    ) -> list[ArtifactEnvelope[ArtifactPayload]]:
        """Return artifact envelopes matching ``kinds``."""
        return cast(
            list[ArtifactEnvelope[ArtifactPayload]],
            super().of_kind(*kinds, latest_only=latest_only),
        )


def _extract_l1_state(
    collection: ArtifactCollection,
) -> tuple[list[L1Document], list[L1Chunk], list[str]]:
    """Hydrate Phase 1 documents and chunks along with consumed artifact IDs."""
    return ArtifactStateProjector.project_l1(collection)


def _collect_retired_entity_ids(
    envelopes: Iterable[ArtifactEnvelope[ArtifactPayload]],
    alias_map: dict[str, str],
) -> set[str]:
    """Return canonical and raw entity IDs marked retired in ``envelopes``."""
    return ArtifactStateProjector.collect_retired_entity_ids(envelopes, alias_map)


def _extract_l2_state(
    collection: ArtifactCollection,
) -> tuple[
    list[L2Entity],
    list[L2Triple],
    dict[str, int],
    dict[str, list[str]],
    dict[str, list[dict[str, str]]],
    dict[str, str],
    list[str],
]:
    """Hydrate and canonicalize Phase 2 / 3b / 4-maturation L2 state."""
    l2_state = ArtifactStateProjector.project_l2(collection)
    return (
        l2_state.entities,
        l2_state.local_triples,
        l2_state.entity_count_by_type,
        l2_state.entity_envelopes_by_id,
        l2_state.entity_mentions_by_id,
        l2_state.alias_map,
        l2_state.consumed_artifact_ids,
    )


def _canonicalize_triples(
    triples: list[L2Triple],
    alias_map: dict[str, str],
    *,
    retired_entity_ids: set[str] | frozenset[str] = frozenset(),
) -> list[L2Triple]:
    """Rewrite triple endpoints via ``alias_map``, drop retired endpoints, and deduplicate."""
    return ArtifactStateProjector.canonicalize_triples(
        triples,
        alias_map,
        retired_entity_ids=retired_entity_ids,
    )


def _resolve_l3_atoms_and_relations(
    theory_atoms: list[TheoryAtom],
    theory_relations: list[TheoryRelation],
    fusion_decisions: Sequence[FusionDecisionArtifact],
) -> tuple[list[TheoryAtom], list[TheoryRelation]]:
    """Apply Phase 5 ``FusionDecisionArtifact`` decisions to produce canonical L3 graph."""
    canon_atoms, canon_rels, _, _ = (
        ArtifactStateProjector.resolve_l3_atoms_and_relations(
            theory_atoms,
            theory_relations,
            list(fusion_decisions),
        )
    )
    return canon_atoms, canon_rels


def _extract_epistemic_deficits(
    collection: ArtifactCollection,
) -> tuple[list[EpistemicDeficitArtifact], list[str]]:
    """Hydrate latest-by-identity epistemic deficit payloads and artifact IDs."""
    deficits, consumed_ids = ArtifactStateProjector.project_epistemic_deficits(
        collection
    )
    return cast(list[EpistemicDeficitArtifact], deficits), consumed_ids


def _populate_canonical_l3(view: EpistemicStateView) -> None:
    """Resolve canonical L3 atoms and relations if not already populated."""
    if not view.canonical_theory_atoms and view.theory_atoms:
        canon_atoms, canon_rels = _resolve_l3_atoms_and_relations(
            view.theory_atoms, view.theory_relations, view.fusion_decisions
        )
        view.canonical_theory_atoms = canon_atoms
        if not view.canonical_theory_relations:
            view.canonical_theory_relations = canon_rels
    elif not view.canonical_theory_relations and view.theory_relations:
        _, canon_rels = _resolve_l3_atoms_and_relations(
            view.theory_atoms, view.theory_relations, view.fusion_decisions
        )
        view.canonical_theory_relations = canon_rels


def _full_state_kwargs(
    collection: ArtifactCollection,
    *,
    schema: SchemaConfig | None = None,
) -> dict[str, Any]:
    """Assemble full cumulative L1–L4 state plus hydrated epistemic deficits."""
    state = ArtifactStateProjector.project_full_state(collection, schema=schema)
    return {
        "documents": state.documents,
        "chunks": state.chunks,
        "entities": state.entities,
        "local_triples": state.local_triples,
        "entity_count_by_type": state.entity_count_by_type,
        "global_triples": state.global_triples,
        "relation_type_distribution": state.relation_type_distribution,
        "theory_atoms": state.theory_atoms,
        "theory_relations": state.theory_relations,
        "fusion_decisions": cast(list[FusionDecisionArtifact], state.fusion_decisions),
        "canonical_theory_atoms": state.canonical_theory_atoms,
        "canonical_theory_relations": state.canonical_theory_relations,
        "entity_envelopes_by_id": state.entity_envelopes_by_id,
        "entity_mentions_by_id": state.entity_mentions_by_id,
        "theoretical_enrichments": cast(
            list[TheoreticalEnrichmentArtifact], state.theoretical_enrichments
        ),
        "epistemic_deficits": cast(
            list[EpistemicDeficitArtifact], state.epistemic_deficits
        ),
        "consumed_artifact_ids": state.consumed_artifact_ids,
    }


@dataclass(slots=True)
class EpistemicStateView:
    """Base contract for cumulative inter-phase artifact views."""

    _allowed_kinds: ClassVar[tuple[ArtifactKind, ...]] = ()
    allowed_kinds: ClassVar[tuple[ArtifactKind, ...]] = ()

    documents: list[L1Document] = field(default_factory=list)
    chunks: list[L1Chunk] = field(default_factory=list)
    entities: list[L2Entity] = field(default_factory=list)
    local_triples: list[L2Triple] = field(default_factory=list)
    entity_count_by_type: dict[str, int] = field(default_factory=dict)
    global_triples: list[L2Triple] = field(default_factory=list)
    relation_type_distribution: dict[str, int] = field(default_factory=dict)
    theory_atoms: list[TheoryAtom] = field(default_factory=list)
    theory_relations: list[TheoryRelation] = field(default_factory=list)
    fusion_decisions: list[FusionDecisionArtifact] = field(default_factory=list)
    canonical_theory_atoms: list[TheoryAtom] = field(default_factory=list)
    canonical_theory_relations: list[TheoryRelation] = field(default_factory=list)
    entity_envelopes_by_id: dict[str, list[str]] = field(default_factory=dict)
    entity_mentions_by_id: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    theoretical_enrichments: list[TheoreticalEnrichmentArtifact] = field(
        default_factory=list
    )
    epistemic_deficits: list[EpistemicDeficitArtifact] = field(default_factory=list)
    consumed_artifact_ids: list[str] = field(default_factory=list)

    @classmethod
    def from_collection(
        cls,
        collection: ArtifactCollection,
        *,
        schema: SchemaConfig | None = None,
    ) -> EpistemicStateView:
        """Hydrate a full cumulative :class:`EpistemicStateView` including deficits.

        Parameters
        ----------
        collection : ArtifactCollection
            Run artifact collection to hydrate from.
        schema : SchemaConfig or None, optional
            Active schema configuration forwarded to Layer-3 hydration.

        Returns
        -------
        EpistemicStateView
            Hydrated cumulative state view with canonical L2/L3 state and deficits.
        """
        return cls(**_full_state_kwargs(collection, schema=schema))

    def to_domain_deficits(self) -> list[EpistemicDeficit]:
        """Convert hydrated deficit payloads into domain :class:`EpistemicDeficit` models.

        Returns
        -------
        list of EpistemicDeficit
            Hydrated epistemic deficit domain contracts.
        """
        return [deficit.to_domain() for deficit in self.epistemic_deficits]

    def to_graph_reader(self) -> ArtifactSubgraphReader:
        """Build an in-memory :class:`ArtifactSubgraphReader` from this view.

        Returns
        -------
        ArtifactSubgraphReader
            Deterministic in-memory graph reader over this view's state.
        """
        return ArtifactSubgraphReader.from_view(self)

    def _l3_atoms_and_relations(self) -> tuple[list[TheoryAtom], list[TheoryRelation]]:
        """Return canonical L3 atoms/relations with raw L3 fallback.

        Returns
        -------
        tuple of (list of TheoryAtom, list of TheoryRelation)
            Active Layer-3 atoms and relations visible in this state view.
        """
        atoms = self.canonical_theory_atoms or self.theory_atoms
        relations = self.canonical_theory_relations or self.theory_relations
        return atoms, relations

    def _subgraph_query(self) -> ProjectedTheorySubgraphQuery:
        """Build a :class:`ProjectedTheorySubgraphQuery` backed by active L3 state."""
        atoms, relations = self._l3_atoms_and_relations()
        return ProjectedTheorySubgraphQuery(atoms=atoms, relations=relations)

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
        return self._subgraph_query().poset_ancestors(atom_ids)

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
        return self._subgraph_query().k_hop_cone(
            atom_ids, perspective=perspective, depth=depth
        )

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
        return self._subgraph_query().contrastive_anchors(
            entity_ids, perspective=perspective
        )


@dataclass(slots=True)
class Phase1ArtifactsView(EpistemicStateView):
    """Cumulative view of Phase 1 foundation artifacts."""

    _allowed_kinds = (ArtifactKind.DOCUMENT, ArtifactKind.CHUNK)
    allowed_kinds = _allowed_kinds

    @classmethod
    def from_collection(
        cls,
        collection: ArtifactCollection,
        *,
        schema: SchemaConfig | None = None,
    ) -> Phase1ArtifactsView:
        """Hydrate a :class:`Phase1ArtifactsView` from an :class:`ArtifactCollection`."""
        _ = schema
        documents, chunks, consumed_ids = _extract_l1_state(collection)
        return cls(
            documents=documents,
            chunks=chunks,
            consumed_artifact_ids=consumed_ids,
        )


@dataclass(slots=True)
class Phase2ArtifactsView(EpistemicStateView):
    """Cumulative view of Phase 1 + Phase 2 / 3b / 4-maturation artifacts."""

    _allowed_kinds = (
        ArtifactKind.DOCUMENT,
        ArtifactKind.CHUNK,
        ArtifactKind.ENTITY_MENTION,
        ArtifactKind.LINKED_ENTITY,
        ArtifactKind.LOCAL_RELATION,
        ArtifactKind.CANONICALIZATION,
    )
    allowed_kinds = _allowed_kinds

    @classmethod
    def from_collection(
        cls,
        collection: ArtifactCollection,
        *,
        schema: SchemaConfig | None = None,
    ) -> Phase2ArtifactsView:
        """Hydrate a canonicalized :class:`Phase2ArtifactsView` from ``collection``."""
        _ = schema
        documents, chunks, l1_ids = _extract_l1_state(collection)
        (
            entities,
            local_triples,
            entity_count_by_type,
            entity_envelopes_by_id,
            entity_mentions_by_id,
            _alias_map,
            l2_ids,
        ) = _extract_l2_state(collection)
        return cls(
            entities=entities,
            local_triples=local_triples,
            entity_count_by_type=entity_count_by_type,
            documents=documents,
            chunks=chunks,
            entity_envelopes_by_id=entity_envelopes_by_id,
            entity_mentions_by_id=entity_mentions_by_id,
            consumed_artifact_ids=[*l1_ids, *l2_ids],
        )


@dataclass(slots=True)
class Phase3ArtifactsView(EpistemicStateView):
    """Cumulative view of Phase 1 + Phase 2/3b/4-maturation + Phase 3 artifacts."""

    _allowed_kinds = (
        ArtifactKind.DOCUMENT,
        ArtifactKind.CHUNK,
        ArtifactKind.ENTITY_MENTION,
        ArtifactKind.LINKED_ENTITY,
        ArtifactKind.LOCAL_RELATION,
        ArtifactKind.CANONICALIZATION,
        ArtifactKind.GLOBAL_RELATION,
    )
    allowed_kinds = _allowed_kinds

    @classmethod
    def from_collection(
        cls,
        collection: ArtifactCollection,
        *,
        schema: SchemaConfig | None = None,
    ) -> Phase3ArtifactsView:
        """Hydrate a cumulative :class:`Phase3ArtifactsView` from ``collection``."""
        _ = schema
        documents, chunks, l1_ids = _extract_l1_state(collection)
        (
            entities,
            local_triples,
            entity_count_by_type,
            entity_envelopes_by_id,
            entity_mentions_by_id,
            alias_map,
            l2_ids,
        ) = _extract_l2_state(collection)

        raw_global_triples: list[L2Triple] = []
        l3_ids: list[str] = []
        for artifact in collection.of_kind(
            ArtifactKind.GLOBAL_RELATION, latest_only=True
        ):
            payload = artifact.payload
            if isinstance(payload, GlobalRelationArtifact):
                l3_ids.append(artifact.artifact_id)
                raw_global_triples.append(payload.to_domain())

        retired_entity_ids = _collect_retired_entity_ids(
            collection.of_kind(ArtifactKind.LINKED_ENTITY, latest_only=True),
            alias_map,
        )
        global_triples = _canonicalize_triples(
            raw_global_triples,
            alias_map,
            retired_entity_ids=retired_entity_ids,
        )
        distribution: dict[str, int] = {}
        for triple in global_triples:
            distribution[triple.predicate] = distribution.get(triple.predicate, 0) + 1

        return cls(
            global_triples=global_triples,
            relation_type_distribution=distribution,
            chunks=chunks,
            documents=documents,
            entities=entities,
            local_triples=local_triples,
            entity_count_by_type=entity_count_by_type,
            entity_envelopes_by_id=entity_envelopes_by_id,
            entity_mentions_by_id=entity_mentions_by_id,
            consumed_artifact_ids=[*l1_ids, *l2_ids, *l3_ids],
        )


@dataclass(slots=True)
class Phase4ArtifactsView(EpistemicStateView):
    """Cumulative view of Phase 1–5 artifacts including canonical L3 fusion."""

    _allowed_kinds = (
        ArtifactKind.DOCUMENT,
        ArtifactKind.CHUNK,
        ArtifactKind.ENTITY_MENTION,
        ArtifactKind.LINKED_ENTITY,
        ArtifactKind.LOCAL_RELATION,
        ArtifactKind.CANONICALIZATION,
        ArtifactKind.GLOBAL_RELATION,
        ArtifactKind.THEORY_ATOM,
        ArtifactKind.THEORY_RELATION,
        ArtifactKind.FUSION_DECISION,
        ArtifactKind.THEORETICAL_ENRICHMENT,
    )
    allowed_kinds = _allowed_kinds

    def __post_init__(self) -> None:
        _populate_canonical_l3(self)

    @classmethod
    def from_collection(
        cls,
        collection: ArtifactCollection,
        *,
        schema: SchemaConfig | None = None,
    ) -> Phase4ArtifactsView:
        """Hydrate a cumulative :class:`Phase4ArtifactsView` from ``collection``.

        Parameters
        ----------
        collection : ArtifactCollection
            Artifact collection produced by Phases 1–4.
        schema : SchemaConfig or None, optional
            Active schema configuration used to identify empirical observation
            component types during enrichment fallback. Defaults to
            ``DEFAULT_SCHEMA``.

        Returns
        -------
        Phase4ArtifactsView
            Hydrated cumulative Layer-1/2/3 view.
        """
        p3 = Phase3ArtifactsView.from_collection(collection)

        components: list[TheoryAtom] = []
        relations: list[TheoryRelation] = []
        fusion_decisions: list[FusionDecisionArtifact] = []
        enrichments: list[TheoreticalEnrichmentArtifact] = []
        p4_ids: list[str] = []

        for artifact in collection.of_kind(
            ArtifactKind.THEORY_ATOM,
            ArtifactKind.THEORY_RELATION,
            ArtifactKind.FUSION_DECISION,
            ArtifactKind.THEORETICAL_ENRICHMENT,
            latest_only=True,
        ):
            p4_ids.append(artifact.artifact_id)
            payload = artifact.payload
            if artifact.kind == ArtifactKind.THEORY_ATOM and isinstance(
                payload, TheoryAtomArtifact
            ):
                components.append(payload.to_domain())
            elif artifact.kind == ArtifactKind.THEORY_RELATION and isinstance(
                payload, TheoryRelationArtifact
            ):
                relations.append(payload.to_domain())
            elif artifact.kind == ArtifactKind.FUSION_DECISION and isinstance(
                payload, FusionDecisionArtifact
            ):
                fusion_decisions.append(payload)
            elif artifact.kind == ArtifactKind.THEORETICAL_ENRICHMENT and isinstance(
                payload, TheoreticalEnrichmentArtifact
            ):
                enrichments.append(payload)

        enriched_atoms, enriched_relations = ArtifactStateProjector.apply_enrichments(
            components,
            relations,
            cast(list[Any], enrichments),
            schema=schema,
        )
        canon_atoms, canon_rels = _resolve_l3_atoms_and_relations(
            enriched_atoms, enriched_relations, fusion_decisions
        )

        return cls(
            theory_atoms=enriched_atoms,
            theory_relations=enriched_relations,
            fusion_decisions=fusion_decisions,
            canonical_theory_atoms=canon_atoms,
            canonical_theory_relations=canon_rels,
            documents=p3.documents,
            chunks=p3.chunks,
            entities=p3.entities,
            local_triples=p3.local_triples,
            entity_count_by_type=p3.entity_count_by_type,
            global_triples=p3.global_triples,
            relation_type_distribution=p3.relation_type_distribution,
            entity_envelopes_by_id=p3.entity_envelopes_by_id,
            entity_mentions_by_id=p3.entity_mentions_by_id,
            theoretical_enrichments=enrichments,
            consumed_artifact_ids=[*p3.consumed_artifact_ids, *p4_ids],
        )


Phase5ArtifactsView = Phase4ArtifactsView


@dataclass(slots=True)
class TheoreticalEnrichmentArtifactsView:
    """Artifact view for theoretical enrichment and tenability evaluation results.

    Parameters
    ----------
    enrichments : list of TheoreticalEnrichmentArtifact
        Enrichment and tenability score artifacts.
    """

    _allowed_kinds = (ArtifactKind.THEORETICAL_ENRICHMENT,)
    allowed_kinds = _allowed_kinds

    enrichments: list[TheoreticalEnrichmentArtifact] = field(default_factory=list)
    consumed_artifact_ids: list[str] = field(default_factory=list)

    @classmethod
    def from_collection(
        cls,
        collection: ArtifactCollection,
        *,
        schema: SchemaConfig | None = None,
    ) -> TheoreticalEnrichmentArtifactsView:
        """Construct the view from an artifact collection."""
        _ = schema
        enrichments: list[TheoreticalEnrichmentArtifact] = []
        consumed_ids: list[str] = []
        for artifact in collection.of_kind(*cls._allowed_kinds, latest_only=True):
            payload = artifact.payload
            if isinstance(payload, TheoreticalEnrichmentArtifact):
                consumed_ids.append(artifact.artifact_id)
                enrichments.append(payload)
        return cls(enrichments=enrichments, consumed_artifact_ids=consumed_ids)


@dataclass(slots=True)
class EpistemicDeficitArtifactsView(EpistemicStateView):
    """Cumulative view including L1–L4 artifacts and top-down epistemic deficits.

    Kept separate from forward :class:`Phase1ArtifactsView` through
    :class:`Phase4ArtifactsView` so :class:`WorkflowDAG` preserves strict forward
    acyclicity while top-down refinement coordinators receive complete state
    and active :class:`EpistemicDeficitArtifact` payloads.
    """

    _allowed_kinds = (
        *Phase4ArtifactsView._allowed_kinds,
        ArtifactKind.EPISTEMIC_DEFICIT,
    )
    allowed_kinds = _allowed_kinds

    def __post_init__(self) -> None:
        _populate_canonical_l3(self)

    @classmethod
    def from_collection(
        cls,
        collection: ArtifactCollection,
        *,
        schema: SchemaConfig | None = None,
    ) -> EpistemicDeficitArtifactsView:
        """Hydrate an :class:`EpistemicDeficitArtifactsView` from ``collection``.

        Parameters
        ----------
        collection : ArtifactCollection
            Run artifact collection containing L1–L4 and epistemic deficit artifacts.
        schema : SchemaConfig or None, optional
            Active schema configuration forwarded to Layer-3 hydration.

        Returns
        -------
        EpistemicDeficitArtifactsView
            Hydrated refinement view.
        """
        return cls(**_full_state_kwargs(collection, schema=schema))


@dataclass(slots=True)
class ArtifactExecutionContext:
    """Per-phase execution context carrying run metadata and upstream artifacts.

    Parameters
    ----------
    run_id : str
        Unique run identifier.
    manifest : RunManifest
        Run manifest.
    pipeline_input : PipelineInput
        Initial pipeline input contract.
    previous : ArtifactCollection or None, optional
        Cumulative artifact collection from completed upstream phases.
    lineage_fingerprint : str or None, optional
        Deterministic lineage fingerprint for the currently executing phase.
    prior_artifacts : ArtifactCollection or None, optional
        Cumulative artifact collection hydrated from historical parent run lineage.
    prior_manifest : RunManifest or None, optional
        RunManifest of the immediate parent or resume run.
    """

    run_id: str
    manifest: RunManifest
    pipeline_input: PipelineInput
    previous: ArtifactCollection | None = None
    lineage_fingerprint: str | None = None
    prior_artifacts: ArtifactCollection | None = None
    prior_manifest: RunManifest | None = None

    def hydrator(
        self,
        phase_key: str,
        phase_name: str,
    ) -> ArtifactHydrator:
        """Construct an ArtifactHydrator bound to this execution context.

        Parameters
        ----------
        phase_key : str
            Unique machine phase key (e.g. 'phase1', 'phase4').
        phase_name : str
            Canonical phase name (e.g. 'Phase 1: Data Foundation').

        Returns
        -------
        ArtifactHydrator
            Bound hydrator instance.
        """
        return ArtifactHydrator(self, phase_key, phase_name)


@dataclass(frozen=True, slots=True)
class IncrementalRetentionScope:
    """Retention scope defining unchanged documents, chunks, and entities across runs.

    Parameters
    ----------
    unchanged_doc_ids : frozenset of str
        Identifiers of documents whose SHA-256 fingerprints did not change.
    unchanged_chunk_ids : frozenset of str
        Identifiers of chunks belonging to unchanged documents.
    unmodified_prior_entity_chunks : dict of str to frozenset of str
        Map of entity ID to its prior source chunk IDs, populated only for entities
        whose entire evidence set fell strictly within unchanged chunks.
    """

    unchanged_doc_ids: frozenset[str]
    unchanged_chunk_ids: frozenset[str]
    unmodified_prior_entity_chunks: dict[str, frozenset[str]]

    @classmethod
    def from_context(
        cls,
        context: ArtifactExecutionContext,
        chunks: Sequence[L1Chunk] | None = None,
    ) -> IncrementalRetentionScope:
        """Construct an IncrementalRetentionScope from execution context and optional chunks.

        Parameters
        ----------
        context : ArtifactExecutionContext
            Phase execution context containing current and prior manifests and artifacts.
        chunks : Sequence of L1Chunk, optional
            Input chunks from current run. If None, unchanged_chunk_ids remains empty.

        Returns
        -------
        IncrementalRetentionScope
            Calculated retention scope.
        """
        prior_manifest = context.prior_manifest
        curr_manifest = context.manifest
        prior_artifacts = context.prior_artifacts

        if prior_manifest is None or curr_manifest is None:
            return cls(frozenset(), frozenset(), {})

        prior_fps = prior_manifest.document_fingerprints
        curr_fps = curr_manifest.document_fingerprints
        unchanged_doc_ids = frozenset(
            d_id for d_id, fp in curr_fps.items() if prior_fps.get(d_id) == fp
        )

        unchanged_chunk_ids = (
            frozenset(c.id for c in chunks if c.source_doc_id in unchanged_doc_ids)
            if chunks is not None
            else frozenset()
        )

        unmodified_prior_entity_chunks: dict[str, frozenset[str]] = {}
        if prior_artifacts is not None and unchanged_chunk_ids:
            for art in prior_artifacts.latest_by_identity.values():
                if (
                    isinstance(art.payload, LinkedEntityArtifact)
                    and not art.payload.is_retired
                ):
                    cids = frozenset(art.payload.source_chunk_ids)
                    if cids and cids.issubset(unchanged_chunk_ids):
                        unmodified_prior_entity_chunks[art.payload.entity_id] = cids

        return cls(
            unchanged_doc_ids, unchanged_chunk_ids, unmodified_prior_entity_chunks
        )


@dataclass(frozen=True, slots=True)
class Phase1HydrationResult:
    """Result of Phase 1 artifact hydration.

    Parameters
    ----------
    delta_source_paths : list of str
        Source document paths requiring ingestion and chunking.
    retained_artifacts : list of ArtifactEnvelope
        Retained DocumentArtifact and ChunkArtifact envelopes from unchanged documents.
    """

    delta_source_paths: list[str]
    retained_artifacts: list[ArtifactEnvelope]


@dataclass(frozen=True, slots=True)
class Phase2HydrationResult:
    """Result of Phase 2 artifact hydration.

    Parameters
    ----------
    delta_chunks : list of L1Chunk
        Chunks requiring entity extraction and local relation discovery.
    entities : list of L2Entity
        Surviving hydrated entities with pruned source chunk IDs.
    triples : list of L2Triple
        Surviving hydrated local triples connecting surviving entities within unchanged chunks.
    mention_envelopes : dict of tuple of (str, str) to str
        Mapping from (entity_id, chunk_id) to mention textual envelope.
    """

    delta_chunks: list[L1Chunk]
    entities: list[L2Entity]
    triples: list[L2Triple]
    mention_envelopes: dict[tuple[str, str], str]


@dataclass(frozen=True, slots=True)
class Phase3HydrationResult:
    """Result of Phase 3 artifact hydration.

    Parameters
    ----------
    delta_candidates : list of CandidatePair
        Candidate entity pairs requiring global relation extraction.
    hydrated_triples : list of L2Triple
        Retained global relation triples between unchanged entities.
    """

    delta_candidates: list[CandidatePair]
    hydrated_triples: list[L2Triple]


@dataclass(frozen=True, slots=True)
class Phase4HydrationResult:
    """Result of Phase 4 artifact hydration.

    Parameters
    ----------
    delta_chunks : list of L1Chunk
        Chunks requiring argument component extraction.
    components : list of TheoryAtom
        Hydrated argument components from unchanged chunks.
    local_relations : list of TheoryRelation
        Hydrated local argument relations connecting surviving components.
    """

    delta_chunks: list[L1Chunk]
    components: list[TheoryAtom]
    local_relations: list[TheoryRelation]


class ArtifactHydrator:
    """Strategy engine orchestrating declarative artifact hydration across incremental runs.

    Parameters
    ----------
    context : ArtifactExecutionContext
        Phase execution context containing current and prior run manifests and artifacts.
    phase_key : str
        Unique machine phase key (e.g., 'phase1', 'phase4').
    phase_name : str
        Canonical phase name (e.g., 'Phase 1: Data Foundation').
    """

    def __init__(
        self,
        context: ArtifactExecutionContext,
        phase_key: str,
        phase_name: str,
    ) -> None:
        self.context = context
        self.phase_key = phase_key
        self.phase_name = phase_name

    @property
    def can_hydrate(self) -> bool:
        """Check if prior artifacts and manifests exist and phase configuration and ledger are unchanged."""
        return (
            self.context.prior_artifacts is not None
            and self.context.prior_manifest is not None
            and self.context.manifest.curation_ledger_fingerprint
            == self.context.prior_manifest.curation_ledger_fingerprint
            and is_phase_unchanged(
                self.context.manifest,
                self.context.prior_manifest,
                self.phase_key,
                self.phase_name,
            )
        )

    def hydrate_phase1(self, source_paths: Sequence[str]) -> Phase1HydrationResult:
        """Hydrate Phase 1 document and chunk artifacts for unchanged source files.

        Parameters
        ----------
        source_paths : Sequence of str
            Input source document file paths.

        Returns
        -------
        Phase1HydrationResult
            Delta source paths to process and retained artifact envelopes.
        """
        if (
            not self.can_hydrate
            or self.context.prior_artifacts is None
            or self.context.prior_manifest is None
        ):
            return Phase1HydrationResult(
                delta_source_paths=list(source_paths), retained_artifacts=[]
            )

        from episteme_pipeline.phases.phase1_foundation.provenance import doc_id

        prior_artifacts = self.context.prior_artifacts

        retained: list[ArtifactEnvelope] = []
        delta_paths: list[str] = []

        prior_fps = self.context.prior_manifest.document_fingerprints
        curr_fps = self.context.manifest.document_fingerprints

        for source_path in source_paths:
            p = Path(source_path)
            d_id = doc_id(p)
            p_str = str(source_path)
            curr_fp = curr_fps.get(d_id) or curr_fps.get(p_str)
            prior_fp = prior_fps.get(d_id) or prior_fps.get(p_str)

            if curr_fp and prior_fp and curr_fp == prior_fp:
                doc_arts = [
                    a
                    for a in prior_artifacts.artifacts
                    if a.kind == ArtifactKind.DOCUMENT
                    and (
                        (
                            isinstance(a.payload, DocumentArtifact)
                            and a.payload.document_id == d_id
                        )
                        or a.provenance.source_document_id == d_id
                        or a.provenance.source_path == p_str
                    )
                ]
                chunk_arts = [
                    a
                    for a in prior_artifacts.artifacts
                    if a.kind == ArtifactKind.CHUNK
                    and (
                        (
                            isinstance(a.payload, ChunkArtifact)
                            and a.payload.document_id == d_id
                        )
                        or a.provenance.source_document_id == d_id
                    )
                ]
                if doc_arts and chunk_arts:
                    for da in doc_arts:
                        retained.append(
                            da.model_copy(update={"run_id": self.context.run_id})
                        )
                    for ca in chunk_arts:
                        retained.append(
                            ca.model_copy(update={"run_id": self.context.run_id})
                        )
                    continue
            delta_paths.append(source_path)

        return Phase1HydrationResult(
            delta_source_paths=delta_paths, retained_artifacts=retained
        )

    def hydrate_phase2(self, chunks: Sequence[L1Chunk]) -> Phase2HydrationResult:
        """Hydrate Phase 2 entities, mentions, and local triples for unchanged chunks.

        Parameters
        ----------
        chunks : Sequence of L1Chunk
            Input chunks from Phase 1.

        Returns
        -------
        Phase2HydrationResult
            Delta chunks to process, surviving entities, surviving local triples, and mention envelopes.
        """
        if not self.can_hydrate or self.context.prior_artifacts is None:
            return Phase2HydrationResult(
                delta_chunks=list(chunks),
                entities=[],
                triples=[],
                mention_envelopes={},
            )

        scope = IncrementalRetentionScope.from_context(self.context, chunks=chunks)
        prior_artifacts = self.context.prior_artifacts

        surviving_entities: list[L2Entity] = []
        for art in prior_artifacts.latest_by_identity.values():
            if (
                isinstance(art.payload, LinkedEntityArtifact)
                and not art.payload.is_retired
            ):
                ent = art.payload.to_domain()
                valid_chunks = [
                    cid
                    for cid in ent.source_chunk_ids
                    if cid in scope.unchanged_chunk_ids
                ]
                if valid_chunks:
                    hydrated_ent = ent.model_copy(
                        update={"source_chunk_ids": valid_chunks}
                    )
                    surviving_entities.append(hydrated_ent)

        surviving_entity_ids = {e.id for e in surviving_entities}

        mention_envelopes: dict[tuple[str, str], str] = {}
        for art in prior_artifacts.latest_by_identity.values():
            if (  # noqa: SIM102 baseline
                isinstance(art.payload, EntityMentionArtifact)
                and not art.payload.is_retired
            ):
                if art.payload.chunk_id in scope.unchanged_chunk_ids:
                    eid = art.payload.entity_id or art.payload.mention_id
                    if eid in surviving_entity_ids:
                        mention_envelopes[(eid, art.payload.chunk_id)] = (
                            art.payload.textual_envelope or ""
                        )

        surviving_triples: list[L2Triple] = []
        for art in prior_artifacts.artifacts:
            if isinstance(art.payload, LocalRelationArtifact):
                triple = art.payload.to_domain()
                if (
                    triple.source_chunk_id in scope.unchanged_chunk_ids
                    and triple.subject_id in surviving_entity_ids
                    and triple.object_id in surviving_entity_ids
                ):
                    surviving_triples.append(triple)

        delta_chunks = [c for c in chunks if c.id not in scope.unchanged_chunk_ids]

        return Phase2HydrationResult(
            delta_chunks=delta_chunks,
            entities=surviving_entities,
            triples=surviving_triples,
            mention_envelopes=mention_envelopes,
        )

    def hydrate_phase3(
        self,
        candidates: Sequence[CandidatePair],
        entities: Sequence[L2Entity],
        chunks: Sequence[L1Chunk],
    ) -> Phase3HydrationResult:
        """Hydrate Phase 3 global relation triples and filter candidate pairs via bidirectional invariant.

        Parameters
        ----------
        candidates : Sequence of CandidatePair
            All candidate entity pairs generated for the current run.
        entities : Sequence of L2Entity
            All current entities.
        chunks : Sequence of L1Chunk
            Input chunks from Phase 1.

        Returns
        -------
        Phase3HydrationResult
            Filtered delta candidate pairs and hydrated global relation triples.
        """
        if not self.can_hydrate or self.context.prior_artifacts is None:
            return Phase3HydrationResult(
                delta_candidates=list(candidates),
                hydrated_triples=[],
            )

        scope = IncrementalRetentionScope.from_context(self.context, chunks=chunks)
        prior_artifacts = self.context.prior_artifacts

        has_prior_entities = any(
            isinstance(art.payload, LinkedEntityArtifact)
            for art in prior_artifacts.artifacts
        )

        if has_prior_entities:
            prior_only = {
                e.id
                for e in entities
                if e.id in scope.unmodified_prior_entity_chunks
                and frozenset(e.source_chunk_ids)
                == scope.unmodified_prior_entity_chunks[e.id]
            }
        else:
            prior_only = {
                e.id
                for e in entities
                if e.source_chunk_ids
                and all(cid in scope.unchanged_chunk_ids for cid in e.source_chunk_ids)
            }

        delta_candidates = [
            c
            for c in candidates
            if c.entity_a.id not in prior_only or c.entity_b.id not in prior_only
        ]

        hydrated_triples: list[L2Triple] = []
        for art in prior_artifacts.artifacts:
            if isinstance(art.payload, GlobalRelationArtifact):  # noqa: SIM102 baseline
                if (
                    art.payload.subject_entity_id in prior_only
                    and art.payload.object_entity_id in prior_only
                ):
                    hydrated_triples.append(art.payload.to_domain())

        return Phase3HydrationResult(
            delta_candidates=delta_candidates,
            hydrated_triples=hydrated_triples,
        )

    def hydrate_phase4(self, chunks: Sequence[L1Chunk]) -> Phase4HydrationResult:
        """Hydrate Phase 4 argument components and local relations for unchanged chunks.

        Parameters
        ----------
        chunks : Sequence of L1Chunk
            Input chunks from Phase 1.

        Returns
        -------
        Phase4HydrationResult
            Delta chunks to process, hydrated argument components, and surviving local relations.
        """
        if not self.can_hydrate or self.context.prior_artifacts is None:
            return Phase4HydrationResult(
                delta_chunks=list(chunks),
                components=[],
                local_relations=[],
            )

        scope = IncrementalRetentionScope.from_context(self.context, chunks=chunks)
        prior_artifacts = self.context.prior_artifacts

        hydrated_components: list[TheoryAtom] = []
        for art in prior_artifacts.artifacts:
            if isinstance(art.payload, TheoryAtomArtifact):
                atom = art.payload.to_domain()
                if atom.source_chunk_id in scope.unchanged_chunk_ids:
                    hydrated_components.append(atom)

        surviving_atom_ids = {atom.id for atom in hydrated_components}

        candidate_local_rels: list[TheoryRelation] = []
        for art in prior_artifacts.artifacts:
            if isinstance(art.payload, TheoryRelationArtifact):
                rel = art.payload.to_domain()
                prov_chunk = art.provenance.source_chunk_id if art.provenance else None
                chunk_ok = prov_chunk is None or prov_chunk in scope.unchanged_chunk_ids
                if rel.scope == "local" and chunk_ok:
                    candidate_local_rels.append(rel)

        # Fixed-point hydration so reified relations and undercutters/backings
        # referencing surviving relation IDs are retained consistently.
        hydrated_local_relations: list[TheoryRelation] = []
        surviving_rel_ids: set[str] = set()
        remaining = list(candidate_local_rels)
        while remaining:
            progressed = False
            next_remaining: list[TheoryRelation] = []
            valid_targets = surviving_atom_ids | surviving_rel_ids
            for rel in remaining:
                premises_ok = all(
                    pid in surviving_atom_ids for pid in rel.effective_premise_ids
                )
                if not premises_ok:
                    continue
                target_ok = rel.target_id in valid_targets
                undercut_ok = (
                    rel.undercuts_relation_id is None
                    or rel.undercuts_relation_id in surviving_rel_ids
                )
                if target_ok and undercut_ok:
                    hydrated_local_relations.append(rel)
                    surviving_rel_ids.add(rel.relation_id)
                    if rel.id:
                        surviving_rel_ids.add(rel.id)
                    progressed = True
                else:
                    next_remaining.append(rel)
            if not progressed:
                break
            remaining = next_remaining

        delta_chunks = [c for c in chunks if c.id not in scope.unchanged_chunk_ids]

        return Phase4HydrationResult(
            delta_chunks=delta_chunks,
            components=hydrated_components,
            local_relations=hydrated_local_relations,
        )
