"""Exact 1-to-1 Kuhn-Munkres bipartite assignment solvers.

Implements lexicographic cardinality-prioritized maximum-weight bipartite
matching (Kuhn, 1955; ``scipy.optimize.linear_sum_assignment``) alongside
unthresholded continuous assignment for threshold-free Soft F1.
"""

from __future__ import annotations

import numpy as np
from scipy.optimize import linear_sum_assignment


def _validate_curation_masks(
    n_rows: int,
    n_cols: int,
    curated_must_link: set[tuple[int, int]] | None,
    curated_cannot_link: set[tuple[int, int]] | None,
) -> tuple[set[tuple[int, int]], set[tuple[int, int]]]:
    """Validate and bound-check must-link and cannot-link index pairs."""
    must_set = set(curated_must_link or ())
    cannot_set = set(curated_cannot_link or ())
    overlap = must_set & cannot_set
    if overlap:
        raise ValueError(
            f"Contradictory curation constraints: pairs appear in both must_link "
            f"and cannot_link: {sorted(overlap)[:5]}"
        )
    bounded_must = {(i, j) for i, j in must_set if 0 <= i < n_rows and 0 <= j < n_cols}
    bounded_cannot = {
        (i, j) for i, j in cannot_set if 0 <= i < n_rows and 0 <= j < n_cols
    }
    return bounded_must, bounded_cannot


def solve_cardinality_prioritized_assignment(
    similarity: np.ndarray,
    *,
    threshold: float,
    curated_must_link: set[tuple[int, int]] | None = None,
    curated_cannot_link: set[tuple[int, int]] | None = None,
) -> list[tuple[int, int, float]]:
    """Solve exact 1-to-1 bipartite matching maximizing ``|M|`` first, then ``sum S_ij``.

    Constructs the lexicographic weight matrix

    .. math::
        W_{ij} = (C + S_{ij}) \\cdot \\mathbb{I}[S_{ij} \\ge \\tau_{\\min}],
        \\qquad C = \\min(m, n) + 1

    and solves ``scipy.optimize.linear_sum_assignment(-W)``, discarding any
    dummy zero-weight or ``cannot_link`` pairs. Because gaining one valid match
    contributes at least ``C > min(m, n)``, cardinality is strictly prioritized
    over similarity tie-breaking without penalizing valid matches.

    Parameters
    ----------
    similarity : np.ndarray
        2D similarity matrix of shape ``(m, n)`` with entries in ``[0.0, 1.0]``.
    threshold : float
        Minimum similarity threshold ``tau_min`` required for discrete matching.
    curated_must_link : set of tuple of (int, int) or None, optional
        Optional index pairs locked at ``S_ij = 1.0`` regardless of ``threshold``.
    curated_cannot_link : set of tuple of (int, int) or None, optional
        Optional forbidden index pairs masked out of valid assignments.

    Returns
    -------
    list of tuple of (int, int, float)
        Matched ``(row_idx, col_idx, similarity)`` triples ordered by ``row_idx``.
    """
    sim = np.asarray(similarity, dtype=np.float64)
    if sim.ndim != 2:
        raise ValueError(f"Expected 2D similarity matrix, got {sim.ndim}D array")
    n_rows, n_cols = sim.shape
    if n_rows == 0 or n_cols == 0:
        return []

    must_set, cannot_set = _validate_curation_masks(
        n_rows, n_cols, curated_must_link, curated_cannot_link
    )

    sim_clipped = np.clip(np.nan_to_num(sim, nan=0.0, posinf=1.0, neginf=0.0), 0.0, 1.0)
    c_const = float(min(n_rows, n_cols) + 1)

    weights = np.where(sim_clipped >= threshold, c_const + sim_clipped, 0.0)
    for i, j in cannot_set:
        weights[i, j] = 0.0
    for i, j in must_set:
        weights[i, j] = 2.0 * c_const + 2.0

    row_ind, col_ind = linear_sum_assignment(-weights)
    matches: list[tuple[int, int, float]] = []
    for r, c in zip(row_ind, col_ind, strict=True):
        ri = int(r)
        ci = int(c)
        if (ri, ci) in cannot_set:
            continue
        if weights[ri, ci] <= 0.0:
            continue
        eff_sim = 1.0 if (ri, ci) in must_set else float(sim_clipped[ri, ci])
        matches.append((ri, ci, eff_sim))
    matches.sort(key=lambda item: item[0])
    return matches


def solve_unthresholded_assignment(
    similarity: np.ndarray,
    *,
    curated_must_link: set[tuple[int, int]] | None = None,
    curated_cannot_link: set[tuple[int, int]] | None = None,
) -> list[tuple[int, int, float]]:
    """Solve unthresholded 1-to-1 assignment maximizing ``sum max(0, S_ij) X_ij``.

    Parameters
    ----------
    similarity : np.ndarray
        2D similarity matrix of shape ``(m, n)``.
    curated_must_link : set of tuple of (int, int) or None, optional
        Optional index pairs locked at ``S_ij = 1.0``.
    curated_cannot_link : set of tuple of (int, int) or None, optional
        Optional forbidden index pairs masked out of valid assignments.

    Returns
    -------
    list of tuple of (int, int, float)
        Matched ``(row_idx, col_idx, similarity)`` triples with positive weight.
    """
    sim = np.asarray(similarity, dtype=np.float64)
    if sim.ndim != 2:
        raise ValueError(f"Expected 2D similarity matrix, got {sim.ndim}D array")
    n_rows, n_cols = sim.shape
    if n_rows == 0 or n_cols == 0:
        return []

    must_set, cannot_set = _validate_curation_masks(
        n_rows, n_cols, curated_must_link, curated_cannot_link
    )

    sim_clean = np.nan_to_num(sim, nan=0.0, posinf=1.0, neginf=0.0)
    weights = np.maximum(0.0, sim_clean)
    for i, j in cannot_set:
        weights[i, j] = 0.0
    max_w = float(np.max(weights)) if weights.size > 0 else 1.0
    must_weight = max(2.0, max_w + 1.0)
    for i, j in must_set:
        weights[i, j] = must_weight

    row_ind, col_ind = linear_sum_assignment(-weights)
    matches: list[tuple[int, int, float]] = []
    for r, c in zip(row_ind, col_ind, strict=True):
        ri = int(r)
        ci = int(c)
        if (ri, ci) in cannot_set:
            continue
        if weights[ri, ci] <= 0.0:
            continue
        eff_sim = (
            1.0 if (ri, ci) in must_set else float(np.clip(sim_clean[ri, ci], 0.0, 1.0))
        )
        matches.append((ri, ci, eff_sim))
    matches.sort(key=lambda item: item[0])
    return matches


__all__ = [
    "solve_cardinality_prioritized_assignment",
    "solve_unthresholded_assignment",
]
