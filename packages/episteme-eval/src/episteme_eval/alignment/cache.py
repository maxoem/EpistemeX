"""Content-addressed disk cache for ``GraphAlignment`` artifacts.

Inherits :class:`FingerprintExcluded` so attaching a cache instance to an
aligner or decorator never perturbs component lineage fingerprints.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from episteme_contracts.evaluation import GraphAlignment
from episteme_contracts.fingerprint import FingerprintExcluded, stable_fingerprint


class GraphAlignmentCache(FingerprintExcluded):
    """Content-addressed JSON cache storing :class:`GraphAlignment` under ``_alignment_cache``.

    Cache keys are deterministic SHA-256 digests over
    ``(view_output_fp, gold_fp, aligner_fp, curation_ledger_fp)`` so any change
    to predictions, reference, thresholds, ``EmbeddingModel``, or HITL curation
    constraints automatically invalidates stale entries.

    Parameters
    ----------
    reports_dir : str or Path
        Root evaluation reports directory. Cache entries live under
        ``Path(reports_dir) / "_alignment_cache" / f"{fingerprint}.json"``.
    """

    def __init__(self, reports_dir: str | Path) -> None:
        """Initialize the content-addressed ``GraphAlignmentCache``."""
        self.reports_dir = Path(reports_dir)
        self.cache_dir = self.reports_dir / "_alignment_cache"
        self.hits: int = 0
        self.misses: int = 0

    @staticmethod
    def compute_cache_key(
        view_output_fp: str,
        gold_fp: str,
        aligner_fp: Any,
        curation_ledger_fp: str | None = None,
    ) -> str:
        """Compute deterministic SHA-256 cache key for an alignment computation.

        Parameters
        ----------
        view_output_fp : str
            Fingerprint of the predicted role view.
        gold_fp : str
            Fingerprint of the gold reference structure.
        aligner_fp : Any
            JSON-serializable fingerprint of the aligner configuration and models.
        curation_ledger_fp : str or None, optional
            Fingerprint of the active :class:`EpistemicCurationLedger`, if any.

        Returns
        -------
        str
            Hexadecimal SHA-256 cache key.
        """
        return stable_fingerprint(
            [view_output_fp, gold_fp, aligner_fp, curation_ledger_fp]
        )

    def path_for(self, key: str) -> Path:
        """Return the cache file path corresponding to ``key``."""
        return self.cache_dir / f"{key}.json"

    def get(self, key: str) -> GraphAlignment | None:
        """Load a cached :class:`GraphAlignment` by ``key``, or ``None`` on miss.

        Parameters
        ----------
        key : str
            Content-addressed SHA-256 cache key.

        Returns
        -------
        GraphAlignment or None
            Cached alignment artifact if present and valid, else ``None``.
        """
        path = self.path_for(key)
        if not path.exists():
            self.misses += 1
            return None
        try:
            alignment = GraphAlignment.model_validate_json(
                path.read_text(encoding="utf-8")
            )
        except Exception:  # noqa: BLE001
            self.misses += 1
            return None
        self.hits += 1
        return alignment

    def put(self, key: str, alignment: GraphAlignment) -> Path:
        """Atomically persist ``alignment`` under ``key`` in ``_alignment_cache``.

        Parameters
        ----------
        key : str
            Content-addressed SHA-256 cache key.
        alignment : GraphAlignment
            Computed alignment artifact to cache.

        Returns
        -------
        Path
            Written cache file path.
        """
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path = self.path_for(key)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(alignment.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(path)
        return path

    def invalidate(self, key: str) -> bool:
        """Remove a cached alignment entry if it exists.

        Parameters
        ----------
        key : str
            Content-addressed SHA-256 cache key.

        Returns
        -------
        bool
            ``True`` if an entry was removed, ``False`` otherwise.
        """
        path = self.path_for(key)
        if path.exists():
            path.unlink()
            return True
        return False

    def clear(self) -> int:
        """Remove all cached alignment JSON files under ``_alignment_cache``.

        Returns
        -------
        int
            Number of cache files removed.
        """
        if not self.cache_dir.exists():
            return 0
        removed = 0
        for path in self.cache_dir.glob("*.json"):
            path.unlink()
            removed += 1
        return removed


__all__ = ["GraphAlignmentCache"]
