"""Immutable ``RunSnapshot`` read model bundling all seven SRP role views."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from episteme_contracts.evaluation import (
    CostLatencyProfile,
    EvaluationDomain,
    ProvenanceBinding,
)
from episteme_contracts.runs import RunManifest
from episteme_contracts.schema import SchemaConfig

from episteme_eval.hydration.views import (
    SnapshotArgumentGraphView,
    SnapshotCascadeView,
    SnapshotGroundingView,
    SnapshotKnowledgeGraphView,
    SnapshotRetrievalView,
    SnapshotTemporalTrajectoryView,
    SnapshotTheoryNetView,
)


@dataclass(frozen=True, slots=True)
class RunSnapshot:
    """Immutable hydrated snapshot of a pipeline run or external prediction.

    Bundles manifest lineage, provenance bindings, cost/latency telemetry, and
    the seven narrow SRP role views consumed by downstream aligners and
    evaluators.

    Attributes
    ----------
    run_id : str
        Evaluated run identifier.
    manifest : RunManifest or None
        Persisted run manifest when hydrated from a pipeline run.
    provenance : ProvenanceBinding
        Cryptographic provenance binding run/dataset/schema/authoritative flags.
    cost_profile : CostLatencyProfile
        Billed-vs-cached token, latency, cache, and USD cost summary.
    schema : SchemaConfig
        Active schema governing L2/L3 entity and relation semantics.
    grounding : SnapshotGroundingView
        Layer-1 documents, chunks, and span-grounded assertions.
    knowledge_graph : SnapshotKnowledgeGraphView
        Canonicalized Stage-4 Layer-2 entities, conceptions, and triples.
    argument_graph : SnapshotArgumentGraphView
        Canonicalized Stage-7 Layer-3 atoms, relations, and hyperedges.
    theory_net : SnapshotTheoryNetView
        Layer-3/4 TheoryNet, subgraph query, and tenability summaries.
    cascade : SnapshotCascadeView
        Conformal triage records and Phase B formal/scenario sidecars.
    retrieval : SnapshotRetrievalView
        In-memory or backend ``GraphReader`` and cost profile.
    temporal_trajectory : SnapshotTemporalTrajectoryView
        Chronologically ordered TheoryNet epoch snapshots and cost profile.
    artifact_counts_by_kind : dict of str to int, optional
        Count of hydrated artifact envelopes keyed by ``ArtifactKind.value``.
    loaded_artifact_ids : tuple of str, optional
        Identifiers of all hydrated artifact envelopes.
    """

    run_id: str
    manifest: RunManifest | None
    provenance: ProvenanceBinding
    cost_profile: CostLatencyProfile
    schema: SchemaConfig
    grounding: SnapshotGroundingView
    knowledge_graph: SnapshotKnowledgeGraphView
    argument_graph: SnapshotArgumentGraphView
    theory_net: SnapshotTheoryNetView
    cascade: SnapshotCascadeView
    retrieval: SnapshotRetrievalView
    temporal_trajectory: SnapshotTemporalTrajectoryView
    artifact_counts_by_kind: dict[str, int] = field(default_factory=dict)
    loaded_artifact_ids: tuple[str, ...] = ()

    def view_for_domain(self, domain: EvaluationDomain) -> Any:
        """Return the canonical SRP role view associated with ``domain``.

        Parameters
        ----------
        domain : EvaluationDomain
            Target evaluation domain.

        Returns
        -------
        Any
            Corresponding role view instance from this snapshot.
        """
        mapping: dict[EvaluationDomain, Any] = {
            EvaluationDomain.SPAN_GROUNDING: self.grounding,
            EvaluationDomain.KNOWLEDGE_GRAPH: self.knowledge_graph,
            EvaluationDomain.ARGUMENT_HYPERGRAPH: self.argument_graph,
            EvaluationDomain.THEORY_NET: self.theory_net,
            EvaluationDomain.VERIFICATION_CASCADE: self.cascade,
            EvaluationDomain.EXTRINSIC_RETRIEVAL: self.retrieval,
            EvaluationDomain.DIACHRONIC_DYNAMICS: self.temporal_trajectory,
            EvaluationDomain.SYSTEM_PERFORMANCE: self.retrieval,
        }
        return mapping[domain]

    def content_fingerprint(self, domain: EvaluationDomain) -> str:
        """Return deterministic content fingerprint for the role view of ``domain``.

        Parameters
        ----------
        domain : EvaluationDomain
            Target evaluation domain.

        Returns
        -------
        str
            SHA-256 hex digest of the role view's domain state.
        """
        view = self.view_for_domain(domain)
        return str(view.content_fingerprint())


__all__ = ["RunSnapshot"]
