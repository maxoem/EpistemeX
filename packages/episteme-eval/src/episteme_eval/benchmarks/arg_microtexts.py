"""Official Peldszus & Stede (2015) bilingual DE/EN Arg-Microtexts GraPat XML adapter.

Parses official ``<arggraph>`` XML files (``<edu>``, ``<adu>``, ``<edge>``) across
German (DE) and English (EN) directories or individual files, mapping:
- ``seg`` -> EDU-to-ADU span attachment
- ``sup`` / ``exa`` -> ``SUPPORTS_ARG``
- ``reb`` -> ``ATTACKS``
- ``und`` -> Pass-2b higher-order undercutter (``UNDERCUTS`` with ``undercuts_relation_id``)
- ``add`` -> Conjunctive multi-premise ``TheoryRelation(premise_ids=...)`` hyperedge

References
----------
.. [1] Peldszus, A., & Stede, M. (2015). Joint Prediction in MST-Style Discourse
   Parsing for Argumentation Mining. *EMNLP*, 938–948.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from typing import Literal

from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    TextAnchor,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.schema import SchemaConfig

from episteme_eval.benchmarks.base import BenchmarkBundle, compute_bundle_fingerprint

ARG_MICROTEXTS_COMPONENT_DEFINITIONS: dict[str, str] = {
    "Proponent": "Argumentative discourse unit (ADU) advancing the proponent's stance.",
    "Opponent": "Argumentative discourse unit (ADU) voicing an opponent objection or rebuttal.",
    "Claim": "Central thesis or root ADU of the microtext argument graph.",
}

ARG_MICROTEXTS_RELATION_DEFINITIONS: dict[str, str] = {
    "SUPPORTS_ARG": "Support or example relation (GraPat ``sup`` / ``exa`` / ``add``).",
    "ATTACKS": "Rebuttal attack targeting an ADU conclusion (GraPat ``reb``).",
    "UNDERCUTS": "Higher-order undercutting defeater targeting an inference edge (GraPat ``und``).",
}

ARG_MICROTEXTS_SCHEMA: SchemaConfig = SchemaConfig(
    version="arg-microtexts-1.0",
    component_types=list(ARG_MICROTEXTS_COMPONENT_DEFINITIONS.keys()),
    argument_relation_types=list(ARG_MICROTEXTS_RELATION_DEFINITIONS.keys()),
    component_definitions=dict(ARG_MICROTEXTS_COMPONENT_DEFINITIONS),
    argument_relation_definitions=dict(ARG_MICROTEXTS_RELATION_DEFINITIONS),
    relation_polarities={
        "SUPPORTS_ARG": 1,
        "ATTACKS": -1,
        "UNDERCUTS": -1,
    },
    component_partitions={
        "Proponent": "A",
        "Opponent": "A",
        "Claim": "A",
    },
    symmetric_relations=frozenset(),
    inverse_relations={},
    functional_relations=frozenset(),
)


def _infer_language_from_path(xml_path: Path, default_lang: str) -> str:
    """Infer ISO language code (``de`` or ``en``) from GraPat XML path components."""
    parts_lower = {p.lower() for p in xml_path.parts}
    if "de" in parts_lower or "_de" in xml_path.stem.lower():
        return "de"
    if "en" in parts_lower or "_en" in xml_path.stem.lower():
        return "en"
    return default_lang


def _parse_grapat_xml_file(
    xml_path: Path,
    *,
    lang_tag: str,
) -> tuple[
    L1Document,
    L1Chunk,
    list[TheoryAtom],
    list[TheoryRelation],
]:
    """Parse one Peldszus & Stede GraPat XML file into L1 and L3 domain objects."""
    tree = ET.parse(xml_path)
    root = tree.getroot()
    graph_id = root.attrib.get("id") or xml_path.stem
    doc_id = f"{lang_tag}::{graph_id}"

    edus: list[tuple[str, str]] = []
    for edu_el in root.findall("edu"):
        edu_id = str(edu_el.attrib.get("id") or "")
        edu_text = " ".join((edu_el.text or "").split())
        if edu_id:
            edus.append((edu_id, edu_text))

    # Concatenate EDUs into canonical document text with exact char offsets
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
    chunk_id = f"{doc_id}::chunk_0"

    doc = L1Document(
        id=doc_id,
        title=graph_id,
        source_path=str(xml_path),
        chapter_count=1,
        chunk_count=1 if full_text else 0,
        metadata={
            "dataset": "arg_microtexts",
            "language": lang_tag,
            "topic_id": root.attrib.get("topic_id", ""),
        },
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
        metadata={"language": lang_tag},
    )

    adu_meta: dict[str, str] = {}
    for adu_el in root.findall("adu"):
        adu_id = str(adu_el.attrib.get("id") or "")
        adu_type = str(adu_el.attrib.get("type") or "pro").strip().lower()
        if adu_id:
            adu_meta[adu_id] = adu_type

    edges_raw: list[dict[str, str]] = []
    for edge_el in root.findall("edge"):
        edges_raw.append(
            {
                "id": str(edge_el.attrib.get("id") or ""),
                "src": str(edge_el.attrib.get("src") or ""),
                "trg": str(edge_el.attrib.get("trg") or ""),
                "type": str(edge_el.attrib.get("type") or "").strip().lower(),
            }
        )

    # Map each ADU to its segmented EDUs (GraPat edge type="seg")
    edus_for_adu: dict[str, list[str]] = defaultdict(list)
    non_seg_edges: list[dict[str, str]] = []
    for edge in edges_raw:
        if edge["type"] == "seg":
            edus_for_adu[edge["trg"]].append(edge["src"])
        else:
            non_seg_edges.append(edge)

    # Identify incoming edges to detect central Claim (ADU with out-degree 0 among ADUs)
    adu_outgoing: set[str] = {
        edge["src"] for edge in non_seg_edges if edge["src"] in adu_meta
    }

    atoms: list[TheoryAtom] = []
    atom_id_by_adu: dict[str, str] = {}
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
            attributed_to = "opponent"
        elif adu_id not in adu_outgoing:
            comp_type = "Claim"
            mode = "asserted"
            attributed_to = None
        else:
            comp_type = "Proponent"
            mode = "asserted"
            attributed_to = None

        atom_id = f"{doc_id}::{adu_id}"
        atom_id_by_adu[adu_id] = atom_id
        atoms.append(
            TheoryAtom(
                id=atom_id,
                text=text or atom_id,
                component_type=comp_type,
                source_chunk_id=chunk_id,
                confidence=1.0,
                intensional_mode=mode,
                attributed_to=attributed_to,
                text_anchor=TextAnchor(
                    source_doc_id=doc_id,
                    char_start=c_start,
                    char_end=c_end,
                    verbatim_quote=full_text[c_start:c_end]
                    if c_end > c_start
                    else text,
                ),
            )
        )

    # Collapse linked-premise ``add`` edges onto their primary outgoing inference edge
    edge_by_id: dict[str, dict[str, str]] = {
        edge["id"]: edge for edge in non_seg_edges if edge["id"]
    }
    added_premises_by_edge: dict[str, list[str]] = defaultdict(list)
    for edge in non_seg_edges:
        if edge["type"] == "add" and edge["trg"] in edge_by_id:
            src_atom = atom_id_by_adu.get(edge["src"])
            if src_atom:
                added_premises_by_edge[edge["trg"]].append(src_atom)

    # First register first-order relations (sup, exa, reb) so undercutters can resolve IDs
    rel_id_map: dict[str, str] = {}
    first_order_relations: list[TheoryRelation] = []
    second_order_edges: list[dict[str, str]] = []

    for edge in non_seg_edges:
        etype = edge["type"]
        if etype == "add":
            continue
        if etype == "und" or edge["trg"] in edge_by_id:
            second_order_edges.append(edge)
            continue

        src_atom = atom_id_by_adu.get(edge["src"])
        trg_atom = atom_id_by_adu.get(edge["trg"])
        if not src_atom or not trg_atom:
            continue

        rel_type = "ATTACKS" if etype == "reb" else "SUPPORTS_ARG"
        canonical_rel_id = (
            f"{doc_id}::{edge['id'] or f'rel_{len(first_order_relations)}'}"
        )
        if edge["id"]:
            rel_id_map[edge["id"]] = canonical_rel_id

        extra_premises = added_premises_by_edge.get(edge["id"], [])
        premise_tuple = tuple(dict.fromkeys([src_atom, *extra_premises]))
        first_order_relations.append(
            TheoryRelation(
                id=canonical_rel_id,
                source_id=src_atom,
                target_id=trg_atom,
                premise_ids=premise_tuple,
                relation_type=rel_type,
                confidence=1.0,
                scope="local",
            )
        )

    second_order_relations: list[TheoryRelation] = []
    for edge in second_order_edges:
        src_atom = atom_id_by_adu.get(edge["src"])
        if not src_atom:
            continue
        raw_trg = edge["trg"]
        target_rel_id = rel_id_map.get(raw_trg)
        if target_rel_id is not None:
            canonical_rel_id = (
                f"{doc_id}::{edge['id'] or f'und_{len(second_order_relations)}'}"
            )
            second_order_relations.append(
                TheoryRelation(
                    id=canonical_rel_id,
                    source_id=src_atom,
                    target_id=target_rel_id,
                    premise_ids=(src_atom,),
                    undercuts_relation_id=target_rel_id,
                    relation_type="UNDERCUTS",
                    confidence=1.0,
                    scope="local",
                )
            )
        elif raw_trg in atom_id_by_adu:
            trg_atom = atom_id_by_adu[raw_trg]
            canonical_rel_id = (
                f"{doc_id}::{edge['id'] or f'und_{len(second_order_relations)}'}"
            )
            second_order_relations.append(
                TheoryRelation(
                    id=canonical_rel_id,
                    source_id=src_atom,
                    target_id=trg_atom,
                    premise_ids=(src_atom,),
                    relation_type="UNDERCUTS",
                    confidence=1.0,
                    scope="local",
                )
            )

    return doc, chunk, atoms, [*first_order_relations, *second_order_relations]


def load_arg_microtexts(
    path: str | Path,
    *,
    language: Literal["de", "en", "both"] = "both",
    limit: int | None = None,
    schema: SchemaConfig | None = None,
) -> BenchmarkBundle:
    """Load official Peldszus & Stede (2015) DE/EN Arg-Microtexts XML corpus.

    Parameters
    ----------
    path : str or Path
        Path to a single GraPat ``.xml`` file or directory tree containing
        ``de/`` and/or ``en/`` ``.xml`` files.
    language : {"de", "en", "both"}, default "both"
        Language filter applied when loading a bilingual corpus directory.
    limit : int or None, optional
        Optional file limit for smoke tests; defaults to ``None`` (full split,
        e.g., all 112 DE + 112 EN texts).
    schema : SchemaConfig or None, optional
        Optional schema override; defaults to :data:`ARG_MICROTEXTS_SCHEMA`.

    Returns
    -------
    BenchmarkBundle
        Bilingual or monolingual L3 argument hypergraph bundle preserving
        ``SUPPORTS_ARG``, ``ATTACKS``, conjunctive ``add`` hyperedges, and
        Pass-2b ``UNDERCUTS`` edges.
    """
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"Arg-Microtexts XML path not found: {target}")

    if target.is_file():
        xml_files = [target]
    else:
        xml_files = sorted(target.rglob("*.xml"))

    if language != "both":
        filtered_files: list[Path] = []
        for xml_file in xml_files:
            inferred = _infer_language_from_path(xml_file, language)
            if inferred == language:
                filtered_files.append(xml_file)
        xml_files = filtered_files

    if limit is not None:
        xml_files = xml_files[: max(0, int(limit))]

    active_schema = schema or ARG_MICROTEXTS_SCHEMA
    documents: list[L1Document] = []
    chunks: list[L1Chunk] = []
    atoms: list[TheoryAtom] = []
    relations: list[TheoryRelation] = []
    doc_ids: list[str] = []
    observed_langs: set[str] = set()

    for xml_file in xml_files:
        default_lang = "en" if language == "both" else language
        lang_tag = _infer_language_from_path(xml_file, default_lang)
        observed_langs.add(lang_tag)
        doc, chunk, doc_atoms, doc_rels = _parse_grapat_xml_file(
            xml_file, lang_tag=lang_tag
        )
        documents.append(doc)
        doc_ids.append(doc.id)
        if chunk.text:
            chunks.append(chunk)
        atoms.extend(doc_atoms)
        relations.extend(doc_rels)

    resolved_lang = "+".join(sorted(observed_langs)) if observed_langs else language
    fp = compute_bundle_fingerprint(
        dataset_id="arg_microtexts",
        schema_config=active_schema,
        documents=documents,
        entities=(),
        triples=(),
        atoms=atoms,
        relations=relations,
    )
    return BenchmarkBundle(
        dataset_id="arg_microtexts",
        tier="tier1_external",
        task_scope="l3_argument_hypergraph_de_en",
        language=resolved_lang,
        schema_config=active_schema,
        documents=tuple(documents),
        chunks=tuple(chunks),
        atoms=tuple(atoms),
        relations=tuple(relations),
        evaluation_regime="full_document_haystack",
        document_ids=tuple(doc_ids),
        dataset_fingerprint=fp,
        metadata={
            "document_count": len(documents),
            "languages": sorted(observed_langs),
            "undercut_edge_count": sum(
                1 for r in relations if r.relation_type == "UNDERCUTS"
            ),
            "multi_premise_edge_count": sum(
                1 for r in relations if len(r.premise_ids) > 1
            ),
        },
    )


__all__ = [
    "ARG_MICROTEXTS_COMPONENT_DEFINITIONS",
    "ARG_MICROTEXTS_RELATION_DEFINITIONS",
    "ARG_MICROTEXTS_SCHEMA",
    "load_arg_microtexts",
]
