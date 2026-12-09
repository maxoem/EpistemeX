"""Narrow SRP role-view, store reader, NLI, retriever, and evaluator protocols."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal, Protocol, TypeVar, runtime_checkable

from episteme_contracts.artifact_payloads import ReadOnlyArtifactEnvelope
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
    EvaluationDomain,
    EvaluationSliceResult,
    GraphAlignment,
    ReifiedInferenceView,
    RetrievedContext,
    ScenarioSummary,
    TenabilitySummary,
    VerificationVerdictSummary,
)
from episteme_contracts.fingerprint import Fingerprintable
from episteme_contracts.protocols.query import GraphReader, TheorySubgraphQuery
from episteme_contracts.runs import RunManifest
from episteme_contracts.signatures import FormalSignatureLedger

ViewT_contra = TypeVar("ViewT_contra", contravariant=True)
RefT_contra = TypeVar("RefT_contra", contravariant=True)


@runtime_checkable
class RunManifestReader(Protocol):
    """Read-only port loading :class:`RunManifest` metadata."""

    def read_manifest(self, run_id: str) -> RunManifest | None:
        """Load the run manifest for ``run_id``, or ``None`` if not found.

        Parameters
        ----------
        run_id : str
            Unique pipeline run identifier.

        Returns
        -------
        RunManifest or None
            Hydrated run manifest, or ``None`` when absent.
        """
        ...

    def list_manifests(self) -> list[RunManifest]:
        """List all persisted run manifests visible to this reader.

        Returns
        -------
        list of RunManifest
            Available run manifests.
        """
        ...


@runtime_checkable
class ArtifactReader(Protocol):
    """Read-only port loading persisted run artifacts and conformal decision logs."""

    async def get_artifact(self, artifact_id: str) -> ReadOnlyArtifactEnvelope | None:
        """Retrieve a single artifact envelope by ``artifact_id``.

        Parameters
        ----------
        artifact_id : str
            Unique artifact identifier.

        Returns
        -------
        ReadOnlyArtifactEnvelope or None
            Artifact envelope if present, else ``None``.
        """
        ...

    async def list_run_artifacts(
        self, run_id: str
    ) -> Sequence[ReadOnlyArtifactEnvelope]:
        """List all persisted artifact envelopes for ``run_id``.

        Parameters
        ----------
        run_id : str
            Target pipeline run identifier.

        Returns
        -------
        Sequence of ReadOnlyArtifactEnvelope
            Ordered artifact envelopes emitted by ``run_id``.
        """
        ...

    async def list_conformal_decisions(
        self, run_id: str
    ) -> Sequence[ConformalDecisionRecord]:
        """Load persisted per-item conformal triage records for ``run_id``.

        Parameters
        ----------
        run_id : str
            Target pipeline run identifier.

        Returns
        -------
        Sequence of ConformalDecisionRecord
            Persisted conformal decision records for ``run_id``.
        """
        ...


@runtime_checkable
class NLIVerifier(Fingerprintable, Protocol):
    """3-class Natural Language Inference verifier port returning ``(entailment, neutral, contradiction)`` probabilities."""

    def predict_nli(
        self, pairs: Sequence[tuple[str, str]]
    ) -> Sequence[tuple[float, float, float]]:
        """Predict 3-way NLI probabilities for ``(premise, hypothesis)`` pairs.

        Parameters
        ----------
        pairs : Sequence of tuple of (str, str)
            Ordered ``(premise, hypothesis)`` text pairs.

        Returns
        -------
        Sequence of tuple of (float, float, float)
            Aligned ``(entailment, neutral, contradiction)`` probabilities summing
            to ``1.0`` for each input pair.
        """
        ...


@runtime_checkable
class ContextRetriever(Fingerprintable, Protocol):
    """Schema-agnostic retrieval port emitting token-budgeted serialized context."""

    async def retrieve_context(
        self,
        query: str,
        *,
        max_tokens: int,
    ) -> RetrievedContext:
        """Retrieve context for ``query`` bounded by ``max_tokens``.

        Parameters
        ----------
        query : str
            Natural-language or competency query string.
        max_tokens : int
            Hard tokenizer cap for ``serialized_context``.

        Returns
        -------
        RetrievedContext
            Token-budgeted serialized context and provenance item IDs.
        """
        ...


@runtime_checkable
class GroundingView(Protocol):
    """SRP role view exposing Layer-1 source documents, chunks, and span anchors."""

    def documents(self) -> Sequence[L1Document]:
        """Return ingested Layer-1 documents."""
        ...

    def chunks(self) -> Sequence[L1Chunk]:
        """Return Layer-1 chunks with optional embeddings and text anchors."""
        ...

    def anchored_spans(self) -> Sequence[AnchoredAssertion]:
        """Return L2/L3 assertions carrying source span/table/formula anchors."""
        ...


@runtime_checkable
class KnowledgeGraphView(Protocol):
    """SRP role view exposing Stage-4 canonicalized Layer-2 knowledge graph state."""

    def entities(self) -> Sequence[L2Entity]:
        """Return canonicalized :math:`\\pi_{L2}` entities."""
        ...

    def conceptions(self) -> Sequence[EntityConception]:
        """Return perspective-stratified entity conceptions."""
        ...

    def triples(
        self, scope: Literal["local", "global", "all"] = "all"
    ) -> Sequence[L2Triple]:
        """Return canonicalized Layer-2 triples filtered by ``scope``."""
        ...

    def equivalence_clusters(self) -> Mapping[str, frozenset[str]]:
        """Return canonical entity ID to merged alias IDs mapping."""
        ...


@runtime_checkable
class ArgumentGraphView(Protocol):
    """SRP role view exposing Stage-7 canonicalized Layer-3 argument hypergraphs."""

    def atoms(self) -> Sequence[TheoryAtom]:
        """Return canonicalized :math:`\\pi_{L3}` theory atoms."""
        ...

    def relations(self) -> Sequence[TheoryRelation]:
        """Return canonicalized Layer-3 theory relations."""
        ...

    def reified_inferences(self) -> Sequence[ReifiedInferenceView]:
        """Return reified multi-premise and higher-order inference summaries."""
        ...

    def atoms_by_perspective(self, perspective: str) -> Sequence[TheoryAtom]:
        """Return theory atoms visible under intensional ``perspective``."""
        ...

    def fusion_clusters(self) -> Mapping[str, frozenset[str]]:
        """Return canonical atom ID to fused member atom IDs mapping."""
        ...


@runtime_checkable
class TheoryNetView(Protocol):
    """SRP role view exposing Layer-3/4 TheoryNet, subgraph queries, and tenability."""

    def theory_net(self) -> TheoryNet:
        """Return the active canonical :class:`TheoryNet`."""
        ...

    def subgraph_query(self) -> TheorySubgraphQuery:
        """Return a :class:`TheorySubgraphQuery` over this run's TheoryNet."""
        ...

    def enrichments(self) -> Sequence[TenabilitySummary]:
        """Return theoretical enrichment and tenability summaries."""
        ...


@runtime_checkable
class CascadeView(Protocol):
    """SRP role view exposing System-1 conformal cascades and Phase B formal/IR sidecars."""

    @property
    def decision_metrics(self) -> Mapping[str, object]:
        """Return read-only aggregated decision metrics from ``RunManifest``."""
        ...

    def conformal_records(
        self, stage_key: str | None = None
    ) -> Sequence[ConformalDecisionRecord]:
        """Return persisted conformal triage records optionally filtered by ``stage_key``."""
        ...

    def verification_verdicts(self) -> Sequence[VerificationVerdictSummary]:
        """Return Phase B formal verification verdicts."""
        ...

    def signature_ledger(self) -> FormalSignatureLedger | None:
        """Return the active held-out formal signature ledger, if any."""
        ...

    def operationalized_scenarios(self) -> Sequence[ScenarioSummary]:
        """Return Phase B operationalized world-model scenario summaries."""
        ...


@runtime_checkable
class RetrievalView(Protocol):
    """SRP role view exposing read-only graph retrieval and cost/latency telemetry."""

    def graph_reader(self) -> GraphReader:
        """Return a read-only :class:`GraphReader` over hydrated run state."""
        ...

    def cost_profile(self) -> CostLatencyProfile:
        """Return the run's token, cache, latency, and USD cost profile."""
        ...


@runtime_checkable
class TemporalTrajectoryView(Protocol):
    """SRP role view exposing ordered diachronic TheoryNet snapshots and cost telemetry."""

    def epoch_snapshots(self) -> Sequence[TheoryNetView]:
        """Return chronologically ordered :class:`TheoryNetView` epoch snapshots."""
        ...

    def cost_profile(self) -> CostLatencyProfile:
        """Return the cumulative or final run cost/latency profile."""
        ...


@runtime_checkable
class GraphAligner(Fingerprintable, Protocol[ViewT_contra, RefT_contra]):
    """Variance-correct protocol computing canonical 1-to-1 :class:`GraphAlignment`."""

    domain: EvaluationDomain

    async def align(
        self,
        predicted: ViewT_contra,
        reference: RefT_contra,
        *,
        run_id: str = "",
        dataset_id: str = "",
    ) -> GraphAlignment:
        """Compute a canonical bipartite alignment between ``predicted`` and ``reference``.

        Parameters
        ----------
        predicted : ViewT_contra
            Predicted role view.
        reference : RefT_contra
            Reference gold structure.
        run_id : str, default ""
            Evaluated run identifier.
        dataset_id : str, default ""
            Reference dataset identifier.

        Returns
        -------
        GraphAlignment
            Immutable bipartite alignment artifact.
        """
        ...


@runtime_checkable
class Evaluator(Fingerprintable, Protocol[ViewT_contra, RefT_contra]):
    """Variance-correct protocol for reference-based domain evaluators."""

    name: str
    domain: EvaluationDomain

    async def evaluate(
        self,
        predicted: ViewT_contra,
        reference: RefT_contra,
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        """Score ``predicted`` against ``reference`` using optional precomputed ``alignment``.

        Parameters
        ----------
        predicted : ViewT_contra
            Typed predicted role view.
        reference : RefT_contra
            Typed reference ground-truth structure.
        alignment : GraphAlignment or None, optional
            Optional shared bipartite correspondence.

        Returns
        -------
        EvaluationSliceResult
            Domain-scoped evaluation slice result.
        """
        ...


@runtime_checkable
class UnsupervisedEvaluator(Fingerprintable, Protocol[ViewT_contra]):
    """Variance-correct protocol for reference-free structural/virtue evaluators."""

    name: str
    domain: EvaluationDomain

    def evaluate_unsupervised(self, predicted: ViewT_contra) -> EvaluationSliceResult:
        """Score ``predicted`` without a gold reference structure.

        Parameters
        ----------
        predicted : ViewT_contra
            Typed predicted role view.

        Returns
        -------
        EvaluationSliceResult
            Domain-scoped unsupervised evaluation slice result.
        """
        ...


__all__ = [
    "ArgumentGraphView",
    "ArtifactReader",
    "CascadeView",
    "ContextRetriever",
    "Evaluator",
    "GraphAligner",
    "GroundingView",
    "KnowledgeGraphView",
    "NLIVerifier",
    "RefT_contra",
    "RetrievalView",
    "RunManifestReader",
    "TemporalTrajectoryView",
    "TheoryNetView",
    "UnsupervisedEvaluator",
    "ViewT_contra",
]
