"""Layer-3/4 Theory-Net structuralist, poset, and reference-free virtue evaluators."""

from __future__ import annotations

from typing import Any

from episteme_contracts.evaluation import (
    EvaluationDomain,
    EvaluationErrorBucket,
    EvaluationSliceResult,
    GraphAlignment,
    MetricValue,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.protocols.evaluation import TheoryNetView
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig
from epistemetrics.adapters.contracts import (
    compute_z1_grounding,
    theory_graph_from_theory_net,
)
from epistemetrics.epistemic.model_evaluation import (
    classify_model_components,
    extract_graph_nodes_and_edges,
)
from epistemetrics.epistemic.poset_evaluation import evaluate_specialization_poset
from epistemetrics.epistemic.qbaf import solve_continuous_qbaf

from episteme_eval.alignment.structuralist_aligner import OptimalStructuralistAligner
from episteme_eval.evaluators._metrics import (
    MATCHED_ALIGNMENT_STATUSES,
    evaluator_fp,
    make_metric,
)

_CORE_MODEL_CLASSES: tuple[str, ...] = (
    "potential_models",
    "actual_models",
    "partial_potential_models",
    "constraints",
    "paradigms",
)
_ALL_MODEL_CLASSES: tuple[str, ...] = (*_CORE_MODEL_CLASSES, "theory_elements")


class StructuralistSubsumptionEvaluator:
    """Evaluates Bourbaki capability subsumption ``G_pred >=cap G_ref`` over ``TheoryNetView``.

    Consumes :class:`GraphAlignment` (or runs :class:`OptimalStructuralistAligner`)
    and reports ``component_completeness`` (renamed from ``mcc`` to prevent
    collision with ``matthews_corrcoef``), ``aor``, ``pfs``, ``edge_fidelity``,
    ``is_subsumed``, and per-class completeness across ``M_p``, ``M``, ``M_pp``,
    ``GC``, ``I_0``, and ``T``.

    Parameters
    ----------
    schema : SchemaConfig or None, optional
        Schema governing TheoryNet relation polarities.
    aligner : OptimalStructuralistAligner or None, optional
        Fallback structuralist aligner used when ``alignment=None``.
    min_component_completeness : float, default 1.0
        Minimum ``component_completeness`` required for ``is_subsumed = 1.0``.
    min_pfs : float, default 0.8
        Minimum Property Fidelity Score required for ``is_subsumed = 1.0``.
    name : str, default "structuralist_subsumption"
        Evaluator identifier emitted in :class:`EvaluationSliceResult`.
    """

    domain: EvaluationDomain = EvaluationDomain.THEORY_NET

    def __init__(
        self,
        *,
        schema: SchemaConfig | None = None,
        aligner: OptimalStructuralistAligner | None = None,
        min_component_completeness: float = 1.0,
        min_pfs: float = 0.8,
        name: str = "structuralist_subsumption",
    ) -> None:
        """Initialize the structuralist capability subsumption evaluator."""
        self.schema = schema or DEFAULT_SCHEMA
        self.aligner = aligner
        self.min_component_completeness = float(min_component_completeness)
        self.min_pfs = float(min_pfs)
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "domain": self.domain.value,
            "schema_version": self.schema.version,
            "schema_fp": stable_fingerprint(self.schema.model_dump(mode="json")),
            "aligner": (
                self.aligner.fingerprint() if self.aligner is not None else None
            ),
            "min_component_completeness": self.min_component_completeness,
            "min_pfs": self.min_pfs,
        }

    async def evaluate(
        self,
        predicted: TheoryNetView,
        reference: TheoryNetView,
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        """Evaluate capability subsumption ``G_pred >=cap G_ref`` using ``GraphAlignment``."""
        active_alignment = alignment
        if active_alignment is None:
            if self.aligner is None:
                raise ValueError(
                    "StructuralistSubsumptionEvaluator requires a GraphAlignment or an "
                    "injected OptimalStructuralistAligner."
                )
            active_alignment = await self.aligner.align(predicted, reference)

        pred_graph = theory_graph_from_theory_net(
            predicted.theory_net(), schema=self.schema
        )
        ref_graph = theory_graph_from_theory_net(
            reference.theory_net(), schema=self.schema
        )
        pred_nodes, pred_edges = extract_graph_nodes_and_edges(pred_graph)
        ref_nodes, ref_edges = extract_graph_nodes_and_edges(ref_graph)

        if not ref_nodes:
            is_empty_pred = len(pred_nodes) == 0
            comp = 1.0 if is_empty_pred else 0.0
            metrics_empty: tuple[MetricValue, ...] = (
                make_metric("component_completeness", self.domain, comp, sample_size=0),
                make_metric(
                    "aor",
                    self.domain,
                    0.0,
                    higher_is_better=False,
                    threshold=0.0,
                    sample_size=0,
                ),
                make_metric("pfs", self.domain, 1.0, sample_size=0),
                make_metric("edge_fidelity", self.domain, 1.0, sample_size=0),
                make_metric(
                    "is_subsumed",
                    self.domain,
                    1.0 if is_empty_pred else 0.0,
                    sample_size=1,
                ),
            )
            return EvaluationSliceResult(
                evaluator_name=self.name,
                evaluator_fingerprint=evaluator_fp(self),
                domain=self.domain,
                slice_name="subsumption",
                metrics=metrics_empty,
                alignment_id=active_alignment.alignment_id,
            )

        ref_classes = classify_model_components(ref_nodes, ref_edges)
        pred_classes = classify_model_components(pred_nodes, pred_edges)

        matched_ref_ids = {
            entry.ref_id
            for entry in active_alignment.node_alignments
            if entry.pred_id is not None
            and entry.ref_id is not None
            and entry.status in MATCHED_ALIGNMENT_STATUSES
            and entry.ref_id in ref_nodes
        }
        ref_to_pred = {
            entry.ref_id: entry.pred_id
            for entry in active_alignment.node_alignments
            if entry.pred_id is not None
            and entry.ref_id is not None
            and entry.status in MATCHED_ALIGNMENT_STATUSES
        }

        component_matches: dict[str, int] = {}
        component_scores: dict[str, float] = {}
        for m_class in _ALL_MODEL_CLASSES:
            ref_set = ref_classes[m_class]
            hit_count = len(ref_set & matched_ref_ids)
            component_matches[m_class] = hit_count
            component_scores[m_class] = (
                float(hit_count) / float(len(ref_set)) if ref_set else 1.0
            )

        total_core_ref = sum(len(ref_classes[k]) for k in _CORE_MODEL_CLASSES)
        total_core_matched = sum(component_matches[k] for k in _CORE_MODEL_CLASSES)
        if total_core_ref > 0:
            component_completeness = float(total_core_matched) / float(total_core_ref)
        else:
            component_completeness = float(len(matched_ref_ids)) / float(len(ref_nodes))

        actual_ref = ref_classes["actual_models"]
        unmatched_actual = sorted(actual_ref - matched_ref_ids)
        aor = (
            float(len(unmatched_actual)) / float(len(actual_ref)) if actual_ref else 0.0
        )

        # Edge fidelity over aligned endpoint pairs
        edge_fidelity_scores: list[float] = []
        if ref_edges:
            pred_edge_map: dict[tuple[str, str], list[dict[str, Any]]] = {}
            for pe in pred_edges:
                pred_edge_map.setdefault((pe["source"], pe["target"]), []).append(pe)
            for re_edge in ref_edges:
                s_pred = ref_to_pred.get(re_edge["source"])
                t_pred = ref_to_pred.get(re_edge["target"])
                if s_pred and t_pred and (s_pred, t_pred) in pred_edge_map:
                    best = 0.0
                    for ce in pred_edge_map[(s_pred, t_pred)]:
                        rel_match = (
                            1.0
                            if ce["relation_type"] == re_edge["relation_type"]
                            else 0.5
                        )
                        pol_match = (
                            1.0 if ce["polarity"] == re_edge["polarity"] else 0.0
                        )
                        w_ref = float(re_edge.get("weight", 1.0))
                        w_pred = float(ce.get("weight", 1.0))
                        w_fid = max(0.0, 1.0 - abs(w_ref - w_pred) / max(w_ref, 1.0))
                        best = max(
                            best, 0.5 * rel_match + 0.3 * pol_match + 0.2 * w_fid
                        )
                    edge_fidelity_scores.append(best)
                else:
                    edge_fidelity_scores.append(0.0)
        edge_fidelity = (
            sum(edge_fidelity_scores) / float(len(edge_fidelity_scores))
            if edge_fidelity_scores
            else 1.0
        )

        # Pass-3 node attribute agreement (node_type & epistemic_status)
        if active_alignment.attribute_agreement is not None:
            node_attr_acc = active_alignment.attribute_agreement.overall_agreement
        elif ref_to_pred:
            type_hits = sum(
                1
                for rid, pid in ref_to_pred.items()
                if rid in ref_nodes
                and pid in pred_nodes
                and ref_nodes[rid]["node_type"] == pred_nodes[pid]["node_type"]
            )
            status_hits = sum(
                1
                for rid, pid in ref_to_pred.items()
                if rid in ref_nodes
                and pid in pred_nodes
                and ref_nodes[rid]["epistemic_status"]
                == pred_nodes[pid]["epistemic_status"]
            )
            node_attr_acc = float(type_hits + status_hits) / float(2 * len(ref_to_pred))
        else:
            node_attr_acc = 0.0

        pfs = 0.5 * node_attr_acc + 0.5 * edge_fidelity
        is_subsumed = (
            (aor == 0.0)
            and (component_completeness >= self.min_component_completeness)
            and (pfs >= self.min_pfs)
        )

        metrics: list[MetricValue] = [
            make_metric(
                "component_completeness",
                self.domain,
                component_completeness,
                threshold=self.min_component_completeness,
                sample_size=total_core_ref or len(ref_nodes),
            ),
            make_metric(
                "aor",
                self.domain,
                aor,
                higher_is_better=False,
                threshold=0.0,
                sample_size=len(actual_ref),
            ),
            make_metric(
                "pfs",
                self.domain,
                pfs,
                threshold=self.min_pfs,
                sample_size=len(ref_to_pred),
            ),
            make_metric(
                "edge_fidelity",
                self.domain,
                edge_fidelity,
                sample_size=len(ref_edges),
            ),
            make_metric(
                "is_subsumed",
                self.domain,
                1.0 if is_subsumed else 0.0,
                sample_size=1,
            ),
        ]
        for m_class in _ALL_MODEL_CLASSES:
            metrics.append(
                make_metric(
                    f"completeness_{m_class}",
                    self.domain,
                    component_scores[m_class],
                    sample_size=len(ref_classes[m_class]),
                )
            )

        buckets: list[EvaluationErrorBucket] = []
        if unmatched_actual:
            buckets.append(
                EvaluationErrorBucket(
                    bucket="axiomatic_omission",
                    count=len(unmatched_actual),
                    description="Reference Actual Model / Axiom laws omitted by predicted TheoryNet.",
                )
            )

        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name="subsumption",
            metrics=tuple(metrics),
            error_buckets=tuple(buckets),
            alignment_id=active_alignment.alignment_id,
            metadata={
                "component_counts_ref": {k: len(v) for k, v in ref_classes.items()},
                "component_counts_pred": {k: len(v) for k, v in pred_classes.items()},
                "component_matches": component_matches,
                "unmatched_actual_models": unmatched_actual,
                "unmatched_ref_nodes": sorted(set(ref_nodes.keys()) - matched_ref_ids),
            },
        )


class SpecializationPosetEvaluator:
    """Evaluates Theory-Element specialization DAGs, root conformity, and reachability.

    Resolves predicted-to-reference ``TheoryElement`` identifiers strictly
    through :class:`GraphAlignment` before calling
    :func:`epistemetrics.epistemic.poset_evaluation.evaluate_specialization_poset`.
    """

    domain: EvaluationDomain = EvaluationDomain.THEORY_NET

    def __init__(
        self,
        *,
        schema: SchemaConfig | None = None,
        aligner: OptimalStructuralistAligner | None = None,
        gold_root_id: str | None = None,
        name: str = "specialization_poset",
    ) -> None:
        """Initialize the Theory-Net specialization poset evaluator."""
        self.schema = schema or DEFAULT_SCHEMA
        self.aligner = aligner
        self.gold_root_id = gold_root_id
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "domain": self.domain.value,
            "schema_version": self.schema.version,
            "schema_fp": stable_fingerprint(self.schema.model_dump(mode="json")),
            "aligner": (
                self.aligner.fingerprint() if self.aligner is not None else None
            ),
            "gold_root_id": self.gold_root_id,
        }

    async def evaluate(
        self,
        predicted: TheoryNetView,
        reference: TheoryNetView,
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        """Evaluate DAG acyclicity, root conformity, poset F1, and reachability F1."""
        active_alignment = alignment
        if active_alignment is None and self.aligner is not None:
            active_alignment = await self.aligner.align(predicted, reference)

        node_mapping: dict[str, str] = {}
        if active_alignment is not None:
            for entry in active_alignment.node_alignments:
                if (
                    entry.pred_id is not None
                    and entry.ref_id is not None
                    and entry.status in MATCHED_ALIGNMENT_STATUSES
                ):
                    node_mapping[entry.pred_id] = entry.ref_id

        pred_graph = theory_graph_from_theory_net(
            predicted.theory_net(), schema=self.schema
        )
        ref_graph = theory_graph_from_theory_net(
            reference.theory_net(), schema=self.schema
        )

        poset_res = evaluate_specialization_poset(
            pred_graph,
            ref_graph,
            gold_root_id=self.gold_root_id,
            node_mapping=node_mapping,
        )

        metrics: tuple[MetricValue, ...] = (
            make_metric(
                "is_dag",
                self.domain,
                1.0 if poset_res.is_dag else 0.0,
                threshold=1.0,
                sample_size=1,
            ),
            make_metric(
                "is_strict_partial_order",
                self.domain,
                1.0 if poset_res.is_strict_partial_order else 0.0,
                threshold=1.0,
                sample_size=1,
            ),
            make_metric(
                "root_conformity",
                self.domain,
                1.0 if poset_res.root_conformity else 0.0,
                sample_size=1,
            ),
            make_metric(
                "hierarchical_subsumption_score",
                self.domain,
                poset_res.hierarchical_subsumption_score,
                sample_size=poset_res.num_predicted_edges,
            ),
            make_metric(
                "poset_precision",
                self.domain,
                poset_res.precision,
                sample_size=poset_res.num_predicted_edges,
            ),
            make_metric(
                "poset_recall",
                self.domain,
                poset_res.recall,
                sample_size=poset_res.num_reference_edges,
            ),
            make_metric(
                "poset_f1",
                self.domain,
                poset_res.f1,
                sample_size=poset_res.num_reference_edges,
            ),
            make_metric(
                "reachability_precision",
                self.domain,
                poset_res.reachability_precision,
                sample_size=poset_res.num_predicted_edges,
            ),
            make_metric(
                "reachability_recall",
                self.domain,
                poset_res.reachability_recall,
                sample_size=poset_res.num_reference_edges,
            ),
            make_metric(
                "reachability_f1",
                self.domain,
                poset_res.reachability_f1,
                sample_size=poset_res.num_reference_edges,
            ),
        )

        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name="poset",
            metrics=metrics,
            alignment_id=(
                active_alignment.alignment_id if active_alignment is not None else None
            ),
            metadata=poset_res.model_dump(mode="json"),
        )


class ReferenceFreeVirtueEvaluator:
    """Zero-LLM reference-free D-QBAF stability and :math:`Z_1` empirical grounding evaluator.

    Implements :class:`~episteme_contracts.protocols.evaluation.UnsupervisedEvaluator`
    strictly over Phase-A implemented ``epistemetrics`` mathematical primitives
    (prohibiting LLM-as-a-Judge on Layer 3/4).
    """

    domain: EvaluationDomain = EvaluationDomain.THEORY_NET

    def __init__(
        self,
        *,
        schema: SchemaConfig | None = None,
        tolerance: float = 1e-4,
        name: str = "reference_free_virtue",
    ) -> None:
        """Initialize the mathematical reference-free virtue evaluator."""
        self.schema = schema or DEFAULT_SCHEMA
        self.tolerance = float(tolerance)
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "domain": self.domain.value,
            "schema_version": self.schema.version,
            "schema_fp": stable_fingerprint(self.schema.model_dump(mode="json")),
            "tolerance": self.tolerance,
        }

    def evaluate_unsupervised(self, predicted: TheoryNetView) -> EvaluationSliceResult:
        """Compute deterministic D-QBAF stability and ``Z_1`` empirical grounding."""
        net = predicted.theory_net()
        tg = theory_graph_from_theory_net(net, schema=self.schema)
        qbaf_res = solve_continuous_qbaf(tg, tolerance=self.tolerance)
        z1_res = compute_z1_grounding(net.atoms, net.relations, self.schema)

        mean_vol = (
            sum(qbaf_res.volatility_index.values())
            / float(len(qbaf_res.volatility_index))
            if qbaf_res.volatility_index
            else 0.0
        )

        metrics: tuple[MetricValue, ...] = (
            make_metric(
                "qbaf_converged",
                self.domain,
                1.0 if qbaf_res.converged else 0.0,
                threshold=1.0,
                sample_size=len(net.atoms),
            ),
            make_metric(
                "qbaf_final_delta",
                self.domain,
                qbaf_res.final_delta,
                higher_is_better=False,
                threshold=self.tolerance,
                sample_size=len(net.atoms),
            ),
            make_metric(
                "qbaf_mean_degree",
                self.domain,
                qbaf_res.mean_degree,
                sample_size=len(net.atoms),
            ),
            make_metric(
                "qbaf_mean_volatility",
                self.domain,
                mean_vol,
                higher_is_better=False,
                sample_size=len(net.atoms),
            ),
            make_metric(
                "z1_empirical_content_ratio",
                self.domain,
                z1_res.empirical_content_ratio,
                sample_size=len(z1_res.a_atom_ids),
            ),
            make_metric(
                "z1_grounded_count",
                self.domain,
                float(len(z1_res.z1_grounded_ids)),
                unit="count",
                sample_size=len(z1_res.a_atom_ids),
            ),
            make_metric(
                "z1_theoretical_count",
                self.domain,
                float(len(z1_res.a_atom_ids)),
                unit="count",
                sample_size=len(net.atoms),
            ),
            make_metric(
                "z1_empirical_count",
                self.domain,
                float(len(z1_res.b_atom_ids)),
                unit="count",
                sample_size=len(net.atoms),
            ),
        )
        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name="virtues",
            metrics=metrics,
            metadata={
                "qbaf_iterations": qbaf_res.iterations,
                "z1_grounded_ids": sorted(z1_res.z1_grounded_ids),
                "a_atom_ids": sorted(z1_res.a_atom_ids),
                "b_atom_ids": sorted(z1_res.b_atom_ids),
            },
        )


__all__ = [
    "ReferenceFreeVirtueEvaluator",
    "SpecializationPosetEvaluator",
    "StructuralistSubsumptionEvaluator",
]
