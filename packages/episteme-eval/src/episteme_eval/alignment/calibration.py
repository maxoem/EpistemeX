"""Topic-disjoint ROC-AUC threshold calibration for bipartite graph aligners.

Calibrates discrete matching thresholds (``node_sim_threshold`` and
``edge_sim_threshold``) against a versioned, topic-disjoint paraphrase vs.
non-paraphrase fixture (Haurel et al., 2026) instead of hardcoding magic
constants.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from importlib import resources
from pathlib import Path
from typing import Any

import numpy as np
from episteme_contracts.protocols.models import EmbeddingModel
from pydantic import BaseModel, ConfigDict

from episteme_eval.alignment.scoring import (
    compute_pairwise_text_cosine_map,
    parse_verbalized_triple,
    score_node_pair,
    score_standalone_edge_components,
    token_jaccard,
)

_FIXTURE_FILENAME = "paraphrase_calibration_v1.json"


class ThresholdCalibrationResult(BaseModel):
    """Calibrated similarity threshold and ROC-AUC meta-validation diagnostics."""

    model_config = ConfigDict(frozen=True)

    threshold: float
    roc_auc: float
    youden_j: float
    fixture_version: str
    topics: tuple[str, ...] = ()
    sample_size: int = 0


def load_calibration_fixture(path: str | Path | None = None) -> dict[str, Any]:
    """Load the versioned topic-disjoint paraphrase/non-paraphrase fixture.

    Parameters
    ----------
    path : str or Path or None, optional
        Optional filesystem override path; defaults to packaged
        ``paraphrase_calibration_v1.json``.

    Returns
    -------
    dict of str to Any
        Parsed calibration fixture payload.
    """
    if path is not None:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    try:
        ref = resources.files("episteme_eval.alignment.fixtures").joinpath(
            _FIXTURE_FILENAME
        )
        return json.loads(ref.read_text(encoding="utf-8"))
    except (FileNotFoundError, ModuleNotFoundError):
        fallback = Path(__file__).resolve().parent / "fixtures" / _FIXTURE_FILENAME
        return json.loads(fallback.read_text(encoding="utf-8"))


def compute_roc_auc(y_true: Sequence[int], y_scores: Sequence[float]) -> float:
    """Compute exact ROC-AUC via Mann-Whitney U statistic with tie averaging.

    Parameters
    ----------
    y_true : Sequence of int
        Binary ground-truth labels (``1`` paraphrase, ``0`` non-paraphrase).
    y_scores : Sequence of float
        Predicted similarity scores aligned with ``y_true``.

    Returns
    -------
    float
        ROC-AUC in ``[0.0, 1.0]``.
    """
    if len(y_true) != len(y_scores):
        raise ValueError("y_true and y_scores must have identical lengths")
    labels = np.asarray(y_true, dtype=np.int64)
    scores = np.asarray(y_scores, dtype=np.float64)
    n_pos = int(np.sum(labels == 1))
    n_neg = int(np.sum(labels == 0))
    if n_pos == 0 or n_neg == 0:
        return 0.5

    pos_scores = scores[labels == 1]
    neg_scores = scores[labels == 0]
    diff = pos_scores[:, None] - neg_scores[None, :]
    wins = float(np.sum(diff > 0.0)) + 0.5 * float(np.sum(diff == 0.0))
    return wins / float(n_pos * n_neg)


def calibrate_similarity_threshold(
    y_true: Sequence[int],
    y_scores: Sequence[float],
    *,
    fixture_version: str = "1.0.0",
    topics: Sequence[str] = (),
    min_threshold: float = 0.25,
    max_threshold: float = 0.92,
) -> ThresholdCalibrationResult:
    """Select the similarity threshold maximizing Youden's ``J = TPR - FPR``.

    Ties in Youden's J are broken by balanced F1 and proximity to the midpoint
    between the highest negative and lowest positive score.

    Parameters
    ----------
    y_true : Sequence of int
        Binary ground-truth labels.
    y_scores : Sequence of float
        Predicted similarity scores.
    fixture_version : str, default "1.0.0"
        Version tag of the calibration fixture.
    topics : Sequence of str, optional
        Topic domains represented in the calibration fixture.
    min_threshold : float, default 0.25
        Lower candidate threshold clamp.
    max_threshold : float, default 0.92
        Upper candidate threshold clamp.

    Returns
    -------
    ThresholdCalibrationResult
        Calibrated threshold, ROC-AUC, Youden's J, and fixture metadata.
    """
    if len(y_true) != len(y_scores) or not y_true:
        raise ValueError(
            "Calibration requires non-empty equal-length labels and scores"
        )

    labels = np.asarray(y_true, dtype=np.int64)
    scores = np.asarray(y_scores, dtype=np.float64)
    roc_auc = compute_roc_auc(y_true, y_scores)

    n_pos = max(1, int(np.sum(labels == 1)))
    n_neg = max(1, int(np.sum(labels == 0)))
    pos_scores = scores[labels == 1]
    neg_scores = scores[labels == 0]
    if pos_scores.size > 0 and neg_scores.size > 0:
        max_neg = float(np.max(neg_scores))
        min_pos = float(np.min(pos_scores))
        raw_mid = (
            0.5 * (max_neg + min_pos)
            if min_pos > max_neg
            else 0.5 * (float(np.mean(neg_scores)) + float(np.mean(pos_scores)))
        )
    else:
        raw_mid = 0.55
    target_midpoint = float(np.clip(raw_mid, min_threshold, max_threshold))

    unique_scores = np.unique(scores)
    midpoints = (
        (unique_scores[:-1] + unique_scores[1:]) / 2.0
        if len(unique_scores) > 1
        else unique_scores
    )
    candidates = sorted(
        {
            float(np.clip(c, min_threshold, max_threshold))
            for c in (
                *unique_scores,
                *midpoints,
                target_midpoint,
                min_threshold,
                max_threshold,
            )
        }
    )

    best_tau = target_midpoint
    best_j = -1.0
    best_f1 = -1.0
    best_mid_dist = float("inf")
    for tau in candidates:
        preds = scores >= tau
        tp = int(np.sum((preds) & (labels == 1)))
        fp = int(np.sum((preds) & (labels == 0)))
        tpr = tp / float(n_pos)
        fpr = fp / float(n_neg)
        j_stat = tpr - fpr
        prec = tp / float(tp + fp) if (tp + fp) > 0 else 0.0
        rec = tpr
        f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 0.0 else 0.0
        mid_dist = abs(float(tau) - target_midpoint)
        better_j = j_stat > best_j + 1e-12
        tied_j = abs(j_stat - best_j) <= 1e-12
        better_f1 = f1 > best_f1 + 1e-12
        tied_f1 = abs(f1 - best_f1) <= 1e-12
        if better_j or (
            tied_j and (better_f1 or (tied_f1 and mid_dist < best_mid_dist - 1e-12))
        ):
            best_j = j_stat
            best_f1 = f1
            best_mid_dist = mid_dist
            best_tau = float(tau)

    return ThresholdCalibrationResult(
        threshold=round(best_tau, 4),
        roc_auc=round(roc_auc, 6),
        youden_j=round(best_j, 6),
        fixture_version=fixture_version,
        topics=tuple(topics),
        sample_size=len(y_true),
    )


async def calibrate_aligner_thresholds(
    *,
    embedding_model: EmbeddingModel | None = None,
    fixture_path: str | Path | None = None,
) -> tuple[ThresholdCalibrationResult, ThresholdCalibrationResult]:
    """Calibrate node and edge similarity thresholds on the topic-disjoint fixture.

    Uses the exact same node and standalone-edge scoring functions as
    :class:`OptimalBipartiteTripleAligner` so calibrated thresholds match the
    aligner's live similarity distribution.

    Parameters
    ----------
    embedding_model : EmbeddingModel or None, optional
        Optional embedding model; when omitted, calibrates deterministic lexical
        similarity scores.
    fixture_path : str or Path or None, optional
        Optional override path to a calibration JSON fixture.

    Returns
    -------
    tuple of (ThresholdCalibrationResult, ThresholdCalibrationResult)
        Calibrated ``(node_calibration, edge_calibration)`` results.
    """
    fixture = load_calibration_fixture(fixture_path)
    version = str(fixture.get("version", "1.0.0"))
    topics = [str(t) for t in fixture.get("topics", ())]
    node_pairs = list(fixture.get("node_pairs", ()))
    edge_pairs = list(fixture.get("edge_pairs", ()))

    parsed_edges = [
        (
            str(p["a"]),
            str(p["b"]),
            parse_verbalized_triple(str(p["a"])),
            parse_verbalized_triple(str(p["b"])),
        )
        for p in edge_pairs
    ]

    all_texts: list[str] = []
    if embedding_model is not None:
        unique_texts: dict[str, int] = {}

        def _add_txt(txt: str) -> None:
            """Register unique non-empty text string for batch embedding."""
            if txt and txt not in unique_texts:
                unique_texts[txt] = len(all_texts)
                all_texts.append(txt)

        for pair in node_pairs:
            _add_txt(str(pair["a"]))
            _add_txt(str(pair["b"]))
        for va, vb, (pa, ra, ta), (pb, rb, tb) in parsed_edges:
            for item in (va, vb, pa, ra, ta, pb, rb, tb):
                _add_txt(item)

        vecs = (
            await embedding_model.aget_text_embedding_batch(all_texts)
            if all_texts
            else []
        )
        vec_map = {txt: list(vecs[idx]) for txt, idx in unique_texts.items()}
    else:
        vec_map = {}

    has_embeddings = bool(vec_map)
    cos_map = compute_pairwise_text_cosine_map(all_texts, all_texts, vec_map)

    node_labels = [int(p["label"]) for p in node_pairs]
    node_scores: list[float] = []
    for p in node_pairs:
        ta = str(p["a"])
        tb = str(p["b"])
        score, _ = score_node_pair(
            ta,
            tb,
            pred_type=str(p.get("type_a", "Concept")),
            ref_type=str(p.get("type_b", "Concept")),
            emb_sim=cos_map.get((ta, tb), 0.0),
            anchor_iou=None,
            has_embeddings=has_embeddings,
        )
        node_scores.append(score)

    def _edge_component_sim(txt_a: str, txt_b: str) -> float:
        """Compute max(lexical, cosine) similarity matching standalone edge scoring."""
        lex = token_jaccard(txt_a, txt_b)
        if has_embeddings:
            return max(lex, cos_map.get((txt_a, txt_b), 0.0))
        return lex

    edge_labels = [int(p["label"]) for p in edge_pairs]
    edge_scores: list[float] = []
    for va, vb, (pa, ra, ta), (pb, rb, tb) in parsed_edges:
        prem_sim = _edge_component_sim(pa, pb)
        tgt_sim = _edge_component_sim(ta, tb)
        rel_sim = 1.0 if ra == rb and ra else _edge_component_sim(ra, rb)
        verbal_sim = _edge_component_sim(va, vb)
        edge_scores.append(
            score_standalone_edge_components(prem_sim, tgt_sim, rel_sim, verbal_sim)
        )

    node_cal = calibrate_similarity_threshold(
        node_labels,
        node_scores,
        fixture_version=version,
        topics=topics,
    )
    edge_cal = calibrate_similarity_threshold(
        edge_labels,
        edge_scores,
        fixture_version=version,
        topics=topics,
    )
    return node_cal, edge_cal


__all__ = [
    "ThresholdCalibrationResult",
    "calibrate_aligner_thresholds",
    "calibrate_similarity_threshold",
    "compute_roc_auc",
    "load_calibration_fixture",
]
