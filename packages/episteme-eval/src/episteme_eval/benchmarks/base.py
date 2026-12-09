"""Shared benchmark bundle contracts and role-view projections for Tier 1–3 corpora."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from episteme_contracts.domain import (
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
    GraphQABenchmarkReference,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig
from pydantic import BaseModel, ConfigDict, Field

from episteme_eval.evaluators.retrieval import RetrievalQuerySpec
from episteme_eval.hydration.views import (
    SnapshotArgumentGraphView,
    SnapshotGroundingView,
    SnapshotKnowledgeGraphView,
    SnapshotTheoryNetView,
)

BenchmarkTier = Literal["tier1_external", "tier2_graph_qa", "tier3_stnb"]


class HumanCeilingReport(BaseModel):
    """Pre-adjudication or adjudicated human scholar IAA ceiling for a benchmark.

    Attributes
    ----------
    nominal_alpha : float or None, optional
        Nominal Krippendorff's :math:`\\alpha` across component/type classifications.
    unitizing_alpha_u : float or None, optional
        Character-continuum unitizing Krippendorff's :math:`\\alpha_U` across spans.
    annotator_count : int, default 0
        Number of independent human scholars contributing annotations.
    adjudication_status : {"accepted", "needs_adjudication", "adjudicated", "rejected", "pending_external_scholar_adjudication"}
        Workflow status decouples code readiness from external scholar annotation turnaround.
    acceptance_threshold : float, default 0.80
        Required nominal :math:`\\alpha` for acceptance without committee adjudication.
    adjudication_floor : float, default 0.67
        Minimum nominal :math:`\\alpha` eligible for borderline adjudication.
    notes : str, default ""
        Provenance or curation notes.
    """

    model_config = ConfigDict(frozen=True)

    nominal_alpha: float | None = None
    unitizing_alpha_u: float | None = None
    annotator_count: int = Field(default=0, ge=0)
    adjudication_status: Literal[
        "accepted",
        "needs_adjudication",
        "adjudicated",
        "rejected",
        "pending_external_scholar_adjudication",
    ] = "pending_external_scholar_adjudication"
    acceptance_threshold: float = 0.80
    adjudication_floor: float = 0.67
    notes: str = ""


class BenchmarkBundle(BaseModel):
    """Immutable normalized benchmark bundle ready for in-memory or pipeline evaluation.

    Attributes
    ----------
    dataset_id : str
        Canonical dataset identifier (e.g., ``"scierc"``, ``"redocred"``, ``"stnb_freud_1915_de"``).
    tier : {"tier1_external", "tier2_graph_qa", "tier3_stnb"}
        Portfolio tier classification.
    task_scope : str
        Explicit task scope preventing cross-task misinterpretation (e.g.,
        ``"l2_stage2_ontology_conformance"``, ``"l3_claim_verification_grounding"``).
    language : str, default "en"
        ISO language code or bilingual tag (e.g., ``"en"``, ``"de"``, ``"de+en"``).
    schema_config : SchemaConfig
        Closed or domain-specific :class:`SchemaConfig` injected for this benchmark.
    documents : tuple of L1Document, optional
        Source documents in the benchmark split.
    chunks : tuple of L1Chunk, optional
        Ordered source text chunks / sentences / haystack segments.
    entities : tuple of L2Entity, optional
        Gold Layer-2 entities.
    triples : tuple of L2Triple, optional
        Gold Layer-2 triples (local and global).
    atoms : tuple of TheoryAtom, optional
        Gold Layer-3 argument/theory atoms.
    relations : tuple of TheoryRelation, optional
        Gold Layer-3 argument/theory relations and hyperedges.
    theory_net : TheoryNet or None, optional
        Optional assembled gold :class:`TheoryNet`.
    qa_reference : GraphQABenchmarkReference or None, optional
        Optional Graph-QA benchmark queries and memorization masks.
    retrieval_queries : tuple of RetrievalQuerySpec, optional
        Optional extrinsic retrieval query specifications.
    evaluation_regime : {"oracle_span", "full_document_haystack", "reference_free"}, default "full_document_haystack"
        Input evaluation regime.
    document_ids : tuple of str, optional
        Ordered unique document/cluster IDs for document-cluster bootstrap CIs.
    human_ceiling : HumanCeilingReport or None, optional
        Optional human scholar IAA ceiling report.
    dataset_fingerprint : str, default ""
        Deterministic SHA-256 fingerprint of loaded benchmark records.
    metadata : dict of str to Any, optional
        Dataset-specific auxiliary metadata (e.g., coreference clusters).
    """

    model_config = ConfigDict(frozen=True)

    dataset_id: str
    tier: BenchmarkTier
    task_scope: str
    language: str = "en"
    schema_config: SchemaConfig = Field(default_factory=lambda: DEFAULT_SCHEMA)
    documents: tuple[L1Document, ...] = ()
    chunks: tuple[L1Chunk, ...] = ()
    entities: tuple[L2Entity, ...] = ()
    triples: tuple[L2Triple, ...] = ()
    atoms: tuple[TheoryAtom, ...] = ()
    relations: tuple[TheoryRelation, ...] = ()
    theory_net: TheoryNet | None = None
    qa_reference: GraphQABenchmarkReference | None = None
    retrieval_queries: tuple[RetrievalQuerySpec, ...] = ()
    evaluation_regime: Literal[
        "oracle_span", "full_document_haystack", "reference_free"
    ] = "full_document_haystack"
    document_ids: tuple[str, ...] = ()
    human_ceiling: HumanCeilingReport | None = None
    dataset_fingerprint: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)

    def to_grounding_view(self) -> SnapshotGroundingView:
        """Project bundle documents, chunks, and anchored assertions into :class:`GroundingView`."""
        anchored: list[AnchoredAssertion] = []
        for ent in self.entities:
            if ent.text_anchor is not None or ent.source_chunk_ids:
                anchored.append(
                    AnchoredAssertion(
                        assertion_id=ent.id,
                        layer="L2",
                        text=ent.name,
                        source_chunk_id=(
                            ent.source_chunk_ids[0] if ent.source_chunk_ids else None
                        ),
                        text_anchor=ent.text_anchor,
                    )
                )
        for atom in self.atoms:
            anchored.append(
                AnchoredAssertion(
                    assertion_id=atom.id,
                    layer="L3",
                    text=atom.text,
                    source_chunk_id=atom.source_chunk_id or None,
                    text_anchor=atom.text_anchor,
                )
            )
        return SnapshotGroundingView(
            documents=self.documents,
            chunks=self.chunks,
            anchored_spans=anchored,
        )

    def to_knowledge_graph_view(
        self,
        *,
        equivalence_clusters: dict[str, frozenset[str]] | None = None,
    ) -> SnapshotKnowledgeGraphView:
        """Project gold L2 entities and triples into :class:`KnowledgeGraphView`."""
        local = [t for t in self.triples if t.scope == "local"]
        glob = [t for t in self.triples if t.scope == "global"]
        return SnapshotKnowledgeGraphView(
            entities=self.entities,
            local_triples=local,
            global_triples=glob,
            equivalence_clusters=equivalence_clusters,
        )

    def to_argument_graph_view(
        self,
        *,
        fusion_clusters: dict[str, frozenset[str]] | None = None,
    ) -> SnapshotArgumentGraphView:
        """Project gold L3 atoms and relations into :class:`ArgumentGraphView`."""
        return SnapshotArgumentGraphView(
            atoms=self.atoms,
            relations=self.relations,
            fusion_clusters=fusion_clusters,
            schema=self.schema_config,
        )

    def to_theory_net_view(self) -> SnapshotTheoryNetView:
        """Project gold atoms/relations or ``theory_net`` into :class:`TheoryNetView`."""
        net = self.theory_net or TheoryNet(
            atoms=list(self.atoms),
            relations=list(self.relations),
        )
        return SnapshotTheoryNetView(theory_net=net, schema=self.schema_config)


def compute_bundle_fingerprint(
    *,
    dataset_id: str,
    schema_config: SchemaConfig,
    documents: Sequence[L1Document],
    entities: Sequence[L2Entity],
    triples: Sequence[L2Triple],
    atoms: Sequence[TheoryAtom],
    relations: Sequence[TheoryRelation],
    qa_reference: GraphQABenchmarkReference | None = None,
) -> str:
    """Compute deterministic SHA-256 content fingerprint for a loaded benchmark bundle."""
    return stable_fingerprint(
        {
            "dataset_id": dataset_id,
            "schema": schema_config.model_dump(mode="json"),
            "doc_ids": [d.id for d in documents],
            "entities": [e.model_dump(mode="json") for e in entities],
            "triples": [t.model_dump(mode="json") for t in triples],
            "atoms": [a.model_dump(mode="json") for a in atoms],
            "relations": [r.model_dump(mode="json") for r in relations],
            "qa": qa_reference.model_dump(mode="json") if qa_reference else None,
        }
    )


__all__ = [
    "BenchmarkBundle",
    "BenchmarkTier",
    "HumanCeilingReport",
    "compute_bundle_fingerprint",
]
