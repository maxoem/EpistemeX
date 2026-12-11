"""Shared Pareto dominance comparison for minimization objectives."""

from collections.abc import Sequence


def pareto_dominates(
    candidate: Sequence[float], reference: Sequence[float], *, tolerance: float = 1e-12
) -> bool:
    """Return whether candidate is no worse on every axis and better on at least one."""
    pairs = tuple(zip(candidate, reference, strict=True))
    return all(a <= b + tolerance for a, b in pairs) and any(
        a < b - tolerance for a, b in pairs
    )
