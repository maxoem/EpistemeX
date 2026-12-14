"""Alignment-backed probability calibration evaluator (ECE, ACE, MCE, Brier)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any, Literal

import numpy as np
from episteme_contracts.evaluation import (
    AlignmentStatus,
    EvaluationDomain,
    EvaluationSliceResult,
    GraphAlignment,
    MetricValue,
    l2_triple_edge_key,
)
from episteme_contracts.protocols.evaluation import (
    ArgumentGraphView,
    KnowledgeGraphView,
    TheoryNetView,
)
from pydantic import BaseModel, ConfigDict, Field

from episteme_eval.alignment.structuralist_aligner import OptimalStructuralistAligner
from episteme_eval.alignment.triple_aligner import OptimalBipartiteTripleAligner
from episteme_eval.evaluators._metrics import evaluator_fp, make_metric


class CalibrationReference(BaseModel):
    """Optional calibration reference wrapper carrying OWA surplus exclusions."""

    model_config = ConfigDict(frozen=True)

    gold: Any = None
    owa_surplus_keys: frozenset[str] = Field(default_factory=frozenset)


def compute_calibration_metrics(
    confidences: Sequence[float],
    labels: Sequence[int],
    *,
    num_bins: int = 10,
) -> tuple[float, float, float, float, list[dict[str, Any]]]:
    """Compute ECE, Adaptive Calibration Error (ACE), MCE, Brier score, and bins.

    Parameters
    ----------
    confidences : Sequence of float
        Predicted confidence probabilities clipped to ``[0.0, 1.0]``.
    labels : Sequence of int
        Binary ground-truth correctness labels ``{0, 1}``.
    num_bins : int, default 10
        Number of uniform and equal-mass calibration bins.

    Returns
    -------
    tuple of (float, float, float, float, list of dict)
        ``(ece, ace, mce, brier, reliability_bins)``.
    """
    n = len(confidences)
    if n == 0:
        return 0.0, 0.0, 0.0, 0.0, []

    probs = np.clip(np.asarray(confidences, dtype=np.float64), 0.0, 1.0)
    y = np.asarray(labels, dtype=np.float64)
    brier = float(np.mean((probs - y) ** 2))

    # 1. Equal-width ECE & MCE (Guo et al., 2017)
    ece = 0.0
    mce = 0.0
    bins_meta: list[dict[str, Any]] = []
    bin_edges = np.linspace(0.0, 1.0, num_bins + 1)
    for idx in range(num_bins):
        lo = float(bin_edges[idx])
        hi = float(bin_edges[idx + 1])
        if idx == 0:
            mask = (probs >= lo) & (probs <= hi)
        else:
            mask = (probs > lo) & (probs <= hi)
        cnt = int(np.sum(mask))
        if cnt > 0:
            mean_conf = float(np.mean(probs[mask]))
            mean_acc = float(np.mean(y[mask]))
            gap = abs(mean_acc - mean_conf)
            ece += (float(cnt) / float(n)) * gap
            mce = max(mce, gap)
        else:
            mean_conf = 0.0
            mean_acc = 0.0
            gap = 0.0
        bins_meta.append(
            {
                "bin_index": idx,
                "lower": round(lo, 4),
                "upper": round(hi, 4),
                "count": cnt,
                "mean_confidence": round(mean_conf, 6),
                "empirical_accuracy": round(mean_acc, 6),
                "gap": round(gap, 6),
            }
        )

    # 2. Equal-mass Adaptive Calibration Error (Nixon et al., 2019)
    order = np.argsort(probs, kind="mergesort")
    sorted_probs = probs[order]
    sorted_y = y[order]
    n_eff_bins = min(num_bins, n)
    ace = 0.0
    for idx in range(n_eff_bins):
        start = (idx * n) // n_eff_bins
        end = ((idx + 1) * n) // n_eff_bins
        if end <= start:
            continue
        b_conf = float(np.mean(sorted_probs[start:end]))
        b_acc = float(np.mean(sorted_y[start:end]))
        ace += (float(end - start) / float(n)) * abs(b_acc - b_conf)

    return ece, ace, mce, brier, bins_meta


class CalibrationEvaluator:
    """Alignment-backed calibration scorer across L2, L3, and TheoryNet predictions.

    Determines binary empirical correctness ``y_i in {0, 1}`` strictly through
    :class:`GraphAlignment` (eliminating raw runtime-UUID false negatives and
    ``TheoryAtom`` key mismatches), and excludes ``GROUNDED_OWA_SURPLUS`` and
    ``SPLIT_PARTITION`` items from negative ``y_i = 0`` corruption.
    """

    def __init__(
        self,
        *,
        domain: EvaluationDomain = EvaluationDomain.KNOWLEDGE_GRAPH,
        num_bins: int = 10,
        completeness_regime: Literal[
            "exhaustive_cwa", "core_only_owa"
        ] = "exhaustive_cwa",
        exclude_split_partition: bool = True,
        owa_surplus_keys: Iterable[str] = (),
        aligner: OptimalBipartiteTripleAligner
        | OptimalStructuralistAligner
        | None = None,
        name: str = "calibration",
    ) -> None:
        """Initialize the alignment-backed calibration evaluator."""
        self.domain = domain
        self.num_bins = max(2, int(num_bins))
        self.completeness_regime: Literal["exhaustive_cwa", "core_only_owa"] = (
            completeness_regime
        )
        self.exclude_split_partition = bool(exclude_split_partition)
        self.owa_surplus_keys: frozenset[str] = frozenset(owa_surplus_keys)
        self.aligner = aligner
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "domain": self.domain.value,
            "num_bins": self.num_bins,
            "completeness_regime": self.completeness_regime,
            "exclude_split_partition": self.exclude_split_partition,
            "owa_surplus_keys": sorted(self.owa_surplus_keys),
            "aligner": (
                self.aligner.fingerprint() if self.aligner is not None else None
            ),
        }

    async def evaluate(
        self,
        predicted: KnowledgeGraphView | ArgumentGraphView | TheoryNetView,
        reference: Any,
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        """Compute ECE, ACE, MCE, and Brier score using ``GraphAlignment`` labels."""
        extra_surplus: frozenset[str] = self.owa_surplus_keys
        gold_ref = reference
        if isinstance(reference, CalibrationReference):
            gold_ref = reference.gold
            extra_surplus = extra_surplus | reference.owa_surplus_keys

        active_alignment = alignment
        if active_alignment is None:
            if self.aligner is None:
                raise ValueError(
                    "CalibrationEvaluator requires a GraphAlignment or an injected aligner."
                )
            active_alignment = await self.aligner.align(predicted, gold_ref)

        confidences: list[float] = []
        labels: list[int] = []
        excluded_count = 0

        def _should_exclude(item_key: str, status: AlignmentStatus | None) -> bool:
            """Return ``True`` when an item should be excluded from negative corruption."""
            if (
                self.exclude_split_partition
                and status == AlignmentStatus.SPLIT_PARTITION
            ):
                return True
            return bool(
                self.completeness_regime == "core_only_owa"
                and (
                    status == AlignmentStatus.GROUNDED_OWA_SURPLUS
                    or item_key in extra_surplus
                )
            )

        if isinstance(predicted, KnowledgeGraphView):
            for ent in predicted.entities():
                if ent.confidence is None:
                    continue
                status = active_alignment.node_status_for_pred(ent.id)
                if _should_exclude(ent.id, status):
                    excluded_count += 1
                    continue
                confidences.append(float(ent.confidence))
                labels.append(1 if active_alignment.is_matched_pred_node(ent.id) else 0)

            for triple in predicted.triples("all"):
                edge_key = l2_triple_edge_key(triple)
                status = active_alignment.edge_status_for_pred(edge_key)
                if _should_exclude(edge_key, status):
                    excluded_count += 1
                    continue
                confidences.append(float(triple.confidence))
                labels.append(
                    1 if active_alignment.is_matched_pred_edge(edge_key) else 0
                )
        elif isinstance(predicted, ArgumentGraphView):
            for atom in predicted.atoms():
                conf = (
                    float(atom.confidence)
                    if atom.confidence is not None
                    else float(atom.modal_prior)
                )
                status = active_alignment.node_status_for_pred(atom.id)
                if _should_exclude(atom.id, status):
                    excluded_count += 1
                    continue
                confidences.append(conf)
                labels.append(
                    1 if active_alignment.is_matched_pred_node(atom.id) else 0
                )

            for rel in predicted.relations():
                conf = (
                    float(rel.calibrated_confidence)
                    if rel.calibrated_confidence is not None
                    else float(rel.confidence)
                )
                status = active_alignment.edge_status_for_pred(rel.relation_id)
                if _should_exclude(rel.relation_id, status):
                    excluded_count += 1
                    continue
                confidences.append(conf)
                labels.append(
                    1 if active_alignment.is_matched_pred_edge(rel.relation_id) else 0
                )
        else:
            net = predicted.theory_net()
            for atom in net.atoms:
                conf = (
                    float(atom.confidence)
                    if atom.confidence is not None
                    else float(atom.modal_prior)
                )
                status = active_alignment.node_status_for_pred(atom.id)
                if _should_exclude(atom.id, status):
                    excluded_count += 1
                    continue
                confidences.append(conf)
                labels.append(
                    1 if active_alignment.is_matched_pred_node(atom.id) else 0
                )

            for rel in net.relations:
                conf = (
                    float(rel.calibrated_confidence)
                    if rel.calibrated_confidence is not None
                    else float(rel.confidence)
                )
                status = active_alignment.edge_status_for_pred(rel.relation_id)
                if _should_exclude(rel.relation_id, status):
                    excluded_count += 1
                    continue
                confidences.append(conf)
                labels.append(
                    1 if active_alignment.is_matched_pred_edge(rel.relation_id) else 0
                )

        ece, ace, mce, brier, bins_meta = compute_calibration_metrics(
            confidences, labels, num_bins=self.num_bins
        )
        n_eval = len(confidences)
        mean_conf = sum(confidences) / float(n_eval) if n_eval > 0 else 0.0
        emp_acc = sum(labels) / float(n_eval) if n_eval > 0 else 0.0

        metrics: tuple[MetricValue, ...] = (
            make_metric(
                "ece", self.domain, ece, higher_is_better=False, sample_size=n_eval
            ),
            make_metric(
                "ace", self.domain, ace, higher_is_better=False, sample_size=n_eval
            ),
            make_metric(
                "mce", self.domain, mce, higher_is_better=False, sample_size=n_eval
            ),
            make_metric(
                "brier_score",
                self.domain,
                brier,
                higher_is_better=False,
                sample_size=n_eval,
            ),
            make_metric("mean_confidence", self.domain, mean_conf, sample_size=n_eval),
            make_metric("empirical_accuracy", self.domain, emp_acc, sample_size=n_eval),
            make_metric(
                "evaluated_item_count",
                self.domain,
                float(n_eval),
                unit="count",
                sample_size=n_eval,
            ),
            make_metric(
                "excluded_owa_split_count",
                self.domain,
                float(excluded_count),
                unit="count",
                sample_size=n_eval + excluded_count,
            ),
        )
        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name=f"calibration:{self.completeness_regime}",
            metrics=metrics,
            alignment_id=active_alignment.alignment_id,
            metadata={
                "reliability_bins": bins_meta,
                "num_bins": self.num_bins,
                "completeness_regime": self.completeness_regime,
            },
        )


__all__ = [
    "CalibrationEvaluator",
    "CalibrationReference",
    "compute_calibration_metrics",
]
