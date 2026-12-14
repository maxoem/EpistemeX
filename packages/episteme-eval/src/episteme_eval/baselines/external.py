"""External published baseline prediction ingestion (KGGen, GT2KG, JSON-LD).

Hydrates external published system outputs strictly through
:meth:`RunSnapshotLoader.load_from_external_prediction` (or
:func:`load_external_prediction`) so published systems are scored with identical
bipartite alignment and metric calculators without ``episteme-pipeline``.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.runs import RunUsageSummary
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig

from episteme_eval.baselines.base import BaselineExecutionResult
from episteme_eval.hydration.loader import RunSnapshotLoader, load_external_prediction
from episteme_eval.hydration.readers import SnapshotHydrationError


def _read_external_mapping(
    source: str | Path | Mapping[str, Any],
) -> tuple[dict[str, Any], str]:
    """Load an external JSON/JSON-LD mapping from a path or in-memory dict."""
    if isinstance(source, (str, Path)):
        path = Path(source)
        if not path.exists():
            raise SnapshotHydrationError(
                f"External prediction file not found: '{path}'"
            )
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SnapshotHydrationError(
                f"Failed to parse external prediction '{path}': {exc}"
            ) from exc
        if not isinstance(data, dict):
            raise SnapshotHydrationError(
                f"Expected JSON object in '{path}', got {type(data).__name__}"
            )
        return data, f"external::{path.stem}"
    data = dict(source)
    return data, f"external::{stable_fingerprint(data)[:12]}"


def _slugify_name(name: str) -> str:
    """Create a deterministic normalized entity ID from a surface name."""
    cleaned = "_".join(name.strip().lower().split())
    return cleaned or "unknown"


def _first_mapping_value(item: Mapping[str, Any], keys: tuple[str, ...]) -> Any:
    """Return the first non-``None`` mapping value across ``keys``."""
    for key in keys:
        val = item.get(key)
        if val is not None:
            return val
    return None


def _normalize_triple_records(
    raw_items: Any,
    entities_by_name: dict[str, dict[str, Any]],
    *,
    default_label: str,
    subj_keys: tuple[str, ...],
    pred_keys: tuple[str, ...],
    obj_keys: tuple[str, ...],
) -> tuple[list[dict[str, Any]], int, int]:
    """Normalize heterogeneous 3-tuple or dict triple records into canonical form."""
    triples: list[dict[str, Any]] = []
    total_entries = 0
    parse_failures = 0

    for item in raw_items:
        total_entries += 1
        subj: str | None = None
        pred: str | None = None
        obj: str | None = None
        conf = 1.0
        if isinstance(item, (list, tuple)) and len(item) >= 3:
            subj = str(item[0]).strip()
            pred = str(item[1]).strip()
            obj = str(item[2]).strip()
        elif isinstance(item, Mapping):
            raw_s = _first_mapping_value(item, subj_keys)
            raw_p = _first_mapping_value(item, pred_keys)
            raw_o = _first_mapping_value(item, obj_keys)
            if raw_s is not None and raw_p is not None and raw_o is not None:
                subj = str(raw_s).strip()
                pred = str(raw_p).strip()
                obj = str(raw_o).strip()
            if item.get("confidence") is not None:
                conf = float(item["confidence"])
        if not subj or not pred or not obj:
            parse_failures += 1
            continue
        s_ent = entities_by_name.setdefault(
            subj, {"id": _slugify_name(subj), "name": subj, "label": default_label}
        )
        o_ent = entities_by_name.setdefault(
            obj, {"id": _slugify_name(obj), "name": obj, "label": default_label}
        )
        triples.append(
            {
                "subject_id": s_ent["id"],
                "predicate": pred.upper().replace(" ", "_"),
                "object_id": o_ent["id"],
                "confidence": conf,
                "scope": "global",
            }
        )

    return triples, total_entries, parse_failures


def normalize_kggen_prediction(
    payload: Mapping[str, Any],
    *,
    schema: SchemaConfig | None = None,
) -> tuple[dict[str, Any], int, int]:
    """Normalize a KGGen-style JSON prediction into canonical external snapshot dict.

    Supports ``entities`` (list of strings or entity dicts) and ``relations`` /
    ``edges`` (list of ``[subject, predicate, object]`` 3-tuples or mappings).

    Parameters
    ----------
    payload : Mapping of str to Any
        Raw KGGen prediction JSON mapping.
    schema : SchemaConfig or None, optional
        Schema supplying default node label; defaults to ``DEFAULT_SCHEMA``.

    Returns
    -------
    tuple of (dict of str to Any, int, int)
        ``(normalized_payload, total_relation_records, parse_failure_records)``.
    """
    active_schema = schema or DEFAULT_SCHEMA
    default_label = (
        active_schema.node_types[0] if active_schema.node_types else "Concept"
    )

    entities_by_name: dict[str, dict[str, Any]] = {}
    for idx, raw_ent in enumerate(payload.get("entities") or ()):
        if isinstance(raw_ent, str):
            ent_name = raw_ent.strip()
            if not ent_name:
                continue
            eid = _slugify_name(ent_name)
            entities_by_name.setdefault(
                ent_name,
                {"id": eid, "name": ent_name, "label": default_label},
            )
        elif isinstance(raw_ent, Mapping):
            ent_name = str(
                raw_ent.get("name") or raw_ent.get("id") or f"ent_{idx}"
            ).strip()
            eid = str(raw_ent.get("id") or _slugify_name(ent_name))
            lbl = str(raw_ent.get("label") or raw_ent.get("type") or default_label)
            entities_by_name.setdefault(
                ent_name,
                {
                    "id": eid,
                    "name": ent_name,
                    "label": lbl,
                    "description": raw_ent.get("description"),
                },
            )

    raw_rels = payload.get("relations")
    if raw_rels is None:
        raw_rels = payload.get("edges") or ()

    triples, total_entries, parse_failures = _normalize_triple_records(
        raw_rels,
        entities_by_name,
        default_label=default_label,
        subj_keys=("subject", "head", "source"),
        pred_keys=("predicate", "relation", "label"),
        obj_keys=("object", "tail", "target"),
    )

    normalized: dict[str, Any] = {
        "entities": list(entities_by_name.values()),
        "global_triples": triples,
    }
    if "run_id" in payload:
        normalized["run_id"] = payload["run_id"]
    return normalized, total_entries, parse_failures


def normalize_gt2kg_prediction(
    payload: Mapping[str, Any],
    *,
    schema: SchemaConfig | None = None,
) -> tuple[dict[str, Any], int, int]:
    """Normalize a GT2KG / Text2KGBench JSON prediction into canonical snapshot dict.

    Supports ``predictions`` or ``triples`` containing mappings with
    ``sub``/``subject``, ``rel``/``predicate``, ``obj``/``object`` (or 3-tuples).

    Parameters
    ----------
    payload : Mapping of str to Any
        Raw GT2KG prediction JSON mapping.
    schema : SchemaConfig or None, optional
        Schema supplying default node label; defaults to ``DEFAULT_SCHEMA``.

    Returns
    -------
    tuple of (dict of str to Any, int, int)
        ``(normalized_payload, total_triple_records, parse_failure_records)``.
    """
    active_schema = schema or DEFAULT_SCHEMA
    default_label = (
        active_schema.node_types[0] if active_schema.node_types else "Concept"
    )

    entities_by_name: dict[str, dict[str, Any]] = {}
    raw_items = payload.get("predictions")
    if raw_items is None:
        raw_items = payload.get("triples") or ()

    triples, total_entries, parse_failures = _normalize_triple_records(
        raw_items,
        entities_by_name,
        default_label=default_label,
        subj_keys=("sub", "subject", "subject_id"),
        pred_keys=("rel", "predicate", "relation"),
        obj_keys=("obj", "object", "object_id"),
    )

    normalized: dict[str, Any] = {
        "entities": list(entities_by_name.values()),
        "global_triples": triples,
    }
    if "run_id" in payload:
        normalized["run_id"] = payload["run_id"]
    return normalized, total_entries, parse_failures


def _detect_external_format(
    data: Mapping[str, Any],
) -> Literal["episteme", "kggen", "gt2kg", "jsonld"]:
    """Auto-detect external baseline prediction serialization format."""
    if "@graph" in data:
        return "jsonld"
    if "predictions" in data:
        return "gt2kg"
    if "triples" in data:
        sample = next(iter(data.get("triples") or ()), None)
        if isinstance(sample, Mapping) and ("sub" in sample or "rel" in sample):
            return "gt2kg"
        if isinstance(sample, (list, tuple)):
            return "gt2kg"
    if "relations" in data or "edges" in data:
        rel_items = data.get("relations") or data.get("edges") or ()
        sample_rel = next(iter(rel_items), None)
        if isinstance(sample_rel, (list, tuple)) or (
            isinstance(sample_rel, Mapping)
            and ("head" in sample_rel or "subject" in sample_rel)
        ):
            return "kggen"
        if isinstance(data.get("entities"), list) and any(
            isinstance(x, str) for x in data["entities"]
        ):
            return "kggen"
    return "episteme"


def ingest_external_baseline(
    source: str | Path | Mapping[str, Any],
    *,
    loader: RunSnapshotLoader | None = None,
    format: Literal["auto", "episteme", "kggen", "gt2kg", "jsonld"] = "auto",
    baseline_name: str = "external_baseline",
    schema: SchemaConfig | None = None,
    run_id: str | None = None,
    provenance_hashes: Mapping[str, str] | None = None,
) -> BaselineExecutionResult:
    """Ingest an external published KG baseline (e.g., KGGen or GT2KG).

    Parameters
    ----------
    source : str or Path or Mapping of str to Any
        Path to external JSON/JSON-LD file or already-parsed mapping.
    loader : RunSnapshotLoader or None, optional
        Optional port-injected loader; when provided, delegates to
        ``loader.load_from_external_prediction(...)``.
    format : {"auto", "episteme", "kggen", "gt2kg", "jsonld"}, default "auto"
        Input serialization schema format.
    baseline_name : str, default "external_baseline"
        Identifier for the external baseline (e.g., ``"KGGen"``, ``"GT2KG"``).
    schema : SchemaConfig or None, optional
        Schema governing L2/L3 semantics; defaults to ``DEFAULT_SCHEMA``.
    run_id : str or None, optional
        Optional explicit run ID override.
    provenance_hashes : Mapping of str to str or None, optional
        Optional manifest hashes forwarded to ``load_from_external_prediction``.

    Returns
    -------
    BaselineExecutionResult
        Hydrated external baseline result with ``tier="external"``.
    """
    t0 = time.perf_counter()
    active_schema = schema or DEFAULT_SCHEMA
    raw_data, default_run_id = _read_external_mapping(source)
    detected_format = _detect_external_format(raw_data) if format == "auto" else format

    total_units = 0
    parse_failures = 0
    if detected_format == "kggen":
        normalized, total_units, parse_failures = normalize_kggen_prediction(
            raw_data, schema=active_schema
        )
    elif detected_format == "gt2kg":
        normalized, total_units, parse_failures = normalize_gt2kg_prediction(
            raw_data, schema=active_schema
        )
    else:
        normalized = raw_data

    resolved_run_id = str(run_id or normalized.get("run_id") or default_run_id)
    if loader is not None:
        snapshot = loader.load_from_external_prediction(
            normalized,
            schema=active_schema,
            run_id=resolved_run_id,
            provenance_hashes=provenance_hashes,
        )
    else:
        snapshot = load_external_prediction(
            normalized,
            schema=active_schema,
            run_id=resolved_run_id,
            provenance_hashes=provenance_hashes,
        )

    n_entities = len(snapshot.knowledge_graph.entities())
    n_triples = len(snapshot.knowledge_graph.triples("all"))
    n_atoms = len(snapshot.argument_graph.atoms())
    is_empty = (n_entities + n_triples + n_atoms) == 0
    effective_total = max(total_units, 1)
    empty_units = 1 if is_empty else 0
    empty_rate = 1.0 if is_empty else 0.0
    parse_fail_rate = (
        float(parse_failures) / float(total_units) if total_units > 0 else 0.0
    )

    elapsed = time.perf_counter() - t0
    fp = stable_fingerprint(
        {
            "baseline_name": baseline_name,
            "format": detected_format,
            "run_id": resolved_run_id,
            "kg_fp": snapshot.knowledge_graph.content_fingerprint(),
            "arg_fp": snapshot.argument_graph.content_fingerprint(),
        }
    )
    usage = RunUsageSummary(stage_latencies_seconds={baseline_name: round(elapsed, 6)})
    return BaselineExecutionResult(
        run_id=resolved_run_id,
        baseline_name=baseline_name,
        baseline_fingerprint=fp,
        tier="external",
        snapshot=snapshot,
        usage_summary=usage,
        cost_profile=snapshot.cost_profile,
        empty_prediction_rate=empty_rate,
        schema_parse_failure_rate=parse_fail_rate,
        total_units=effective_total,
        empty_units=empty_units,
        parse_failure_units=parse_failures,
        metadata={"detected_format": detected_format},
    )


__all__ = [
    "ingest_external_baseline",
    "normalize_gt2kg_prediction",
    "normalize_kggen_prediction",
]
