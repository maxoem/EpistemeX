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
from collections import Counter
from pathlib import Path
from typing import Any, Literal

from episteme_contracts.benchmarks import (
    SCIERC_ENTITY_DEFINITIONS,
    SCIERC_RELATION_DEFINITIONS,
    SCIERC_SCHEMA,
)
from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TextAnchor,
)
from episteme_contracts.schema import SchemaConfig

from episteme_eval.benchmarks.base import BenchmarkBundle, compute_bundle_fingerprint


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


def _collapse_mentions_to_entities(
    *,
    doc_id: str,
    chunk_id: str,
    entity_by_span: dict[tuple[int, int], L2Entity],
    clusters_raw: list[list[list[int]]],
    tok_to_sent: dict[int, int],
) -> tuple[
    list[L2Entity],
    dict[tuple[int, int], L2Entity],
    dict[str, set[int]],
    list[dict[str, Any]],
]:
    """Collapse mention-level spans into canonical cluster entities (``vertexSet`` semantics)."""
    spans = sorted(entity_by_span.keys())
    parent: dict[tuple[int, int], tuple[int, int]] = {s: s for s in spans}

    def _find(x: tuple[int, int]) -> tuple[int, int]:
        """Return union-find representative with path compression."""
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def _union(a: tuple[int, int], b: tuple[int, int]) -> None:
        """Merge two span components deterministically."""
        ra, rb = _find(a), _find(b)
        if ra == rb:
            return
        if ra < rb:
            parent[rb] = ra
        else:
            parent[ra] = rb

    for cluster in clusters_raw:
        member_spans = [
            (int(pair[0]), int(pair[1]))
            for pair in cluster
            if (int(pair[0]), int(pair[1])) in entity_by_span
        ]
        if len(member_spans) < 2:
            continue
        first = member_spans[0]
        for other in member_spans[1:]:
            _union(first, other)

    grouped: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for s in spans:
        grouped.setdefault(_find(s), []).append(s)

    ordered_components = sorted(
        (sorted(members) for members in grouped.values()),
        key=lambda members: members[0],
    )

    canonical_entities: list[L2Entity] = []
    span_to_canonical: dict[tuple[int, int], L2Entity] = {}
    cluster_sent_sets: dict[str, set[int]] = {}
    doc_cluster_meta: list[dict[str, Any]] = []

    for c_idx, member_spans in enumerate(ordered_components):
        member_ents = [entity_by_span[s] for s in member_spans]
        non_generic = [e for e in member_ents if e.label != "Generic"]
        label_pool = non_generic if non_generic else member_ents

        label_counts = Counter(e.label for e in label_pool)
        # Most frequent label; tie-break by earliest span order
        best_label = max(
            (e.label for e in label_pool),
            key=lambda lbl: (
                label_counts[lbl],
                -next(i for i, e in enumerate(label_pool) if e.label == lbl),
            ),
        )
        # Longest surface name among preferred pool; tie-break by earliest span
        canonical_src = max(
            enumerate(label_pool),
            key=lambda pair: (len(pair[1].name), -pair[0]),
        )[1]

        ent_id = f"{doc_id}::cluster_{c_idx}"
        canonical = L2Entity(
            id=ent_id,
            label=best_label,
            name=canonical_src.name,
            is_mature=True,
            source_chunk_ids=[chunk_id],
            text_anchor=canonical_src.text_anchor,
        )
        canonical_entities.append(canonical)
        for s in member_spans:
            span_to_canonical[s] = canonical

        sent_set = {tok_to_sent[s[0]] for s in member_spans if s[0] in tok_to_sent}
        cluster_sent_sets[ent_id] = sent_set
        doc_cluster_meta.append(
            {
                "entity_id": ent_id,
                "mention_ids": [e.id for e in member_ents],
                "mention_names": sorted({e.name for e in member_ents if e.name}),
                "sentence_ids": sorted(sent_set),
            }
        )

    return canonical_entities, span_to_canonical, cluster_sent_sets, doc_cluster_meta


def load_scierc(
    path: str | Path,
    *,
    limit: int | None = None,
    schema: SchemaConfig | None = None,
    granularity: Literal["entity", "mention"] = "entity",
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
    granularity : {"entity", "mention"}, default "entity"
        When ``"entity"``, collapses ``clusters`` into canonical cluster-level
        :class:`L2Entity` records and deduplicated entity-level :class:`L2Triple`
        edges matching Re-DocRED ``vertexSet`` semantics. When ``"mention"``,
        emits unmerged mention-level entities and triples.

    Returns
    -------
    BenchmarkBundle
        Complete normalized SciERC bundle with documents, chunks, entities,
        triples, and coreference clusters.

    Raises
    ------
    FileNotFoundError
        If ``path`` does not exist.
    ValueError
        If ``granularity`` is not ``"entity"`` or ``"mention"``.
    """
    if granularity not in ("entity", "mention"):
        raise ValueError(
            f"Unsupported SciERC granularity {granularity!r}; expected 'entity' or 'mention'."
        )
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
    coref_clusters: dict[str, list[Any]] = {}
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
                entity_by_span[(t_start, t_end)] = entity
                if granularity == "mention":
                    entities.append(entity)

        if granularity == "entity":
            (
                canonical_ents,
                span_to_canonical,
                cluster_sent_sets,
                doc_cluster_meta,
            ) = _collapse_mentions_to_entities(
                doc_id=doc_id,
                chunk_id=chunk_id,
                entity_by_span=entity_by_span,
                clusters_raw=clusters_raw,
                tok_to_sent=tok_to_sent,
            )
            entities.extend(canonical_ents)
            seen_entity_triples: set[tuple[str, str, str]] = set()
            for rel_list in rel_by_sent:
                for rel in rel_list:
                    s1, e1, s2, e2, rel_type = (
                        int(rel[0]),
                        int(rel[1]),
                        int(rel[2]),
                        int(rel[3]),
                        str(rel[4]),
                    )
                    head = span_to_canonical.get((s1, e1))
                    tail = span_to_canonical.get((s2, e2))
                    if head is None or tail is None or head.id == tail.id:
                        continue
                    triple_key = (head.id, rel_type, tail.id)
                    if triple_key in seen_entity_triples:
                        continue
                    seen_entity_triples.add(triple_key)
                    h_sents = cluster_sent_sets.get(head.id, set())
                    t_sents = cluster_sent_sets.get(tail.id, set())
                    is_local = bool(h_sents & t_sents)
                    triples.append(
                        L2Triple(
                            subject_id=head.id,
                            predicate=rel_type,
                            object_id=tail.id,
                            confidence=1.0,
                            scope="local" if is_local else "global",
                            source_chunk_id=chunk_id,
                        )
                    )
            if doc_cluster_meta:
                coref_clusters[doc_id] = doc_cluster_meta
        else:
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
            "granularity": granularity,
            "coreference_clusters": coref_clusters,
        },
    )


__all__ = [
    "SCIERC_ENTITY_DEFINITIONS",
    "SCIERC_RELATION_DEFINITIONS",
    "SCIERC_SCHEMA",
    "load_scierc",
]
