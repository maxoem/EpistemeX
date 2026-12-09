"""Full-split SciFact scientific claim verification and rationale grounding adapter.

Explicitly scoped as **Scientific Claim Verification & Rationale Grounding**
(``task_scope="l3_claim_verification_grounding"``) rather than multi-node
argument-graph extraction, removing the legacy ``limit=5`` truncation.

References
----------
.. [1] Wadden, D., Lin, S., Lo, K., Wang, L. L., van Zuylen, M., Cohan, A.,
   & Hajishirzi, H. (2020). Fact or Fiction: Verifying Scientific Claims.
   *EMNLP*, 7534–7550.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from episteme_contracts.domain import L1Chunk, L1Document, TextAnchor
from episteme_contracts.evaluation import (
    GraphQABenchmarkReference,
    GraphQAItem,
    GraphQAVerdict,
)
from episteme_contracts.schema import SchemaConfig

from episteme_eval.benchmarks.base import BenchmarkBundle, compute_bundle_fingerprint
from episteme_eval.evaluators.retrieval import RetrievalQuerySpec

SCIFACT_SCHEMA: SchemaConfig = SchemaConfig(
    version="scifact-1.0",
    component_types=["Claim", "EvidenceRationale"],
    argument_relation_types=["SUPPORTS_ARG", "ATTACKS"],
    component_definitions={
        "Claim": "Scientific assertion requiring empirical verification.",
        "EvidenceRationale": "Abstract sentence supporting or refuting a claim.",
    },
    argument_relation_definitions={
        "SUPPORTS_ARG": "Rationale supports the scientific claim.",
        "ATTACKS": "Rationale refutes the scientific claim.",
    },
    relation_polarities={"SUPPORTS_ARG": 1, "ATTACKS": -1},
    component_partitions={"Claim": "A", "EvidenceRationale": "B"},
    symmetric_relations=frozenset(),
    inverse_relations={},
    functional_relations=frozenset(),
)

_SCIFACT_VERDICT_MAP: dict[str, GraphQAVerdict] = {
    "SUPPORT": "Supported",
    "SUPPORTED": "Supported",
    "CONTRADICT": "Refuted",
    "REFUTES": "Refuted",
    "REFUTED": "Refuted",
    "NOT_ENOUGH_INFO": "Insufficient Evidence",
    "NEI": "Insufficient Evidence",
}


def _resolve_claim_verdict(evidence_map: dict[str, Any]) -> GraphQAVerdict:
    """Resolve SciFact document-evidence map into ternary verdict."""
    labels: set[str] = set()
    for entries in evidence_map.values():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            lbl = str(entry.get("label") or "").strip().upper()
            if lbl:
                labels.add(lbl)
    if any(lbl in {"SUPPORT", "SUPPORTED"} for lbl in labels):
        return "Supported"
    if any(lbl in {"CONTRADICT", "REFUTES", "REFUTED"} for lbl in labels):
        return "Refuted"
    return "Insufficient Evidence"


def load_scifact(
    claims_path: str | Path,
    *,
    corpus_path: str | Path | None = None,
    limit: int | None = None,
    schema: SchemaConfig | None = None,
) -> BenchmarkBundle:
    """Load full SciFact claims (and optional corpus abstracts) into a :class:`BenchmarkBundle`.

    Parameters
    ----------
    claims_path : str or Path
        Filesystem path to SciFact ``claims_dev.jsonl`` / ``claims_train.jsonl``.
    corpus_path : str or Path or None, optional
        Optional path to SciFact ``corpus.jsonl`` containing abstract sentences.
    limit : int or None, optional
        Optional claim cap for smoke tests; defaults to ``None`` (full split).
    schema : SchemaConfig or None, optional
        Optional schema override; defaults to :data:`SCIFACT_SCHEMA`.

    Returns
    -------
    BenchmarkBundle
        Bundle scoped to ``l3_claim_verification_grounding`` carrying both
        ``retrieval_queries`` and ``qa_reference`` with gold rationale spans.
    """
    claims_file = Path(claims_path)
    if not claims_file.is_file():
        raise FileNotFoundError(f"SciFact claims file not found: {claims_file}")

    corpus_by_doc: dict[str, dict[str, Any]] = {}
    documents: list[L1Document] = []
    chunks: list[L1Chunk] = []
    if corpus_path is not None:
        corpus_file = Path(corpus_path)
        if not corpus_file.is_file():
            raise FileNotFoundError(f"SciFact corpus file not found: {corpus_file}")
        for line in corpus_file.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            did = str(row["doc_id"])
            corpus_by_doc[did] = row
            title = str(row.get("title") or did)
            abstract_sents = [str(s) for s in row.get("abstract", [])]
            prefix = f"{title}\n"
            sent_offsets: list[tuple[int, int]] = []
            cursor = len(prefix)
            for s_idx, sent in enumerate(abstract_sents):
                if s_idx > 0:
                    cursor += 1
                sent_offsets.append((cursor, cursor + len(sent)))
                cursor += len(sent)
            full_text = prefix + " ".join(abstract_sents)
            row["_sent_offsets"] = sent_offsets
            chunk_id = f"{did}::chunk_0"
            documents.append(
                L1Document(
                    id=did,
                    title=title,
                    source_path=str(corpus_file),
                    chapter_count=1,
                    chunk_count=1,
                    metadata={"dataset": "scifact"},
                )
            )
            chunks.append(
                L1Chunk(
                    id=chunk_id,
                    text=full_text,
                    source_doc_id=did,
                    sequence_index=0,
                    token_count=len(full_text.split()),
                    text_anchor=TextAnchor(
                        source_doc_id=did,
                        char_start=0,
                        char_end=len(full_text),
                        verbatim_quote=full_text,
                    ),
                )
            )

    claim_lines = [
        ln.strip()
        for ln in claims_file.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    if limit is not None:
        claim_lines = claim_lines[: max(0, int(limit))]

    retrieval_queries: list[RetrievalQuerySpec] = []
    qa_items: list[GraphQAItem] = []
    cluster_ids: list[str] = []

    for idx, line in enumerate(claim_lines):
        row = json.loads(line)
        claim_id = str(row.get("id") or f"scifact_{idx}")
        claim_text = str(row.get("claim") or "").strip()
        evidence: dict[str, Any] = dict(row.get("evidence") or {})
        cited_doc_ids = [str(d) for d in row.get("cited_doc_ids", [])]
        gold_doc_ids = tuple(sorted({str(d) for d in evidence}))
        verdict = _resolve_claim_verdict(evidence)

        supporting_facts: list[str] = []
        gold_passages: list[str] = []
        gold_spans: list[TextAnchor] = []
        for did in gold_doc_ids:
            doc_obj = corpus_by_doc.get(did)
            if doc_obj is None:
                continue
            abstract_sents = [str(s) for s in doc_obj.get("abstract", [])]
            sent_offsets: list[tuple[int, int]] = doc_obj.get("_sent_offsets", [])
            gold_passages.append(" ".join(abstract_sents))
            for ev_entry in evidence.get(did, []):
                for sent_idx in ev_entry.get("sentences", []):
                    s_i = int(sent_idx)
                    if 0 <= s_i < len(abstract_sents):
                        sent_text = abstract_sents[s_i]
                        supporting_facts.append(sent_text)
                        c_start, c_end = (
                            sent_offsets[s_i]
                            if s_i < len(sent_offsets)
                            else (None, None)
                        )
                        gold_spans.append(
                            TextAnchor(
                                source_doc_id=did,
                                char_start=c_start,
                                char_end=c_end,
                                verbatim_quote=sent_text,
                            )
                        )

        retrieval_queries.append(
            RetrievalQuerySpec(
                query_id=claim_id,
                query_text=claim_text,
                gold_target_ids=gold_doc_ids or tuple(cited_doc_ids),
                gold_spans=tuple(gold_spans),
            )
        )
        cluster_doc = gold_doc_ids[0] if gold_doc_ids else claim_id
        cluster_ids.append(cluster_doc)
        qa_items.append(
            GraphQAItem(
                query_id=claim_id,
                query=claim_text,
                gold_answer=verdict,
                supporting_facts=tuple(dict.fromkeys(supporting_facts)),
                reasoning_hop_count=1,
                expected_conclusion_polarity=verdict,
                document_id=cluster_doc,
                target_claim_text=claim_text,
                gold_passages=tuple(dict.fromkeys(gold_passages)),
                slice_tags=("claim_verification",),
            )
        )

    qa_ref = GraphQABenchmarkReference(
        dataset_id="scifact",
        corpus_regime="closed_book_stratified",
        items=tuple(qa_items),
        upper_bound_kind="gold_passages",
    )
    active_schema = schema or SCIFACT_SCHEMA
    fp = compute_bundle_fingerprint(
        dataset_id="scifact",
        schema_config=active_schema,
        documents=documents,
        entities=(),
        triples=(),
        atoms=(),
        relations=(),
        qa_reference=qa_ref,
    )
    return BenchmarkBundle(
        dataset_id="scifact",
        tier="tier1_external",
        task_scope="l3_claim_verification_grounding",
        language="en",
        schema_config=active_schema,
        documents=tuple(documents),
        chunks=tuple(chunks),
        qa_reference=qa_ref,
        retrieval_queries=tuple(retrieval_queries),
        evaluation_regime="full_document_haystack",
        document_ids=tuple(dict.fromkeys(cluster_ids)),
        dataset_fingerprint=fp,
        metadata={
            "claim_count": len(qa_items),
            "corpus_doc_count": len(documents),
        },
    )


__all__ = [
    "SCIFACT_SCHEMA",
    "load_scifact",
]
