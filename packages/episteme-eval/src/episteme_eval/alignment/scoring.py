"""Shared pure similarity scoring primitives for graph alignment and calibration.

Provides a single source of truth for surface normalization, token Jaccard,
composite node similarity, verbalized triple parsing, standalone edge scoring,
and vectorized pairwise cosine lookup via :func:`cosine_similarity_matrix`.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence

import numpy as np
from epistemetrics.core.similarity import cosine_similarity_matrix

_TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)
_VERBAL_TRIPLE_RE = re.compile(r"^\s*(.*?)\s*--([A-Za-z0-9_:\-]+)-->\s*(.*?)\s*$")
UNTYPED_NODE_SENTINELS: frozenset[str] = frozenset({"", "entity", "unknown", "untyped"})


def normalize_text(text: str) -> str:
    """Normalize surface text to lowercase whitespace-collapsed alphanumeric tokens.

    Parameters
    ----------
    text : str
        Input surface string.

    Returns
    -------
    str
        Canonicalized whitespace-delimited lowercase token string.
    """
    return " ".join(_TOKEN_RE.findall(text.lower()))


def tokenize(text: str) -> set[str]:
    """Extract lowercase alphanumeric token set from ``text``.

    Parameters
    ----------
    text : str
        Input text string.

    Returns
    -------
    set of str
        Unique lowercase alphanumeric tokens.
    """
    return {tok.lower() for tok in _TOKEN_RE.findall(text)}


def token_jaccard(text_a: str, text_b: str) -> float:
    """Compute token Jaccard similarity in ``[0.0, 1.0]``.

    Parameters
    ----------
    text_a : str
        First text string.
    text_b : str
        Second text string.

    Returns
    -------
    float
        Jaccard overlap in ``[0.0, 1.0]``, returning ``0.0`` when either side
        has no alphanumeric tokens.
    """
    norm_a = normalize_text(text_a)
    norm_b = normalize_text(text_b)
    if norm_a and norm_a == norm_b:
        return 1.0
    toks_a = set(norm_a.split()) if norm_a else set()
    toks_b = set(norm_b.split()) if norm_b else set()
    if not toks_a or not toks_b:
        return 0.0
    return float(len(toks_a & toks_b)) / float(len(toks_a | toks_b))


def parse_verbalized_triple(text: str) -> tuple[str, str, str]:
    """Parse ``'premise --RELATION--> target'`` into ``(premise, relation, target)``.

    Parameters
    ----------
    text : str
        Verbalized triple string.

    Returns
    -------
    tuple of (str, str, str)
        Extracted ``(premise, relation, target)`` strings; falls back to
        ``(text, "", text)`` if the separator pattern is absent.
    """
    match = _VERBAL_TRIPLE_RE.match(text)
    if match is None:
        cleaned = text.strip()
        return cleaned, "", cleaned
    premise, rel, target = match.groups()
    target_clean = target.strip()
    if target_clean.startswith("(") and target_clean.endswith(")"):
        target_clean = target_clean[1:-1].strip()
    return premise.strip(), rel.strip().upper(), target_clean


def score_node_pair(
    pred_name: str,
    ref_name: str,
    *,
    pred_type: str = "",
    ref_type: str = "",
    emb_sim: float = 0.0,
    anchor_iou: float | None = None,
    has_embeddings: bool = False,
    ignore_node_types: bool = False,
) -> tuple[float, dict[str, float]]:
    """Compute composite node similarity in ``[0.0, 1.0]`` with component breakdown.

    Shared verbatim by :class:`OptimalBipartiteTripleAligner` and
    :func:`calibrate_aligner_thresholds` so threshold calibration matches live
    alignment scores exactly.

    Parameters
    ----------
    pred_name : str
        Predicted node surface/canonical name.
    ref_name : str
        Reference node surface/canonical name.
    pred_type : str, default ""
        Predicted node category or component type.
    ref_type : str, default ""
        Reference node category or component type.
    emb_sim : float, default 0.0
        Non-negative cosine similarity between node embeddings.
    anchor_iou : float or None, optional
        Character-span IoU when both nodes expose text anchors.
    has_embeddings : bool, default False
        Whether dense embeddings were supplied for the current alignment.
    ignore_node_types : bool, default False
        When ``True`` (or when either type is in :data:`UNTYPED_NODE_SENTINELS`),
        treats ``type_compatibility`` neutrally and redistributes its weight
        across active non-type similarity features.

    Returns
    -------
    tuple of (float, dict of str to float)
        Composite similarity score in ``[0.0, 1.0]`` and component breakdown.
    """
    pred_norm = normalize_text(pred_name)
    ref_norm = normalize_text(ref_name)
    lex_sim = token_jaccard(pred_name, ref_name)
    pred_type_norm = pred_type.strip().lower()
    ref_type_norm = ref_type.strip().lower()
    types_neutral = (
        ignore_node_types
        or pred_type_norm in UNTYPED_NODE_SENTINELS
        or ref_type_norm in UNTYPED_NODE_SENTINELS
    )
    type_match = 1.0 if (types_neutral or pred_type_norm == ref_type_norm) else 0.0
    clamped_emb = max(0.0, float(emb_sim)) if has_embeddings else 0.0

    if pred_norm and pred_norm == ref_norm and (types_neutral or type_match == 1.0):
        breakdown: dict[str, float] = {
            "surface": 1.0,
            "embedding": clamped_emb if has_embeddings else 1.0,
            "type_compatibility": 1.0,
        }
        if anchor_iou is not None:
            breakdown["anchor_iou"] = anchor_iou
        return 1.0, breakdown

    semantic_signal = max(lex_sim, clamped_emb, anchor_iou or 0.0)
    if semantic_signal <= 1e-9:
        zero_bd: dict[str, float] = {
            "surface": 0.0,
            "embedding": 0.0,
            "type_compatibility": type_match,
        }
        if anchor_iou is not None:
            zero_bd["anchor_iou"] = anchor_iou
        return 0.0, zero_bd

    if types_neutral:
        if has_embeddings and anchor_iou is not None:
            score = (0.45 * clamped_emb + 0.25 * lex_sim + 0.20 * anchor_iou) / 0.90
        elif has_embeddings:
            score = (0.55 * clamped_emb + 0.30 * lex_sim) / 0.85
        elif anchor_iou is not None:
            score = (0.50 * lex_sim + 0.35 * anchor_iou) / 0.85
        else:
            score = lex_sim
    elif has_embeddings and anchor_iou is not None:
        score = (
            0.45 * clamped_emb + 0.25 * lex_sim + 0.20 * anchor_iou + 0.10 * type_match
        )
    elif has_embeddings:
        score = 0.55 * clamped_emb + 0.30 * lex_sim + 0.15 * type_match
    elif anchor_iou is not None:
        score = 0.50 * lex_sim + 0.35 * anchor_iou + 0.15 * type_match
    else:
        score = 0.85 * lex_sim + 0.15 * type_match

    score = float(max(0.0, min(1.0, score)))
    out_bd: dict[str, float] = {
        "surface": round(lex_sim, 6),
        "embedding": round(clamped_emb, 6),
        "type_compatibility": round(type_match, 6),
    }
    if anchor_iou is not None:
        out_bd["anchor_iou"] = round(anchor_iou, 6)
    return score, out_bd


def score_standalone_edge_components(
    prem_sim: float,
    tgt_sim: float,
    rel_sim: float,
    verbal_sim: float,
) -> float:
    """Compute contextualized standalone edge similarity from component similarities.

    Parameters
    ----------
    prem_sim : float
        Premise/subject similarity in ``[0.0, 1.0]``.
    tgt_sim : float
        Target/object similarity in ``[0.0, 1.0]``.
    rel_sim : float
        Relation predicate similarity in ``[0.0, 1.0]``.
    verbal_sim : float
        Full verbalized triple similarity in ``[0.0, 1.0]``.

    Returns
    -------
    float
        Composite edge similarity in ``[0.0, 1.0]``, or ``0.0`` when either
        endpoint has zero semantic match.
    """
    endpoint_geo = math.sqrt(max(0.0, prem_sim) * max(0.0, tgt_sim))
    if endpoint_geo <= 1e-6:
        return 0.0
    return float(
        max(0.0, min(1.0, 0.55 * endpoint_geo + 0.25 * verbal_sim + 0.20 * rel_sim))
    )


def compute_pairwise_text_cosine_map(
    texts_a: Sequence[str],
    texts_b: Sequence[str],
    emb_map: Mapping[str, list[float]],
) -> dict[tuple[str, str], float]:
    """Precompute clamped pairwise cosine similarities using ``cosine_similarity_matrix``.

    Parameters
    ----------
    texts_a : Sequence of str
        Left-hand text keys.
    texts_b : Sequence of str
        Right-hand text keys.
    emb_map : Mapping of str to list of float
        Precomputed dense embedding vectors keyed by text string.

    Returns
    -------
    dict of tuple of (str, str) to float
        Mapping from ``(text_a, text_b)`` to non-negative cosine similarity in
        ``[0.0, 1.0]``.
    """
    if not emb_map:
        return {}
    unique_a = [t for t in dict.fromkeys(texts_a) if emb_map.get(t)]
    unique_b = [t for t in dict.fromkeys(texts_b) if emb_map.get(t)]
    if not unique_a or not unique_b:
        return {}

    dims_a = {len(emb_map[t]) for t in unique_a}
    dims_b = {len(emb_map[t]) for t in unique_b}
    if len(dims_a) == 1 and dims_a == dims_b:
        mat_a = np.asarray([emb_map[t] for t in unique_a], dtype=np.float32)
        mat_b = np.asarray([emb_map[t] for t in unique_b], dtype=np.float32)
        sim_mat = np.asarray(cosine_similarity_matrix(mat_a, mat_b), dtype=np.float64)
        sim_mat = np.clip(np.nan_to_num(sim_mat, nan=0.0), 0.0, 1.0)
        out: dict[tuple[str, str], float] = {}
        for i, ta in enumerate(unique_a):
            row = sim_mat[i]
            for j, tb in enumerate(unique_b):
                out[(ta, tb)] = float(row[j])
        return out

    # Fallback when heterogeneous vector lengths appear in the same batch
    from epistemetrics.core.similarity import cosine_similarity

    return {
        (ta, tb): max(0.0, cosine_similarity(emb_map[ta], emb_map[tb]))
        for ta in unique_a
        for tb in unique_b
    }


__all__ = [
    "UNTYPED_NODE_SENTINELS",
    "compute_pairwise_text_cosine_map",
    "normalize_text",
    "parse_verbalized_triple",
    "score_node_pair",
    "score_standalone_edge_components",
    "token_jaccard",
    "tokenize",
]
