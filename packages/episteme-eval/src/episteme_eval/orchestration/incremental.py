"""Incremental document-stream vs. batch ingestion stability runner.

Addresses the incremental KB construction challenge (Haurel et al., 2026 §6) by
comparing single-batch ingestion against sequential 1-document-at-a-time stream
ingestion across forward, reverse, and seeded shuffled document permutations.
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from episteme_contracts.evaluation import (
    AlignmentStatus,
    EvaluationDomain,
    GraphAlignment,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.protocols.evaluation import GraphAligner
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig
from epistemetrics.adapters.contracts import theory_graph_from_theory_net
from epistemetrics.epistemic.qbaf import solve_continuous_qbaf
from pydantic import BaseModel, ConfigDict, Field

from episteme_eval.alignment.scoring import normalize_text
from episteme_eval.alignment.triple_aligner import OptimalBipartiteTripleAligner
from episteme_eval.evaluators.knowledge_graph import GraphHealthCheck
from episteme_eval.hydration.loader import RunSnapshotLoader
from episteme_eval.hydration.snapshot import RunSnapshot
from episteme_eval.orchestration.ablation import RunnablePipeline


class IncrementalStepSnapshot(BaseModel):
    """Per-document ingestion telemetry emitted along a stream ordering."""

    model_config = ConfigDict(frozen=True)

    order_name: str
    step_index: int
    document_path: str
    run_id: str
    entity_count: int
    triple_count: int
    atom_count: int
    duplicate_entity_count: int
    duplicate_entity_rate: float
    cross_document_contradiction_count: int
    s_used: float
    dqbaf_mean_tau: float
    dqbaf_max_tau_drift: float = 0.0


class OrderPairInvariance(BaseModel):
    """Order-invariance and D-QBAF drift between two final ingested snapshots."""

    model_config = ConfigDict(frozen=True)

    order_a: str
    order_b: str
    aligned_node_jaccard: float
    aligned_edge_jaccard: float
    duplicate_entity_delta: int
    contradiction_count_delta: int
    s_used_delta: float
    dqbaf_mean_abs_tau_drift: float


class IncrementalStabilityReport(BaseModel):
    """Complete order-invariance, drift, and monotonicity stability report."""

    model_config = ConfigDict(frozen=True)

    dataset_id: str
    document_paths: tuple[str, ...]
    batch_run_id: str
    stream_orders: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    step_snapshots: tuple[IncrementalStepSnapshot, ...] = ()
    order_invariance: tuple[OrderPairInvariance, ...] = ()
    mean_node_jaccard: float = 1.0
    mean_edge_jaccard: float = 1.0
    max_duplicate_entity_rate: float = 0.0
    max_dqbaf_tau_drift: float = 0.0
    s_used_monotone_by_order: dict[str, bool] = Field(default_factory=dict)


def _compute_duplicate_entities(snapshot: RunSnapshot) -> tuple[int, float]:
    """Count duplicate entity clusters sharing normalized surface names."""
    entities = list(snapshot.knowledge_graph.entities())
    if not entities:
        return 0, 0.0
    by_norm: dict[str, set[str]] = defaultdict(set)
    for ent in entities:
        norm = normalize_text(ent.name)
        if norm:
            by_norm[norm].add(ent.id)
    duplicates = sum(max(0, len(ids) - 1) for ids in by_norm.values())
    return duplicates, round(float(duplicates) / float(len(entities)), 6)


def _compute_cross_doc_contradictions(
    snapshot: RunSnapshot, schema: SchemaConfig
) -> int:
    """Count negative-polarity edges connecting nodes originating in different documents."""
    chunk_to_doc: dict[str, str] = {
        c.id: c.source_doc_id for c in snapshot.grounding.chunks() if c.source_doc_id
    }
    node_docs: dict[str, set[str]] = defaultdict(set)
    for ent in snapshot.knowledge_graph.entities():
        for cid in ent.source_chunk_ids:
            doc = chunk_to_doc.get(cid)
            if doc:
                node_docs[ent.id].add(doc)
        if ent.text_anchor is not None and ent.text_anchor.source_doc_id:
            node_docs[ent.id].add(ent.text_anchor.source_doc_id)
    for atom in snapshot.argument_graph.atoms():
        if atom.source_chunk_id:
            doc = chunk_to_doc.get(atom.source_chunk_id)
            if doc:
                node_docs[atom.id].add(doc)
        if atom.text_anchor is not None and atom.text_anchor.source_doc_id:
            node_docs[atom.id].add(atom.text_anchor.source_doc_id)

    cross_contradictions = 0
    for triple in snapshot.knowledge_graph.triples("all"):
        if schema.get_relation_polarity(triple.predicate) >= 0:
            continue
        s_docs = node_docs.get(triple.subject_id, set())
        o_docs = node_docs.get(triple.object_id, set())
        if s_docs and o_docs and len(s_docs | o_docs) >= 2:
            cross_contradictions += 1

    for rel in snapshot.argument_graph.relations():
        pol = schema.resolve_edge_polarity(
            rel.relation_type,
            weight_support=rel.weight_support,
            weight_attack=rel.weight_attack,
            weight=rel.weight,
        )
        if pol >= 0:
            continue
        tgt_docs = node_docs.get(rel.target_id, set())
        prem_docs: set[str] = set()
        for pid in rel.effective_premise_ids:
            prem_docs.update(node_docs.get(pid, set()))
        if prem_docs and tgt_docs and len(prem_docs | tgt_docs) >= 2:
            cross_contradictions += 1

    return cross_contradictions


def _solve_dqbaf_degrees(
    snapshot: RunSnapshot, schema: SchemaConfig
) -> dict[str, float]:
    """Compute D-QBAF equilibrium degrees for all atoms in ``snapshot``."""
    net = snapshot.theory_net.theory_net()
    if not net.atoms:
        return {}
    tg = theory_graph_from_theory_net(net, schema=schema)
    result = solve_continuous_qbaf(tg)
    return {k: float(v) for k, v in result.degrees.items()}


def _jaccard_from_alignment(alignment: GraphAlignment) -> tuple[float, float]:
    """Compute aligned 1-to-1 node Jaccard and edge Jaccard from ``GraphAlignment``."""
    matched_statuses = {
        AlignmentStatus.EXACT,
        AlignmentStatus.SOFT_MATCH,
        AlignmentStatus.CURATED_MATCH,
    }
    n_pred = sum(1 for e in alignment.node_alignments if e.pred_id is not None)
    n_ref = sum(1 for e in alignment.node_alignments if e.ref_id is not None)
    n_matched = sum(
        1
        for e in alignment.node_alignments
        if e.pred_id is not None
        and e.ref_id is not None
        and e.status in matched_statuses
    )
    node_union = n_pred + n_ref - n_matched
    node_jaccard = (
        float(n_matched) / float(node_union)
        if node_union > 0
        else (1.0 if n_pred == 0 and n_ref == 0 else 0.0)
    )

    e_pred = sum(1 for e in alignment.edge_alignments if e.pred_edge_key is not None)
    e_ref = sum(1 for e in alignment.edge_alignments if e.ref_edge_key is not None)
    e_matched = sum(
        1
        for e in alignment.edge_alignments
        if e.pred_edge_key is not None
        and e.ref_edge_key is not None
        and e.status in matched_statuses
    )
    edge_union = e_pred + e_ref - e_matched
    edge_jaccard = (
        float(e_matched) / float(edge_union)
        if edge_union > 0
        else (1.0 if e_pred == 0 and e_ref == 0 else 0.0)
    )
    return round(node_jaccard, 6), round(edge_jaccard, 6)


async def _compute_aligned_tau_drift(
    snap_a: RunSnapshot,
    tau_a: Mapping[str, float],
    snap_b: RunSnapshot,
    tau_b: Mapping[str, float],
    *,
    aligner: GraphAligner[Any, Any],
    dataset_id: str,
) -> tuple[float, float]:
    """Compute ``(max_abs_drift, mean_abs_drift)`` over bipartite-aligned atoms."""
    if not tau_a or not tau_b:
        return 0.0, 0.0
    matched_statuses = {
        AlignmentStatus.EXACT,
        AlignmentStatus.SOFT_MATCH,
        AlignmentStatus.CURATED_MATCH,
    }
    alignment = await aligner.align(
        snap_a.argument_graph,
        snap_b.argument_graph,
        run_id=snap_a.run_id,
        dataset_id=dataset_id,
    )
    diffs = [
        abs(tau_a[node.pred_id] - tau_b[node.ref_id])
        for node in alignment.node_alignments
        if node.pred_id is not None
        and node.ref_id is not None
        and node.status in matched_statuses
        and node.pred_id in tau_a
        and node.ref_id in tau_b
    ]
    if not diffs:
        shared_ids = tau_a.keys() & tau_b.keys()
        diffs = [abs(tau_a[aid] - tau_b[aid]) for aid in shared_ids]
    if not diffs:
        return 0.0, 0.0
    return max(diffs), sum(diffs) / float(len(diffs))


class IncrementalIngestionRunner:
    """Evaluates sequential document-stream vs. single-batch ingestion stability.

    Measures order-invariance (aligned node/edge Jaccard across document
    permutations and vs. batch), duplicate-entity drift, cross-document
    contradiction emergence, and ``S_used`` / D-QBAF equilibrium stability
    (Haurel et al., 2026 §6).

    Parameters
    ----------
    snapshot_loader : RunSnapshotLoader
        Port-injected run snapshot loader.
    kg_aligner : GraphAligner
        Bipartite aligner scoring node and edge correspondence across runs.
    arg_aligner : GraphAligner or None, optional
        Optional bipartite aligner for ``ArgumentGraphView`` atom alignment when
        computing D-QBAF ``tau*`` drift across runs; defaults to an
        :class:`OptimalBipartiteTripleAligner` over ``ARGUMENT_HYPERGRAPH``.
    schema : SchemaConfig or None, optional
        Active schema governing polarity and D-QBAF solving.
    health_check : GraphHealthCheck or None, optional
        Structural health evaluator computing ``S_used``.
    """

    def __init__(
        self,
        *,
        snapshot_loader: RunSnapshotLoader,
        kg_aligner: GraphAligner[Any, Any],
        arg_aligner: GraphAligner[Any, Any] | None = None,
        schema: SchemaConfig | None = None,
        health_check: GraphHealthCheck | None = None,
    ) -> None:
        """Initialize the incremental document-stream stability runner."""
        self.snapshot_loader = snapshot_loader
        self.kg_aligner = kg_aligner
        self.schema = schema or DEFAULT_SCHEMA
        self.arg_aligner: GraphAligner[Any, Any] = (
            arg_aligner
            or OptimalBipartiteTripleAligner(
                domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
                schema=self.schema,
            )
        )
        self.health_check = health_check or GraphHealthCheck()

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable runner fingerprint."""
        return {
            "class": type(self).__name__,
            "schema_fp": stable_fingerprint(self.schema.model_dump(mode="json")),
            "kg_aligner": self.kg_aligner.fingerprint(),
            "arg_aligner": self.arg_aligner.fingerprint(),
            "health_check": self.health_check.fingerprint(),
        }

    def _s_used(self, snapshot: RunSnapshot) -> float:
        """Compute ``S_used`` reachability on the snapshot's L2 knowledge graph."""
        sl = self.health_check.evaluate_unsupervised(snapshot.knowledge_graph)
        for m in sl.metrics:
            if m.name == "s_used":
                return float(m.value)
        return 0.0

    async def run_stability_check(
        self,
        *,
        document_paths: Sequence[str],
        pipeline_factory: Callable[[], RunnablePipeline],
        dataset_id: str = "incremental_corpus",
        num_shuffled_orders: int = 1,
        include_reverse: bool = True,
        seed: int = 42,
        run_prefix: str = "incr",
    ) -> IncrementalStabilityReport:
        """Execute single-batch and multi-order sequential stream ingestion.

        Parameters
        ----------
        document_paths : Sequence of str
            Ordered document paths comprising the multi-document corpus.
        pipeline_factory : Callable[[], RunnablePipeline]
            Zero-argument factory producing a pipeline bound to the shared stores.
        dataset_id : str, default "incremental_corpus"
            Dataset identifier for alignment provenance.
        num_shuffled_orders : int, default 1
            Number of deterministic random permutations to evaluate alongside
            ``"forward"`` (and optional ``"reverse"``).
        include_reverse : bool, default True
            When ``True`` and ``len(document_paths) >= 2``, includes reversed order.
        seed : int, default 42
            Deterministic seed controlling shuffled document orders.
        run_prefix : str, default "incr"
            Prefix for generated run identifiers.

        Returns
        -------
        IncrementalStabilityReport
            Order-invariance Jaccards, duplicate/contradiction drift, and
            ``S_used`` / D-QBAF stability diagnostics.
        """
        docs = tuple(document_paths)
        if not docs:
            raise ValueError(
                "IncrementalIngestionRunner requires at least one document."
            )

        # 1. Single-batch ingestion
        batch_run_id = f"{run_prefix}-batch"
        batch_pipeline = pipeline_factory()
        batch_exec = await batch_pipeline.run(
            PipelineInput(source_paths=list(docs)), run_id=batch_run_id
        )
        batch_snap = await self.snapshot_loader.load_snapshot(
            batch_run_id, execution_result=batch_exec
        )
        batch_dups, _ = _compute_duplicate_entities(batch_snap)
        batch_contra = _compute_cross_doc_contradictions(batch_snap, self.schema)
        batch_s_used = self._s_used(batch_snap)
        batch_tau = _solve_dqbaf_degrees(batch_snap, self.schema)

        # 2. Build stream orderings
        orders: dict[str, tuple[str, ...]] = {"forward": docs}
        if include_reverse and len(docs) >= 2:
            orders["reverse"] = tuple(reversed(docs))
        rng = random.Random(seed)
        seen_perms = set(orders.values())
        for idx in range(max(0, num_shuffled_orders)):
            shuffled = list(docs)
            for _ in range(8):
                rng.shuffle(shuffled)
                cand = tuple(shuffled)
                if cand not in seen_perms:
                    break
            orders[f"shuffled_{idx + 1}"] = tuple(shuffled)
            seen_perms.add(tuple(shuffled))

        step_snapshots: list[IncrementalStepSnapshot] = []
        final_by_order: dict[
            str, tuple[RunSnapshot, int, int, float, dict[str, float]]
        ] = {}
        monotone_by_order: dict[str, bool] = {}

        for order_name, ordered_docs in orders.items():
            prev_run_id: str | None = None
            prev_snap: RunSnapshot | None = None
            prev_tau: dict[str, float] = {}
            prev_s_used: float | None = None
            is_monotone = True
            accumulated_paths: list[str] = []

            for step_idx, doc_path in enumerate(ordered_docs, start=1):
                accumulated_paths.append(doc_path)
                step_run_id = f"{run_prefix}-{order_name}-step{step_idx}"
                step_pipe = pipeline_factory()
                step_exec = await step_pipe.run(
                    PipelineInput(source_paths=list(accumulated_paths)),
                    run_id=step_run_id,
                    parent_run_id=prev_run_id,
                )
                step_snap = await self.snapshot_loader.load_snapshot(
                    step_run_id, execution_result=step_exec
                )
                dup_cnt, dup_rate = _compute_duplicate_entities(step_snap)
                contra_cnt = _compute_cross_doc_contradictions(step_snap, self.schema)
                s_used = self._s_used(step_snap)
                if prev_s_used is not None and s_used + 1e-6 < prev_s_used:
                    is_monotone = False
                prev_s_used = s_used

                curr_tau = _solve_dqbaf_degrees(step_snap, self.schema)
                if prev_snap is not None:
                    max_tau_drift, _ = await _compute_aligned_tau_drift(
                        step_snap,
                        curr_tau,
                        prev_snap,
                        prev_tau,
                        aligner=self.arg_aligner,
                        dataset_id=dataset_id,
                    )
                else:
                    max_tau_drift = 0.0
                mean_tau = (
                    sum(curr_tau.values()) / float(len(curr_tau)) if curr_tau else 0.0
                )
                step_snapshots.append(
                    IncrementalStepSnapshot(
                        order_name=order_name,
                        step_index=step_idx,
                        document_path=doc_path,
                        run_id=step_run_id,
                        entity_count=len(step_snap.knowledge_graph.entities()),
                        triple_count=len(step_snap.knowledge_graph.triples("all")),
                        atom_count=len(step_snap.argument_graph.atoms()),
                        duplicate_entity_count=dup_cnt,
                        duplicate_entity_rate=dup_rate,
                        cross_document_contradiction_count=contra_cnt,
                        s_used=round(s_used, 6),
                        dqbaf_mean_tau=round(mean_tau, 6),
                        dqbaf_max_tau_drift=round(max_tau_drift, 6),
                    )
                )
                prev_run_id = step_run_id
                prev_snap = step_snap
                prev_tau = curr_tau
                if step_idx == len(ordered_docs):
                    final_by_order[order_name] = (
                        step_snap,
                        dup_cnt,
                        contra_cnt,
                        s_used,
                        curr_tau,
                    )

            monotone_by_order[order_name] = is_monotone

        # 3. Pairwise order invariance across streams + vs. single-batch
        order_invariance: list[OrderPairInvariance] = []
        order_names = list(orders.keys())

        async def _compare_final(
            name_a: str,
            data_a: tuple[RunSnapshot, int, int, float, dict[str, float]],
            name_b: str,
            data_b: tuple[RunSnapshot, int, int, float, dict[str, float]],
        ) -> OrderPairInvariance:
            """Compare two final snapshots via bipartite KG and argument alignment."""
            snap_a, dup_a, contra_a, su_a, tau_a = data_a
            snap_b, dup_b, contra_b, su_b, tau_b = data_b
            alignment = await self.kg_aligner.align(
                snap_a.knowledge_graph,
                snap_b.knowledge_graph,
                run_id=snap_a.run_id,
                dataset_id=dataset_id,
            )
            node_j, edge_j = _jaccard_from_alignment(alignment)
            _, mean_abs_drift = await _compute_aligned_tau_drift(
                snap_a,
                tau_a,
                snap_b,
                tau_b,
                aligner=self.arg_aligner,
                dataset_id=dataset_id,
            )
            return OrderPairInvariance(
                order_a=name_a,
                order_b=name_b,
                aligned_node_jaccard=node_j,
                aligned_edge_jaccard=edge_j,
                duplicate_entity_delta=abs(dup_a - dup_b),
                contradiction_count_delta=abs(contra_a - contra_b),
                s_used_delta=round(abs(su_a - su_b), 6),
                dqbaf_mean_abs_tau_drift=round(mean_abs_drift, 6),
            )

        batch_tuple = (batch_snap, batch_dups, batch_contra, batch_s_used, batch_tau)
        for name in order_names:
            order_invariance.append(
                await _compare_final(name, final_by_order[name], "batch", batch_tuple)
            )
        for i, name_a in enumerate(order_names):
            for name_b in order_names[i + 1 :]:
                order_invariance.append(
                    await _compare_final(
                        name_a,
                        final_by_order[name_a],
                        name_b,
                        final_by_order[name_b],
                    )
                )

        mean_node_j = (
            sum(p.aligned_node_jaccard for p in order_invariance)
            / float(len(order_invariance))
            if order_invariance
            else 1.0
        )
        mean_edge_j = (
            sum(p.aligned_edge_jaccard for p in order_invariance)
            / float(len(order_invariance))
            if order_invariance
            else 1.0
        )
        max_dup_rate = max(
            (s.duplicate_entity_rate for s in step_snapshots), default=0.0
        )
        max_tau_drift = max(
            (
                max((s.dqbaf_max_tau_drift for s in step_snapshots), default=0.0),
                max(
                    (p.dqbaf_mean_abs_tau_drift for p in order_invariance), default=0.0
                ),
            )
        )

        return IncrementalStabilityReport(
            dataset_id=dataset_id,
            document_paths=docs,
            batch_run_id=batch_run_id,
            stream_orders=orders,
            step_snapshots=tuple(step_snapshots),
            order_invariance=tuple(order_invariance),
            mean_node_jaccard=round(mean_node_j, 6),
            mean_edge_jaccard=round(mean_edge_j, 6),
            max_duplicate_entity_rate=round(max_dup_rate, 6),
            max_dqbaf_tau_drift=round(max_tau_drift, 6),
            s_used_monotone_by_order=monotone_by_order,
        )


__all__ = [
    "IncrementalIngestionRunner",
    "IncrementalStabilityReport",
    "IncrementalStepSnapshot",
    "OrderPairInvariance",
]
