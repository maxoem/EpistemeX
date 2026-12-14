"""Metrics for ranked retrieval results."""

from collections.abc import Sequence


def hit_rate_at(first_hit_ranks: Sequence[int | None], cutoff: int) -> float:
    """Return the fraction of queries with a hit within the cutoff, or zero for no queries."""
    if not first_hit_ranks:
        return 0.0
    return sum(rank is not None and rank <= cutoff for rank in first_hit_ranks) / len(
        first_hit_ranks
    )
