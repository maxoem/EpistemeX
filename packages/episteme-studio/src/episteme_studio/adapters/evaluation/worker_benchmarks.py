"""Load benchmark bundles for evaluation execution."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from episteme_contracts.domain import (
    L2Entity,
    L2Triple,
)
from episteme_contracts.schema import DEFAULT_SCHEMA

if TYPE_CHECKING:
    from episteme_eval.benchmarks import BenchmarkBundle


def _load_benchmark_bundle(
    gold_path: Path,
    *,
    dataset_type: str | None = None,
    limit: int | None = None,
) -> BenchmarkBundle:
    """Load a gold benchmark file into a normalized ``BenchmarkBundle``.

    Parameters
    ----------
    gold_path : Path
        Filesystem path to the gold benchmark file or directory.
    dataset_type : str or None, optional
        Explicit dataset type hint (e.g. ``'structuralist'``, ``'scierc'``,
        ``'redocred'``, ``'text2kgbench'``, ``'scifact'``, ``'arg_microtexts'``,
        ``'abstrct'``).
    limit : int or None, optional
        Optional record cap forwarded to loaders that support it.

    Returns
    -------
    BenchmarkBundle
        Normalized gold benchmark bundle.

    Raises
    ------
    ValueError
        If the dataset type or file format is unsupported.
    """

    from episteme_eval.benchmarks import (
        BenchmarkBundle,
        load_abstrct,
        load_arg_microtexts,
        load_redocred,
        load_scierc,
        load_scifact,
        load_text2kgbench,
    )
    from episteme_eval.benchmarks.structuralist import load_structuralist_benchmark

    dtype = (dataset_type or "").strip().lower()
    suffix = gold_path.suffix.lower()

    if dtype in ("structuralist", "stnb", "theorynet") or (
        not dtype and suffix == ".jsonld"
    ):
        return load_structuralist_benchmark(gold_path, regime="oracle_span")
    if dtype == "scierc":
        return load_scierc(gold_path, limit=limit)
    if dtype == "redocred":
        return load_redocred(gold_path, limit=limit)
    if dtype == "text2kgbench":
        return load_text2kgbench(gold_path, limit=limit)
    if dtype == "scifact":
        return load_scifact(gold_path, limit=limit)
    if dtype == "arg_microtexts":
        return load_arg_microtexts(gold_path, limit=limit)
    if dtype == "abstrct":
        return load_abstrct(gold_path, limit=limit)

    if suffix == ".json":
        raw = json.loads(gold_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and ("entities" in raw or "triples" in raw):
            gold_entities = [
                L2Entity(
                    id=str(e["id"]),
                    name=str(e.get("name") or e.get("label") or e["id"]),
                    label=str(e.get("label") or e.get("type") or "Concept"),
                )
                for e in raw.get("entities", [])
                if isinstance(e, dict) and "id" in e
            ]
            gold_triples = [
                L2Triple(
                    subject_id=str(t["subject_id"]),
                    predicate=str(t["predicate"]),
                    object_id=str(t["object_id"]),
                    confidence=float(t.get("confidence", 1.0)),
                    scope=str(t.get("scope", "local")),
                )
                for t in raw.get("triples", [])
                if isinstance(t, dict)
                and {"subject_id", "predicate", "object_id"} <= set(t)
            ]
            return BenchmarkBundle(
                dataset_id=gold_path.stem,
                tier="tier1_external",
                task_scope="l2_knowledge_graph",
                schema_config=DEFAULT_SCHEMA,
                entities=tuple(gold_entities),
                triples=tuple(gold_triples),
            )

    raise ValueError(
        f"Unsupported gold benchmark format or dataset_type "
        f"'{dataset_type or suffix}' for {gold_path}"
    )
