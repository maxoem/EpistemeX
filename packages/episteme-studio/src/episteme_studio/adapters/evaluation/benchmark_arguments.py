"""Validate and preview local GraPat XML and AbstRCT BRAT annotations."""

from __future__ import annotations

import re
from xml.etree import ElementTree as ET

from episteme_contracts.argument_benchmark_formats import (
    grapat_edges,
    normalize_abstrct_relation,
)

from episteme_studio.domain.evaluation import BenchmarkPreviewRecord

_BRAT_ID = re.compile(r"[TR][0-9]+")
_GRAPAT_FIRST_ORDER = frozenset({"sup", "exa", "reb"})
_ABSTRCT_COMPONENTS = frozenset({"MajorClaim", "Claim", "Premise"})
_ABSTRCT_RELATIONS = frozenset({"support", "supports", "attack", "partialattack"})


def argument_format(content: str) -> str | None:
    """Recognize a raw GraPat graph or BRAT standoff annotation file."""
    if content.lstrip().startswith("<") and re.search(r"<arggraph\b", content):
        return "arg_microtexts"
    for line in content.splitlines():
        if line.strip() and not line.startswith("#"):
            if _BRAT_ID.fullmatch(line.partition("\t")[0]):
                return "abstrct"
            break
    return None


def inspect_grapat(
    content: str, *, preview_limit: int = 0, source_doc: str | None = None
) -> tuple[list[BenchmarkPreviewRecord], int, int]:
    """Check segmentation and relation references and project ADUs and edges."""
    if re.search(r"<!ENTITY\b", content, re.IGNORECASE):
        raise ValueError("GraPat XML entity declarations are unsupported.")
    try:
        root = ET.fromstring(content)
    except ET.ParseError as error:
        raise ValueError(f"Invalid GraPat XML: {error}") from error
    if root.tag != "arggraph":
        raise ValueError("Expected the GraPat arggraph root.")

    edus: dict[str, str] = {}
    adus: dict[str, str] = {}
    ids: set[str] = set()
    for element in root.findall("edu"):
        identifier = _require_identifier(element.get("id", ""), "GraPat EDU", ids)
        text = " ".join("".join(element.itertext()).split())
        if not text:
            raise ValueError(f"GraPat EDU {identifier!r} has no text.")
        edus[identifier] = text
    for element in root.findall("adu"):
        identifier = _require_identifier(element.get("id", ""), "GraPat ADU", ids)
        role = element.get("type", "pro").strip().lower()
        if role not in {"pro", "opp"}:
            raise ValueError(f"GraPat ADU {identifier!r} has unknown type {role!r}.")
        adus[identifier] = role
    if not edus or not adus:
        raise ValueError("GraPat requires at least one EDU and one ADU.")

    edges = grapat_edges(edge.attrib for edge in root.findall("edge"))
    first_order_ids = {
        edge["id"] for edge in edges if edge["type"] in _GRAPAT_FIRST_ORDER
    }
    segments: dict[str, list[str]] = {adu: [] for adu in adus}
    relations: list[dict[str, str]] = []
    for edge in edges:
        identifier = _require_identifier(edge["id"], "GraPat edge", ids)
        src, trg = edge["src"], edge["trg"]
        match edge["type"]:
            case "seg":
                if src not in edus or trg not in adus:
                    raise ValueError(
                        f"GraPat seg edge {identifier!r} must connect an EDU to an ADU."
                    )
                segments[trg].append(src)
                continue
            case "sup" | "exa" | "reb":
                targets = adus
            case "add":
                targets = first_order_ids
            case "und":
                targets = first_order_ids | adus.keys()
            case other:
                raise ValueError(
                    f"GraPat edge {identifier!r} has unknown type {other!r}."
                )
        if src not in adus or trg not in targets:
            raise ValueError(
                f"GraPat {edge['type']} edge {identifier!r} has invalid endpoints {src!r}, {trg!r}."
            )
        relations.append(edge)

    source_doc = root.get("id") or source_doc
    records = [
        BenchmarkPreviewRecord(
            record_id=identifier,
            type="atom",
            class_or_category=adus[identifier],
            label_or_text=" ".join(edus[edu] for edu in segments[identifier]),
            source_doc=source_doc,
            extra={"edu_ids": segments[identifier]},
        )
        for identifier in list(adus)[:preview_limit]
    ]
    records.extend(
        _relation_record(edge["id"], edge["type"], edge["src"], edge["trg"], source_doc)
        for edge in relations[: max(0, preview_limit - len(records))]
    )
    return records, len(adus), len(relations)


def inspect_abstrct(
    content: str,
    text: str | None = None,
    *,
    preview_limit: int = 0,
    source_doc: str | None = None,
) -> tuple[list[BenchmarkPreviewRecord], int, int]:
    """Check BRAT atoms and relations, and check offsets against text when supplied."""
    records: list[BenchmarkPreviewRecord] = []
    ids: set[str] = set()
    atoms: set[str] = set()
    relations: list[tuple[str, str, str, str]] = []
    for number, line in enumerate(content.splitlines(), start=1):
        if not line.strip() or line.startswith("#"):
            continue
        location = f"AbstRCT annotation line {number}"
        identifier, *fields = line.split("\t", maxsplit=2)
        if not _BRAT_ID.fullmatch(identifier) or not fields:
            raise ValueError(
                f"{location} needs a BRAT T/R identifier and tab-separated fields."
            )
        _require_identifier(identifier, location, ids)
        if identifier.startswith("T"):
            component, _, raw_spans = fields[0].partition(" ")
            if (
                component not in _ABSTRCT_COMPONENTS
                or len(fields) != 2
                or not fields[1].strip()
            ):
                raise ValueError(
                    f"{location} {identifier} needs a component type, spans, and quote."
                )
            spans = _check_brat_spans(
                raw_spans, fields[1], text, f"{location} {identifier}"
            )
            atoms.add(identifier)
            if len(records) < preview_limit:
                records.append(
                    BenchmarkPreviewRecord(
                        record_id=identifier,
                        type="atom",
                        class_or_category=component,
                        label_or_text=fields[1],
                        source_doc=source_doc,
                        extra={"spans": spans},
                    )
                )
        else:
            tokens = fields[0].split()
            if (
                len(fields) != 1
                or len(tokens) != 3
                or tokens[0].lower().replace("-", "").replace("_", "")
                not in _ABSTRCT_RELATIONS
            ):
                raise ValueError(
                    f"{location} {identifier} needs a relation label, Arg1, and Arg2."
                )
            arguments = dict(
                token.split(":", 1) for token in tokens[1:] if ":" in token
            )
            if arguments.keys() != {"Arg1", "Arg2"}:
                raise ValueError(f"{location} {identifier} must name Arg1 and Arg2.")
            relations.append(
                (identifier, tokens[0], arguments["Arg1"], arguments["Arg2"])
            )
    if not atoms:
        raise ValueError("AbstRCT requires at least one text-bound annotation.")
    for identifier, label, source, target in relations:
        if source not in atoms or target not in atoms:
            raise ValueError(
                f"AbstRCT relation {identifier} references missing T annotation {source!r} or {target!r}."
            )
        if len(records) < preview_limit:
            record = _relation_record(
                identifier,
                normalize_abstrct_relation(label),
                source,
                target,
                source_doc,
            )
            record.extra["source_label"] = label
            records.append(record)
    return records, len(atoms), len(relations)


def _check_brat_spans(
    raw: str, quote: str, text: str | None, location: str
) -> list[tuple[int, int]]:
    """Check ordered half-open spans and compare their source text with the quote."""
    spans: list[tuple[int, int]] = []
    previous_end = 0
    for segment in raw.split(";"):
        try:
            start, end = map(int, segment.split())
        except ValueError as error:
            raise ValueError(
                f"{location} has an invalid start/end span {segment!r}."
            ) from error
        if not previous_end <= start < end or (text is not None and end > len(text)):
            raise ValueError(
                f"{location} has an out-of-bounds or overlapping span {start}:{end}."
            )
        spans.append((start, end))
        previous_end = end
    if text is not None:
        source_quote = " ".join(text[start:end] for start, end in spans)
        if source_quote.split() != quote.split():
            raise ValueError(
                f"{location} quote does not match the declared text offsets."
            )
    return spans


def _require_identifier(identifier: str, location: str, ids: set[str]) -> str:
    """Require a nonempty identifier unique within the annotation resource."""
    if not identifier.strip() or identifier in ids:
        raise ValueError(f"{location} has a missing or duplicate ID {identifier!r}.")
    ids.add(identifier)
    return identifier


def _relation_record(
    identifier: str, label: str, source: str, target: str, source_doc: str | None
) -> BenchmarkPreviewRecord:
    """Project an annotation relation with its original endpoints."""
    return BenchmarkPreviewRecord(
        record_id=identifier,
        type="relation",
        class_or_category=label,
        label_or_text=f"{source} → {target}",
        source_doc=source_doc,
        extra={"source": source, "target": target},
    )
