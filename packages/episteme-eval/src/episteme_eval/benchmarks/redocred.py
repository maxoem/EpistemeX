"""Re-DocRED general-domain document-level cross-sentence RE & coreference adapter.

Stress-tests Stage-3 global cross-sentence relations and Stage-4 entity
consolidation over multi-mention Wikipedia documents (``vertexSet``).

References
----------
.. [1] Tan, Q., He, R., Bing, L., & Ng, H. T. (2022). Revisiting DocRED —
   Addressing the False Negative Problem in Relation Extraction. *EMNLP*,
   8472–8487.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TextAnchor,
)
from episteme_contracts.kg_benchmark_formats import redocred_document_identity
from episteme_contracts.schema import SchemaConfig

from episteme_eval.benchmarks.base import BenchmarkBundle, compute_bundle_fingerprint

REDOCRED_DEFAULT_NODE_DEFINITIONS: dict[str, str] = {
    "PER": "Person or named individual.",
    "ORG": "Organization, institution, or company.",
    "LOC": "Geographical location or geopolitical entity.",
    "TIME": "Temporal expression or date.",
    "NUM": "Numeric quantity or measurement.",
    "MISC": "Miscellaneous named entity.",
}


def build_redocred_schema(
    relation_types: Sequence[str],
    *,
    node_types: Sequence[str] | None = None,
    relation_definitions: Mapping[str, str] | None = None,
    schema_version: str = "redocred-1.0",
) -> SchemaConfig:
    """Build a closed :class:`SchemaConfig` for Re-DocRED Wikidata predicates."""
    rel_list = sorted({str(r) for r in relation_types if str(r).strip()})
    node_list = sorted(
        {
            *REDOCRED_DEFAULT_NODE_DEFINITIONS.keys(),
            *(str(n) for n in (node_types or ()) if str(n).strip()),
        }
    )
    node_defs = {
        nt: REDOCRED_DEFAULT_NODE_DEFINITIONS.get(nt, f"Re-DocRED entity type '{nt}'.")
        for nt in node_list
    }
    defs = {
        rel: (
            str(relation_definitions[rel])
            if relation_definitions and rel in relation_definitions
            else f"Re-DocRED relation '{rel}'."
        )
        for rel in rel_list
    }
    return SchemaConfig(
        version=schema_version,
        node_types=node_list,
        relation_types=rel_list,
        node_definitions=node_defs,
        relation_definitions=defs,
        relation_polarities={rel: 0 for rel in rel_list},
        symmetric_relations=frozenset(),
        inverse_relations={},
        functional_relations=frozenset(),
    )


def load_redocred(
    path: str | Path,
    *,
    rel_info_path: str | Path | None = None,
    limit: int | None = None,
    schema: SchemaConfig | None = None,
) -> BenchmarkBundle:
    """Load a Re-DocRED JSON split into a typed :class:`BenchmarkBundle`.

    Parameters
    ----------
    path : str or Path
        Filesystem path to a Re-DocRED split JSON file (e.g., ``dev_revised.json``).
    rel_info_path : str or Path or None, optional
        Optional path to DocRED ``rel_info.json`` mapping Wikidata PIDs to labels.
    limit : int or None, optional
        Optional document cap; defaults to ``None`` (full split).
    schema : SchemaConfig or None, optional
        Optional pre-built schema override.

    Returns
    -------
    BenchmarkBundle
        Normalized Re-DocRED bundle separating intra-sentence (``local``) and
        cross-sentence (``global``) triples and recording ``vertexSet`` coreference
        clusters in ``metadata["coreference_clusters"]``.
    """
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"Re-DocRED dataset file not found: {file_path}")

    rel_info: dict[str, str] = {}
    if rel_info_path is not None:
        info_file = Path(rel_info_path)
        if not info_file.is_file():
            raise FileNotFoundError(f"Re-DocRED rel_info file not found: {info_file}")
        rel_info = {
            str(k): str(v)
            for k, v in json.loads(info_file.read_text(encoding="utf-8")).items()
        }

    raw_docs: list[dict[str, Any]] = json.loads(file_path.read_text(encoding="utf-8"))
    if limit is not None:
        raw_docs = raw_docs[: max(0, int(limit))]

    documents: list[L1Document] = []
    chunks: list[L1Chunk] = []
    entities: list[L2Entity] = []
    triples: list[L2Triple] = []
    doc_ids: list[str] = []
    coref_clusters: dict[str, list[dict[str, Any]]] = {}
    observed_relations: set[str] = set()
    observed_node_types: set[str] = set(REDOCRED_DEFAULT_NODE_DEFINITIONS.keys())

    for doc_idx, row in enumerate(raw_docs):
        doc_id, title = redocred_document_identity(
            doc_idx, str(row.get("title") or "")
        )
        doc_ids.append(doc_id)
        sents: list[list[str]] = [list(s) for s in row.get("sents", [])]

        # Build full text and per-(sent_id, tok_id) char offsets
        parts: list[str] = []
        sent_tok_offsets: dict[tuple[int, int], tuple[int, int]] = {}
        cursor = 0
        total_tokens = 0
        for s_idx, sent in enumerate(sents):
            if s_idx > 0:
                parts.append(" ")
                cursor += 1
            for t_idx, tok in enumerate(sent):
                if t_idx > 0:
                    parts.append(" ")
                    cursor += 1
                c_start = cursor
                parts.append(tok)
                cursor += len(tok)
                sent_tok_offsets[(s_idx, t_idx)] = (c_start, cursor)
                total_tokens += 1
        full_text = "".join(parts)
        chunk_id = f"{doc_id}::chunk_0"

        documents.append(
            L1Document(
                id=doc_id,
                title=title,
                source_path=str(file_path),
                chapter_count=1,
                chunk_count=1 if full_text else 0,
                metadata={"dataset": "redocred", "sentence_count": len(sents)},
            )
        )
        if full_text:
            chunks.append(
                L1Chunk(
                    id=chunk_id,
                    text=full_text,
                    source_doc_id=doc_id,
                    sequence_index=0,
                    token_count=total_tokens,
                    text_anchor=TextAnchor(
                        source_doc_id=doc_id,
                        char_start=0,
                        char_end=len(full_text),
                        verbatim_quote=full_text,
                    ),
                )
            )

        vertex_set: list[list[dict[str, Any]]] = list(row.get("vertexSet", []))
        ent_id_by_idx: dict[int, str] = {}
        ent_sent_sets: dict[int, set[int]] = {}
        doc_clusters: list[dict[str, Any]] = []

        for v_idx, mentions in enumerate(vertex_set):
            if not mentions:
                continue
            rep = mentions[0]
            canonical_name = str(rep.get("name") or "").strip()
            ent_type = str(rep.get("type") or "MISC").strip() or "MISC"
            observed_node_types.add(ent_type)
            ent_id = f"{doc_id}::ent_{v_idx}"
            ent_id_by_idx[v_idx] = ent_id
            ent_sent_sets[v_idx] = {
                int(m["sent_id"]) for m in mentions if "sent_id" in m
            }

            first_anchor: TextAnchor | None = None
            rep_sent = int(rep.get("sent_id", -1))
            rep_pos = rep.get("pos") or []
            if (
                len(rep_pos) >= 2
                and (rep_sent, int(rep_pos[0])) in sent_tok_offsets
                and (rep_sent, int(rep_pos[1]) - 1) in sent_tok_offsets
            ):
                c_start = sent_tok_offsets[(rep_sent, int(rep_pos[0]))][0]
                c_end = sent_tok_offsets[(rep_sent, int(rep_pos[1]) - 1)][1]
                first_anchor = TextAnchor(
                    source_doc_id=doc_id,
                    char_start=c_start,
                    char_end=c_end,
                    verbatim_quote=full_text[c_start:c_end],
                )
                if not canonical_name:
                    canonical_name = full_text[c_start:c_end]

            entities.append(
                L2Entity(
                    id=ent_id,
                    label=ent_type,
                    name=canonical_name or ent_id,
                    is_mature=True,
                    source_chunk_ids=[chunk_id],
                    text_anchor=first_anchor,
                )
            )
            doc_clusters.append(
                {
                    "entity_id": ent_id,
                    "mention_count": len(mentions),
                    "mention_names": sorted(
                        {
                            str(m.get("name", "")).strip()
                            for m in mentions
                            if m.get("name")
                        }
                    ),
                    "sentence_ids": sorted(ent_sent_sets[v_idx]),
                }
            )

        if doc_clusters:
            coref_clusters[doc_id] = doc_clusters

        for lbl in row.get("labels", []):
            h_idx = int(lbl["h"])
            t_idx = int(lbl["t"])
            raw_rel = str(lbl["r"])
            pred = rel_info.get(raw_rel, raw_rel)
            if h_idx not in ent_id_by_idx or t_idx not in ent_id_by_idx:
                continue
            observed_relations.add(pred)
            h_sents = ent_sent_sets.get(h_idx, set())
            t_sents = ent_sent_sets.get(t_idx, set())
            # Cross-sentence unless head and tail co-occur in at least one shared sentence
            is_local = bool(h_sents & t_sents)
            triples.append(
                L2Triple(
                    subject_id=ent_id_by_idx[h_idx],
                    predicate=pred,
                    object_id=ent_id_by_idx[t_idx],
                    confidence=1.0,
                    scope="local" if is_local else "global",
                    source_chunk_id=chunk_id,
                )
            )

    if schema is not None:
        active_schema = schema
    else:
        active_schema = build_redocred_schema(
            sorted(observed_relations),
            node_types=sorted(observed_node_types),
            relation_definitions={rel_info.get(k, k): v for k, v in rel_info.items()},
        )

    fp = compute_bundle_fingerprint(
        dataset_id="redocred",
        schema_config=active_schema,
        documents=documents,
        entities=entities,
        triples=triples,
        atoms=(),
        relations=(),
    )
    return BenchmarkBundle(
        dataset_id="redocred",
        tier="tier1_external",
        task_scope="l2_cross_sentence_re_and_coreference",
        language="en",
        schema_config=active_schema,
        documents=tuple(documents),
        chunks=tuple(chunks),
        entities=tuple(entities),
        triples=tuple(triples),
        evaluation_regime="full_document_haystack",
        document_ids=tuple(doc_ids),
        dataset_fingerprint=fp,
        metadata={
            "document_count": len(documents),
            "coreference_clusters": coref_clusters,
            "local_triple_count": sum(1 for t in triples if t.scope == "local"),
            "global_triple_count": sum(1 for t in triples if t.scope == "global"),
        },
    )


__all__ = [
    "REDOCRED_DEFAULT_NODE_DEFINITIONS",
    "build_redocred_schema",
    "load_redocred",
]
