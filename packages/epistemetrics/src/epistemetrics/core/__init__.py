"""
Core domain contracts, models, and exceptions for epistemetrics.
"""

from __future__ import annotations

from epistemetrics.core.exceptions import (
    AdapterError,
    AlgorithmConvergenceError,
    AlgorithmError,
    DomainValidationError,
    EpistemetricsError,
    GDSNotAvailableError,
    GDSProjectionError,
    GraphNotFoundError,
    RepositoryConnectionError,
)
from epistemetrics.core.models import (
    AlgorithmExecutionMode,
    CentralityResult,
    PartitionResult,
)
from epistemetrics.core.similarity import (
    cosine_similarity,
    cosine_similarity_matrix,
    l2_normalize,
)

__all__ = [
    "AdapterError",
    "AlgorithmConvergenceError",
    "AlgorithmError",
    "AlgorithmExecutionMode",
    "CentralityResult",
    "DomainValidationError",
    "EpistemetricsError",
    "GDSNotAvailableError",
    "GDSProjectionError",
    "GraphNotFoundError",
    "PartitionResult",
    "RepositoryConnectionError",
    "cosine_similarity",
    "cosine_similarity_matrix",
    "l2_normalize",
]
