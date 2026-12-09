"""AbstRCT biomedical RCT abstract argument-graph benchmark adapter.

Bridges short discourse microtexts and full scientific literature with
medical abstract ``MajorClaim``, ``Claim``, and ``Premise`` spans connected by
``Support`` and ``Attack`` relations (BRAT ``.txt``/``.ann`` or JSONL).

References
----------
.. [1] Mayer, T., Cabrio, E., & Villata, S. (2020). Transformer-based Argument
   Mining for Healthcare Applications. *ECAI*, 2108–2115.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    TextAnchor,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.schema import SchemaConfig

from episteme_eval.benchmarks.base import BenchmarkBundle, compute_bundle_fingerprint

ABSTRCT_COMPONENT_DEFINITIONS: dict[str, str] = {
    "MajorClaim": "Primary overarching biomedical RCT conclusion or thesis.",
    "Claim": "Intermediate clinical claim or efficacy conclusion.",
    "Premise": "Empirical trial observation or clinical evidence supporting/attacking a claim.",
}

ABSTRCT_RELATION_DEFINITIONS: dict[str, str] = {
    "SUPPORTS_ARG": "Supportive evidential relation from premise/claim to target claim.",
    "ATTACKS": "Attack or partial-attack counter-evidence relation.",
}

ABSTRCT_SCHEMA: SchemaConfig = SchemaConfig(
    version="abstrct-1.0",
    component_types=list(ABSTRCT_COMPONENT_DEFINITIONS.keys()),
    argument_relation_types=list(ABSTRCT_RELATION_DEFINITIONS.keys()),
    component_definitions=dict(ABSTRCT_COMPONENT_DEFINITIONS),
    argument_relation_definitions=dict(ABSTRCT_RELATION_DEFINITIONS),
    relation_polarities={
        "SUPPORTS_ARG": 1,
        "ATTACKS": -1,
    },
    component_partitions={
        "MajorClaim": "A",
        "Claim": "A",
        "Premise": "B",
    },
    symmetric_relations=frozenset(),
    inverse_relations={},
    functional_relations=frozenset(),
)


def _normalize_abstrct_relation(raw_rel: str) -> str:
    """Normalize AbstRCT relation labels into canonical ``SUPPORTS_ARG`` or ``ATTACKS``."""
    norm = raw_rel.strip().lower().replace("-", "_")
    if "attack" in norm:
        return "ATTACKS"
    return "SUPPORTS_ARG"


def _parse_brat_pair(
    txt_path: Path,
    ann_path: Path,
) -> tuple[L1Document, L1Chunk, list[TheoryAtom], list[TheoryRelation]]:
    """Parse one BRAT ``.txt`` + ``.ann`` document pair."""
    doc_id = txt_path.stem
    full_text = txt_path.read_text(encoding="utf-8")
    chunk_id = f"{doc_id}::chunk_0"

    doc = L1Document(
        id=doc_id,
        title=doc_id,
        source_path=str(txt_path),
        chapter_count=1,
        chunk_count=1 if full_text else 0,
        metadata={"dataset": "abstrct", "format": "brat"},
    )
    chunk = L1Chunk(
        id=chunk_id,
        text=full_text,
        source_doc_id=doc_id,
        sequence_index=0,
        token_count=len(full_text.split()),
        text_anchor=TextAnchor(
            source_doc_id=doc_id,
            char_start=0,
            char_end=len(full_text),
            verbatim_quote=full_text,
        ),
    )

    atoms: list[TheoryAtom] = []
    atom_id_by_brat: dict[str, str] = {}
    raw_rels: list[tuple[str, str, str, str]] = []

    for raw_line in ann_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        ann_id = parts[0].strip()
        meta = parts[1].strip()
        if ann_id.startswith("T"):
            tokens = meta.split()
            if len(tokens) < 3:
                continue
            comp_type = tokens[0]
            # Handle optional discontinuous spans separated by ';'
            span_str = " ".join(tokens[1:]).split(";")[0].split()
            c_start = int(span_str[0])
            c_end = int(span_str[1])
            quote = parts[2] if len(parts) > 2 else full_text[c_start:c_end]
            atom_id = f"{doc_id}::{ann_id}"
            atom_id_by_brat[ann_id] = atom_id
            atoms.append(
                TheoryAtom(
                    id=atom_id,
                    text=quote,
                    component_type=comp_type,
                    source_chunk_id=chunk_id,
                    confidence=1.0,
                    text_anchor=TextAnchor(
                        source_doc_id=doc_id,
                        char_start=c_start,
                        char_end=c_end,
                        verbatim_quote=full_text[c_start:c_end]
                        if 0 <= c_start < c_end <= len(full_text)
                        else quote,
                    ),
                )
            )
        elif ann_id.startswith("R"):
            tokens = meta.split()
            if len(tokens) < 3:
                continue
            rel_raw = tokens[0]
            arg1 = tokens[1].split(":", 1)[-1]
            arg2 = tokens[2].split(":", 1)[-1]
            raw_rels.append((ann_id, rel_raw, arg1, arg2))

    relations: list[TheoryRelation] = []
    for ann_id, rel_raw, arg1, arg2 in raw_rels:
        src_id = atom_id_by_brat.get(arg1)
        trg_id = atom_id_by_brat.get(arg2)
        if not src_id or not trg_id:
            continue
        relations.append(
            TheoryRelation(
                id=f"{doc_id}::{ann_id}",
                source_id=src_id,
                target_id=trg_id,
                relation_type=_normalize_abstrct_relation(rel_raw),
                confidence=1.0,
                scope="local",
            )
        )

    return doc, chunk, atoms, relations


def load_abstrct(
    path: str | Path,
    *,
    limit: int | None = None,
    schema: SchemaConfig | None = None,
) -> BenchmarkBundle:
    """Load an AbstRCT biomedical argument-graph corpus (BRAT dir or JSONL).

    Parameters
    ----------
    path : str or Path
        Directory of paired ``.txt``/``.ann`` BRAT files or a JSONL file.
    limit : int or None, optional
        Optional document cap; defaults to ``None`` (full split).
    schema : SchemaConfig or None, optional
        Optional schema override; defaults to :data:`ABSTRCT_SCHEMA`.

    Returns
    -------
    BenchmarkBundle
        Normalized AbstRCT Layer-3 argument-graph bundle.
    """
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"AbstRCT dataset path not found: {target}")

    active_schema = schema or ABSTRCT_SCHEMA
    documents: list[L1Document] = []
    chunks: list[L1Chunk] = []
    atoms: list[TheoryAtom] = []
    relations: list[TheoryRelation] = []
    doc_ids: list[str] = []

    if target.is_dir():
        ann_files = sorted(target.rglob("*.ann"))
        pairs = [
            (ann.with_suffix(".txt"), ann)
            for ann in ann_files
            if ann.with_suffix(".txt").is_file()
        ]
        if limit is not None:
            pairs = pairs[: max(0, int(limit))]
        for txt_path, ann_path in pairs:
            doc, chunk, doc_atoms, doc_rels = _parse_brat_pair(txt_path, ann_path)
            documents.append(doc)
            doc_ids.append(doc.id)
            if chunk.text:
                chunks.append(chunk)
            atoms.extend(doc_atoms)
            relations.extend(doc_rels)
    else:
        lines = [
            ln.strip()
            for ln in target.read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]
        if limit is not None:
            lines = lines[: max(0, int(limit))]
        for idx, line in enumerate(lines):
            row: dict[str, Any] = json.loads(line)
            doc_id = str(row.get("id") or f"abstrct_{idx}")
            text = str(row.get("text") or "")
            chunk_id = f"{doc_id}::chunk_0"
            doc_ids.append(doc_id)
            documents.append(
                L1Document(
                    id=doc_id,
                    title=str(row.get("title") or doc_id),
                    source_path=str(target),
                    chapter_count=1,
                    chunk_count=1 if text else 0,
                    metadata={"dataset": "abstrct", "format": "jsonl"},
                )
            )
            if text:
                chunks.append(
                    L1Chunk(
                        id=chunk_id,
                        text=text,
                        source_doc_id=doc_id,
                        sequence_index=0,
                        token_count=len(text.split()),
                        text_anchor=TextAnchor(
                            source_doc_id=doc_id,
                            char_start=0,
                            char_end=len(text),
                            verbatim_quote=text,
                        ),
                    )
                )
            id_map: dict[str, str] = {}
            for comp in row.get("components", []):
                cid = str(comp["id"])
                atom_id = f"{doc_id}::{cid}"
                id_map[cid] = atom_id
                span_start = comp.get("char_start")
                span_end = comp.get("char_end")
                anchor = (
                    TextAnchor(
                        source_doc_id=doc_id,
                        char_start=int(span_start),
                        char_end=int(span_end),
                        verbatim_quote=str(comp["text"]),
                    )
                    if span_start is not None and span_end is not None
                    else None
                )
                atoms.append(
                    TheoryAtom(
                        id=atom_id,
                        text=str(comp["text"]),
                        component_type=str(comp.get("type") or "Premise"),
                        source_chunk_id=chunk_id,
                        confidence=1.0,
                        text_anchor=anchor,
                    )
                )
            for r_idx, rel in enumerate(row.get("relations", [])):
                src_id = id_map.get(str(rel["source_id"]))
                trg_id = id_map.get(str(rel["target_id"]))
                if not src_id or not trg_id:
                    continue
                relations.append(
                    TheoryRelation(
                        id=f"{doc_id}::rel_{r_idx}",
                        source_id=src_id,
                        target_id=trg_id,
                        relation_type=_normalize_abstrct_relation(
                            str(rel.get("type") or "Support")
                        ),
                        confidence=1.0,
                        scope="local",
                    )
                )

    fp = compute_bundle_fingerprint(
        dataset_id="abstrct",
        schema_config=active_schema,
        documents=documents,
        entities=(),
        triples=(),
        atoms=atoms,
        relations=relations,
    )
    return BenchmarkBundle(
        dataset_id="abstrct",
        tier="tier1_external",
        task_scope="l3_biomedical_argument_graphs",
        language="en",
        schema_config=active_schema,
        documents=tuple(documents),
        chunks=tuple(chunks),
        atoms=tuple(atoms),
        relations=tuple(relations),
        evaluation_regime="full_document_haystack",
        document_ids=tuple(doc_ids),
        dataset_fingerprint=fp,
        metadata={"document_count": len(documents)},
    )


__all__ = [
    "ABSTRCT_COMPONENT_DEFINITIONS",
    "ABSTRCT_RELATION_DEFINITIONS",
    "ABSTRCT_SCHEMA",
    "load_abstrct",
]
