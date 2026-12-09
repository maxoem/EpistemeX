"""Tier-2 schema-agnostic Graph-QA benchmark adapters (QASPER, MuSiQue, post-cutoff & counterfactual).

Produces :class:`BenchmarkBundle` instances carrying :class:`GraphQABenchmarkReference`,
``canonical_closed_book_mask`` memorization stratification, ``gold_passages``
for Condition 5 ``GoldGraphOrOracleRetriever`` upper bounds, and deterministic
counterfactual entity anonymization.

References
----------
.. [1] Dasigi, P., Lo, K., Beltagy, I., Cohan, A., Smith, N. A., & Gardner, M.
   (2021). A Dataset of Information-Seeking Questions and Answers Anchored in
   Research Papers (*QASPER*). *NAACL*, 4599–4610.
.. [2] Trivedi, H., Balasubramanian, N., Khot, T., & Sabharwal, A. (2022).
   MuSiQue: Multihop Questions via Single-hop Question Composition. *TACL*,
   10, 539–554.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from episteme_contracts.domain import L1Chunk, L1Document, TextAnchor
from episteme_contracts.evaluation import (
    GraphQABenchmarkReference,
    GraphQACorpusRegime,
    GraphQAItem,
)
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig

from episteme_eval.benchmarks.base import BenchmarkBundle, compute_bundle_fingerprint


def _extract_qasper_answer(ans_obj: Mapping[str, Any]) -> tuple[str, tuple[str, ...]]:
    """Extract canonical answer string and evidence paragraphs from a QASPER answer record."""
    inner = (
        ans_obj.get("answer") if isinstance(ans_obj.get("answer"), Mapping) else ans_obj
    )
    if not isinstance(inner, Mapping):
        return "", ()
    evidence = tuple(
        str(e).strip() for e in inner.get("evidence", []) if str(e).strip()
    )
    if inner.get("unanswerable"):
        return "Insufficient Evidence", evidence
    yes_no = inner.get("yes_no")
    if isinstance(yes_no, bool):
        return ("Yes" if yes_no else "No"), evidence
    free_form = str(inner.get("free_form_answer") or "").strip()
    if free_form:
        return free_form, evidence
    spans = [
        str(s).strip() for s in inner.get("extractive_spans", []) if str(s).strip()
    ]
    return "; ".join(spans), evidence


def load_qasper(
    path: str | Path,
    *,
    canonical_closed_book_mask: Mapping[str, bool] | None = None,
    canonical_mask_reader_fingerprint: str | None = None,
    upper_bound_kind: Literal["gold_graph", "gold_passages"] = "gold_passages",
    limit: int | None = None,
    schema: SchemaConfig | None = None,
) -> BenchmarkBundle:
    """Load a QASPER JSON split into a Tier-2 Graph-QA :class:`BenchmarkBundle`.

    Parameters
    ----------
    path : str or Path
        Path to QASPER JSON file (keyed by paper ID or list of paper records).
    canonical_closed_book_mask : Mapping of str to bool or None, optional
        Pinned ``{query_id: is_memorized}`` mask from canonical ``ClosedBook`` run.
    canonical_mask_reader_fingerprint : str or None, optional
        Fingerprint of the canonical reader LLM that produced the mask.
    upper_bound_kind : {"gold_graph", "gold_passages"}, default "gold_passages"
        Explicit Condition 5 upper-bound classification.
    limit : int or None, optional
        Optional paper limit; defaults to ``None`` (full split).
    schema : SchemaConfig or None, optional
        Optional schema override; defaults to :data:`DEFAULT_SCHEMA`.

    Returns
    -------
    BenchmarkBundle
        Normalized QASPER bundle for 5-condition Graph-QA evaluation.
    """
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"QASPER dataset file not found: {file_path}")

    raw_data = json.loads(file_path.read_text(encoding="utf-8"))
    if isinstance(raw_data, Mapping):
        paper_items = [(str(pid), dict(val)) for pid, val in raw_data.items()]
    else:
        paper_items = [
            (str(row.get("paper_id") or row.get("id") or f"qasper_{i}"), dict(row))
            for i, row in enumerate(raw_data)
        ]
    if limit is not None:
        paper_items = paper_items[: max(0, int(limit))]

    documents: list[L1Document] = []
    chunks: list[L1Chunk] = []
    qa_items: list[GraphQAItem] = []
    doc_ids: list[str] = []

    for paper_id, paper in paper_items:
        doc_ids.append(paper_id)
        title = str(paper.get("title") or paper_id)
        abstract = str(paper.get("abstract") or "").strip()
        full_text_sections = paper.get("full_text", [])

        section_texts: list[str] = []
        if abstract:
            section_texts.append(abstract)
        for sec in full_text_sections:
            sec_name = str(sec.get("section_name") or "").strip()
            paras = [
                str(p).strip() for p in sec.get("paragraphs", []) if str(p).strip()
            ]
            if sec_name or paras:
                block = (
                    f"{sec_name}\n" + "\n".join(paras) if sec_name else "\n".join(paras)
                )
                section_texts.append(block.strip())

        for s_idx, sec_txt in enumerate(section_texts):
            chunks.append(
                L1Chunk(
                    id=f"{paper_id}::sec_{s_idx}",
                    text=sec_txt,
                    source_doc_id=paper_id,
                    sequence_index=s_idx,
                    token_count=len(sec_txt.split()),
                    text_anchor=TextAnchor(
                        source_doc_id=paper_id,
                        verbatim_quote=sec_txt,
                    ),
                )
            )

        documents.append(
            L1Document(
                id=paper_id,
                title=title,
                source_path=str(file_path),
                chapter_count=max(1, len(section_texts)),
                chunk_count=len(section_texts),
                metadata={"dataset": "qasper"},
            )
        )

        for q_idx, q_obj in enumerate(paper.get("qas", [])):
            qid = str(q_obj.get("question_id") or f"{paper_id}::q_{q_idx}")
            q_text = str(q_obj.get("question") or "").strip()
            answers = list(q_obj.get("answers", []))
            gold_answer = ""
            evidence: tuple[str, ...] = ()
            for cand in answers:
                ans_str, ev = _extract_qasper_answer(cand)
                if ans_str:
                    gold_answer = ans_str
                    evidence = ev
                    break
            if not q_text or not gold_answer:
                continue

            qa_items.append(
                GraphQAItem(
                    query_id=qid,
                    query=q_text,
                    gold_answer=gold_answer,
                    supporting_facts=evidence,
                    reasoning_hop_count=max(1, min(3, len(evidence) or 1)),
                    document_id=paper_id,
                    gold_passages=evidence,
                    slice_tags=("qasper", "scientific_paper_qa"),
                )
            )

    qa_ref = GraphQABenchmarkReference(
        dataset_id="qasper",
        corpus_regime="closed_book_stratified",
        items=tuple(qa_items),
        canonical_closed_book_mask=(
            dict(canonical_closed_book_mask)
            if canonical_closed_book_mask is not None
            else None
        ),
        canonical_mask_reader_fingerprint=canonical_mask_reader_fingerprint,
        upper_bound_kind=upper_bound_kind,
    )
    active_schema = schema or DEFAULT_SCHEMA
    fp = compute_bundle_fingerprint(
        dataset_id="qasper",
        schema_config=active_schema,
        documents=documents,
        entities=(),
        triples=(),
        atoms=(),
        relations=(),
        qa_reference=qa_ref,
    )
    return BenchmarkBundle(
        dataset_id="qasper",
        tier="tier2_graph_qa",
        task_scope="e2e_schema_agnostic_graph_qa",
        language="en",
        schema_config=active_schema,
        documents=tuple(documents),
        chunks=tuple(chunks),
        qa_reference=qa_ref,
        evaluation_regime="full_document_haystack",
        document_ids=tuple(doc_ids),
        dataset_fingerprint=fp,
        metadata={"paper_count": len(documents), "query_count": len(qa_items)},
    )


def load_musique(
    path: str | Path,
    *,
    canonical_closed_book_mask: Mapping[str, bool] | None = None,
    canonical_mask_reader_fingerprint: str | None = None,
    upper_bound_kind: Literal["gold_graph", "gold_passages"] = "gold_passages",
    limit: int | None = None,
    schema: SchemaConfig | None = None,
) -> BenchmarkBundle:
    """Load a MuSiQue multi-hop QA JSON/JSONL split into a Tier-2 :class:`BenchmarkBundle`.

    Parameters
    ----------
    path : str or Path
        Path to MuSiQue JSONL or JSON array file.
    canonical_closed_book_mask : Mapping of str to bool or None, optional
        Pinned ``{query_id: is_memorized}`` mask from canonical ``ClosedBook`` run.
    canonical_mask_reader_fingerprint : str or None, optional
        Fingerprint of the canonical reader LLM that produced the mask.
    upper_bound_kind : {"gold_graph", "gold_passages"}, default "gold_passages"
        Explicit Condition 5 upper-bound classification.
    limit : int or None, optional
        Optional question cap; defaults to ``None`` (full split).
    schema : SchemaConfig or None, optional
        Optional schema override; defaults to :data:`DEFAULT_SCHEMA`.

    Returns
    -------
    BenchmarkBundle
        Normalized MuSiQue multi-hop bundle.
    """
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"MuSiQue dataset file not found: {file_path}")

    raw_text = file_path.read_text(encoding="utf-8").strip()
    if raw_text.startswith("["):
        rows: list[dict[str, Any]] = json.loads(raw_text)
    else:
        rows = [json.loads(line) for line in raw_text.splitlines() if line.strip()]
    if limit is not None:
        rows = rows[: max(0, int(limit))]

    documents: list[L1Document] = []
    chunks: list[L1Chunk] = []
    qa_items: list[GraphQAItem] = []
    doc_ids: list[str] = []

    for idx, row in enumerate(rows):
        qid = str(row.get("id") or f"musique_{idx}")
        doc_id = str(row.get("document_id") or qid)
        doc_ids.append(doc_id)
        paragraphs = list(row.get("paragraphs", []))

        gold_passages: list[str] = []
        for p_idx, para in enumerate(paragraphs):
            title = str(para.get("title") or "")
            p_text = str(para.get("paragraph_text") or para.get("text") or "").strip()
            formatted = f"{title}: {p_text}" if title else p_text
            if formatted:
                chunks.append(
                    L1Chunk(
                        id=f"{doc_id}::para_{p_idx}",
                        text=formatted,
                        source_doc_id=doc_id,
                        sequence_index=p_idx,
                        token_count=len(formatted.split()),
                        text_anchor=TextAnchor(
                            source_doc_id=doc_id,
                            verbatim_quote=formatted,
                        ),
                    )
                )
            if para.get("is_supporting"):
                gold_passages.append(formatted)

        documents.append(
            L1Document(
                id=doc_id,
                title=qid,
                source_path=str(file_path),
                chapter_count=1,
                chunk_count=len(paragraphs),
                metadata={"dataset": "musique"},
            )
        )

        decomp = list(row.get("question_decomposition", []))
        hop_count = max(1, len(decomp) or int(row.get("reasoning_hop_count", 2)))
        answer = str(row.get("answer") or "").strip()
        if not row.get("answerable", True):
            answer = "Insufficient Evidence"
        question = str(row.get("question") or "").strip()
        if not question:
            continue

        qa_items.append(
            GraphQAItem(
                query_id=qid,
                query=question,
                gold_answer=answer,
                supporting_facts=tuple(gold_passages),
                reasoning_hop_count=hop_count,
                document_id=doc_id,
                gold_passages=tuple(gold_passages),
                slice_tags=("musique", "multi_hop") if hop_count >= 2 else ("musique",),
            )
        )

    qa_ref = GraphQABenchmarkReference(
        dataset_id="musique",
        corpus_regime="closed_book_stratified",
        items=tuple(qa_items),
        canonical_closed_book_mask=(
            dict(canonical_closed_book_mask)
            if canonical_closed_book_mask is not None
            else None
        ),
        canonical_mask_reader_fingerprint=canonical_mask_reader_fingerprint,
        upper_bound_kind=upper_bound_kind,
    )
    active_schema = schema or DEFAULT_SCHEMA
    fp = compute_bundle_fingerprint(
        dataset_id="musique",
        schema_config=active_schema,
        documents=documents,
        entities=(),
        triples=(),
        atoms=(),
        relations=(),
        qa_reference=qa_ref,
    )
    return BenchmarkBundle(
        dataset_id="musique",
        tier="tier2_graph_qa",
        task_scope="e2e_multi_hop_graph_qa",
        language="en",
        schema_config=active_schema,
        documents=tuple(documents),
        chunks=tuple(chunks),
        qa_reference=qa_ref,
        evaluation_regime="full_document_haystack",
        document_ids=tuple(dict.fromkeys(doc_ids)),
        dataset_fingerprint=fp,
        metadata={"query_count": len(qa_items)},
    )


def load_post_cutoff_or_counterfactual_qa(
    path: str | Path,
    *,
    corpus_regime: Literal["post_cutoff", "counterfactual"] = "post_cutoff",
    dataset_id: str | None = None,
    upper_bound_kind: Literal["gold_graph", "gold_passages"] = "gold_passages",
    min_publication_year: int = 2025,
    limit: int | None = None,
    schema: SchemaConfig | None = None,
) -> BenchmarkBundle:
    """Load post-cutoff (2025–2026) or counterfactual zero-memorization QA splits.

    Enforces strict leakage guards:
    - For ``corpus_regime="post_cutoff"``, every document/item must declare a
      ``publication_year >= min_publication_year`` (default ``2025``).
    - For ``corpus_regime="counterfactual"``, requires a non-empty
      ``anonymized_entity_map`` in each record or top-level manifest.
    """
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(
            f"Post-cutoff/counterfactual QA file not found: {file_path}"
        )

    raw_text = file_path.read_text(encoding="utf-8").strip()
    top_entity_map: dict[str, str] = {}
    if raw_text.startswith("{"):
        payload: dict[str, Any] = json.loads(raw_text)
        rows = list(payload.get("items", []))
        top_entity_map = {
            str(k): str(v)
            for k, v in dict(payload.get("anonymized_entity_map", {})).items()
        }
    elif raw_text.startswith("["):
        rows = json.loads(raw_text)
    else:
        rows = [json.loads(ln) for ln in raw_text.splitlines() if ln.strip()]

    if limit is not None:
        rows = rows[: max(0, int(limit))]

    resolved_id = dataset_id or f"graph_qa_{corpus_regime}"
    documents: list[L1Document] = []
    chunks: list[L1Chunk] = []
    qa_items: list[GraphQAItem] = []
    doc_ids: list[str] = []

    for idx, row in enumerate(rows):
        doc_id = str(
            row.get("document_id") or row.get("query_id") or f"{resolved_id}_{idx}"
        )
        if corpus_regime == "post_cutoff":
            pub_year = row.get("publication_year")
            if pub_year is None or int(pub_year) < min_publication_year:
                raise ValueError(
                    f"Post-cutoff QA item '{doc_id}' violates min_publication_year="
                    f"{min_publication_year}: got {pub_year!r}."
                )
        else:
            row_map = row.get("anonymized_entity_map") or top_entity_map
            if not row_map:
                raise ValueError(
                    f"Counterfactual QA item '{doc_id}' requires non-empty 'anonymized_entity_map'."
                )

        doc_ids.append(doc_id)
        passages = [str(p) for p in row.get("passages", row.get("gold_passages", []))]
        for p_idx, p_text in enumerate(passages):
            chunks.append(
                L1Chunk(
                    id=f"{doc_id}::chunk_{p_idx}",
                    text=p_text,
                    source_doc_id=doc_id,
                    sequence_index=p_idx,
                    token_count=len(p_text.split()),
                    text_anchor=TextAnchor(
                        source_doc_id=doc_id,
                        verbatim_quote=p_text,
                    ),
                )
            )
        documents.append(
            L1Document(
                id=doc_id,
                title=str(row.get("title") or doc_id),
                source_path=str(file_path),
                chapter_count=1,
                chunk_count=len(passages),
                metadata={
                    "corpus_regime": corpus_regime,
                    "publication_year": row.get("publication_year"),
                },
            )
        )

        qid = str(row.get("query_id") or f"{doc_id}::q_{idx}")
        qa_items.append(
            GraphQAItem(
                query_id=qid,
                query=str(row["query"]),
                gold_answer=str(row["gold_answer"]),
                supporting_facts=tuple(
                    str(f) for f in row.get("supporting_facts", passages)
                ),
                reasoning_hop_count=max(1, int(row.get("reasoning_hop_count", 2))),
                expected_conclusion_polarity=row.get("expected_conclusion_polarity"),
                document_id=doc_id,
                gold_passages=tuple(str(p) for p in row.get("gold_passages", passages)),
                slice_tags=(
                    corpus_regime,
                    *tuple(str(t) for t in row.get("slice_tags", ())),
                ),
            )
        )

    qa_regime: GraphQACorpusRegime = corpus_regime
    qa_ref = GraphQABenchmarkReference(
        dataset_id=resolved_id,
        corpus_regime=qa_regime,
        items=tuple(qa_items),
        upper_bound_kind=upper_bound_kind,
    )
    active_schema = schema or DEFAULT_SCHEMA
    fp = compute_bundle_fingerprint(
        dataset_id=resolved_id,
        schema_config=active_schema,
        documents=documents,
        entities=(),
        triples=(),
        atoms=(),
        relations=(),
        qa_reference=qa_ref,
    )
    return BenchmarkBundle(
        dataset_id=resolved_id,
        tier="tier2_graph_qa",
        task_scope="e2e_zero_memorization_graph_qa",
        language="en",
        schema_config=active_schema,
        documents=tuple(documents),
        chunks=tuple(chunks),
        qa_reference=qa_ref,
        evaluation_regime="full_document_haystack",
        document_ids=tuple(dict.fromkeys(doc_ids)),
        dataset_fingerprint=fp,
        metadata={
            "corpus_regime": corpus_regime,
            "query_count": len(qa_items),
        },
    )


def _rewrite_text(text: str, replacements: Mapping[str, str]) -> str:
    """Apply deterministic longest-match-first entity anonymization."""
    updated = text
    for src in sorted(replacements.keys(), key=len, reverse=True):
        dst = replacements[src]
        pattern = re.compile(rf"\b{re.escape(src)}\b")
        updated = pattern.sub(dst, updated)
    return updated


def anonymize_qa_bundle_counterfactual(
    bundle: BenchmarkBundle,
    entity_replacements: Mapping[str, str],
    *,
    dataset_id: str | None = None,
) -> BenchmarkBundle:
    """Create a counterfactual entity-anonymized split from an existing QA bundle.

    Parameters
    ----------
    bundle : BenchmarkBundle
        Source Tier-2 QA benchmark bundle.
    entity_replacements : Mapping of str to str
        Deterministic mapping from original entity strings to synthetic tokens
        (e.g., ``{"Alan Turing": "Entity_X19"}``).
    dataset_id : str or None, optional
        Optional target dataset ID (defaults to ``"{bundle.dataset_id}_counterfactual"``).

    Returns
    -------
    BenchmarkBundle
        Counterfactual bundle with ``qa_reference.corpus_regime == "counterfactual"``.
    """
    if not entity_replacements:
        raise ValueError(
            "entity_replacements must be non-empty for counterfactual splits."
        )

    new_chunks = tuple(
        chunk.model_copy(
            update={
                "text": (rewritten := _rewrite_text(chunk.text, entity_replacements)),
                "token_count": len(rewritten.split()),
                "text_anchor": (
                    chunk.text_anchor.model_copy(
                        update={
                            "verbatim_quote": _rewrite_text(
                                chunk.text_anchor.verbatim_quote or chunk.text,
                                entity_replacements,
                            )
                        }
                    )
                    if chunk.text_anchor is not None
                    else None
                ),
            }
        )
        for chunk in bundle.chunks
    )

    new_qa_ref: GraphQABenchmarkReference | None = None
    if bundle.qa_reference is not None:
        new_items = tuple(
            item.model_copy(
                update={
                    "query": _rewrite_text(item.query, entity_replacements),
                    "gold_answer": _rewrite_text(item.gold_answer, entity_replacements),
                    "supporting_facts": tuple(
                        _rewrite_text(sf, entity_replacements)
                        for sf in item.supporting_facts
                    ),
                    "gold_passages": tuple(
                        _rewrite_text(gp, entity_replacements)
                        for gp in item.gold_passages
                    ),
                    "slice_tags": tuple(
                        dict.fromkeys([*item.slice_tags, "counterfactual"])
                    ),
                }
            )
            for item in bundle.qa_reference.items
        )
        new_qa_ref = bundle.qa_reference.model_copy(
            update={
                "dataset_id": dataset_id or f"{bundle.dataset_id}_counterfactual",
                "corpus_regime": "counterfactual",
                "items": new_items,
            }
        )

    target_id = dataset_id or f"{bundle.dataset_id}_counterfactual"
    fp = compute_bundle_fingerprint(
        dataset_id=target_id,
        schema_config=bundle.schema_config,
        documents=bundle.documents,
        entities=bundle.entities,
        triples=bundle.triples,
        atoms=bundle.atoms,
        relations=bundle.relations,
        qa_reference=new_qa_ref,
    )
    return bundle.model_copy(
        update={
            "dataset_id": target_id,
            "chunks": new_chunks,
            "qa_reference": new_qa_ref,
            "dataset_fingerprint": fp,
            "metadata": {
                **bundle.metadata,
                "corpus_regime": "counterfactual",
                "anonymized_entity_map": dict(entity_replacements),
            },
        }
    )


__all__ = [
    "anonymize_qa_bundle_counterfactual",
    "load_musique",
    "load_post_cutoff_or_counterfactual_qa",
    "load_qasper",
]
