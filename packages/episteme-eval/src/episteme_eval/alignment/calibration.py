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
from typing import Any, Literal

import numpy as np
from episteme_contracts.protocols.models import EmbeddingModel
from pydantic import BaseModel, ConfigDict, Field

from episteme_eval.alignment.scoring import (
    compute_pairwise_text_cosine_map,
    parse_verbalized_triple,
    score_node_pair,
    score_standalone_edge_components,
    token_jaccard,
)

CalibrationLanguage = Literal["en", "de", "all"]
CalibrationFixtureVersion = Literal["v1", "v2"]
DEFAULT_CALIBRATION_FIXTURE_VERSION: CalibrationFixtureVersion = "v2"
HARD_NEGATIVE_KINDS: tuple[str, ...] = (
    "direction_inversion",
    "polarity_flip",
    "sibling_concept",
    "same_context_distinct_claim",
    "partial_endpoint_mismatch",
)
_FIXTURE_FILENAMES: dict[str, str] = {
    "v1": "paraphrase_calibration_v1.json",
    "v2": "paraphrase_calibration_v2.json",
}
_VALID_LANGUAGES: frozenset[str] = frozenset({"en", "de", "all"})


class ThresholdCalibrationResult(BaseModel):
    """Calibrated similarity threshold and ROC-AUC meta-validation diagnostics."""

    model_config = ConfigDict(frozen=True)

    threshold: float
    roc_auc: float
    youden_j: float
    fixture_version: str
    language: CalibrationLanguage = "all"
    topics: tuple[str, ...] = ()
    sample_size: int = 0
    hard_negative_fpr: dict[str, float] = Field(default_factory=dict)


def load_calibration_fixture(
    path: str | Path | None = None,
    *,
    fixture_version: CalibrationFixtureVersion = DEFAULT_CALIBRATION_FIXTURE_VERSION,
) -> dict[str, Any]:
    """Load a versioned topic-disjoint paraphrase/non-paraphrase fixture.

    Parameters
    ----------
    path : str or Path or None, optional
        Optional filesystem override path; defaults to the packaged fixture
        selected by ``fixture_version``.
    fixture_version : {"v1", "v2"}, default "v2"
        Packaged calibration fixture version to load when ``path`` is ``None``.

    Returns
    -------
    dict of str to Any
        Parsed calibration fixture payload.

    Raises
    ------
    ValueError
        If ``fixture_version`` is not a recognized packaged fixture key.
    """
    if path is not None:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    if fixture_version not in _FIXTURE_FILENAMES:
        valid = ", ".join(sorted(_FIXTURE_FILENAMES))
        raise ValueError(
            f"Unsupported fixture_version {fixture_version!r}; expected one of: {valid}"
        )
    filename = _FIXTURE_FILENAMES[fixture_version]
    try:
        ref = resources.files("episteme_eval.alignment.fixtures").joinpath(filename)
        return json.loads(ref.read_text(encoding="utf-8"))
    except (FileNotFoundError, ModuleNotFoundError):
        fallback = Path(__file__).resolve().parent / "fixtures" / filename
        return json.loads(fallback.read_text(encoding="utf-8"))


def compute_hard_negative_fpr(
    y_true: Sequence[int],
    y_scores: Sequence[float],
    negative_kinds: Sequence[str | None],
    threshold: float,
) -> dict[str, float]:
    """Compute false-positive rate per hard-negative category at ``threshold``.

    Parameters
    ----------
    y_true : Sequence of int
        Binary ground-truth labels (``1`` paraphrase, ``0`` non-paraphrase).
    y_scores : Sequence of float
        Predicted similarity scores aligned with ``y_true``.
    negative_kinds : Sequence of str or None
        Optional hard-negative category metadata aligned with ``y_true``.
    threshold : float
        Decision threshold; scores ``>= threshold`` are predicted positive.

    Returns
    -------
    dict of str to float
        Mapping from sorted hard-negative category name to FPR in ``[0.0, 1.0]``
        rounded to 6 decimal places.

    Raises
    ------
    ValueError
        If input sequences have mismatched lengths.
    """
    if not (len(y_true) == len(y_scores) == len(negative_kinds)):
        raise ValueError(
            "y_true, y_scores, and negative_kinds must have identical lengths"
        )
    totals: dict[str, int] = {}
    false_positives: dict[str, int] = {}
    for label, score, kind in zip(y_true, y_scores, negative_kinds, strict=True):
        if int(label) != 0 or not kind:
            continue
        key = str(kind)
        totals[key] = totals.get(key, 0) + 1
        if float(score) >= float(threshold):
            false_positives[key] = false_positives.get(key, 0) + 1
    return {
        key: round(float(false_positives.get(key, 0)) / float(totals[key]), 6)
        for key in sorted(totals)
    }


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
    fixture_version: str = DEFAULT_CALIBRATION_FIXTURE_VERSION,
    language: CalibrationLanguage = "all",
    topics: Sequence[str] = (),
    negative_kinds: Sequence[str | None] | None = None,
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
    fixture_version : str, default "v2"
        Version tag of the calibration fixture.
    language : {"en", "de", "all"}, default "all"
        Language slice represented in the calibration run.
    topics : Sequence of str, optional
        Topic domains represented in the calibration fixture.
    negative_kinds : Sequence of str or None, optional
        Optional per-sample hard-negative category metadata for FPR diagnostics.
    min_threshold : float, default 0.25
        Lower candidate threshold clamp.
    max_threshold : float, default 0.92
        Upper candidate threshold clamp.

    Returns
    -------
    ThresholdCalibrationResult
        Calibrated threshold, ROC-AUC, Youden's J, hard-negative FPR breakdown,
        and fixture metadata.

    Raises
    ------
    ValueError
        If ``y_true`` and ``y_scores`` are empty or mismatched in length, or if
        ``negative_kinds`` does not match ``y_true`` in length.
    """
    if len(y_true) != len(y_scores) or not y_true:
        raise ValueError(
            "Calibration requires non-empty equal-length labels and scores"
        )
    if negative_kinds is not None and len(negative_kinds) != len(y_true):
        raise ValueError("negative_kinds must have identical length to y_true")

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

    rounded_tau = round(best_tau, 4)
    hard_neg_fpr = (
        compute_hard_negative_fpr(y_true, y_scores, negative_kinds, rounded_tau)
        if negative_kinds is not None
        else {}
    )
    return ThresholdCalibrationResult(
        threshold=rounded_tau,
        roc_auc=round(roc_auc, 6),
        youden_j=round(best_j, 6),
        fixture_version=fixture_version,
        language=language,
        topics=tuple(topics),
        sample_size=len(y_true),
        hard_negative_fpr=hard_neg_fpr,
    )


async def calibrate_aligner_thresholds(
    *,
    embedding_model: EmbeddingModel | None = None,
    fixture_path: str | Path | None = None,
    language: CalibrationLanguage = "all",
    fixture_version: CalibrationFixtureVersion = DEFAULT_CALIBRATION_FIXTURE_VERSION,
) -> tuple[ThresholdCalibrationResult, ThresholdCalibrationResult]:
    """Calibrate node and edge similarity thresholds on a topic-disjoint fixture.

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
    language : {"en", "de", "all"}, default "all"
        Language slice to calibrate on (``"en"``, ``"de"``, or ``"all"``).
    fixture_version : {"v1", "v2"}, default "v2"
        Packaged calibration fixture version used when ``fixture_path`` is ``None``.

    Returns
    -------
    tuple of (ThresholdCalibrationResult, ThresholdCalibrationResult)
        Calibrated ``(node_calibration, edge_calibration)`` results.

    Raises
    ------
    ValueError
        If ``language`` is invalid or no calibration pairs match the requested
        language slice.
    """
    if language not in _VALID_LANGUAGES:
        valid = ", ".join(sorted(_VALID_LANGUAGES))
        raise ValueError(f"Unsupported language {language!r}; expected one of: {valid}")

    fixture = load_calibration_fixture(fixture_path, fixture_version=fixture_version)
    version = str(fixture.get("version", fixture_version))
    topics = [str(t) for t in fixture.get("topics", ())]

    def _matches_language(pair: dict[str, Any]) -> bool:
        """Return whether ``pair`` belongs to the requested language slice."""
        if language == "all":
            return True
        pair_lang = str(pair.get("language", "en")).strip().lower()
        return pair_lang == language

    node_pairs = [p for p in fixture.get("node_pairs", ()) if _matches_language(p)]
    edge_pairs = [p for p in fixture.get("edge_pairs", ()) if _matches_language(p)]
    if not node_pairs or not edge_pairs:
        raise ValueError(
            f"Fixture {version!r} has no node/edge pairs for language {language!r}"
        )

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

    node_negative_kinds = [p.get("negative_kind") for p in node_pairs]
    edge_negative_kinds = [p.get("negative_kind") for p in edge_pairs]
    node_cal = calibrate_similarity_threshold(
        node_labels,
        node_scores,
        fixture_version=version,
        language=language,
        topics=topics,
        negative_kinds=node_negative_kinds,
    )
    edge_cal = calibrate_similarity_threshold(
        edge_labels,
        edge_scores,
        fixture_version=version,
        language=language,
        topics=topics,
        negative_kinds=edge_negative_kinds,
    )
    return node_cal, edge_cal


__all__ = [
    "DEFAULT_CALIBRATION_FIXTURE_VERSION",
    "HARD_NEGATIVE_KINDS",
    "CalibrationFixtureVersion",
    "CalibrationLanguage",
    "ThresholdCalibrationResult",
    "calibrate_aligner_thresholds",
    "calibrate_similarity_threshold",
    "compute_hard_negative_fpr",
    "compute_roc_auc",
    "load_calibration_fixture",
]
