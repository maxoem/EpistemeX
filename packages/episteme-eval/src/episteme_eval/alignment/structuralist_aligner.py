"""Exact class-stratified Kuhn-Munkres aligner for Bourbaki TheoryNets.

Wraps ``epistemetrics`` Bourbaki model-class similarity across
``M_p, M, M_pp, GC, I_0, T`` with exact cardinality-prioritized
``linear_sum_assignment``, HITL :class:`EpistemicCurationLedger` overrides,
and :class:`GraphAlignmentCache` persistence.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

import numpy as np
from episteme_contracts.curation import EpistemicCurationLedger
from episteme_contracts.domain import TheoryNet
from episteme_contracts.evaluation import (
    AlignmentStatus,
    AttributeAgreementMatrix,
    AttributeFieldAgreement,
    EdgeAlignment,
    EvaluationDomain,
    GraphAlignment,
    NodeAlignment,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.protocols.evaluation import TheoryNetView
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig
from epistemetrics.adapters.contracts import theory_graph_from_theory_net
from epistemetrics.epistemic.model_evaluation import (
    classify_model_components,
    compute_node_match_similarity,
    extract_graph_nodes_and_edges,
)
from epistemetrics.graph.theory_graph import TheoryGraph

from episteme_eval.alignment.cache import GraphAlignmentCache
from episteme_eval.alignment.solver import (
    solve_cardinality_prioritized_assignment,
    solve_unthresholded_assignment,
)

_EVAL_MODEL_CLASSES: tuple[str, ...] = (
    "potential_models",
    "actual_models",
    "partial_potential_models",
    "constraints",
    "paradigms",
    "theory_elements",
)


def structuralist_edge_key(index: int, edge: dict[str, Any]) -> str:
    """Identify an edge in the ordered Suite 15 structuralist graph projection."""
    return f"struct::{index}::{edge['source']}::{edge['relation_type'].value}::{edge['target']}"


class OptimalStructuralistAligner:
    """Class-stratified Kuhn-Munkres aligner for :class:`TheoryNetView` graphs.

    Implements :class:`~episteme_contracts.protocols.evaluation.GraphAligner` and
    :class:`~episteme_contracts.fingerprint.Fingerprintable`.

    Parameters
    ----------
    schema : SchemaConfig or None, optional
        Schema governing TheoryNet polarity and relation semantics.
    sim_threshold : float, default 0.50
        Minimum Bourbaki node similarity threshold required for discrete matches.
    exact_match_threshold : float, default 0.99
        Threshold above which exact matches receive ``AlignmentStatus.EXACT``.
    curation_ledger : EpistemicCurationLedger or None, optional
        Optional HITL ledger enforcing ``must_link`` and ``cannot_link`` pairs.
    cache : GraphAlignmentCache or None, optional
        Optional ``FingerprintExcluded`` disk cache for ``GraphAlignment`` artifacts.
    """

    domain: EvaluationDomain = EvaluationDomain.THEORY_NET

    def __init__(
        self,
        *,
        schema: SchemaConfig | None = None,
        sim_threshold: float = 0.50,
        exact_match_threshold: float = 0.99,
        curation_ledger: EpistemicCurationLedger | None = None,
        cache: GraphAlignmentCache | None = None,
    ) -> None:
        """Initialize the class-stratified Kuhn-Munkres structuralist aligner."""
        self.schema = schema or DEFAULT_SCHEMA
        self.sim_threshold = float(sim_threshold)
        self.exact_match_threshold = float(exact_match_threshold)
        self.curation_ledger = curation_ledger
        self.cache = cache

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable aligner configuration fingerprint."""
        return {
            "class": type(self).__name__,
            "domain": self.domain.value,
            "schema_version": self.schema.version,
            "edge_assignment_version": 2,
            "sim_threshold": self.sim_threshold,
            "exact_match_threshold": self.exact_match_threshold,
        }

    def _to_theory_graph(
        self, target: TheoryNetView | TheoryNet | TheoryGraph
    ) -> TheoryGraph:
        """Convert a ``TheoryNetView``, ``TheoryNet``, or ``TheoryGraph`` into ``TheoryGraph``."""
        if isinstance(target, TheoryGraph):
            return target
        if isinstance(target, TheoryNet):
            return theory_graph_from_theory_net(target, schema=self.schema)
        return theory_graph_from_theory_net(target.theory_net(), schema=self.schema)

    def _curation_masks(
        self,
        pred_ids: list[str],
        ref_ids: list[str],
        pred_nodes: dict[str, dict[str, Any]],
        ref_nodes: dict[str, dict[str, Any]],
    ) -> tuple[set[tuple[int, int]], set[tuple[int, int]]]:
        """Resolve ``must_link`` and ``cannot_link`` index pairs for node lists."""
        if self.curation_ledger is None:
            return set(), set()
        must_link: set[tuple[int, int]] = set()
        cannot_link: set[tuple[int, int]] = set()
        for i, pid in enumerate(pred_ids):
            pname = str(pred_nodes[pid]["name"])
            for j, rid in enumerate(ref_ids):
                rname = str(ref_nodes[rid]["name"])
                if self.curation_ledger.is_cannot_link(pid, rid, pname, rname):
                    cannot_link.add((i, j))
                elif self.curation_ledger.is_must_link(pid, rid, pname, rname):
                    must_link.add((i, j))
        return must_link, cannot_link

    @staticmethod
    def _graph_fingerprint(
        nodes: dict[str, dict[str, Any]],
        edges: list[dict[str, Any]],
    ) -> str:
        """Compute deterministic content fingerprint over extracted structuralist graph."""
        return stable_fingerprint(
            {
                "nodes": [
                    {
                        "id": nid,
                        "name": nodes[nid]["name"],
                        "type": str(nodes[nid]["node_type"]),
                        "status": str(nodes[nid]["epistemic_status"]),
                        "axiom": nodes[nid].get("formal_axiom", ""),
                    }
                    for nid in sorted(nodes)
                ],
                "edges": [
                    (
                        str(e["source"]),
                        str(e["relation_type"]),
                        str(e["target"]),
                        int(e.get("polarity", 0)),
                    )
                    for e in edges
                ],
            }
        )

    async def align(
        self,
        predicted: TheoryNetView | TheoryNet | TheoryGraph,
        reference: TheoryNetView | TheoryNet | TheoryGraph,
        *,
        run_id: str = "",
        dataset_id: str = "",
    ) -> GraphAlignment:
        """Compute class-stratified Kuhn-Munkres :class:`GraphAlignment`.

        Parameters
        ----------
        predicted : TheoryNetView or TheoryNet or TheoryGraph
            Predicted theory graph or role view.
        reference : TheoryNetView or TheoryNet or TheoryGraph
            Reference gold theory graph or role view.
        run_id : str, default ""
            Evaluated run identifier.
        dataset_id : str, default ""
            Reference dataset identifier.

        Returns
        -------
        GraphAlignment
            Canonical 1-to-1 structuralist correspondence artifact.
        """
        pred_graph = self._to_theory_graph(predicted)
        ref_graph = self._to_theory_graph(reference)
        pred_nodes, pred_edges = extract_graph_nodes_and_edges(pred_graph)
        ref_nodes, ref_edges = extract_graph_nodes_and_edges(ref_graph)

        aligner_fp = stable_fingerprint(self.fingerprint())
        ledger_fp = None
        if self.curation_ledger is not None:
            ledger_fp = stable_fingerprint(
                {
                    **self.curation_ledger.model_dump(mode="json"),
                    "must_link_entities": sorted(
                        self.curation_ledger.must_link_entities
                    ),
                    "cannot_link_entities": sorted(
                        self.curation_ledger.cannot_link_entities
                    ),
                }
            )
        pred_fp = self._graph_fingerprint(pred_nodes, pred_edges)
        ref_fp = self._graph_fingerprint(ref_nodes, ref_edges)
        cache_key = GraphAlignmentCache.compute_cache_key(
            pred_fp, ref_fp, aligner_fp, ledger_fp
        )
        if self.cache is not None:
            cached = self.cache.get(cache_key)
            if cached is not None:
                return cached

        pred_classes = classify_model_components(pred_nodes, pred_edges)
        ref_classes = classify_model_components(ref_nodes, ref_edges)

        matched_pred: set[str] = set()
        matched_ref: set[str] = set()
        node_alignments: list[NodeAlignment] = []
        pred_to_ref: dict[str, str] = {}
        matched_breakdowns: dict[tuple[str, str], dict[str, float]] = {}

        # Stage 1: Class-stratified exact Kuhn-Munkres assignment across M_p, M, M_pp, GC, I_0, T
        for m_class in _EVAL_MODEL_CLASSES:
            cand_pred = sorted(
                pid for pid in pred_classes[m_class] if pid not in matched_pred
            )
            cand_ref = sorted(
                rid for rid in ref_classes[m_class] if rid not in matched_ref
            )
            if not cand_pred or not cand_ref:
                continue

            sim_mat = np.zeros((len(cand_pred), len(cand_ref)), dtype=np.float64)
            bd_map: dict[tuple[int, int], dict[str, float]] = {}
            for i, pid in enumerate(cand_pred):
                for j, rid in enumerate(cand_ref):
                    score, props = compute_node_match_similarity(
                        ref_nodes[rid], pred_nodes[pid]
                    )
                    sim_mat[i, j] = score
                    bd_map[(i, j)] = props

            must_link, cannot_link = self._curation_masks(
                cand_pred, cand_ref, pred_nodes, ref_nodes
            )
            matches = solve_cardinality_prioritized_assignment(
                sim_mat,
                threshold=self.sim_threshold,
                curated_must_link=must_link,
                curated_cannot_link=cannot_link,
            )
            for ri, ci, sim_val in matches:
                pid = cand_pred[ri]
                rid = cand_ref[ci]
                matched_pred.add(pid)
                matched_ref.add(rid)
                pred_to_ref[pid] = rid
                matched_breakdowns[(pid, rid)] = bd_map[(ri, ci)]
                status = (
                    AlignmentStatus.CURATED_MATCH
                    if (ri, ci) in must_link
                    else (
                        AlignmentStatus.EXACT
                        if sim_val >= self.exact_match_threshold
                        and pred_nodes[pid]["name"].strip().lower()
                        == ref_nodes[rid]["name"].strip().lower()
                        else AlignmentStatus.SOFT_MATCH
                    )
                )
                node_alignments.append(
                    NodeAlignment(
                        pred_id=pid,
                        ref_id=rid,
                        similarity=round(sim_val, 6),
                        status=status,
                        component_breakdown=bd_map[(ri, ci)],
                    )
                )

        # Stage 2: Exact Kuhn-Munkres fallback for remaining unmatched nodes
        rem_pred = sorted(pid for pid in pred_nodes if pid not in matched_pred)
        rem_ref = sorted(rid for rid in ref_nodes if rid not in matched_ref)
        if rem_pred and rem_ref:
            sim_mat = np.zeros((len(rem_pred), len(rem_ref)), dtype=np.float64)
            bd_map = {}
            for i, pid in enumerate(rem_pred):
                for j, rid in enumerate(rem_ref):
                    score, props = compute_node_match_similarity(
                        ref_nodes[rid], pred_nodes[pid]
                    )
                    sim_mat[i, j] = score
                    bd_map[(i, j)] = props
            must_link, cannot_link = self._curation_masks(
                rem_pred, rem_ref, pred_nodes, ref_nodes
            )
            fallback_matches = solve_cardinality_prioritized_assignment(
                sim_mat,
                threshold=self.sim_threshold,
                curated_must_link=must_link,
                curated_cannot_link=cannot_link,
            )
            for ri, ci, sim_val in fallback_matches:
                pid = rem_pred[ri]
                rid = rem_ref[ci]
                matched_pred.add(pid)
                matched_ref.add(rid)
                pred_to_ref[pid] = rid
                matched_breakdowns[(pid, rid)] = bd_map[(ri, ci)]
                status = (
                    AlignmentStatus.CURATED_MATCH
                    if (ri, ci) in must_link
                    else (
                        AlignmentStatus.EXACT
                        if sim_val >= self.exact_match_threshold
                        and pred_nodes[pid]["name"].strip().lower()
                        == ref_nodes[rid]["name"].strip().lower()
                        else AlignmentStatus.SOFT_MATCH
                    )
                )
                node_alignments.append(
                    NodeAlignment(
                        pred_id=pid,
                        ref_id=rid,
                        similarity=round(sim_val, 6),
                        status=status,
                        component_breakdown=bd_map[(ri, ci)],
                    )
                )

        for pid in sorted(pred_nodes):
            if pid not in matched_pred:
                node_alignments.append(
                    NodeAlignment(
                        pred_id=pid,
                        ref_id=None,
                        similarity=0.0,
                        status=AlignmentStatus.SPURIOUS,
                    )
                )
        for rid in sorted(ref_nodes):
            if rid not in matched_ref:
                node_alignments.append(
                    NodeAlignment(
                        pred_id=None,
                        ref_id=rid,
                        similarity=0.0,
                        status=AlignmentStatus.OMITTED,
                    )
                )

        # Edge alignment (graph-consistent + unthresholded)
        edge_sim = np.zeros((len(pred_edges), len(ref_edges)), dtype=np.float64)
        pred_keys = [
            structuralist_edge_key(i, edge) for i, edge in enumerate(pred_edges)
        ]
        ref_keys = [structuralist_edge_key(i, edge) for i, edge in enumerate(ref_edges)]
        edge_must: set[tuple[int, int]] = set()
        edge_cannot: set[tuple[int, int]] = set()
        for i, pe in enumerate(pred_edges):
            for j, re_edge in enumerate(ref_edges):
                if (
                    pred_to_ref.get(pe["source"]) != re_edge["source"]
                    or pred_to_ref.get(pe["target"]) != re_edge["target"]
                ):
                    if self.sim_threshold <= 0.0:
                        edge_cannot.add((i, j))
                    continue
                if self.curation_ledger is not None:
                    pair = (pred_keys[i], ref_keys[j])
                    if pair in self.curation_ledger.cannot_link_entities:
                        edge_cannot.add((i, j))
                    elif pair in self.curation_ledger.must_link_entities:
                        edge_must.add((i, j))
                rel_match = (
                    1.0 if pe["relation_type"] == re_edge["relation_type"] else 0.5
                )
                pol_match = 1.0 if pe["polarity"] == re_edge["polarity"] else 0.0
                edge_sim[i, j] = 0.7 * rel_match + 0.3 * pol_match

        forced_pred = {i for i, _ in edge_must}
        forced_ref = {j for _, j in edge_must}
        if len(forced_pred) != len(edge_must) or len(forced_ref) != len(edge_must):
            raise ValueError("Required structuralist edge pairs must be one-to-one.")
        for i, j in edge_must:
            edge_cannot.update((i, k) for k in range(len(ref_edges)) if k != j)
            edge_cannot.update((k, j) for k in range(len(pred_edges)) if k != i)

        edge_matches = solve_cardinality_prioritized_assignment(
            edge_sim,
            threshold=self.sim_threshold,
            curated_must_link=edge_must,
            curated_cannot_link=edge_cannot,
        )
        unthresh_edge_matches = solve_unthresholded_assignment(
            edge_sim, curated_must_link=edge_must, curated_cannot_link=edge_cannot
        )

        def _build_edge_entries(
            selected: list[tuple[int, int, float]],
        ) -> list[EdgeAlignment]:
            """Convert matched and unmatched structuralist edge indices into ``EdgeAlignment`` entries."""
            matched_p = {ri: (ci, s) for ri, ci, s in selected}
            matched_r = {ci for _, ci, _ in selected}
            entries: list[EdgeAlignment] = []
            for ri, (ci, s) in sorted(matched_p.items()):
                pe = pred_edges[ri]
                re_edge = ref_edges[ci]
                p_rel = str(pe["relation_type"].value)
                r_rel = str(re_edge["relation_type"].value)
                entries.append(
                    EdgeAlignment(
                        pred_edge_key=pred_keys[ri],
                        ref_edge_key=ref_keys[ci],
                        pred_premise_ids=(str(pe["source"]),),
                        pred_target_id=str(pe["target"]),
                        ref_premise_ids=(str(re_edge["source"]),),
                        ref_target_id=str(re_edge["target"]),
                        target_kind="node",
                        pred_relation=p_rel,
                        ref_relation=r_rel,
                        similarity=round(s, 6),
                        polarity_concordant=(pe["polarity"] == re_edge["polarity"]),
                        status=(
                            AlignmentStatus.CURATED_MATCH
                            if (ri, ci) in edge_must
                            else (
                                AlignmentStatus.EXACT
                                if s >= self.exact_match_threshold
                                else AlignmentStatus.SOFT_MATCH
                            )
                        ),
                    )
                )
            for ri, pe in enumerate(pred_edges):
                if ri in matched_p:
                    continue
                p_rel = str(pe["relation_type"].value)
                entries.append(
                    EdgeAlignment(
                        pred_edge_key=pred_keys[ri],
                        ref_edge_key=None,
                        pred_premise_ids=(str(pe["source"]),),
                        pred_target_id=str(pe["target"]),
                        target_kind="node",
                        pred_relation=p_rel,
                        similarity=0.0,
                        status=AlignmentStatus.SPURIOUS,
                    )
                )
            for ci, re_edge in enumerate(ref_edges):
                if ci in matched_r:
                    continue
                r_rel = str(re_edge["relation_type"].value)
                entries.append(
                    EdgeAlignment(
                        pred_edge_key=None,
                        ref_edge_key=ref_keys[ci],
                        ref_premise_ids=(str(re_edge["source"]),),
                        ref_target_id=str(re_edge["target"]),
                        target_kind="node",
                        ref_relation=r_rel,
                        similarity=0.0,
                        status=AlignmentStatus.OMITTED,
                    )
                )
            return entries

        edge_alignments = _build_edge_entries(edge_matches)
        unthresh_alignments = _build_edge_entries(unthresh_edge_matches)

        # Pass-3 attribute agreement over node_type and epistemic_status
        type_matches = 0
        status_matches = 0
        type_res: Counter[str] = Counter()
        status_res: Counter[str] = Counter()
        n_compared = len(matched_breakdowns)
        for pid, rid in matched_breakdowns:
            pn = pred_nodes[pid]
            rn = ref_nodes[rid]
            if pn["node_type"] == rn["node_type"]:
                type_matches += 1
            else:
                type_res[f"{rn['node_type'].value}->{pn['node_type'].value}"] += 1
            if pn["epistemic_status"] == rn["epistemic_status"]:
                status_matches += 1
            else:
                status_res[
                    f"{rn['epistemic_status'].value}->{pn['epistemic_status'].value}"
                ] += 1

        node_fields: dict[str, AttributeFieldAgreement] = {}
        if n_compared > 0:
            node_fields["node_type"] = AttributeFieldAgreement(
                field_name="node_type",
                exact_agreement_rate=round(type_matches / float(n_compared), 6),
                matched_count=type_matches,
                total_compared=n_compared,
                residual_counts=dict(type_res),
            )
            node_fields["epistemic_status"] = AttributeFieldAgreement(
                field_name="epistemic_status",
                exact_agreement_rate=round(status_matches / float(n_compared), 6),
                matched_count=status_matches,
                total_compared=n_compared,
                residual_counts=dict(status_res),
            )
        overall_attr = (
            round((type_matches + status_matches) / float(2 * n_compared), 6)
            if n_compared > 0
            else 1.0
        )
        cov_recall = (
            round(len(matched_ref) / float(len(ref_nodes)), 6) if ref_nodes else 1.0
        )
        attr_matrix = AttributeAgreementMatrix(
            aligned_coverage_recall=cov_recall,
            node_fields=node_fields,
            edge_fields={},
            overall_agreement=overall_attr,
        )

        alignment = GraphAlignment(
            alignment_id=f"struct-align::{cache_key[:16]}",
            run_id=run_id,
            dataset_id=dataset_id,
            domain=self.domain,
            aligner_fingerprint=aligner_fp,
            curation_ledger_fingerprint=ledger_fp,
            node_alignments=tuple(node_alignments),
            edge_alignments=tuple(edge_alignments),
            standalone_edge_alignments=tuple(edge_alignments),
            unthresholded_edge_alignments=tuple(unthresh_alignments),
            unthresholded_standalone_edge_alignments=tuple(unthresh_alignments),
            attribute_agreement=attr_matrix,
            directionality_inversion_rate=0.0,
        )
        if self.cache is not None:
            self.cache.put(cache_key, alignment)
        return alignment


__all__ = ["OptimalStructuralistAligner"]
