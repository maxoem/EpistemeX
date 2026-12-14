"""Read-only SRP role-view implementations wrapping projected run state.

Each view exposes strictly the slice required by its domain evaluators under
:mod:`episteme_contracts.protocols.evaluation` and provides deterministic
``content_fingerprint()`` hashes for alignment caching.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any, Literal

from episteme_contracts.artifact_payloads import TheoreticalEnrichmentPayload
from episteme_contracts.artifact_projection import (
    ProjectedEpistemicState,
    ProjectedTheorySubgraphQuery,
    atom_matches_perspective,
)
from episteme_contracts.domain import (
    EntityConception,
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TheoryAtom,
    TheoryNet,
    TheoryRelation,
)
from episteme_contracts.evaluation import (
    AnchoredAssertion,
    ConformalDecisionRecord,
    CostLatencyProfile,
    ReifiedInferenceView,
    ScenarioSummary,
    TenabilitySummary,
    VerificationVerdictSummary,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.protocols.evaluation import TheoryNetView
from episteme_contracts.protocols.query import GraphReader, TheorySubgraphQuery
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig
from episteme_contracts.signatures import FormalSignatureLedger
from epistemetrics.adapters.contracts import theory_graph_from_theory_net
from epistemetrics.graph.theory_graph import TheoryGraph


class SnapshotGroundingView:
    """Read-only :class:`GroundingView` over L1 documents, chunks, and span anchors."""

    def __init__(
        self,
        *,
        documents: Sequence[L1Document] = (),
        chunks: Sequence[L1Chunk] = (),
        anchored_spans: Sequence[AnchoredAssertion] = (),
    ) -> None:
        """Initialize the read-only Layer-1 grounding view."""
        self._documents = tuple(sorted(documents, key=lambda doc: doc.id))
        self._chunks = tuple(
            sorted(chunks, key=lambda chunk: (chunk.sequence_index, chunk.id))
        )
        self._anchored_spans = tuple(
            sorted(
                anchored_spans,
                key=lambda span: (span.layer, span.assertion_id),
            )
        )

    @classmethod
    def from_projected_state(
        cls, state: ProjectedEpistemicState
    ) -> SnapshotGroundingView:
        """Construct a :class:`SnapshotGroundingView` from projected L1–L4 state."""
        assertions: list[AnchoredAssertion] = []
        for entity in state.entities:
            if entity.text_anchor is not None or entity.source_chunk_ids:
                assertions.append(
                    AnchoredAssertion(
                        assertion_id=entity.id,
                        layer="L2",
                        text=entity.name,
                        source_chunk_id=(
                            entity.source_chunk_ids[0]
                            if entity.source_chunk_ids
                            else None
                        ),
                        text_anchor=entity.text_anchor,
                    )
                )
        atoms = state.canonical_theory_atoms or state.theory_atoms
        for atom in atoms:
            assertions.append(
                AnchoredAssertion(
                    assertion_id=atom.id,
                    layer="L3",
                    text=atom.text,
                    source_chunk_id=atom.source_chunk_id or None,
                    text_anchor=atom.text_anchor,
                )
            )
        return cls(
            documents=state.documents,
            chunks=state.chunks,
            anchored_spans=assertions,
        )

    def documents(self) -> Sequence[L1Document]:
        """Return ingested Layer-1 documents."""
        return self._documents

    def chunks(self) -> Sequence[L1Chunk]:
        """Return Layer-1 chunks with optional embeddings and text anchors."""
        return self._chunks

    def anchored_spans(self) -> Sequence[AnchoredAssertion]:
        """Return L2/L3 assertions carrying source span/table/formula anchors."""
        return self._anchored_spans

    def content_fingerprint(self) -> str:
        """Return deterministic SHA-256 fingerprint of grounding state."""
        return stable_fingerprint(
            {
                "documents": [doc.model_dump(mode="json") for doc in self._documents],
                "chunks": [
                    chunk.model_dump(mode="json", exclude={"embedding"})
                    for chunk in self._chunks
                ],
                "anchored_spans": [
                    span.model_dump(mode="json") for span in self._anchored_spans
                ],
            }
        )


class SnapshotKnowledgeGraphView:
    """Read-only :class:`KnowledgeGraphView` over canonicalized Stage-4 L2 state."""

    def __init__(
        self,
        *,
        entities: Sequence[L2Entity] = (),
        local_triples: Sequence[L2Triple] = (),
        global_triples: Sequence[L2Triple] = (),
        equivalence_clusters: Mapping[str, frozenset[str]] | None = None,
    ) -> None:
        """Initialize the read-only Layer-2 knowledge graph view."""
        self._entities = tuple(sorted(entities, key=lambda ent: ent.id))
        self._local_triples = tuple(local_triples)
        self._global_triples = tuple(global_triples)
        conceptions_by_id: dict[str, EntityConception] = {}
        for ent in self._entities:
            for conc in ent.conceptions:
                conceptions_by_id.setdefault(conc.id, conc)
        self._conceptions = tuple(
            sorted(conceptions_by_id.values(), key=lambda conc: conc.id)
        )
        frozen_clusters = {
            cid: frozenset(members)
            for cid, members in sorted((equivalence_clusters or {}).items())
        }
        self._equivalence_clusters: Mapping[str, frozenset[str]] = MappingProxyType(
            frozen_clusters
        )

    @classmethod
    def from_projected_state(
        cls, state: ProjectedEpistemicState
    ) -> SnapshotKnowledgeGraphView:
        """Construct a :class:`SnapshotKnowledgeGraphView` from projected state."""
        return cls(
            entities=state.entities,
            local_triples=state.local_triples,
            global_triples=state.global_triples,
            equivalence_clusters=state.l2_equivalence_clusters,
        )

    def entities(self) -> Sequence[L2Entity]:
        """Return canonicalized :math:`\\pi_{L2}` entities."""
        return self._entities

    def conceptions(self) -> Sequence[EntityConception]:
        """Return perspective-stratified entity conceptions."""
        return self._conceptions

    def triples(
        self, scope: Literal["local", "global", "all"] = "all"
    ) -> Sequence[L2Triple]:
        """Return canonicalized Layer-2 triples filtered by ``scope``."""
        if scope == "local":
            return self._local_triples
        if scope == "global":
            return self._global_triples
        return (*self._local_triples, *self._global_triples)

    def equivalence_clusters(self) -> Mapping[str, frozenset[str]]:
        """Return canonical entity ID to merged alias IDs mapping."""
        return self._equivalence_clusters

    def content_fingerprint(self) -> str:
        """Return deterministic SHA-256 fingerprint of canonical L2 state."""
        return stable_fingerprint(
            {
                "entities": [ent.model_dump(mode="json") for ent in self._entities],
                "triples": [
                    triple.model_dump(mode="json") for triple in self.triples("all")
                ],
                "clusters": {
                    cid: sorted(members)
                    for cid, members in self._equivalence_clusters.items()
                },
            }
        )


class SnapshotArgumentGraphView:
    """Read-only :class:`ArgumentGraphView` over canonicalized Stage-7 L3 hypergraphs."""

    def __init__(
        self,
        *,
        atoms: Sequence[TheoryAtom] = (),
        relations: Sequence[TheoryRelation] = (),
        fusion_clusters: Mapping[str, frozenset[str]] | None = None,
        schema: SchemaConfig | None = None,
    ) -> None:
        """Initialize the read-only Layer-3 argument hypergraph view."""
        self._schema = schema or DEFAULT_SCHEMA
        self._atoms = tuple(sorted(atoms, key=lambda atom: atom.id))
        self._relations = tuple(relations)
        self._reified_inferences = tuple(
            ReifiedInferenceView(
                inference_id=rel.relation_id,
                premise_ids=rel.effective_premise_ids,
                target_id=rel.target_id,
                relation_type=rel.relation_type,
                undercuts_relation_id=rel.undercuts_relation_id,
                polarity=self._schema.resolve_edge_polarity(
                    rel.relation_type,
                    weight_support=rel.weight_support,
                    weight_attack=rel.weight_attack,
                    weight=rel.weight,
                ),
                confidence=float(rel.confidence),
            )
            for rel in self._relations
        )
        frozen_clusters = {
            cid: frozenset(members)
            for cid, members in sorted((fusion_clusters or {}).items())
        }
        self._fusion_clusters: Mapping[str, frozenset[str]] = MappingProxyType(
            frozen_clusters
        )

    @classmethod
    def from_projected_state(
        cls,
        state: ProjectedEpistemicState,
        *,
        schema: SchemaConfig | None = None,
    ) -> SnapshotArgumentGraphView:
        """Construct a :class:`SnapshotArgumentGraphView` from projected state."""
        atoms = state.canonical_theory_atoms or state.theory_atoms
        relations = state.canonical_theory_relations or state.theory_relations
        return cls(
            atoms=atoms,
            relations=relations,
            fusion_clusters=state.l3_fusion_clusters,
            schema=schema,
        )

    def atoms(self) -> Sequence[TheoryAtom]:
        """Return canonicalized :math:`\\pi_{L3}` theory atoms."""
        return self._atoms

    def relations(self) -> Sequence[TheoryRelation]:
        """Return canonicalized Layer-3 theory relations."""
        return self._relations

    def reified_inferences(self) -> Sequence[ReifiedInferenceView]:
        """Return reified multi-premise and higher-order inference summaries."""
        return self._reified_inferences

    def atoms_by_perspective(self, perspective: str) -> Sequence[TheoryAtom]:
        """Return theory atoms visible under intensional ``perspective``."""
        return tuple(
            atom for atom in self._atoms if atom_matches_perspective(atom, perspective)
        )

    def fusion_clusters(self) -> Mapping[str, frozenset[str]]:
        """Return canonical atom ID to fused member atom IDs mapping."""
        return self._fusion_clusters

    def content_fingerprint(self) -> str:
        """Return deterministic SHA-256 fingerprint of canonical L3 state."""
        return stable_fingerprint(
            {
                "atoms": [atom.model_dump(mode="json") for atom in self._atoms],
                "relations": [rel.model_dump(mode="json") for rel in self._relations],
                "fusion_clusters": {
                    cid: sorted(members)
                    for cid, members in self._fusion_clusters.items()
                },
            }
        )


class SnapshotTheoryNetView:
    """Read-only :class:`TheoryNetView` exposing ``TheoryNet``, queries, and tenability."""

    def __init__(
        self,
        *,
        theory_net: TheoryNet,
        enrichments: Sequence[TenabilitySummary] = (),
        schema: SchemaConfig | None = None,
    ) -> None:
        """Initialize the read-only Layer-3/4 TheoryNet view."""
        self._theory_net = theory_net
        self._schema = schema or DEFAULT_SCHEMA
        self._subgraph_query = ProjectedTheorySubgraphQuery(
            atoms=theory_net.atoms,
            relations=theory_net.relations,
        )
        self._enrichments = tuple(enrichments)

    @classmethod
    def from_projected_state(
        cls,
        state: ProjectedEpistemicState,
        *,
        schema: SchemaConfig | None = None,
    ) -> SnapshotTheoryNetView:
        """Construct a :class:`SnapshotTheoryNetView` from projected state."""
        atoms = state.canonical_theory_atoms or state.theory_atoms
        relations = state.canonical_theory_relations or state.theory_relations
        net = TheoryNet(atoms=list(atoms), relations=list(relations))
        summaries = [
            cls._summary_from_payload(payload)
            for payload in state.theoretical_enrichments
        ]
        return cls(theory_net=net, enrichments=summaries, schema=schema)

    @staticmethod
    def _summary_from_payload(
        payload: TheoreticalEnrichmentPayload,
    ) -> TenabilitySummary:
        """Project a :class:`TheoreticalEnrichmentPayload` into :class:`TenabilitySummary`."""
        return TenabilitySummary(
            enrichment_id=payload.enrichment_id,
            cluster_id=payload.cluster_id,
            theory_id=payload.theory_id,
            claimant_atom_ids=tuple(payload.claimant_atom_ids),
            local_tenability=payload.local_tenability,
            aggregated_tenability=payload.aggregated_tenability,
            admissible_blur_delta=payload.admissible_blur_delta,
            is_tenable=payload.is_tenable,
            anomalies=tuple(payload.anomalies),
        )

    def theory_net(self) -> TheoryNet:
        """Return the active canonical :class:`TheoryNet`."""
        return self._theory_net

    def subgraph_query(self) -> TheorySubgraphQuery:
        """Return a :class:`TheorySubgraphQuery` over this run's TheoryNet."""
        return self._subgraph_query

    def enrichments(self) -> Sequence[TenabilitySummary]:
        """Return theoretical enrichment and tenability summaries."""
        return self._enrichments

    def to_theory_graph(self, *, schema: SchemaConfig | None = None) -> TheoryGraph:
        """Convert the underlying ``TheoryNet`` into an ``epistemetrics.TheoryGraph``."""
        return theory_graph_from_theory_net(
            self._theory_net,
            schema=schema or self._schema,
        )

    def content_fingerprint(self) -> str:
        """Return deterministic SHA-256 fingerprint of TheoryNet and enrichments."""
        return stable_fingerprint(
            {
                "theory_net": self._theory_net.model_dump(mode="json"),
                "enrichments": [
                    enr.model_dump(mode="json") for enr in self._enrichments
                ],
            }
        )


class SnapshotCascadeView:
    """Read-only :class:`CascadeView` exposing conformal triage records and sidecars."""

    def __init__(
        self,
        *,
        conformal_records: Sequence[ConformalDecisionRecord] = (),
        decision_metrics: Mapping[str, Any] | None = None,
        verification_verdicts: Sequence[VerificationVerdictSummary] = (),
        signature_ledger: FormalSignatureLedger | None = None,
        operationalized_scenarios: Sequence[ScenarioSummary] = (),
    ) -> None:
        """Initialize the read-only conformal cascade and Phase B sidecar view."""
        self._records = tuple(conformal_records)
        self._decision_metrics: Mapping[str, Any] = MappingProxyType(
            dict(decision_metrics or {})
        )
        self._verdicts = tuple(verification_verdicts)
        self._signature_ledger = signature_ledger
        self._scenarios = tuple(operationalized_scenarios)

    @property
    def decision_metrics(self) -> Mapping[str, Any]:
        """Return read-only aggregated decision metrics from ``RunManifest``."""
        return self._decision_metrics

    def conformal_records(
        self, stage_key: str | None = None
    ) -> Sequence[ConformalDecisionRecord]:
        """Return persisted conformal triage records optionally filtered by ``stage_key``."""
        if stage_key is None:
            return self._records
        return tuple(
            rec
            for rec in self._records
            if rec.phase_key == stage_key or rec.task_id == stage_key
        )

    def verification_verdicts(self) -> Sequence[VerificationVerdictSummary]:
        """Return Phase B formal verification verdicts."""
        return self._verdicts

    def signature_ledger(self) -> FormalSignatureLedger | None:
        """Return the active held-out formal signature ledger, if any."""
        return self._signature_ledger

    def operationalized_scenarios(self) -> Sequence[ScenarioSummary]:
        """Return Phase B operationalized world-model scenario summaries."""
        return self._scenarios

    def content_fingerprint(self) -> str:
        """Return deterministic SHA-256 fingerprint of conformal cascade state."""
        return stable_fingerprint(
            {
                "conformal_records": [
                    rec.model_dump(mode="json") for rec in self._records
                ],
                "decision_metrics": dict(self._decision_metrics),
            }
        )


class SnapshotRetrievalView:
    """Read-only :class:`RetrievalView` exposing ``GraphReader`` and ``CostLatencyProfile``."""

    def __init__(
        self,
        *,
        graph_reader: GraphReader,
        cost_profile: CostLatencyProfile,
    ) -> None:
        """Initialize the read-only retrieval and cost/latency view."""
        self._graph_reader = graph_reader
        self._cost_profile = cost_profile

    def graph_reader(self) -> GraphReader:
        """Return a read-only :class:`GraphReader` over hydrated run state."""
        return self._graph_reader

    def cost_profile(self) -> CostLatencyProfile:
        """Return the run's token, cache, latency, and USD cost profile."""
        return self._cost_profile

    def content_fingerprint(self) -> str:
        """Return deterministic SHA-256 fingerprint of retrieval cost profile."""
        return stable_fingerprint(self._cost_profile.model_dump(mode="json"))


class SnapshotTemporalTrajectoryView:
    """Read-only :class:`TemporalTrajectoryView` exposing ordered TheoryNet epochs."""

    def __init__(
        self,
        *,
        epoch_snapshots: Sequence[TheoryNetView] = (),
        cost_profile: CostLatencyProfile | None = None,
    ) -> None:
        """Initialize the read-only temporal trajectory view."""
        self._epochs = tuple(epoch_snapshots)
        self._cost_profile = cost_profile or CostLatencyProfile()

    def epoch_snapshots(self) -> Sequence[TheoryNetView]:
        """Return chronologically ordered :class:`TheoryNetView` epoch snapshots."""
        return self._epochs

    def cost_profile(self) -> CostLatencyProfile:
        """Return the cumulative or final run cost/latency profile."""
        return self._cost_profile

    def content_fingerprint(self) -> str:
        """Return deterministic SHA-256 fingerprint across epoch TheoryNets."""
        return stable_fingerprint(
            [epoch.theory_net().model_dump(mode="json") for epoch in self._epochs]
        )


__all__ = [
    "SnapshotArgumentGraphView",
    "SnapshotCascadeView",
    "SnapshotGroundingView",
    "SnapshotKnowledgeGraphView",
    "SnapshotRetrievalView",
    "SnapshotTemporalTrajectoryView",
    "SnapshotTheoryNetView",
]
