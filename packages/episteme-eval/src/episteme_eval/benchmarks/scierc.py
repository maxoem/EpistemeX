"""Full-split SciERC benchmark adapter with closed ``SchemaConfig`` and coreference clusters.

Replaces the legacy ``limit=5`` stub and loads complete SciERC splits (default
``limit=None``) with character-accurate :class:`TextAnchor` spans, intra- and
cross-sentence triples, and coreference clusters.

References
----------
.. [1] Luan, Y., He, L., Ostendorf, M., & Hajishirzi, H. (2018). Multi-Task
   Identification of Entities, Relations, and Coreference for Scientific
   Knowledge Graph Construction. *EMNLP*, 3219–3232.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TextAnchor,
)
from episteme_contracts.schema import SchemaConfig

from episteme_eval.benchmarks.base import BenchmarkBundle, compute_bundle_fingerprint

SCIERC_ENTITY_DEFINITIONS: dict[str, str] = {
    "Task": "Scientific task, problem, or application objective.",
    "Method": "Algorithm, model, framework, technique, or system.",
    "Metric": "Quantitative evaluation measure or benchmark metric.",
    "Material": "Dataset, corpus, resource, or experimental input material.",
    "OtherScientificTerm": "General scientific concept or domain phenomenon.",
    "Generic": "Anaphoric or generic reference (e.g., 'it', 'the method').",
}

SCIERC_RELATION_DEFINITIONS: dict[str, str] = {
    "USED-FOR": "Method/material is used for a task or method.",
    "FEATURE-OF": "Property or sub-feature belonging to a target concept.",
    "HYPONYM-OF": "Specific term is a subtype or instance of a broader term.",
    "PART-OF": "Component or part belonging to a larger system or object.",
    "COMPARE": "Symmetric comparison or contrast between two entities.",
    "CONJUNCTION": "Symmetric coordination or conjunction of entities.",
    "EVALUATE-FOR": "Metric is used to evaluate a task or method.",
}

SCIERC_SCHEMA: SchemaConfig = SchemaConfig(
    version="scierc-1.0",
    node_types=list(SCIERC_ENTITY_DEFINITIONS.keys()),
    relation_types=list(SCIERC_RELATION_DEFINITIONS.keys()),
    node_definitions=dict(SCIERC_ENTITY_DEFINITIONS),
    relation_definitions=dict(SCIERC_RELATION_DEFINITIONS),
    relation_polarities={rel: 0 for rel in SCIERC_RELATION_DEFINITIONS},
    symmetric_relations=frozenset({"COMPARE", "CONJUNCTION"}),
    inverse_relations={},
    functional_relations=frozenset(),
)


def _compute_token_char_offsets(
    sentences: list[list[str]],
) -> tuple[str, list[tuple[int, int]]]:
    """Concatenate SciERC tokenized sentences and return per-token ``(char_start, char_end)``."""
    parts: list[str] = []
    offsets: list[tuple[int, int]] = []
    cursor = 0
    for s_idx, sent in enumerate(sentences):
        if s_idx > 0:
            parts.append(" ")
            cursor += 1
        for t_idx, tok in enumerate(sent):
            if t_idx > 0:
                parts.append(" ")
                cursor += 1
            start = cursor
            parts.append(tok)
            cursor += len(tok)
            offsets.append((start, cursor))
    return "".join(parts), offsets


def load_scierc(
    path: str | Path,
    *,
    limit: int | None = None,
    schema: SchemaConfig | None = None,
) -> BenchmarkBundle:
    """Load a full-split SciERC JSONL file into a typed :class:`BenchmarkBundle`.

    Parameters
    ----------
    path : str or Path
        Filesystem path to the SciERC JSONL file (e.g., ``test.json``).
    limit : int or None, optional
        Optional document cap for smoke tests; defaults to ``None`` (full split).
    schema : SchemaConfig or None, optional
        Optional custom schema override; defaults to :data:`SCIERC_SCHEMA`.

    Returns
    -------
    BenchmarkBundle
        Complete normalized SciERC bundle with documents, chunks, entities,
        triples, and coreference clusters.

    Raises
    ------
    FileNotFoundError
        If ``path`` does not exist.
    """
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"SciERC dataset file not found: {file_path}")

    active_schema = schema or SCIERC_SCHEMA
    raw_lines = [
        line.strip()
        for line in file_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if limit is not None:
        raw_lines = raw_lines[: max(0, int(limit))]

    documents: list[L1Document] = []
    chunks: list[L1Chunk] = []
    entities: list[L2Entity] = []
    triples: list[L2Triple] = []
    coref_clusters: dict[str, list[list[str]]] = {}
    doc_ids: list[str] = []

    for doc_idx, line in enumerate(raw_lines):
        row: dict[str, Any] = json.loads(line)
        doc_id = str(row.get("doc_key") or f"scierc_doc_{doc_idx}")
        doc_ids.append(doc_id)
        sentences: list[list[str]] = [list(s) for s in row.get("sentences", [])]
        ner_by_sent: list[list[list[Any]]] = list(row.get("ner", []))
        rel_by_sent: list[list[list[Any]]] = list(row.get("relations", []))
        clusters_raw: list[list[list[int]]] = list(row.get("clusters", []))

        full_text, tok_offsets = _compute_token_char_offsets(sentences)
        flat_tokens = [tok for sent in sentences for tok in sent]
        chunk_id = f"{doc_id}::chunk_0"

        documents.append(
            L1Document(
                id=doc_id,
                title=doc_id,
                source_path=str(file_path),
                chapter_count=1,
                chunk_count=1 if full_text else 0,
                metadata={"dataset": "scierc", "sentence_count": len(sentences)},
            )
        )
        if full_text:
            chunks.append(
                L1Chunk(
                    id=chunk_id,
                    text=full_text,
                    source_doc_id=doc_id,
                    sequence_index=0,
                    token_count=len(flat_tokens),
                    text_anchor=TextAnchor(
                        source_doc_id=doc_id,
                        char_start=0,
                        char_end=len(full_text),
                        verbatim_quote=full_text,
                    ),
                )
            )

        # Map (token_start, token_end) -> sentence index for local vs. global scope
        tok_to_sent: dict[int, int] = {}
        tok_cursor = 0
        for s_idx, sent in enumerate(sentences):
            for _ in sent:
                tok_to_sent[tok_cursor] = s_idx
                tok_cursor += 1

        entity_by_span: dict[tuple[int, int], L2Entity] = {}
        for ner_list in ner_by_sent:
            for span in ner_list:
                t_start, t_end, label = int(span[0]), int(span[1]), str(span[2])
                if t_start < 0 or t_end >= len(flat_tokens) or t_start > t_end:
                    continue
                ent_id = f"{doc_id}::ent_{t_start}_{t_end}"
                surface = " ".join(flat_tokens[t_start : t_end + 1])
                c_start = tok_offsets[t_start][0]
                c_end = tok_offsets[t_end][1]
                entity = L2Entity(
                    id=ent_id,
                    label=label,
                    name=surface,
                    is_mature=True,
                    source_chunk_ids=[chunk_id],
                    text_anchor=TextAnchor(
                        source_doc_id=doc_id,
                        char_start=c_start,
                        char_end=c_end,
                        verbatim_quote=full_text[c_start:c_end],
                    ),
                )
                entities.append(entity)
                entity_by_span[(t_start, t_end)] = entity

        for rel_list in rel_by_sent:
            for rel in rel_list:
                s1, e1, s2, e2, rel_type = (
                    int(rel[0]),
                    int(rel[1]),
                    int(rel[2]),
                    int(rel[3]),
                    str(rel[4]),
                )
                head = entity_by_span.get((s1, e1))
                tail = entity_by_span.get((s2, e2))
                if head is None or tail is None:
                    continue
                is_cross_sent = tok_to_sent.get(s1, -1) != tok_to_sent.get(s2, -1)
                triples.append(
                    L2Triple(
                        subject_id=head.id,
                        predicate=rel_type,
                        object_id=tail.id,
                        confidence=1.0,
                        scope="global" if is_cross_sent else "local",
                        source_chunk_id=chunk_id,
                    )
                )

        doc_clusters: list[list[str]] = []
        for cluster in clusters_raw:
            member_ids = [
                entity_by_span[(int(pair[0]), int(pair[1]))].id
                for pair in cluster
                if (int(pair[0]), int(pair[1])) in entity_by_span
            ]
            if member_ids:
                doc_clusters.append(member_ids)
        if doc_clusters:
            coref_clusters[doc_id] = doc_clusters

    fp = compute_bundle_fingerprint(
        dataset_id="scierc",
        schema_config=active_schema,
        documents=documents,
        entities=entities,
        triples=triples,
        atoms=(),
        relations=(),
    )
    return BenchmarkBundle(
        dataset_id="scierc",
        tier="tier1_external",
        task_scope="l2_ner_re_coreference",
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
        },
    )


__all__ = [
    "SCIERC_ENTITY_DEFINITIONS",
    "SCIERC_RELATION_DEFINITIONS",
    "SCIERC_SCHEMA",
    "load_scierc",
]
