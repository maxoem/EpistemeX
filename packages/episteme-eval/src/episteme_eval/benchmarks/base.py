"""Shared benchmark bundle contracts and role-view projections for Tier 1–3 corpora."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Any, Literal

from episteme_contracts.benchmarks import BenchmarkTier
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

    def slice_document(self, doc_id: str) -> BenchmarkBundle:
        """Return a single-document :class:`BenchmarkBundle` isolated to ``doc_id``.

        Partitions documents, chunks, entities, triples, atoms, relations
        (including second-order undercutting edges targeting first-order
        relations), QA items, retrieval queries, and coreference metadata
        without cross-document leakage while preserving ``schema_config``.

        Parameters
        ----------
        doc_id : str
            Target document identifier present in ``self.document_ids`` or
            ``self.documents``.

        Returns
        -------
        BenchmarkBundle
            Immutable single-document bundle with recomputed SHA-256 fingerprint.

        Raises
        ------
        KeyError
            If ``doc_id`` is not present in this bundle.
        """
        ordered_ids = self.document_ids or tuple(d.id for d in self.documents)
        if doc_id not in ordered_ids:
            raise KeyError(
                f"Document ID {doc_id!r} not found in BenchmarkBundle {self.dataset_id!r}."
            )

        doc_documents = tuple(d for d in self.documents if d.id == doc_id)
        doc_chunks = tuple(c for c in self.chunks if c.source_doc_id == doc_id)
        doc_chunk_ids = {c.id for c in doc_chunks}
        prefix = f"{doc_id}::"

        doc_entities = tuple(
            e
            for e in self.entities
            if (
                e.text_anchor.source_doc_id == doc_id
                if e.text_anchor is not None and e.text_anchor.source_doc_id
                else (
                    any(cid in doc_chunk_ids for cid in e.source_chunk_ids)
                    if e.source_chunk_ids
                    else e.id.startswith(prefix)
                )
            )
        )
        doc_entity_ids = {e.id for e in doc_entities}
        doc_triples = tuple(
            t
            for t in self.triples
            if t.subject_id in doc_entity_ids and t.object_id in doc_entity_ids
        )

        doc_atoms = tuple(
            a
            for a in self.atoms
            if (
                a.text_anchor.source_doc_id == doc_id
                if a.text_anchor is not None and a.text_anchor.source_doc_id
                else (
                    a.source_chunk_id in doc_chunk_ids
                    if a.source_chunk_id
                    else a.id.startswith(prefix)
                )
            )
        )
        doc_atom_ids = {a.id for a in doc_atoms}

        # Two-pass relation slicing preserves higher-order undercutters (e.g., GraPat `und`)
        first_order_ids: set[str] = set()
        for rel in self.relations:
            if (
                rel.undercuts_relation_id is None
                and all(pid in doc_atom_ids for pid in rel.effective_premise_ids)
                and rel.target_id in doc_atom_ids
            ):
                first_order_ids.add(rel.relation_id)

        selected_rel_indices: list[int] = []
        for idx, rel in enumerate(self.relations):
            if not all(pid in doc_atom_ids for pid in rel.effective_premise_ids):
                continue
            if (
                rel.undercuts_relation_id is None
                and rel.target_id in doc_atom_ids
                or (
                    rel.undercuts_relation_id is not None
                    and rel.undercuts_relation_id in first_order_ids
                )
                or rel.target_id in first_order_ids
            ):
                selected_rel_indices.append(idx)
        doc_relations = tuple(self.relations[i] for i in selected_rel_indices)

        doc_theory_net = (
            TheoryNet(atoms=list(doc_atoms), relations=list(doc_relations))
            if self.theory_net is not None
            else None
        )

        doc_qa_ref: GraphQABenchmarkReference | None = None
        if self.qa_reference is not None:
            qa_items = tuple(
                item
                for item in self.qa_reference.items
                if item.document_id == doc_id or item.query_id == doc_id
            )
            qa_ids = {item.query_id for item in qa_items}
            masked = (
                {
                    qid: flag
                    for qid, flag in self.qa_reference.canonical_closed_book_mask.items()
                    if qid in qa_ids
                }
                if self.qa_reference.canonical_closed_book_mask is not None
                else None
            )
            doc_qa_ref = self.qa_reference.model_copy(
                update={
                    "items": qa_items,
                    "canonical_closed_book_mask": masked,
                }
            )

        doc_query_targets = doc_chunk_ids | doc_entity_ids | doc_atom_ids | {doc_id}
        doc_queries = tuple(
            q
            for q in self.retrieval_queries
            if q.query_id == doc_id
            or any(
                tid in doc_query_targets or tid.startswith(prefix)
                for tid in q.gold_target_ids
            )
            or any(sp.source_doc_id == doc_id for sp in q.gold_spans)
        )

        doc_meta = dict(self.metadata)
        doc_meta["document_count"] = 1
        doc_meta["sliced_from_dataset_fingerprint"] = self.dataset_fingerprint
        raw_clusters = doc_meta.get("coreference_clusters")
        if isinstance(raw_clusters, dict):
            doc_meta["coreference_clusters"] = (
                {doc_id: raw_clusters[doc_id]} if doc_id in raw_clusters else {}
            )

        fp = compute_bundle_fingerprint(
            dataset_id=self.dataset_id,
            schema_config=self.schema_config,
            documents=doc_documents,
            entities=doc_entities,
            triples=doc_triples,
            atoms=doc_atoms,
            relations=doc_relations,
            qa_reference=doc_qa_ref,
        )
        return BenchmarkBundle(
            dataset_id=self.dataset_id,
            tier=self.tier,
            task_scope=self.task_scope,
            language=self.language,
            schema_config=self.schema_config,
            documents=doc_documents,
            chunks=doc_chunks,
            entities=doc_entities,
            triples=doc_triples,
            atoms=doc_atoms,
            relations=doc_relations,
            theory_net=doc_theory_net,
            qa_reference=doc_qa_ref,
            retrieval_queries=doc_queries,
            evaluation_regime=self.evaluation_regime,
            document_ids=(doc_id,),
            human_ceiling=self.human_ceiling,
            dataset_fingerprint=fp,
            metadata=doc_meta,
        )

    def iter_document_bundles(self) -> Iterator[BenchmarkBundle]:
        """Yield one isolated :class:`BenchmarkBundle` per unique document ID.

        Yields
        ------
        BenchmarkBundle
            Single-document slice produced by :meth:`slice_document`.
        """
        ordered_ids = tuple(
            dict.fromkeys(self.document_ids or tuple(d.id for d in self.documents))
        )
        for doc_id in ordered_ids:
            yield self.slice_document(doc_id)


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
