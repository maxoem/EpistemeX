"""Bounded OrderedDict LRU + TTL cache utility for Studio services."""

from __future__ import annotations

import time
from collections import OrderedDict


class BoundedLRUCache[K, V]:
    """In-memory bounded LRU cache with per-entry TTL expiration.

    Parameters
    ----------
    max_entries : int, default 128
        Maximum number of entries retained before least-recently-used eviction.
    ttl_seconds : float, default 3600.0
        Time-to-live in seconds for each cached entry. Non-positive disables TTL.
    """

    def __init__(self, max_entries: int = 128, ttl_seconds: float = 3600.0) -> None:
        self.max_entries = max(1, max_entries)
        self.ttl_seconds = ttl_seconds
        self._entries: OrderedDict[K, tuple[V, float | None]] = OrderedDict()
        self.hits = 0
        self.misses = 0
        self.evictions = 0

    def _is_expired(self, expires_at: float | None, now: float) -> bool:
        """Return True if an entry has a finite expiration time in the past."""
        return expires_at is not None and now >= expires_at

    def _purge_expired(self, now: float) -> None:
        """Remove all expired entries without disturbing LRU order."""
        if self.ttl_seconds <= 0:
            return
        expired_keys = [
            k for k, (_, exp) in self._entries.items() if self._is_expired(exp, now)
        ]
        for k in expired_keys:
            del self._entries[k]

    def get(self, key: K) -> V | None:
        """Retrieve a cached value by key, updating LRU recency on hit."""
        now = time.monotonic()
        entry = self._entries.get(key)
        if entry is None:
            self.misses += 1
            return None
        value, expires_at = entry
        if self._is_expired(expires_at, now):
            del self._entries[key]
            self.misses += 1
            return None
        self._entries.move_to_end(key)
        self.hits += 1
        return value

    def put(self, key: K, value: V) -> None:
        """Insert or update a cached value, evicting LRU entries if at capacity."""
        now = time.monotonic()
        expires_at = (now + self.ttl_seconds) if self.ttl_seconds > 0 else None
        if key in self._entries:
            self._entries[key] = (value, expires_at)
            self._entries.move_to_end(key)
            return
        self._purge_expired(now)
        while len(self._entries) >= self.max_entries:
            self._entries.popitem(last=False)
            self.evictions += 1
        self._entries[key] = (value, expires_at)

    def values(self) -> list[V]:
        """Return all non-expired cached values in LRU-to-MRU order."""
        self._purge_expired(time.monotonic())
        return [v for v, _ in self._entries.values()]

    def items(self) -> list[tuple[K, V]]:
        """Return all non-expired (key, value) pairs in LRU-to-MRU order."""
        self._purge_expired(time.monotonic())
        return [(k, v) for k, (v, _) in self._entries.items()]

    def clear(self) -> None:
        """Remove all cached entries."""
        self._entries.clear()

    def __len__(self) -> int:
        """Return count of currently stored non-expired entries."""
        self._purge_expired(time.monotonic())
        return len(self._entries)

    def __contains__(self, key: K) -> bool:
        """Return True if key is present and unexpired without altering stats."""
        entry = self._entries.get(key)
        if entry is None:
            return False
        if self._is_expired(entry[1], time.monotonic()):
            del self._entries[key]
            return False
        return True

    def stats(self) -> dict[str, int | float]:
        """Return cache utilization and hit/miss/eviction telemetry."""
        return {
            "size": len(self),
            "max_entries": self.max_entries,
            "ttl_seconds": self.ttl_seconds,
            "hits": self.hits,
            "misses": self.misses,
            "evictions": self.evictions,
        }
