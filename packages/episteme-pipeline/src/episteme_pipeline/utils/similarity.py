"""Mathematical similarity utilities for dense representation vectors.

Re-exports shared core primitives from :mod:`epistemetrics.core.similarity`
and provides pipeline-specific neighborhood scaling and standardization helpers.
"""

from __future__ import annotations

import numpy as np
from epistemetrics.core.similarity import (
    cosine_similarity,
    cosine_similarity_matrix,
    l2_normalize,
)


def csls_similarity_matrix(
    a: np.ndarray | list[list[float]] | list[float],
    b: np.ndarray | list[list[float]] | list[float] | None = None,
    k_nearest: int = 10,
) -> np.ndarray:
    """Compute Cross-Domain Similarity Local Scaling (CSLS) matrix (Conneau et al., 2018).

    Penalizes hub nodes and compensates for anisotropic embedding geometries via
    local neighborhood scaling:
    :math:`\\text{CSLS}(\\mathbf{u}, \\mathbf{v}) = 2 \\cos(\\mathbf{u}, \\mathbf{v}) - r_T(\\mathbf{u}) - r_T(\\mathbf{v})`
    where :math:`r_T(\\mathbf{u})` is the mean cosine similarity to its :math:`T` nearest neighbors.

    Parameters
    ----------
    a : np.ndarray or list of list of float or list of float
        First set of vectors of shape (N, D).
    b : np.ndarray or list of list of float or list of float or None, optional
        Second set of vectors of shape (M, D). If None, computes symmetric CSLS of shape (N, N).
    k_nearest : int, default 10
        Neighborhood size T for mean nearest-neighbor cosine similarity.

    Returns
    -------
    np.ndarray
        CSLS similarity matrix of shape (N, M) or (N, N).
    """
    sim = cosine_similarity_matrix(a, b)
    if not isinstance(sim, np.ndarray) or sim.ndim != 2:
        return np.asarray(sim, dtype=np.float32)

    n, m = sim.shape

    if b is None or (n == m and np.allclose(sim, sim.T)):
        if n <= 2:
            return np.asarray(sim, dtype=np.float32)
        t = min(max(1, k_nearest), n - 1)
        sim_off = sim.copy()
        np.fill_diagonal(sim_off, -np.inf)
        top_t = np.partition(sim_off, -t, axis=1)[:, -t:]
        r_a = np.mean(top_t, axis=1)
        csls = 2.0 * sim - r_a[:, None] - r_a[None, :]
        np.fill_diagonal(csls, 1.0)
        return np.asarray(csls, dtype=np.float32)
    else:
        if n <= 1 or m <= 1:
            return np.asarray(sim, dtype=np.float32)
        t_a = min(max(1, k_nearest), m)
        t_b = min(max(1, k_nearest), n)
        top_t_a = np.partition(sim, -t_a, axis=1)[:, -t_a:]
        r_a = np.mean(top_t_a, axis=1)
        top_t_b = np.partition(sim.T, -t_b, axis=1)[:, -t_b:]
        r_b = np.mean(top_t_b, axis=1)
        csls = 2.0 * sim - r_a[:, None] - r_b[None, :]
        return np.asarray(csls, dtype=np.float32)


def dynamic_k_effective(
    n: int,
    k_min: int = 2,
    k_max: int = 20,
    gamma: float = 2.0,
) -> int:
    """Compute sub-linear candidate degree bound :math:`K_{\\text{eff}}(N) = \\min(K_{\\max}, \\max(K_{\\min}, \\lceil \\gamma \\sqrt{N} \\rceil))`.

    Mitigates quadratic candidate explosion on small and medium input corpora.

    Parameters
    ----------
    n : int
        Number of entities or argument components in the candidate pool.
    k_min : int, default 2
        Minimum allowed candidate degree.
    k_max : int, default 20
        Maximum allowed candidate degree.
    gamma : float, default 2.0
        Sub-linear scaling factor.

    Returns
    -------
    int
        Bounded candidate degree limit.
    """
    import math

    if n <= 1:
        return 0
    k_val = math.ceil(gamma * math.sqrt(n))
    return min(k_max, max(k_min, k_val))


def z_score_normalize(
    similarity_matrix: np.ndarray,
    symmetric: bool = True,
) -> np.ndarray:
    """Standardize similarity matrix into zero-mean, unit-variance z-scores.

    Parameters
    ----------
    similarity_matrix : np.ndarray
        Pairwise similarity matrix of shape (N, N) or (N, M).
    symmetric : bool, default True
        If True and matrix is square, computes mean and standard deviation over
        upper-triangular non-diagonal entries to prevent self-similarity diagonal skew.

    Returns
    -------
    np.ndarray
        Standardized z-score matrix with identical shape and float32 dtype.
    """
    sim = np.asarray(similarity_matrix, dtype=np.float32)
    if sim.ndim != 2:
        return sim

    if symmetric and sim.shape[0] == sim.shape[1]:
        n = sim.shape[0]
        if n <= 1:
            return np.zeros_like(sim)
        triu_indices = np.triu_indices(n, k=1)
        values = sim[triu_indices]
        mean = float(np.mean(values))
        std = float(np.std(values))
        if std == 0.0:
            std = 1e-10
        z = (sim - mean) / std
        np.fill_diagonal(z, 0.0)
        return np.asarray(z, dtype=np.float32)
    else:
        mean = float(np.mean(sim))
        std = float(np.std(sim))
        if std == 0.0:
            std = 1e-10
        return np.asarray((sim - mean) / std, dtype=np.float32)


__all__ = [
    "cosine_similarity",
    "cosine_similarity_matrix",
    "csls_similarity_matrix",
    "dynamic_k_effective",
    "l2_normalize",
    "z_score_normalize",
]
