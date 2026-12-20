"""External published baseline prediction ingestion (KG and Argument Graph).

Supports single-snapshot and per-document bundle ingestion for:
- KG formats: Episteme canonical JSON, JSON-LD (``@graph``), KGGen, GT2KG/Text2KGBench
- Argument Graph formats: BRAT (``.txt``/``.ann``), GraPat XML (``<arggraph>``),
  and JSONL components/relations (``arg_jsonl`` / ``jsonl``)

Hydrates external published system outputs strictly through
:meth:`RunSnapshotLoader.load_from_external_prediction` (or
:func:`load_external_prediction`) so published systems are scored with identical
bipartite alignment and metric calculators without ``episteme-pipeline``.
"""

from __future__ import annotations

import json
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from episteme_contracts.argument_benchmark_formats import (
    grapat_edges,
    normalize_abstrct_relation,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.runs import RunUsageSummary
from episteme_contracts.schema import DEFAULT_SCHEMA, IntensionalMode, SchemaConfig

from episteme_eval.baselines.base import BaselineExecutionResult
from episteme_eval.hydration.loader import RunSnapshotLoader, load_external_prediction
from episteme_eval.hydration.readers import SnapshotHydrationError

ExternalPredictionFormat = Literal[
    "auto",
    "episteme",
    "kggen",
    "gt2kg",
    "jsonld",
    "brat",
    "grapat",
    "arg_jsonl",
    "jsonl",
]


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


def _normalize_arg_relation_label(
    raw_label: str,
    schema: SchemaConfig,
) -> str:
    """Normalize an external argument relation label against ``schema``."""
    cleaned = raw_label.strip()
    if not cleaned:
        return "SUPPORTS_ARG"
    if cleaned in schema.argument_relation_types:
        return cleaned
    upper = cleaned.upper().replace("-", "_").replace(" ", "_")
    if upper in schema.argument_relation_types:
        return upper
    lower = cleaned.lower()
    if "undercut" in lower or lower == "und":
        return "UNDERCUTS"
    if "rebut" in lower or lower == "reb" or "attack" in lower:
        return "ATTACKS"
    if "support" in lower or lower in {"sup", "exa", "add"}:
        return "SUPPORTS_ARG"
    return normalize_abstrct_relation(cleaned)


def _infer_grapat_lang(path: Path, default_lang: str = "en") -> str | None:
    """Infer optional ISO language tag (``de``/``en``) from a GraPat XML path."""
    parts_lower = {p.lower() for p in path.parts}
    if "de" in parts_lower or "_de" in path.stem.lower():
        return "de"
    if "en" in parts_lower or "_en" in path.stem.lower():
        return "en"
    return default_lang if default_lang else None


def _build_doc_and_chunk_dicts(
    *,
    doc_id: str,
    text: str,
    dataset_format: str,
    source_path: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    """Build canonical ``L1Document`` and ``L1Chunk`` payload dictionaries."""
    chunk_id = f"{doc_id}::chunk_0"
    docs = [
        {
            "id": doc_id,
            "title": doc_id,
            "source_path": source_path,
            "chapter_count": 1,
            "chunk_count": 1 if text else 0,
            "metadata": {"external_format": dataset_format},
        }
    ]
    chunks: list[dict[str, Any]] = []
    if text:
        chunks.append(
            {
                "id": chunk_id,
                "text": text,
                "source_doc_id": doc_id,
                "sequence_index": 0,
                "token_count": len(text.split()),
                "text_anchor": {
                    "source_doc_id": doc_id,
                    "char_start": 0,
                    "char_end": len(text),
                    "verbatim_quote": text,
                },
            }
        )
    return docs, chunks, chunk_id


def _resolve_external_arg_relations(
    raw_relations: Sequence[dict[str, Any]],
    *,
    doc_id: str,
    atom_id_map: Mapping[str, str],
    schema: SchemaConfig,
    default_scope: Literal["local", "global"] = "local",
) -> tuple[list[dict[str, Any]], int]:
    """Resolve external argument relations deterministically via fixed-point iteration.

    Returns ``(resolved_relation_dicts, unresolved_failure_count)``.
    """
    pending: list[tuple[int, dict[str, Any]]] = list(enumerate(raw_relations))
    resolved: list[dict[str, Any]] = []
    rel_id_map: dict[str, str] = {}

    while pending:
        progressed = False
        next_pending: list[tuple[int, dict[str, Any]]] = []
        pending_ids = {
            str(item["id"]).strip()
            for _, item in pending
            if item.get("id") and str(item["id"]).strip()
        }
        for r_idx, item in pending:
            raw_premises = item.get("premise_ids") or ()
            if not raw_premises and item.get("source_id"):
                raw_premises = (item["source_id"],)
            mapped_premises: list[str] = []
            seen_p: set[str] = set()
            for raw_pid in raw_premises:
                pid_str = str(raw_pid).strip()
                if not pid_str or pid_str in seen_p:
                    continue
                seen_p.add(pid_str)
                mapped_pid = atom_id_map.get(pid_str, pid_str)
                mapped_premises.append(mapped_pid)
            if not mapped_premises:
                continue

            raw_und = item.get("undercuts_relation_id")
            raw_und_str = (
                str(raw_und).strip()
                if raw_und is not None and str(raw_und).strip()
                else None
            )
            undercuts_rel_id: str | None = None
            if raw_und_str is not None:
                if raw_und_str in rel_id_map:
                    undercuts_rel_id = rel_id_map[raw_und_str]
                elif raw_und_str in pending_ids:
                    next_pending.append((r_idx, item))
                    continue
                else:
                    next_pending.append((r_idx, item))
                    continue

            raw_tgt = str(item.get("target_id") or "").strip()
            if raw_tgt in atom_id_map:
                target_id = atom_id_map[raw_tgt]
            elif raw_tgt in rel_id_map:
                target_id = rel_id_map[raw_tgt]
                if undercuts_rel_id is None:
                    undercuts_rel_id = target_id
            elif undercuts_rel_id is not None and not raw_tgt:
                target_id = undercuts_rel_id
            elif raw_tgt in pending_ids:
                next_pending.append((r_idx, item))
                continue
            elif raw_tgt:
                target_id = raw_tgt
            else:
                continue

            local_id = (
                str(item["id"]).strip()
                if item.get("id") and str(item["id"]).strip()
                else None
            )
            canonical_rel_id = (
                local_id
                if (local_id is not None and local_id.startswith(f"{doc_id}::"))
                else f"{doc_id}::{local_id or f'rel_{r_idx}'}"
            )
            rel_label = _normalize_arg_relation_label(
                str(item.get("relation_type") or "SUPPORTS_ARG"), schema
            )
            raw_scope = str(item.get("scope") or default_scope).strip().lower()
            scope: Literal["local", "global"] = (
                "global" if raw_scope == "global" else "local"
            )
            conf = float(item.get("confidence", 1.0))
            premise_list = (
                mapped_premises
                if len(mapped_premises) > 1 or bool(item.get("premise_ids"))
                else []
            )
            resolved.append(
                {
                    "id": canonical_rel_id,
                    "source_id": mapped_premises[0],
                    "target_id": target_id,
                    "premise_ids": premise_list,
                    "undercuts_relation_id": undercuts_rel_id,
                    "relation_type": rel_label,
                    "confidence": conf,
                    "scope": scope,
                }
            )
            if local_id is not None:
                rel_id_map[local_id] = canonical_rel_id
            progressed = True

        if not progressed:
            break
        pending = next_pending

    return resolved, len(pending)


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


def normalize_brat_prediction(
    ann_text: str,
    *,
    text: str | None = None,
    doc_id: str = "doc",
    schema: SchemaConfig | None = None,
) -> tuple[dict[str, Any], int, int]:
    """Normalize a BRAT ``.ann`` (plus optional ``.txt``) Argument Graph prediction.

    Supports span annotations (``T<n>`` including discontinuous ``;`` spans),
    first- and second-order relation annotations (``R<n>`` targeting ``T<m>`` or
    ``R<m>``), and optional ``A<n>`` scoping attributes (``IntensionalMode``,
    ``AttributedTo``).

    Parameters
    ----------
    ann_text : str
        Contents of a BRAT ``.ann`` file.
    text : str or None, optional
        Optional paired ``.txt`` document text used to populate ``L1Chunk`` and
        exact ``TextAnchor.verbatim_quote`` fields.
    doc_id : str, default "doc"
        Document identifier used to scope generated atom and relation IDs.
    schema : SchemaConfig or None, optional
        Schema governing argument relation labels; defaults to ``DEFAULT_SCHEMA``.

    Returns
    -------
    tuple of (dict of str to Any, int, int)
        ``(normalized_payload, total_annotation_records, parse_failure_records)``.
    """
    active_schema = schema or DEFAULT_SCHEMA
    full_text = text or ""
    docs, chunks, chunk_id = _build_doc_and_chunk_dicts(
        doc_id=doc_id, text=full_text, dataset_format="brat"
    )

    atoms_by_brat: dict[str, dict[str, Any]] = {}
    atom_id_map: dict[str, str] = {}
    raw_rels: list[dict[str, Any]] = []
    raw_attrs: list[tuple[str, str, str | None]] = []
    total_records = 0
    parse_failures = 0

    for raw_line in ann_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        total_records += 1
        parts = line.split("\t")
        if len(parts) < 2:
            parse_failures += 1
            continue
        ann_id = parts[0].strip()
        meta = parts[1].strip()
        if ann_id.startswith("T"):
            tokens = meta.split()
            if len(tokens) < 3:
                parse_failures += 1
                continue
            comp_type = tokens[0]
            raw_segments = " ".join(tokens[1:]).split(";")
            starts: list[int] = []
            ends: list[int] = []
            bad_span = False
            for seg in raw_segments:
                span_tokens = seg.split()
                if len(span_tokens) < 2:
                    bad_span = True
                    break
                try:
                    starts.append(int(span_tokens[0]))
                    ends.append(int(span_tokens[1]))
                except ValueError:
                    bad_span = True
                    break
            if bad_span or not starts or not ends:
                parse_failures += 1
                continue
            c_start = min(starts)
            c_end = max(ends)
            quote = (
                parts[2]
                if len(parts) > 2
                else (
                    full_text[c_start:c_end]
                    if 0 <= c_start < c_end <= len(full_text)
                    else ""
                )
            )
            verbatim = (
                full_text[c_start:c_end]
                if full_text and 0 <= c_start < c_end <= len(full_text)
                else quote
            )
            atom_id = f"{doc_id}::{ann_id}"
            atom_id_map[ann_id] = atom_id
            atoms_by_brat[ann_id] = {
                "id": atom_id,
                "text": quote or atom_id,
                "component_type": comp_type,
                "source_chunk_id": chunk_id,
                "confidence": 1.0,
                "intensional_mode": "asserted",
                "attributed_to": None,
                "text_anchor": {
                    "source_doc_id": doc_id,
                    "char_start": c_start,
                    "char_end": c_end,
                    "verbatim_quote": verbatim or quote,
                },
            }
        elif ann_id.startswith("R"):
            tokens = meta.split()
            if len(tokens) < 3:
                parse_failures += 1
                continue
            rel_raw = tokens[0]
            arg1 = tokens[1].split(":", 1)[-1]
            arg2 = tokens[2].split(":", 1)[-1]
            if not arg1 or not arg2:
                parse_failures += 1
                continue
            raw_rels.append(
                {
                    "id": ann_id,
                    "source_id": arg1,
                    "target_id": arg2,
                    "relation_type": rel_raw,
                    "confidence": 1.0,
                    "scope": "local",
                }
            )
        elif ann_id.startswith("A"):
            tokens = meta.split()
            if len(tokens) < 2:
                parse_failures += 1
                continue
            attr_name = tokens[0]
            target_id = tokens[1]
            attr_val = " ".join(tokens[2:]).strip() if len(tokens) > 2 else None
            raw_attrs.append((attr_name, target_id, attr_val))

    for attr_name, target_id, attr_val in raw_attrs:
        atom = atoms_by_brat.get(target_id)
        if atom is None:
            continue
        key = attr_name.lower()
        if key in {"intensionalmode", "intensional_mode"} and attr_val:
            atom["intensional_mode"] = IntensionalMode.normalize_literal(attr_val)
        elif key in {"attributedto", "attributed_to"} and attr_val:
            atom["attributed_to"] = attr_val

    relations, unresolved = _resolve_external_arg_relations(
        raw_rels,
        doc_id=doc_id,
        atom_id_map=atom_id_map,
        schema=active_schema,
        default_scope="local",
    )
    parse_failures += unresolved

    normalized: dict[str, Any] = {
        "documents": docs,
        "chunks": chunks,
        "atoms": list(atoms_by_brat.values()),
        "relations": relations,
    }
    return normalized, total_records, parse_failures


def normalize_grapat_prediction(
    xml_content: str,
    *,
    doc_id: str | None = None,
    schema: SchemaConfig | None = None,
) -> tuple[dict[str, Any], int, int]:
    """Normalize a GraPat ``<arggraph>`` XML prediction into canonical snapshot dict.

    Maps ``seg`` EDU attachments to ``TextAnchor`` offsets, ``opp`` ADUs to
    ``intensional_mode="attributed"`` / ``attributed_to="opponent"``, ``add``
    edges to conjunctive ``premise_ids`` hyperedges, ``sup``/``exa`` to
    ``SUPPORTS_ARG``, ``reb`` to ``ATTACKS``, and ``und`` to ``UNDERCUTS`` with
    deterministic fixed-point ``undercuts_relation_id`` resolution.

    Parameters
    ----------
    xml_content : str
        UTF-8 GraPat XML document string.
    doc_id : str or None, optional
        Optional document ID override; defaults to the XML root ``id`` attribute.
    schema : SchemaConfig or None, optional
        Schema governing argument relation labels; defaults to ``DEFAULT_SCHEMA``.

    Returns
    -------
    tuple of (dict of str to Any, int, int)
        ``(normalized_payload, total_records, parse_failure_records)``.
    """
    active_schema = schema or DEFAULT_SCHEMA
    try:
        root = ET.fromstring(xml_content)
    except ET.ParseError:
        return {"atoms": [], "relations": []}, 1, 1

    resolved_doc_id = str(doc_id or root.attrib.get("id") or "grapat_doc")
    edus: list[tuple[str, str]] = []
    for edu_el in root.findall("edu"):
        edu_id = str(edu_el.attrib.get("id") or "").strip()
        edu_text = " ".join((edu_el.text or "").split())
        if edu_id:
            edus.append((edu_id, edu_text))

    parts: list[str] = []
    edu_spans: dict[str, tuple[int, int, str]] = {}
    cursor = 0
    for idx, (edu_id, edu_text) in enumerate(edus):
        if idx > 0:
            parts.append(" ")
            cursor += 1
        start = cursor
        parts.append(edu_text)
        cursor += len(edu_text)
        edu_spans[edu_id] = (start, cursor, edu_text)
    full_text = "".join(parts)
    docs, chunks, chunk_id = _build_doc_and_chunk_dicts(
        doc_id=resolved_doc_id, text=full_text, dataset_format="grapat"
    )

    adu_meta: dict[str, str] = {}
    for adu_el in root.findall("adu"):
        adu_id = str(adu_el.attrib.get("id") or "").strip()
        adu_type = str(adu_el.attrib.get("type") or "pro").strip().lower()
        if adu_id:
            adu_meta[adu_id] = adu_type

    edges_raw = grapat_edges(edge.attrib for edge in root.findall("edge"))
    edus_for_adu: dict[str, list[str]] = defaultdict(list)
    non_seg_edges: list[dict[str, str]] = []
    for edge in edges_raw:
        if edge["type"] == "seg":
            edus_for_adu[edge["trg"]].append(edge["src"])
        else:
            non_seg_edges.append(edge)

    adu_outgoing = {edge["src"] for edge in non_seg_edges if edge["src"] in adu_meta}
    atoms: list[dict[str, Any]] = []
    atom_id_map: dict[str, str] = {}
    for adu_id, adu_role in sorted(adu_meta.items()):
        linked_edus = edus_for_adu.get(adu_id, [])
        if linked_edus:
            spans = [edu_spans[eid] for eid in linked_edus if eid in edu_spans]
            c_start = min(sp[0] for sp in spans) if spans else 0
            c_end = max(sp[1] for sp in spans) if spans else 0
            text = " ".join(sp[2] for sp in spans)
        else:
            c_start = 0
            c_end = 0
            text = adu_id

        if adu_role == "opp":
            comp_type = "Opponent"
            mode = "attributed"
            attributed_to: str | None = "opponent"
        elif adu_id not in adu_outgoing:
            comp_type = "Claim"
            mode = "asserted"
            attributed_to = None
        else:
            comp_type = "Proponent"
            mode = "asserted"
            attributed_to = None

        atom_id = f"{resolved_doc_id}::{adu_id}"
        atom_id_map[adu_id] = atom_id
        atoms.append(
            {
                "id": atom_id,
                "text": text or atom_id,
                "component_type": comp_type,
                "source_chunk_id": chunk_id,
                "confidence": 1.0,
                "intensional_mode": mode,
                "attributed_to": attributed_to,
                "text_anchor": {
                    "source_doc_id": resolved_doc_id,
                    "char_start": c_start,
                    "char_end": c_end,
                    "verbatim_quote": (
                        full_text[c_start:c_end] if c_end > c_start else text
                    ),
                },
            }
        )

    edge_by_id = {edge["id"]: edge for edge in non_seg_edges if edge["id"]}
    added_premises_by_edge: dict[str, list[str]] = defaultdict(list)
    for edge in non_seg_edges:
        if (
            edge["type"] == "add"
            and edge["trg"] in edge_by_id
            and edge["src"] in atom_id_map
        ):
            added_premises_by_edge[edge["trg"]].append(edge["src"])

    raw_rels: list[dict[str, Any]] = []
    for edge in non_seg_edges:
        etype = edge["type"]
        if etype == "add":
            continue
        is_second_order = etype == "und" or edge["trg"] in edge_by_id
        extras = added_premises_by_edge.get(edge["id"], [])
        premise_list = list(dict.fromkeys([edge["src"], *extras]))
        rel_entry: dict[str, Any] = {
            "id": edge["id"] or None,
            "source_id": edge["src"],
            "target_id": edge["trg"],
            "premise_ids": premise_list,
            "relation_type": etype,
            "confidence": 1.0,
            "scope": "local",
        }
        if is_second_order and edge["trg"] in edge_by_id:
            rel_entry["undercuts_relation_id"] = edge["trg"]
        raw_rels.append(rel_entry)

    relations, unresolved = _resolve_external_arg_relations(
        raw_rels,
        doc_id=resolved_doc_id,
        atom_id_map=atom_id_map,
        schema=active_schema,
        default_scope="local",
    )
    total_records = len(adu_meta) + len(non_seg_edges)
    return (
        {
            "documents": docs,
            "chunks": chunks,
            "atoms": atoms,
            "relations": relations,
        },
        total_records,
        unresolved,
    )


def normalize_argument_jsonl_prediction(
    payload: Mapping[str, Any] | str,
    *,
    doc_id: str | None = None,
    schema: SchemaConfig | None = None,
) -> tuple[dict[str, Any], int, int]:
    """Normalize a JSONL Argument Graph record (components/adus/atoms + relations).

    Parameters
    ----------
    payload : Mapping of str to Any or str
        Parsed JSON object or single JSONL line string.
    doc_id : str or None, optional
        Optional document ID override.
    schema : SchemaConfig or None, optional
        Schema governing argument relation labels; defaults to ``DEFAULT_SCHEMA``.

    Returns
    -------
    tuple of (dict of str to Any, int, int)
        ``(normalized_payload, total_records, parse_failure_records)``.
    """
    active_schema = schema or DEFAULT_SCHEMA
    if isinstance(payload, str):
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError:
            return {"atoms": [], "relations": []}, 1, 1
        if not isinstance(parsed, Mapping):
            return {"atoms": [], "relations": []}, 1, 1
        row: Mapping[str, Any] = parsed
    else:
        row = payload

    resolved_doc_id = str(
        doc_id or row.get("doc_id") or row.get("id") or "arg_jsonl_doc"
    )
    full_text = str(row.get("text") or "")
    docs, chunks, chunk_id = _build_doc_and_chunk_dicts(
        doc_id=resolved_doc_id, text=full_text, dataset_format="arg_jsonl"
    )

    raw_components = (
        row.get("components")
        if row.get("components") is not None
        else (
            row.get("adus") if row.get("adus") is not None else (row.get("atoms") or ())
        )
    )
    raw_relations = (
        row.get("relations")
        if row.get("relations") is not None
        else (row.get("edges") or ())
    )

    atoms: list[dict[str, Any]] = []
    atom_id_map: dict[str, str] = {}
    total_records = 0
    parse_failures = 0

    for idx, comp in enumerate(raw_components):
        total_records += 1
        if not isinstance(comp, Mapping):
            parse_failures += 1
            continue
        local_id = str(comp.get("id") or f"c_{idx}").strip()
        scoped_id = (
            local_id
            if local_id.startswith(f"{resolved_doc_id}::")
            else f"{resolved_doc_id}::{local_id}"
        )
        atom_id_map[local_id] = scoped_id
        text = str(_first_mapping_value(comp, ("text", "span", "quote")) or local_id)
        comp_type = str(
            _first_mapping_value(comp, ("component_type", "type", "label"))
            or (
                active_schema.component_types[0]
                if active_schema.component_types
                else "Claim"
            )
        )
        mode = IntensionalMode.normalize_literal(comp.get("intensional_mode"))
        attributed_to_raw = comp.get("attributed_to")
        attributed_to = (
            str(attributed_to_raw).strip()
            if attributed_to_raw is not None and str(attributed_to_raw).strip()
            else None
        )
        atom_dict: dict[str, Any] = {
            "id": scoped_id,
            "text": text,
            "component_type": comp_type,
            "source_chunk_id": str(comp.get("source_chunk_id") or chunk_id),
            "confidence": float(comp.get("confidence", 1.0)),
            "intensional_mode": mode,
            "attributed_to": attributed_to,
            "entity_ids": [str(eid) for eid in (comp.get("entity_ids") or ())],
        }
        c_start = _first_mapping_value(comp, ("char_start", "start"))
        c_end = _first_mapping_value(comp, ("char_end", "end"))
        if isinstance(comp.get("text_anchor"), Mapping):
            atom_dict["text_anchor"] = dict(comp["text_anchor"])
        elif c_start is not None and c_end is not None:
            start_i = int(c_start)
            end_i = int(c_end)
            verbatim = (
                full_text[start_i:end_i]
                if full_text and 0 <= start_i < end_i <= len(full_text)
                else text
            )
            atom_dict["text_anchor"] = {
                "source_doc_id": resolved_doc_id,
                "char_start": start_i,
                "char_end": end_i,
                "verbatim_quote": verbatim,
            }
        atoms.append(atom_dict)

    prepared_rels: list[dict[str, Any]] = []
    for rel in raw_relations:
        total_records += 1
        if not isinstance(rel, Mapping):
            parse_failures += 1
            continue
        raw_premises = _first_mapping_value(rel, ("premise_ids", "premises"))
        premise_list = (
            [str(p) for p in raw_premises]
            if isinstance(raw_premises, (list, tuple))
            else []
        )
        src_val = _first_mapping_value(rel, ("source_id", "source", "src", "from"))
        tgt_val = _first_mapping_value(rel, ("target_id", "target", "trg", "to"))
        und_val = _first_mapping_value(rel, ("undercuts_relation_id", "undercuts"))
        rel_type_val = _first_mapping_value(
            rel, ("relation_type", "relation", "type", "label")
        )
        if (not src_val and not premise_list) or (not tgt_val and not und_val):
            parse_failures += 1
            continue
        prepared_rels.append(
            {
                "id": rel.get("id"),
                "source_id": str(src_val) if src_val is not None else "",
                "target_id": str(tgt_val) if tgt_val is not None else "",
                "premise_ids": premise_list,
                "undercuts_relation_id": (
                    str(und_val) if und_val is not None else None
                ),
                "relation_type": str(rel_type_val or "SUPPORTS_ARG"),
                "confidence": float(rel.get("confidence", 1.0)),
                "scope": str(rel.get("scope") or "local"),
            }
        )

    relations, unresolved = _resolve_external_arg_relations(
        prepared_rels,
        doc_id=resolved_doc_id,
        atom_id_map=atom_id_map,
        schema=active_schema,
        default_scope="local",
    )
    parse_failures += unresolved

    normalized: dict[str, Any] = {
        "documents": docs,
        "chunks": chunks,
        "atoms": atoms,
        "relations": relations,
    }
    if "run_id" in row:
        normalized["run_id"] = row["run_id"]
    return normalized, total_records, parse_failures


def _detect_external_format(
    data: Mapping[str, Any],
) -> Literal["episteme", "kggen", "gt2kg", "jsonld", "brat", "grapat", "arg_jsonl"]:
    """Auto-detect external baseline prediction serialization format."""
    if "@graph" in data:
        return "jsonld"
    if isinstance(data.get("ann"), str):
        return "brat"
    if isinstance(data.get("xml"), str):
        return "grapat"
    if "components" in data or "adus" in data:
        return "arg_jsonl"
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
    format: ExternalPredictionFormat = "auto",
    baseline_name: str = "external_baseline",
    schema: SchemaConfig | None = None,
    run_id: str | None = None,
    provenance_hashes: Mapping[str, str] | None = None,
    doc_id: str | None = None,
) -> BaselineExecutionResult:
    """Ingest an external published KG or Argument Graph baseline prediction.

    Parameters
    ----------
    source : str or Path or Mapping of str to Any
        Path to external JSON, JSON-LD, JSONL, BRAT ``.ann``, or GraPat
        ``.xml`` file, or an already-parsed mapping.
    loader : RunSnapshotLoader or None, optional
        Optional port-injected loader; when provided, delegates to
        ``loader.load_from_external_prediction(...)``.
    format : ExternalPredictionFormat, default "auto"
        Input serialization schema format.
    baseline_name : str, default "external_baseline"
        Identifier for the external baseline (e.g., ``"KGGen"``, ``"GT2KG"``).
    schema : SchemaConfig or None, optional
        Schema governing L2/L3 semantics; defaults to ``DEFAULT_SCHEMA``.
    run_id : str or None, optional
        Optional explicit run ID override.
    provenance_hashes : Mapping of str to str or None, optional
        Optional manifest hashes forwarded to ``load_from_external_prediction``.
    doc_id : str or None, optional
        Optional document ID override forwarded to Argument Graph normalizers.

    Returns
    -------
    BaselineExecutionResult
        Hydrated external baseline result with ``tier="external"``.
    """
    t0 = time.perf_counter()
    active_schema = schema or DEFAULT_SCHEMA
    raw_data: dict[str, Any]
    default_run_id: str
    detected_format: str
    total_units = 0
    parse_failures = 0

    if isinstance(source, (str, Path)):
        path = Path(source)
        if not path.exists():
            raise SnapshotHydrationError(
                f"External prediction file not found: '{path}'"
            )
        suffix = path.suffix.lower()
        effective_fmt = format
        if effective_fmt == "auto":
            if suffix == ".ann":
                effective_fmt = "brat"
            elif suffix == ".xml":
                effective_fmt = "grapat"
            elif suffix == ".jsonl":
                effective_fmt = "arg_jsonl"

        if effective_fmt == "brat":
            ann_text = path.read_text(encoding="utf-8")
            txt_path = path.with_suffix(".txt")
            doc_text = (
                txt_path.read_text(encoding="utf-8") if txt_path.is_file() else None
            )
            resolved_doc = doc_id or path.stem
            normalized, total_units, parse_failures = normalize_brat_prediction(
                ann_text, text=doc_text, doc_id=resolved_doc, schema=active_schema
            )
            detected_format = "brat"
            default_run_id = f"external::{resolved_doc}"
        elif effective_fmt == "grapat":
            xml_text = path.read_text(encoding="utf-8")
            resolved_doc = doc_id
            if resolved_doc is None:
                lang = _infer_grapat_lang(path, default_lang="")
                root_id = path.stem
                try:
                    root_id = str(ET.fromstring(xml_text).attrib.get("id") or path.stem)
                except ET.ParseError:
                    root_id = path.stem
                resolved_doc = f"{lang}::{root_id}" if lang else root_id
            normalized, total_units, parse_failures = normalize_grapat_prediction(
                xml_text, doc_id=resolved_doc, schema=active_schema
            )
            detected_format = "grapat"
            default_run_id = f"external::{resolved_doc}"
        elif effective_fmt in {"arg_jsonl", "jsonl"} and suffix == ".jsonl":
            first_line = next(
                (
                    ln.strip()
                    for ln in path.read_text(encoding="utf-8").splitlines()
                    if ln.strip()
                ),
                "{}",
            )
            normalized, total_units, parse_failures = (
                normalize_argument_jsonl_prediction(
                    first_line, doc_id=doc_id or path.stem, schema=active_schema
                )
            )
            detected_format = "arg_jsonl"
            default_run_id = f"external::{doc_id or path.stem}"
        else:
            raw_data, default_run_id = _read_external_mapping(path)
            detected_format = (
                _detect_external_format(raw_data)
                if effective_fmt == "auto"
                else effective_fmt
            )
            normalized, total_units, parse_failures = _normalize_mapping_by_format(
                raw_data,
                detected_format=detected_format,
                schema=active_schema,
                doc_id=doc_id or path.stem,
            )
    else:
        raw_data, default_run_id = _read_external_mapping(source)
        detected_format = (
            _detect_external_format(raw_data) if format == "auto" else format
        )
        normalized, total_units, parse_failures = _normalize_mapping_by_format(
            raw_data,
            detected_format=detected_format,
            schema=active_schema,
            doc_id=doc_id,
        )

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


def _normalize_mapping_by_format(
    raw_data: Mapping[str, Any],
    *,
    detected_format: str,
    schema: SchemaConfig,
    doc_id: str | None = None,
) -> tuple[dict[str, Any], int, int]:
    """Dispatch an in-memory prediction mapping to its format normalizer."""
    if detected_format == "kggen":
        return normalize_kggen_prediction(raw_data, schema=schema)
    if detected_format == "gt2kg":
        return normalize_gt2kg_prediction(raw_data, schema=schema)
    if detected_format == "brat":
        ann_content = str(raw_data.get("ann") or "")
        doc_text = raw_data.get("text")
        resolved_doc = str(doc_id or raw_data.get("doc_id") or "doc")
        return normalize_brat_prediction(
            ann_content,
            text=str(doc_text) if doc_text is not None else None,
            doc_id=resolved_doc,
            schema=schema,
        )
    if detected_format == "grapat":
        xml_content = str(raw_data.get("xml") or "")
        resolved_doc = doc_id or (
            str(raw_data["doc_id"]) if raw_data.get("doc_id") else None
        )
        return normalize_grapat_prediction(
            xml_content,
            doc_id=resolved_doc,
            schema=schema,
        )
    if detected_format in {"arg_jsonl", "jsonl"}:
        return normalize_argument_jsonl_prediction(
            raw_data,
            doc_id=doc_id,
            schema=schema,
        )
    return dict(raw_data), 0, 0


def ingest_external_baseline_bundle(
    source: str | Path | Mapping[str, Any],
    *,
    loader: RunSnapshotLoader | None = None,
    format: ExternalPredictionFormat = "auto",
    baseline_name: str = "external_baseline",
    schema: SchemaConfig | None = None,
    provenance_hashes: Mapping[str, str] | None = None,
    doc_id_resolver: Callable[[Path], str] | None = None,
) -> dict[str, BaselineExecutionResult]:
    """Ingest a per-document keyed bundle of external KG or Argument Graph predictions.

    Supports:
    - In-memory ``{doc_id: payload}`` mapping (or wrapped ``{"documents": {...}}`` /
      ``{"predictions_by_doc_id": {...}}``).
    - JSON bundle file mapping ``doc_id -> payload`` (or a JSON list of records
      containing ``doc_id``/``id``).
    - JSONL file where each line is a per-document KG or Argument Graph record
      carrying ``doc_id``/``id``.
    - Directory containing per-document BRAT ``.ann`` (with optional ``.txt``),
      GraPat ``.xml``, or ``.json`` prediction files.

    Parameters
    ----------
    source : str or Path or Mapping of str to Any
        Directory, JSON/JSONL bundle file, or in-memory ``doc_id -> payload`` mapping.
    loader : RunSnapshotLoader or None, optional
        Optional port-injected loader forwarded to :func:`ingest_external_baseline`.
    format : ExternalPredictionFormat, default "auto"
        Input serialization schema format.
    baseline_name : str, default "external_baseline"
        Identifier for the external baseline.
    schema : SchemaConfig or None, optional
        Schema governing L2/L3 semantics; defaults to ``DEFAULT_SCHEMA``.
    provenance_hashes : Mapping of str to str or None, optional
        Optional manifest hashes forwarded to ``load_from_external_prediction``.
    doc_id_resolver : Callable[[Path], str] or None, optional
        Optional callback converting a per-document prediction file path into its
        canonical benchmark ``doc_id``.

    Returns
    -------
    dict of str to BaselineExecutionResult
        Per-document hydrated baseline results keyed by ``doc_id``.
    """
    active_schema = schema or DEFAULT_SCHEMA
    results: dict[str, BaselineExecutionResult] = {}

    if isinstance(source, (str, Path)):
        path = Path(source)
        if not path.exists():
            raise SnapshotHydrationError(
                f"External prediction bundle source not found: '{path}'"
            )
        if path.is_dir():
            candidates = sorted(
                p
                for p in path.rglob("*")
                if p.is_file()
                and not p.name.startswith(".")
                and p.suffix.lower() in {".ann", ".xml", ".json"}
            )
            for file_path in candidates:
                suffix = file_path.suffix.lower()
                if doc_id_resolver is not None:
                    doc_id = doc_id_resolver(file_path)
                elif suffix == ".xml":
                    lang = _infer_grapat_lang(file_path, default_lang="")
                    root_id = file_path.stem
                    try:
                        root_id = str(
                            ET.fromstring(
                                file_path.read_text(encoding="utf-8")
                            ).attrib.get("id")
                            or file_path.stem
                        )
                    except ET.ParseError:
                        root_id = file_path.stem
                    doc_id = f"{lang}::{root_id}" if lang else root_id
                elif suffix == ".json":
                    try:
                        parsed = json.loads(file_path.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError) as exc:
                        raise SnapshotHydrationError(
                            f"Failed to parse external prediction '{file_path}': {exc}"
                        ) from exc
                    if isinstance(parsed, Mapping) and parsed.get("doc_id"):
                        doc_id = str(parsed["doc_id"])
                    else:
                        doc_id = file_path.stem
                elif suffix == ".ann":
                    lang = _infer_grapat_lang(file_path, default_lang="")
                    doc_id = f"{lang}::{file_path.stem}" if lang else file_path.stem
                else:
                    doc_id = file_path.stem
                results[doc_id] = ingest_external_baseline(
                    file_path,
                    loader=loader,
                    format=format,
                    baseline_name=baseline_name,
                    schema=active_schema,
                    run_id=f"{baseline_name}::{doc_id}",
                    provenance_hashes=provenance_hashes,
                    doc_id=doc_id,
                )
            return results

        suffix = path.suffix.lower()
        if suffix == ".jsonl":
            lines = [
                ln.strip()
                for ln in path.read_text(encoding="utf-8").splitlines()
                if ln.strip()
            ]
            for idx, line in enumerate(lines):
                try:
                    row = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise SnapshotHydrationError(
                        f"Invalid JSONL row {idx} in '{path}': {exc}"
                    ) from exc
                if not isinstance(row, Mapping):
                    raise SnapshotHydrationError(
                        f"Expected JSON object on row {idx} in '{path}', got {type(row).__name__}"
                    )
                doc_id = str(row.get("doc_id") or row.get("id") or f"doc_{idx}")
                row_format: ExternalPredictionFormat = (
                    "arg_jsonl" if format == "jsonl" else format
                )
                if row_format == "auto" and (
                    "components" in row
                    or "adus" in row
                    or (
                        "atoms" in row
                        and "entities" not in row
                        and "global_triples" not in row
                    )
                    or (
                        "relations" in row
                        and any(
                            isinstance(r, Mapping)
                            and ("relation_type" in r or "undercuts_relation_id" in r)
                            for r in (row.get("relations") or ())
                        )
                    )
                ):
                    row_format = "arg_jsonl"
                results[doc_id] = ingest_external_baseline(
                    row,
                    loader=loader,
                    format=row_format,
                    baseline_name=baseline_name,
                    schema=active_schema,
                    run_id=f"{baseline_name}::{doc_id}",
                    provenance_hashes=provenance_hashes,
                    doc_id=doc_id,
                )
            return results

        try:
            raw_obj = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SnapshotHydrationError(
                f"Failed to parse external prediction bundle '{path}': {exc}"
            ) from exc

        if isinstance(raw_obj, list):
            for idx, item in enumerate(raw_obj):
                if not isinstance(item, Mapping):
                    raise SnapshotHydrationError(
                        f"Expected JSON object at index {idx} in '{path}', got {type(item).__name__}"
                    )
                doc_id = str(item.get("doc_id") or item.get("id") or f"doc_{idx}")
                results[doc_id] = ingest_external_baseline(
                    item,
                    loader=loader,
                    format=format,
                    baseline_name=baseline_name,
                    schema=active_schema,
                    run_id=f"{baseline_name}::{doc_id}",
                    provenance_hashes=provenance_hashes,
                    doc_id=doc_id,
                )
            return results

        if not isinstance(raw_obj, Mapping):
            raise SnapshotHydrationError(
                f"Expected JSON object or list in '{path}', got {type(raw_obj).__name__}"
            )
        bundle_map: Mapping[str, Any] = raw_obj
    else:
        bundle_map = source

    if isinstance(bundle_map.get("predictions_by_doc_id"), Mapping):
        entries: Mapping[str, Any] = bundle_map["predictions_by_doc_id"]
    elif isinstance(bundle_map.get("documents"), Mapping):
        entries = bundle_map["documents"]
    else:
        entries = bundle_map

    for doc_key, payload in entries.items():
        doc_id = str(doc_key)
        if not isinstance(payload, (str, Path, Mapping)):
            raise SnapshotHydrationError(
                f"Unsupported payload type {type(payload).__name__} for doc_id={doc_id!r}."
            )
        results[doc_id] = ingest_external_baseline(
            payload,
            loader=loader,
            format=format,
            baseline_name=baseline_name,
            schema=active_schema,
            run_id=f"{baseline_name}::{doc_id}",
            provenance_hashes=provenance_hashes,
            doc_id=doc_id,
        )
    return results


__all__ = [
    "ExternalPredictionFormat",
    "ingest_external_baseline",
    "ingest_external_baseline_bundle",
    "normalize_argument_jsonl_prediction",
    "normalize_brat_prediction",
    "normalize_grapat_prediction",
    "normalize_gt2kg_prediction",
    "normalize_kggen_prediction",
]
