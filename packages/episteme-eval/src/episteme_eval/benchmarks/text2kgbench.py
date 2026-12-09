"""Text2KGBench & KELM-sub Stage-2 ontology-conformance micro-benchmark adapter.

Explicitly scoped as a Stage-2 sentence/short-paragraph ontology-conformance
micro-benchmark supporting cross-schema transfer evaluation (``ISSUE-131 §2.5``).

References
----------
.. [1] Ghanem, H., & Cruz, C. (2025). Enhancing Knowledge Graph Construction:
   Evaluating with Emphasis on Hallucination, Omission, and Graph Similarity
   Metrics. *arXiv:2502.05239*.
.. [2] Han, J., Collier, N., Buntine, W., & Shareghi, E. (2023). PiVe: Prompting
   with Iterative Verification Improving Graph-Based Generative Capability of
   LLMs. *arXiv:2305.12392*.
.. [3] Mihindukulasooriya, N., Tiwari, S., Enguix, C. F., & Lata, K. (2023).
   Text2KGBench: A Benchmark for Ontology-Driven Knowledge Graph Generation from
   Text. *ISWC*, 247–265.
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
from episteme_contracts.schema import SchemaConfig

from episteme_eval.benchmarks.base import BenchmarkBundle, compute_bundle_fingerprint


def build_text2kgbench_schema(
    ontology_payload: Mapping[str, Any] | None = None,
    *,
    observed_relations: Sequence[str] = (),
    observed_concepts: Sequence[str] = (),
    schema_version: str = "text2kgbench-1.0",
) -> SchemaConfig:
    """Build a closed :class:`SchemaConfig` from Text2KGBench ontology JSON."""
    concepts: list[str] = []
    node_defs: dict[str, str] = {}
    relations: list[str] = []
    rel_defs: dict[str, str] = {}

    if ontology_payload is not None:
        for item in ontology_payload.get("concepts", []):
            if isinstance(item, Mapping):
                lbl = str(item.get("label") or item.get("qid") or "").strip()
                desc = str(item.get("description") or f"Ontology concept '{lbl}'.")
            else:
                lbl = str(item).strip()
                desc = f"Ontology concept '{lbl}'."
            if lbl and lbl not in node_defs:
                concepts.append(lbl)
                node_defs[lbl] = desc

        for item in ontology_payload.get("relations", []):
            if isinstance(item, Mapping):
                lbl = str(item.get("label") or item.get("pid") or "").strip()
                desc = str(item.get("description") or f"Ontology relation '{lbl}'.")
            else:
                lbl = str(item).strip()
                desc = f"Ontology relation '{lbl}'."
            if lbl and lbl not in rel_defs:
                relations.append(lbl)
                rel_defs[lbl] = desc

    for lbl in observed_concepts:
        s = str(lbl).strip()
        if s and s not in node_defs:
            concepts.append(s)
            node_defs[s] = f"Concept '{s}'."
    if not concepts:
        concepts = ["Entity"]
        node_defs["Entity"] = "Ontology-grounded entity."

    for rel in observed_relations:
        s = str(rel).strip()
        if s and s not in rel_defs:
            relations.append(s)
            rel_defs[s] = f"Ontology relation '{s}'."

    return SchemaConfig(
        version=schema_version,
        node_types=concepts,
        relation_types=relations,
        node_definitions=node_defs,
        relation_definitions=rel_defs,
        relation_polarities={r: 0 for r in relations},
        symmetric_relations=frozenset(),
        inverse_relations={},
        functional_relations=frozenset(),
    )


def _extract_triples(raw_triples: Sequence[Any]) -> list[tuple[str, str, str]]:
    """Normalize dict or list/tuple triple encodings into ``(sub, rel, obj)``."""
    parsed: list[tuple[str, str, str]] = []
    for entry in raw_triples:
        if isinstance(entry, Mapping):
            sub = str(
                entry.get("sub") or entry.get("subject") or entry.get("head") or ""
            ).strip()
            rel = str(
                entry.get("rel")
                or entry.get("predicate")
                or entry.get("relation")
                or ""
            ).strip()
            obj = str(
                entry.get("obj") or entry.get("object") or entry.get("tail") or ""
            ).strip()
            if sub and rel and obj:
                parsed.append((sub, rel, obj))
        elif isinstance(entry, (list, tuple)) and len(entry) >= 3:
            sub = str(entry[0]).strip()
            rel = str(entry[1]).strip()
            obj = str(entry[2]).strip()
            if sub and rel and obj:
                parsed.append((sub, rel, obj))
    return parsed


def load_text2kgbench(
    path: str | Path,
    *,
    ontology_path: str | Path | None = None,
    dataset_id: str = "text2kgbench",
    limit: int | None = None,
    schema: SchemaConfig | None = None,
) -> BenchmarkBundle:
    """Load Text2KGBench or KELM-sub JSON/JSONL into a Stage-2 :class:`BenchmarkBundle`.

    Parameters
    ----------
    path : str or Path
        Path to a Text2KGBench JSONL or KELM-sub JSON/JSONL file.
    ontology_path : str or Path or None, optional
        Optional Text2KGBench ontology JSON defining ``concepts`` and ``relations``.
    dataset_id : str, default "text2kgbench"
        Identifier string (e.g., ``"text2kgbench"`` or ``"kelm_sub"``).
    limit : int or None, optional
        Optional record cap; defaults to ``None`` (full split).
    schema : SchemaConfig or None, optional
        Optional closed schema override.

    Returns
    -------
    BenchmarkBundle
        Bundle with explicit ``task_scope="l2_stage2_ontology_conformance"``.
    """
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"Text2KGBench/KELM-sub file not found: {file_path}")

    ontology_payload: Mapping[str, Any] | None = None
    if ontology_path is not None:
        ont_file = Path(ontology_path)
        if not ont_file.is_file():
            raise FileNotFoundError(f"Ontology file not found: {ont_file}")
        ontology_payload = json.loads(ont_file.read_text(encoding="utf-8"))

    raw_text = file_path.read_text(encoding="utf-8").strip()
    if raw_text.startswith("["):
        rows: list[dict[str, Any]] = json.loads(raw_text)
    else:
        rows = [json.loads(line) for line in raw_text.splitlines() if line.strip()]
    if limit is not None:
        rows = rows[: max(0, int(limit))]

    documents: list[L1Document] = []
    chunks: list[L1Chunk] = []
    entities: list[L2Entity] = []
    triples: list[L2Triple] = []
    doc_ids: list[str] = []
    observed_relations: set[str] = set()

    for idx, row in enumerate(rows):
        doc_id = str(row.get("id") or f"{dataset_id}_item_{idx}")
        doc_ids.append(doc_id)
        text = str(
            row.get("sent") or row.get("text") or row.get("sentence") or ""
        ).strip()
        chunk_id = f"{doc_id}::chunk_0"

        documents.append(
            L1Document(
                id=doc_id,
                title=doc_id,
                source_path=str(file_path),
                chapter_count=1,
                chunk_count=1 if text else 0,
                metadata={"dataset": dataset_id, "stage_scope": "stage2"},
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

        ent_ids_by_name: dict[str, str] = {}
        default_concept = (
            schema.node_types[0] if schema and schema.node_types else "Entity"
        )

        parsed_triples = _extract_triples(row.get("triples", []))
        for sub, rel, obj in parsed_triples:
            observed_relations.add(rel)
            for surface in (sub, obj):
                if surface not in ent_ids_by_name:
                    eid = f"{doc_id}::ent_{len(ent_ids_by_name)}"
                    ent_ids_by_name[surface] = eid
                    pos = text.find(surface) if text else -1
                    anchor = (
                        TextAnchor(
                            source_doc_id=doc_id,
                            char_start=pos,
                            char_end=pos + len(surface),
                            verbatim_quote=text[pos : pos + len(surface)],
                        )
                        if pos >= 0
                        else None
                    )
                    entities.append(
                        L2Entity(
                            id=eid,
                            label=default_concept,
                            name=surface,
                            is_mature=True,
                            source_chunk_ids=[chunk_id],
                            text_anchor=anchor,
                        )
                    )
            triples.append(
                L2Triple(
                    subject_id=ent_ids_by_name[sub],
                    predicate=rel,
                    object_id=ent_ids_by_name[obj],
                    confidence=1.0,
                    scope="local",
                    source_chunk_id=chunk_id,
                )
            )

    active_schema = schema or build_text2kgbench_schema(
        ontology_payload,
        observed_relations=sorted(observed_relations),
        schema_version=f"{dataset_id}-1.0",
    )
    fp = compute_bundle_fingerprint(
        dataset_id=dataset_id,
        schema_config=active_schema,
        documents=documents,
        entities=entities,
        triples=triples,
        atoms=(),
        relations=(),
    )
    return BenchmarkBundle(
        dataset_id=dataset_id,
        tier="tier1_external",
        task_scope="l2_stage2_ontology_conformance",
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
            "stage_scope": "stage2_micro_benchmark",
        },
    )


__all__ = [
    "build_text2kgbench_schema",
    "load_text2kgbench",
]
