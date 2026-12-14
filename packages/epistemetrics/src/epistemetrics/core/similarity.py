"""Mathematical similarity primitives for dense representation vectors.

Provides numerically stable L2 normalization and cosine similarity matrix
computation with zero-norm safeguards to prevent NaN propagation.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np


def l2_normalize(vectors: np.ndarray | list[list[float]] | list[float]) -> np.ndarray:
    """Compute L2-normalized vectors with safe division guarding against zero norms.

    Parameters
    ----------
    vectors : np.ndarray or list of list of float or list of float
        Input vector array of shape ``(D,)`` for a single vector or ``(N, D)``
        for a batch of ``N`` vectors.

    Returns
    -------
    np.ndarray
        L2-normalized vector array with identical shape and ``float32`` dtype.

    Raises
    ------
    ValueError
        If ``vectors`` is not 1D or 2D.

    Notes
    -----
    Norms equal to zero are clamped to ``1e-10`` before division to prevent
    zero-division errors and ``NaN`` propagation.
    """
    arr = np.asarray(vectors, dtype=np.float32)
    if arr.ndim == 1:
        norm = np.linalg.norm(arr)
        if norm == 0.0:
            norm = 1e-10
        return arr / norm
    if arr.ndim == 2:
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms[norms == 0.0] = 1e-10
        return arr / norms
    raise ValueError(f"Expected 1D or 2D array, got {arr.ndim}D array")


def cosine_similarity_matrix(
    a: np.ndarray | list[list[float]] | list[float],
    b: np.ndarray | list[list[float]] | list[float] | None = None,
) -> np.ndarray | float:
    """Compute pairwise cosine similarity matrix between vector sets.

    Parameters
    ----------
    a : np.ndarray or list of list of float or list of float
        First set of vectors of shape ``(N, D)`` or single vector ``(D,)``.
    b : np.ndarray or list of list of float or list of float or None, optional
        Second set of vectors of shape ``(M, D)`` or single vector ``(D,)``.
        If ``None``, computes self-similarity matrix of shape ``(N, N)``.

    Returns
    -------
    np.ndarray or float
        Cosine similarity matrix of shape ``(N, M)`` (or ``(N, N)`` if ``b`` is ``None``),
        scalar ``float`` if both inputs are 1D, or 1D vector when one input is 1D.
    """
    norm_a = l2_normalize(a)
    if b is None:
        if norm_a.ndim == 1:
            return float(np.dot(norm_a, norm_a))
        return np.dot(norm_a, norm_a.T)

    norm_b = l2_normalize(b)
    if norm_a.ndim == 1 and norm_b.ndim == 1:
        return float(np.dot(norm_a, norm_b))
    if norm_a.ndim == 1 and norm_b.ndim == 2:
        return np.dot(norm_b, norm_a)
    if norm_a.ndim == 2 and norm_b.ndim == 1:
        return np.dot(norm_a, norm_b)
    return np.dot(norm_a, norm_b.T)


def cosine_similarity(
    vec_a: Sequence[float] | np.ndarray,
    vec_b: Sequence[float] | np.ndarray,
) -> float:
    """Compute scalar cosine similarity between two equal-length 1D vectors.

    Parameters
    ----------
    vec_a : Sequence of float or np.ndarray
        First embedding vector.
    vec_b : Sequence of float or np.ndarray
        Second embedding vector.

    Returns
    -------
    float
        Cosine similarity in ``[-1.0, 1.0]``, or ``0.0`` when inputs are
        empty, mismatched in dimension, or have zero norm.
    """
    arr_a = np.asarray(vec_a, dtype=np.float32)
    arr_b = np.asarray(vec_b, dtype=np.float32)
    if (
        arr_a.ndim != 1
        or arr_b.ndim != 1
        or arr_a.size == 0
        or arr_a.shape != arr_b.shape
    ):
        return 0.0
    if float(np.linalg.norm(arr_a)) <= 1e-12 or float(np.linalg.norm(arr_b)) <= 1e-12:
        return 0.0
    return float(cosine_similarity_matrix(arr_a, arr_b))


__all__ = [
    "cosine_similarity",
    "cosine_similarity_matrix",
    "l2_normalize",
]
