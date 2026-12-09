"""Multiclass confusion matrix, Gorodkin MCC, and 2x2 reasoning-faithfulness evaluator."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any, Literal

from episteme_contracts.domain import L1Chunk
from episteme_contracts.evaluation import (
    AlignmentStatus,
    ConformalDecisionRecord,
    ConfusionMatrixResult,
    EvaluationDomain,
    EvaluationErrorBucket,
    EvaluationSliceResult,
    GraphAlignment,
    MetricValue,
    ReasoningFaithfulnessMatrix,
    UncensoredCascadeItem,
    UncensoredCascadeReference,
    l2_triple_edge_key,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.protocols.evaluation import (
    ArgumentGraphView,
    CascadeView,
    KnowledgeGraphView,
    TheoryNetView,
)
from episteme_contracts.schema import DEFAULT_SCHEMA, INTENSIONAL_MODES, SchemaConfig
from epistemetrics.adapters.contracts import theory_graph_from_theory_net
from epistemetrics.epistemic.model_evaluation import (
    classify_model_components,
    extract_graph_nodes_and_edges,
)
from pydantic import BaseModel, ConfigDict

from episteme_eval.evaluators._metrics import (
    MATCHED_ALIGNMENT_STATUSES,
    evaluator_fp,
    is_anchor_verbatim_grounded,
    make_metric,
    match_cascade_records,
)

ConfusionTask = Literal[
    "entity_type",
    "relation_type",
    "acc",
    "arc",
    "intensional_mode",
    "bourbaki_model_class",
    "cascade_triage",
    "epistemic_router",
    "records",
]

_CASCADE_TRIAGE_LABELS: tuple[str, ...] = (
    "fast_exit",
    "escalate_to_system2",
)

_EPISTEMIC_ROUTER_LABELS: tuple[str, ...] = (
    "FORMAL_CASCADE",
    "EMPIRICAL_WORLD",
    "BRIDGE_SYNTHESIS",
    "DQBAF_ONLY",
)

_BOURBAKI_LABELS: tuple[str, ...] = (
    "potential_models",
    "actual_models",
    "partial_potential_models",
    "constraints",
    "paradigms",
    "theory_elements",
)

_DEFAULT_TASK_DOMAINS: dict[ConfusionTask, EvaluationDomain] = {
    "entity_type": EvaluationDomain.KNOWLEDGE_GRAPH,
    "relation_type": EvaluationDomain.KNOWLEDGE_GRAPH,
    "acc": EvaluationDomain.ARGUMENT_HYPERGRAPH,
    "arc": EvaluationDomain.ARGUMENT_HYPERGRAPH,
    "intensional_mode": EvaluationDomain.ARGUMENT_HYPERGRAPH,
    "bourbaki_model_class": EvaluationDomain.THEORY_NET,
    "cascade_triage": EvaluationDomain.VERIFICATION_CASCADE,
    "epistemic_router": EvaluationDomain.VERIFICATION_CASCADE,
    "records": EvaluationDomain.KNOWLEDGE_GRAPH,
}


class ClassificationRecord(BaseModel):
    """Single aligned, omitted, or spurious taxonomic classification record.

    Attributes
    ----------
    item_id : str
        Identifier of the classified node, edge, or item.
    gold_label : str or None, optional
        Reference class label (``None`` for ``SPURIOUS`` predictions).
    pred_label : str or None, optional
        Predicted class label (``None`` for ``OMITTED`` references).
    evidence_grounded : bool or None, optional
        Whether the cited warrant/span/path is grounded and valid.
    alignment_status : AlignmentStatus or None, optional
        Optional alignment status from :class:`GraphAlignment`.
    """

    model_config = ConfigDict(frozen=True)

    item_id: str
    gold_label: str | None = None
    pred_label: str | None = None
    evidence_grounded: bool | None = None
    alignment_status: AlignmentStatus | None = None


def compute_gorodkin_mcc(matrix: Sequence[Sequence[int]]) -> float:
    """Compute multiclass Gorodkin Matthews Correlation Coefficient (Gorodkin, 2004).

    Parameters
    ----------
    matrix : Sequence of Sequence of int
        Square :math:`K \\times K` confusion matrix where ``matrix[i][j]`` is
        the count with gold class ``i`` and predicted class ``j``.

    Returns
    -------
    float
        Multiclass MCC in ``[-1.0, 1.0]``, or ``0.0`` when degenerate.
    """
    k = len(matrix)
    if k == 0:
        return 0.0
    row_sums = [sum(matrix[i]) for i in range(k)]
    col_sums = [sum(matrix[i][j] for i in range(k)) for j in range(k)]
    total = sum(row_sums)
    if total == 0:
        return 0.0
    correct = sum(matrix[i][i] for i in range(k))
    cov_xy = correct * total - sum(col_sums[i] * row_sums[i] for i in range(k))
    sum_p2 = sum(p * p for p in col_sums)
    sum_t2 = sum(t * t for t in row_sums)
    denom_sq = (total * total - sum_p2) * (total * total - sum_t2)
    if denom_sq <= 0:
        return 0.0
    return float(cov_xy) / math.sqrt(float(denom_sq))


def compute_cohens_kappa(matrix: Sequence[Sequence[int]]) -> float:
    """Compute Cohen's kappa agreement coefficient from a square confusion matrix."""
    k = len(matrix)
    if k == 0:
        return 0.0
    row_sums = [sum(matrix[i]) for i in range(k)]
    col_sums = [sum(matrix[i][j] for i in range(k)) for j in range(k)]
    total = sum(row_sums)
    if total == 0:
        return 0.0
    correct = sum(matrix[i][i] for i in range(k))
    p_o = float(correct) / float(total)
    p_e = float(sum(col_sums[i] * row_sums[i] for i in range(k))) / float(total * total)
    if abs(1.0 - p_e) <= 1e-12:
        return 1.0 if abs(p_o - 1.0) <= 1e-12 else 0.0
    return (p_o - p_e) / (1.0 - p_e)


def compute_confusion_matrix_result(
    task_name: str,
    records: Sequence[ClassificationRecord],
    labels: Sequence[str],
    *,
    aligned_recall_coverage: float | None = None,
    top_k_confusions: int = 10,
) -> ConfusionMatrixResult:
    """Build conditioned :math:`K \\times K` and unconditioned :math:`(K+2) \\times (K+2)` matrices.

    Parameters
    ----------
    task_name : str
        Classification task identifier.
    records : Sequence of ClassificationRecord
        Aligned, omitted (``pred_label=None``), and spurious (``gold_label=None``)
        classification records.
    labels : Sequence of str
        Ordered canonical class labels :math:`(c_1, \\dots, c_K)`.
    aligned_recall_coverage : float or None, optional
        Optional explicit recall-coverage override; computed from records when omitted.
    top_k_confusions : int, default 10
        Maximum number of off-diagonal error pairs emitted in ``top_confusions``.

    Returns
    -------
    ConfusionMatrixResult
        Conditioned and unconditioned matrices with per-class PRF, Gorodkin MCC,
        Cohen's kappa, and ``aligned_recall_coverage``.
    """
    ordered_labels = list(dict.fromkeys(labels))
    for rec in records:
        if rec.gold_label is not None and rec.gold_label not in ordered_labels:
            ordered_labels.append(rec.gold_label)
        if rec.pred_label is not None and rec.pred_label not in ordered_labels:
            ordered_labels.append(rec.pred_label)

    k = len(ordered_labels)
    idx_by_label = {lbl: idx for idx, lbl in enumerate(ordered_labels)}

    cond_mat = [[0 for _ in range(k)] for _ in range(k)]
    uncond_labels = (*ordered_labels, "OMITTED", "SPURIOUS")
    omitted_idx = k
    spurious_idx = k + 1
    uncond_mat = [[0 for _ in range(k + 2)] for _ in range(k + 2)]

    gold_total = 0
    aligned_gold_total = 0

    for rec in records:
        if rec.gold_label is not None:
            gold_total += 1
        if rec.gold_label is not None and rec.pred_label is not None:
            aligned_gold_total += 1
            gi = idx_by_label[rec.gold_label]
            pj = idx_by_label[rec.pred_label]
            cond_mat[gi][pj] += 1
            uncond_mat[gi][pj] += 1
        elif rec.gold_label is not None and rec.pred_label is None:
            gi = idx_by_label[rec.gold_label]
            uncond_mat[gi][omitted_idx] += 1
        elif rec.gold_label is None and rec.pred_label is not None:
            pj = idx_by_label[rec.pred_label]
            uncond_mat[spurious_idx][pj] += 1

    eff_coverage = (
        float(aligned_recall_coverage)
        if aligned_recall_coverage is not None
        else (float(aligned_gold_total) / float(gold_total) if gold_total > 0 else 1.0)
    )

    per_prec: dict[str, float] = {}
    per_rec: dict[str, float] = {}
    per_f1: dict[str, float] = {}
    per_sup: dict[str, int] = {}

    f1_present: list[float] = []
    weighted_f1_sum = 0.0
    total_cond = sum(sum(row) for row in cond_mat)
    correct_cond = sum(cond_mat[i][i] for i in range(k))

    for idx, lbl in enumerate(ordered_labels):
        tp = cond_mat[idx][idx]
        sup = sum(cond_mat[idx])
        pred_pos = sum(cond_mat[r][idx] for r in range(k))
        prec = float(tp) / float(pred_pos) if pred_pos > 0 else 0.0
        rec = float(tp) / float(sup) if sup > 0 else 0.0
        f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 0.0 else 0.0
        per_prec[lbl] = round(prec, 6)
        per_rec[lbl] = round(rec, 6)
        per_f1[lbl] = round(f1, 6)
        per_sup[lbl] = sup
        if sup > 0 or pred_pos > 0:
            f1_present.append(f1)
            weighted_f1_sum += f1 * float(sup)

    macro_f1 = (
        sum(f1_present) / float(len(f1_present))
        if f1_present
        else (1.0 if total_cond == 0 else 0.0)
    )
    weighted_f1 = (
        weighted_f1_sum / float(total_cond)
        if total_cond > 0
        else (1.0 if total_cond == 0 else 0.0)
    )
    accuracy = float(correct_cond) / float(total_cond) if total_cond > 0 else 0.0
    mcc = compute_gorodkin_mcc(cond_mat)
    kappa = compute_cohens_kappa(cond_mat)

    conf_pairs: list[tuple[str, str, int]] = []
    for i in range(k):
        for j in range(k):
            if i != j and cond_mat[i][j] > 0:
                conf_pairs.append(
                    (ordered_labels[i], ordered_labels[j], cond_mat[i][j])
                )
    conf_pairs.sort(key=lambda item: (-item[2], item[0], item[1]))

    return ConfusionMatrixResult(
        task_name=task_name,
        labels=tuple(ordered_labels),
        matrix=tuple(tuple(row) for row in cond_mat),
        unconditioned_labels=uncond_labels,
        unconditioned_matrix=tuple(tuple(row) for row in uncond_mat),
        aligned_recall_coverage=round(eff_coverage, 6),
        per_class_precision=per_prec,
        per_class_recall=per_rec,
        per_class_f1=per_f1,
        per_class_support=per_sup,
        macro_f1=round(macro_f1, 6),
        weighted_f1=round(weighted_f1, 6),
        accuracy=round(accuracy, 6),
        matthews_corrcoef=round(mcc, 6),
        cohens_kappa=round(kappa, 6),
        top_confusions=tuple(conf_pairs[:top_k_confusions]),
    )


def compute_reasoning_faithfulness_matrix(
    task_name: str, records: Sequence[ClassificationRecord]
) -> ReasoningFaithfulnessMatrix:
    """Build the 2x2 ``(label_correct) x (evidence_grounded)`` matrix (Turpin et al., 2023)."""
    c_g = 0
    c_u = 0
    i_g = 0
    i_u = 0
    for rec in records:
        if (
            rec.gold_label is None
            or rec.pred_label is None
            or rec.evidence_grounded is None
        ):
            continue
        is_correct = rec.pred_label == rec.gold_label
        is_grounded = bool(rec.evidence_grounded)
        if is_correct and is_grounded:
            c_g += 1
        elif is_correct and not is_grounded:
            c_u += 1
        elif not is_correct and is_grounded:
            i_g += 1
        else:
            i_u += 1

    total = c_g + c_u + i_g + i_u
    total_correct = c_g + c_u
    shortcut_rate = float(c_u) / float(total_correct) if total_correct > 0 else 0.0
    grounded_acc = float(c_g) / float(total) if total > 0 else 0.0
    return ReasoningFaithfulnessMatrix(
        task_name=task_name,
        correct_and_grounded=c_g,
        correct_and_ungrounded=c_u,
        incorrect_and_grounded=i_g,
        incorrect_and_ungrounded=i_u,
        unfaithful_shortcut_rate=round(shortcut_rate, 6),
        grounded_accuracy=round(grounded_acc, 6),
    )


class ClassificationConfusionEvaluator:
    """Multiclass confusion matrix and 2x2 reasoning-faithfulness evaluator.

    Supports Stage-2 ``entity_type`` & ``relation_type``, Stage-6 ``acc`` &
    ``arc``, 4-class ``intensional_mode``, ``bourbaki_model_class``, and direct
    ``Sequence[ClassificationRecord]`` inputs. Always emits
    ``aligned_recall_coverage`` alongside conditioned :math:`K \\times K` and
    unconditioned :math:`(K+2) \\times (K+2)` ``OMITTED``/``SPURIOUS`` matrices.
    """

    def __init__(
        self,
        *,
        task: ConfusionTask = "entity_type",
        domain: EvaluationDomain | None = None,
        schema: SchemaConfig | None = None,
        labels: Sequence[str] | None = None,
        source_chunks: Sequence[L1Chunk] = (),
        stage_key: str | None = None,
        name: str | None = None,
    ) -> None:
        """Initialize the multiclass confusion and faithfulness evaluator."""
        self.task: ConfusionTask = task
        self.domain: EvaluationDomain = domain or _DEFAULT_TASK_DOMAINS[task]
        self.schema = schema or DEFAULT_SCHEMA
        self.labels: tuple[str, ...] | None = (
            tuple(labels) if labels is not None else None
        )
        self.source_chunks = tuple(source_chunks)
        self.stage_key = stage_key
        self.name = name or f"classification_confusion_{task}"

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "task": self.task,
            "domain": self.domain.value,
            "schema_version": self.schema.version,
            "schema_fp": stable_fingerprint(self.schema.model_dump(mode="json")),
            "labels": list(self.labels) if self.labels is not None else None,
            "stage_key": self.stage_key,
        }

    def _default_labels(self) -> list[str]:
        """Return canonical class labels for ``self.task``."""
        if self.labels is not None:
            return list(self.labels)
        if self.task == "entity_type":
            return list(self.schema.node_types)
        if self.task == "relation_type":
            return list(self.schema.relation_types)
        if self.task == "acc":
            return list(self.schema.component_types)
        if self.task == "arc":
            return ["SUPPORTS_ARG", "ATTACKS", "UNDERCUTS"]
        if self.task == "intensional_mode":
            return list(INTENSIONAL_MODES)
        if self.task == "bourbaki_model_class":
            return list(_BOURBAKI_LABELS)
        if self.task == "cascade_triage":
            return list(_CASCADE_TRIAGE_LABELS)
        if self.task == "epistemic_router":
            return list(_EPISTEMIC_ROUTER_LABELS)
        return []

    def _extract_cascade_records(
        self,
        predicted: CascadeView,
        reference: UncensoredCascadeReference,
    ) -> list[ClassificationRecord]:
        """Build cascade triage or ``EpistemicNodeRouter`` classification records."""
        pred_records = list(predicted.conformal_records(stage_key=self.stage_key))
        matched, unmatched_recs, unmatched_refs = match_cascade_records(
            pred_records, reference, stage_key=self.stage_key
        )

        def _pred_route(rec: ConformalDecisionRecord) -> str | None:
            """Resolve predicted triage or router label from ``rec``."""
            if self.task == "epistemic_router":
                if rec.selected_value is not None:
                    return rec.selected_value
                if len(rec.prediction_set) == 1:
                    return rec.prediction_set[0]
                return None
            return "fast_exit" if rec.fast_exit else "escalate_to_system2"

        def _gold_route(
            rec: ConformalDecisionRecord, ref_item: UncensoredCascadeItem
        ) -> str:
            """Resolve gold triage or router label for ``(rec, ref_item)``."""
            if self.task == "epistemic_router":
                return (
                    ref_item.expected_route
                    if ref_item.expected_route is not None
                    else ref_item.true_label
                )
            if ref_item.expected_route in _CASCADE_TRIAGE_LABELS:
                return str(ref_item.expected_route)
            pred_val = (
                rec.selected_value
                if rec.selected_value is not None
                else (rec.prediction_set[0] if len(rec.prediction_set) == 1 else None)
            )
            return (
                "fast_exit"
                if (pred_val is not None and pred_val == ref_item.true_label)
                else "escalate_to_system2"
            )

        out: list[ClassificationRecord] = []
        for rec, ref_item in matched:
            p_lbl = _pred_route(rec)
            out.append(
                ClassificationRecord(
                    item_id=rec.item_id,
                    gold_label=_gold_route(rec, ref_item),
                    pred_label=p_lbl,
                    evidence_grounded=ref_item.evidence_grounded,
                    alignment_status=(
                        AlignmentStatus.EXACT
                        if p_lbl is not None
                        else AlignmentStatus.OMITTED
                    ),
                )
            )
        for rec in unmatched_recs:
            out.append(
                ClassificationRecord(
                    item_id=rec.item_id,
                    gold_label=None,
                    pred_label=_pred_route(rec),
                    alignment_status=AlignmentStatus.SPURIOUS,
                )
            )
        for ref_item in unmatched_refs:
            g_lbl = (
                ref_item.expected_route
                if ref_item.expected_route is not None
                else (
                    ref_item.true_label
                    if self.task == "epistemic_router"
                    else "escalate_to_system2"
                )
            )
            out.append(
                ClassificationRecord(
                    item_id=ref_item.item_id,
                    gold_label=g_lbl,
                    pred_label=None,
                    evidence_grounded=ref_item.evidence_grounded,
                    alignment_status=AlignmentStatus.OMITTED,
                )
            )
        return out

    def _build_records_from_views(
        self,
        predicted: (
            KnowledgeGraphView | ArgumentGraphView | TheoryNetView | CascadeView
        ),
        reference: (
            KnowledgeGraphView
            | ArgumentGraphView
            | TheoryNetView
            | UncensoredCascadeReference
        ),
        alignment: GraphAlignment | None,
    ) -> list[ClassificationRecord]:
        """Extract aligned, omitted, and spurious classification records via ``alignment``."""
        records: list[ClassificationRecord] = []

        if self.task in {"cascade_triage", "epistemic_router"}:
            if not isinstance(predicted, CascadeView) or not isinstance(
                reference, UncensoredCascadeReference
            ):
                raise TypeError(
                    f"task='{self.task}' requires CascadeView and UncensoredCascadeReference inputs."
                )
            return self._extract_cascade_records(predicted, reference)

        if self.task == "entity_type":
            if not isinstance(predicted, KnowledgeGraphView) or not isinstance(
                reference, KnowledgeGraphView
            ):
                raise TypeError(
                    "task='entity_type' requires KnowledgeGraphView inputs."
                )
            pred_map = {e.id: e for e in predicted.entities()}
            ref_map = {e.id: e for e in reference.entities()}
            return self._extract_node_records(
                pred_labels={eid: e.label for eid, e in pred_map.items()},
                ref_labels={rid: r.label for rid, r in ref_map.items()},
                pred_anchors={eid: e.text_anchor for eid, e in pred_map.items()},
                pred_chunks={
                    eid: (e.source_chunk_ids[0] if e.source_chunk_ids else None)
                    for eid, e in pred_map.items()
                },
                alignment=alignment,
            )

        if self.task == "relation_type":
            if not isinstance(predicted, KnowledgeGraphView) or not isinstance(
                reference, KnowledgeGraphView
            ):
                raise TypeError(
                    "task='relation_type' requires KnowledgeGraphView inputs."
                )
            pred_triples = {l2_triple_edge_key(t): t for t in predicted.triples("all")}
            ref_triples = {l2_triple_edge_key(t): t for t in reference.triples("all")}
            return self._extract_edge_records(
                pred_labels={
                    k: t.predicate.strip().upper() for k, t in pred_triples.items()
                },
                ref_labels={
                    k: t.predicate.strip().upper() for k, t in ref_triples.items()
                },
                alignment=alignment,
            )

        if self.task in {"acc", "intensional_mode"}:
            if not isinstance(predicted, ArgumentGraphView) or not isinstance(
                reference, ArgumentGraphView
            ):
                raise TypeError(
                    f"task='{self.task}' requires ArgumentGraphView inputs."
                )
            pred_atoms = {a.id: a for a in predicted.atoms()}
            ref_atoms = {a.id: a for a in reference.atoms()}
            if self.task == "acc":
                p_lbls = {aid: a.component_type for aid, a in pred_atoms.items()}
                r_lbls = {rid: r.component_type for rid, r in ref_atoms.items()}
            else:
                p_lbls = {aid: a.intensional_mode for aid, a in pred_atoms.items()}
                r_lbls = {rid: r.intensional_mode for rid, r in ref_atoms.items()}
            return self._extract_node_records(
                pred_labels=p_lbls,
                ref_labels=r_lbls,
                pred_anchors={aid: a.text_anchor for aid, a in pred_atoms.items()},
                pred_chunks={
                    aid: a.source_chunk_id or None for aid, a in pred_atoms.items()
                },
                alignment=alignment,
            )

        if self.task == "arc":
            if not isinstance(predicted, ArgumentGraphView) or not isinstance(
                reference, ArgumentGraphView
            ):
                raise TypeError("task='arc' requires ArgumentGraphView inputs.")
            p_rels = {
                r.relation_id: r.relation_type.strip().upper()
                for r in predicted.relations()
            }
            r_rels = {
                r.relation_id: r.relation_type.strip().upper()
                for r in reference.relations()
            }
            return self._extract_edge_records(
                pred_labels=p_rels, ref_labels=r_rels, alignment=alignment
            )

        if self.task == "bourbaki_model_class":
            if not isinstance(predicted, TheoryNetView) or not isinstance(
                reference, TheoryNetView
            ):
                raise TypeError(
                    "task='bourbaki_model_class' requires TheoryNetView inputs."
                )
            p_tg = theory_graph_from_theory_net(
                predicted.theory_net(), schema=self.schema
            )
            r_tg = theory_graph_from_theory_net(
                reference.theory_net(), schema=self.schema
            )
            p_nodes, p_edges = extract_graph_nodes_and_edges(p_tg)
            r_nodes, r_edges = extract_graph_nodes_and_edges(r_tg)
            p_classes = classify_model_components(p_nodes, p_edges)
            r_classes = classify_model_components(r_nodes, r_edges)

            def _node_class_map(classes: dict[str, set[str]]) -> dict[str, str]:
                out: dict[str, str] = {}
                for cls_name in _BOURBAKI_LABELS:
                    for nid in classes.get(cls_name, ()):
                        out.setdefault(nid, cls_name)
                return out

            p_cls_map = _node_class_map(p_classes)
            r_cls_map = _node_class_map(r_classes)
            p_atom_map = {a.id: a for a in predicted.theory_net().atoms}
            return self._extract_node_records(
                pred_labels=p_cls_map,
                ref_labels=r_cls_map,
                pred_anchors={
                    aid: a.text_anchor
                    for aid, a in p_atom_map.items()
                    if aid in p_cls_map
                },
                pred_chunks={
                    aid: a.source_chunk_id or None
                    for aid, a in p_atom_map.items()
                    if aid in p_cls_map
                },
                alignment=alignment,
            )

        return records

    def _extract_node_records(
        self,
        *,
        pred_labels: dict[str, str],
        ref_labels: dict[str, str],
        pred_anchors: dict[str, Any],
        pred_chunks: dict[str, str | None],
        alignment: GraphAlignment | None,
    ) -> list[ClassificationRecord]:
        """Build node-level :class:`ClassificationRecord` list via ``alignment``."""
        records: list[ClassificationRecord] = []
        matched_pred: set[str] = set()
        matched_ref: set[str] = set()

        def _is_grounded(pid: str) -> bool | None:
            if not self.source_chunks:
                return None
            return is_anchor_verbatim_grounded(
                pred_anchors.get(pid),
                self.source_chunks,
                source_chunk_id=pred_chunks.get(pid),
            )

        if alignment is not None:
            for entry in alignment.node_alignments:
                if (
                    entry.pred_id is not None
                    and entry.ref_id is not None
                    and entry.status in MATCHED_ALIGNMENT_STATUSES
                    and entry.pred_id in pred_labels
                    and entry.ref_id in ref_labels
                ):
                    matched_pred.add(entry.pred_id)
                    matched_ref.add(entry.ref_id)
                    records.append(
                        ClassificationRecord(
                            item_id=entry.pred_id,
                            gold_label=ref_labels[entry.ref_id],
                            pred_label=pred_labels[entry.pred_id],
                            evidence_grounded=_is_grounded(entry.pred_id),
                            alignment_status=entry.status,
                        )
                    )
        else:
            for nid in sorted(set(pred_labels) & set(ref_labels)):
                matched_pred.add(nid)
                matched_ref.add(nid)
                records.append(
                    ClassificationRecord(
                        item_id=nid,
                        gold_label=ref_labels[nid],
                        pred_label=pred_labels[nid],
                        evidence_grounded=_is_grounded(nid),
                        alignment_status=AlignmentStatus.EXACT,
                    )
                )

        for rid in sorted(set(ref_labels) - matched_ref):
            records.append(
                ClassificationRecord(
                    item_id=rid,
                    gold_label=ref_labels[rid],
                    pred_label=None,
                    alignment_status=AlignmentStatus.OMITTED,
                )
            )
        for pid in sorted(set(pred_labels) - matched_pred):
            records.append(
                ClassificationRecord(
                    item_id=pid,
                    gold_label=None,
                    pred_label=pred_labels[pid],
                    evidence_grounded=_is_grounded(pid),
                    alignment_status=AlignmentStatus.SPURIOUS,
                )
            )
        return records

    @staticmethod
    def _extract_edge_records(
        *,
        pred_labels: dict[str, str],
        ref_labels: dict[str, str],
        alignment: GraphAlignment | None,
    ) -> list[ClassificationRecord]:
        """Build edge-level :class:`ClassificationRecord` list via ``alignment``."""
        records: list[ClassificationRecord] = []
        matched_pred: set[str] = set()
        matched_ref: set[str] = set()

        if alignment is not None:
            for entry in alignment.edge_alignments:
                if (
                    entry.pred_edge_key is not None
                    and entry.ref_edge_key is not None
                    and entry.status in MATCHED_ALIGNMENT_STATUSES
                ):
                    p_lbl = entry.pred_relation or pred_labels.get(entry.pred_edge_key)
                    r_lbl = entry.ref_relation or ref_labels.get(entry.ref_edge_key)
                    if p_lbl is not None and r_lbl is not None:
                        matched_pred.add(entry.pred_edge_key)
                        matched_ref.add(entry.ref_edge_key)
                        records.append(
                            ClassificationRecord(
                                item_id=entry.pred_edge_key,
                                gold_label=r_lbl.strip().upper(),
                                pred_label=p_lbl.strip().upper(),
                                alignment_status=entry.status,
                            )
                        )
        else:
            for eid in sorted(set(pred_labels) & set(ref_labels)):
                matched_pred.add(eid)
                matched_ref.add(eid)
                records.append(
                    ClassificationRecord(
                        item_id=eid,
                        gold_label=ref_labels[eid],
                        pred_label=pred_labels[eid],
                        alignment_status=AlignmentStatus.EXACT,
                    )
                )

        for rid in sorted(set(ref_labels) - matched_ref):
            records.append(
                ClassificationRecord(
                    item_id=rid,
                    gold_label=ref_labels[rid],
                    pred_label=None,
                    alignment_status=AlignmentStatus.OMITTED,
                )
            )
        for pid in sorted(set(pred_labels) - matched_pred):
            records.append(
                ClassificationRecord(
                    item_id=pid,
                    gold_label=None,
                    pred_label=pred_labels[pid],
                    alignment_status=AlignmentStatus.SPURIOUS,
                )
            )
        return records

    async def evaluate(
        self,
        predicted: (
            KnowledgeGraphView
            | ArgumentGraphView
            | TheoryNetView
            | CascadeView
            | Sequence[ClassificationRecord]
        ),
        reference: Any = None,
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        """Compute conditioned & unconditioned confusion matrices and faithfulness."""
        if isinstance(
            predicted,
            (KnowledgeGraphView, ArgumentGraphView, TheoryNetView, CascadeView),
        ):
            if reference is None:
                raise ValueError(
                    "ClassificationConfusionEvaluator requires a reference view when scoring role views."
                )
            records = self._build_records_from_views(predicted, reference, alignment)
        else:
            records = list(predicted)

        effective_labels = self._default_labels()
        if (
            self.labels is None
            and isinstance(reference, UncensoredCascadeReference)
            and reference.router_labels
            and self.task == "epistemic_router"
        ):
            effective_labels = list(reference.router_labels)

        cm_result = compute_confusion_matrix_result(
            self.task, records, effective_labels
        )
        uncond_mcc = compute_gorodkin_mcc(cm_result.unconditioned_matrix)

        has_faithfulness = any(
            rec.gold_label is not None
            and rec.pred_label is not None
            and rec.evidence_grounded is not None
            for rec in records
        )
        faith_matrices: tuple[ReasoningFaithfulnessMatrix, ...] = ()
        metrics: list[MetricValue] = [
            make_metric(
                "accuracy",
                self.domain,
                cm_result.accuracy,
                sample_size=len(records),
            ),
            make_metric(
                "macro_f1",
                self.domain,
                cm_result.macro_f1,
                sample_size=len(records),
            ),
            make_metric(
                "weighted_f1",
                self.domain,
                cm_result.weighted_f1,
                sample_size=len(records),
            ),
            make_metric(
                "matthews_corrcoef",
                self.domain,
                cm_result.matthews_corrcoef,
                sample_size=len(records),
            ),
            make_metric(
                "unconditioned_matthews_corrcoef",
                self.domain,
                uncond_mcc,
                sample_size=len(records),
            ),
            make_metric(
                "cohens_kappa",
                self.domain,
                cm_result.cohens_kappa,
                sample_size=len(records),
            ),
            make_metric(
                "aligned_recall_coverage",
                self.domain,
                cm_result.aligned_recall_coverage,
                sample_size=len(records),
            ),
        ]

        if has_faithfulness:
            faith = compute_reasoning_faithfulness_matrix(self.task, records)
            faith_matrices = (faith,)
            metrics.extend(
                [
                    make_metric(
                        "unfaithful_shortcut_rate",
                        self.domain,
                        faith.unfaithful_shortcut_rate,
                        higher_is_better=False,
                        sample_size=(
                            faith.correct_and_grounded + faith.correct_and_ungrounded
                        ),
                    ),
                    make_metric(
                        "grounded_accuracy",
                        self.domain,
                        faith.grounded_accuracy,
                        sample_size=len(records),
                    ),
                ]
            )

        buckets = tuple(
            EvaluationErrorBucket(
                bucket=f"type_confusion:{gold_lbl}->{pred_lbl}",
                count=cnt,
                description=f"Predicted '{pred_lbl}' for gold '{gold_lbl}'.",
            )
            for gold_lbl, pred_lbl, cnt in cm_result.top_confusions
        )

        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name=self.task,
            metrics=tuple(metrics),
            error_buckets=buckets,
            confusion_matrices=(cm_result,),
            faithfulness_matrices=faith_matrices,
            alignment_id=alignment.alignment_id if alignment is not None else None,
            metadata={"record_count": len(records)},
        )


__all__ = [
    "ClassificationConfusionEvaluator",
    "ClassificationRecord",
    "ConfusionTask",
    "compute_cohens_kappa",
    "compute_confusion_matrix_result",
    "compute_gorodkin_mcc",
    "compute_reasoning_faithfulness_matrix",
]
