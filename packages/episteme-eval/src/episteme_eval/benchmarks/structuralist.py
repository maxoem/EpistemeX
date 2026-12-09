"""Tier-3 Unabridged Structuralist Theory-Net Benchmark (STNB DE/EN) adapter.

Implements ``WP-6`` (``ISSUE-132 §2.2``):
- Injects an explicit Bourbaki :data:`BOURBAKI_STNB_SCHEMA` (``TheoryElement``,
  ``PotentialModel``, ``ActualModel``, ``PartialPotentialModel``, ``Constraint``,
  ``Paradigm``) so Layer-3/4 evaluation predicts Bourbaki classes directly rather
  than collapsing into ``DEFAULT_SCHEMA``.
- Defaults to ``regime="full_document_haystack"`` loading complete unabridged
  primary source texts and verifying all character spans, while supporting
  ``regime="oracle_span"`` to isolate L3/L4 abstraction from Stage-1 chunking.
- Computes and reports pre-adjudication scholar IAA ceilings (nominal
  Krippendorff's :math:`\\alpha` and continuum character-span :math:`\\alpha_U`).

References
----------
.. [1] Balzer, W., Moulines, C. U., & Sneed, J. D. (1987). *An Architectonic for
   Science: The Structuralist Program*. D. Reidel.
.. [2] Balzer, W., & Marcou, P. C. (1989). Freud's Conception of the Unconscious:
   A Structuralist Reconstruction. *Philosophy of Science*, 56(4), 585–607.
.. [3] Westmeyer, H. (Ed.). (1989). *Psychological Theories from a Structuralist
   Point of View*. Springer-Verlag.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

import epistemetrics as em
import networkx as nx
from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    TextAnchor,
    TheoryAtom,
    TheoryNet,
    TheoryRelation,
)
from episteme_contracts.schema import SchemaConfig
from epistemetrics.adapters.contracts import theory_graph_from_theory_net

from episteme_eval.benchmarks.base import (
    BenchmarkBundle,
    HumanCeilingReport,
    compute_bundle_fingerprint,
)
from episteme_eval.statistics.agreement import (
    InterAnnotatorAgreement,
    UnitizingSpan,
)

BOURBAKI_COMPONENT_DEFINITIONS: dict[str, str] = {
    "TheoryElement": "Modular structuralist core-application pair T = <K, I>.",
    "PotentialModel": "Bourbaki M_p: primitive base sets, functions, and conceptual vocabulary.",
    "ActualModel": "Bourbaki M: substantive governing laws and axiomatic empirical principles.",
    "PartialPotentialModel": "Bourbaki M_pp: T-non-theoretical empirical observation basis.",
    "Constraint": "Bourbaki GC: cross-model invariance constraint across applications.",
    "Paradigm": "Bourbaki I_0: historically anchored exemplar intended applications.",
}

BOURBAKI_RELATION_DEFINITIONS: dict[str, str] = {
    "SPECIALIZES": (
        "Vertical specialization poset relation T_0 -> T_1 (parent base theory "
        "element to specialized child element, matching str:specializes target->source)."
    ),
    "REDUCES_TO": "Intertheoretical reduction link between distinct theory-nets.",
    "CONSTRAINS": "Global invariance constraint association onto theory elements.",
    "PRESUPPOSES": "Pre-theoreticity determination dependency between theory elements.",
    "SUPPORTS_ARG": "Supporting theoretical relation or empirical corroboration.",
    "ATTACKS": "Dialectical attack or anomaly conflict relation.",
    "HAS_POTENTIAL_MODEL": "Associates a TheoryElement with its PotentialModel M_p.",
    "HAS_ACTUAL_MODEL": "Associates a TheoryElement with its ActualModel M.",
    "HAS_PARTIAL_POTENTIAL_MODEL": "Associates a TheoryElement with its PartialPotentialModel M_pp.",
    "HAS_PARADIGM": "Associates a TheoryElement with its exemplar Paradigm I_0.",
    "EMPIRICALLY_EQUIVALENT": "Symmetric empirical equivalence between theory formulations.",
}

BOURBAKI_STNB_SCHEMA: SchemaConfig = SchemaConfig(
    version="stnb-bourbaki-1.0",
    component_types=list(BOURBAKI_COMPONENT_DEFINITIONS.keys()),
    argument_relation_types=list(BOURBAKI_RELATION_DEFINITIONS.keys()),
    component_definitions=dict(BOURBAKI_COMPONENT_DEFINITIONS),
    argument_relation_definitions=dict(BOURBAKI_RELATION_DEFINITIONS),
    relation_polarities={
        "SPECIALIZES": 0,
        "REDUCES_TO": 1,
        "CONSTRAINS": 0,
        "PRESUPPOSES": 0,
        "SUPPORTS_ARG": 1,
        "ATTACKS": -1,
        "HAS_POTENTIAL_MODEL": 0,
        "HAS_ACTUAL_MODEL": 0,
        "HAS_PARTIAL_POTENTIAL_MODEL": 0,
        "HAS_PARADIGM": 0,
        "EMPIRICALLY_EQUIVALENT": 0,
    },
    component_partitions={
        "TheoryElement": "A",
        "PotentialModel": "A",
        "ActualModel": "A",
        "PartialPotentialModel": "B",
        "Constraint": "A",
        "Paradigm": "B",
    },
    symmetric_relations=frozenset({"EMPIRICALLY_EQUIVALENT"}),
    inverse_relations={},
    functional_relations=frozenset(),
)

_EDGE_PROPERTY_MAP: tuple[tuple[str, str, str], ...] = (
    ("reducesTo", "REDUCES_TO", "reducesTo"),
    ("hasConstraint", "CONSTRAINS", "hasConstraint"),
    ("hasActualModel", "HAS_ACTUAL_MODEL", "hasActualModel"),
    ("hasPotentialModel", "HAS_POTENTIAL_MODEL", "hasPotentialModel"),
    (
        "hasPartialPotentialModel",
        "HAS_PARTIAL_POTENTIAL_MODEL",
        "hasPartialPotentialModel",
    ),
    ("hasParadigm", "HAS_PARADIGM", "hasParadigm"),
    ("hasIntendedApplication", "HAS_PARADIGM", "hasIntendedApplication"),
    ("presupposes", "PRESUPPOSES", "presupposes"),
    ("attacks", "ATTACKS", "attacks"),
    ("supports", "SUPPORTS_ARG", "supports"),
    ("explains", "SUPPORTS_ARG", "explains"),
)


def _as_list(value: Any) -> list[str]:
    """Normalize a scalar or list JSON-LD value into a list of strings."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v) for v in value if v is not None]
    if isinstance(value, str):
        return [value]
    return [str(value)]


def _extract_anchor_dict(item: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """Resolve ``Episteme:textAnchor`` / ``glp:textAnchor`` / ``textAnchor`` cleanly."""
    for key in ("Episteme:textAnchor", "glp:textAnchor", "textAnchor"):
        cand = item.get(key)
        if isinstance(cand, Mapping):
            return cand
    return None


def _chunk_full_text(
    full_text: str,
    *,
    source_doc_id: str,
    chunk_size_chars: int = 1200,
    chunk_overlap_chars: int = 150,
) -> list[L1Chunk]:
    """Slice an unabridged primary text into deterministic overlapping ``L1Chunk`` windows."""
    if not full_text:
        return []
    size = max(200, int(chunk_size_chars))
    overlap = max(0, min(size // 2, int(chunk_overlap_chars)))
    chunks: list[L1Chunk] = []
    pos = 0
    seq = 0
    n = len(full_text)
    while pos < n:
        end = min(n, pos + size)
        if end < n:
            # Prefer snapping to nearest whitespace/newline near the right edge
            ws = full_text.rfind("\n", pos + size // 2, end)
            if ws <= pos:
                ws = full_text.rfind(" ", pos + size // 2, end)
            if ws > pos:
                end = ws
        snippet = full_text[pos:end]
        if snippet.strip():
            chunks.append(
                L1Chunk(
                    id=f"{source_doc_id}::haystack_{seq}",
                    text=snippet,
                    source_doc_id=source_doc_id,
                    sequence_index=seq,
                    token_count=len(snippet.split()),
                    text_anchor=TextAnchor(
                        source_doc_id=source_doc_id,
                        char_start=pos,
                        char_end=end,
                        verbatim_quote=snippet,
                    ),
                    metadata={
                        "char_start": pos,
                        "char_end": end,
                        "evaluation_regime": "full_document_haystack",
                    },
                )
            )
            seq += 1
        if end >= n:
            break
        pos = max(pos + 1, end - overlap)
    return chunks


def _resolve_source_text_path(
    benchmark_path: Path,
    payload: Mapping[str, Any],
    source_text_path: str | Path | None,
) -> Path | None:
    """Resolve the unabridged primary source text path for ``full_document_haystack``."""
    if source_text_path is not None:
        return Path(source_text_path)

    meta_path = payload.get("sourceTextPath") or payload.get("Episteme:sourceTextPath")
    if isinstance(meta_path, str) and meta_path.strip():
        cand = Path(meta_path)
        if cand.is_file():
            return cand
        rel_to_json = benchmark_path.parent / cand
        if rel_to_json.is_file():
            return rel_to_json

    stem = benchmark_path.stem
    candidates: list[Path] = []
    if stem.startswith("stnb_"):
        bare = stem[len("stnb_") :]
        candidates.extend(
            [
                benchmark_path.with_name(f"{bare}.txt"),
                benchmark_path.with_name(f"{bare}.md"),
            ]
        )
    candidates.extend(
        [
            benchmark_path.with_suffix(".txt"),
            benchmark_path.with_suffix(".md"),
        ]
    )
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _parse_human_ceiling(payload: Mapping[str, Any]) -> HumanCeilingReport | None:
    """Parse optional pre-adjudication scholar IAA ceiling metadata from JSON-LD."""
    raw = payload.get("humanCeiling") or payload.get("interAnnotatorAgreement")
    if not isinstance(raw, Mapping):
        return None
    status = str(
        raw.get("adjudicationStatus")
        or raw.get("adjudication_status")
        or "pending_external_scholar_adjudication"
    )
    valid_statuses = {
        "accepted",
        "needs_adjudication",
        "adjudicated",
        "rejected",
        "pending_external_scholar_adjudication",
    }
    resolved_status: Literal[
        "accepted",
        "needs_adjudication",
        "adjudicated",
        "rejected",
        "pending_external_scholar_adjudication",
    ] = status if status in valid_statuses else "pending_external_scholar_adjudication"  # type: ignore[assignment]
    return HumanCeilingReport(
        nominal_alpha=raw.get("nominalAlpha")
        if raw.get("nominalAlpha") is not None
        else raw.get("nominal_alpha"),
        unitizing_alpha_u=raw.get("unitizingAlphaU")
        if raw.get("unitizingAlphaU") is not None
        else raw.get("unitizing_alpha_u"),
        annotator_count=int(
            raw.get("annotatorCount") or raw.get("annotator_count") or 0
        ),
        adjudication_status=resolved_status,
        notes=str(raw.get("notes") or ""),
    )


def compute_stnb_human_ceiling(
    annotator_envelopes: Sequence[Mapping[str, Any]],
    *,
    document_lengths: Mapping[str, int] | None = None,
    acceptance_threshold: float = 0.80,
    adjudication_floor: float = 0.67,
) -> HumanCeilingReport:
    """Compute pre-adjudication scholar IAA ceiling (nominal :math:`\\alpha` + span :math:`\\alpha_U`).

    Parameters
    ----------
    annotator_envelopes : Sequence of Mapping
        Independent scholar JSON-LD ``@graph`` envelopes for the same primary text.
    document_lengths : Mapping of str to int or None, optional
        Optional document character lengths keyed by ``sourceDocId``.
    acceptance_threshold : float, default 0.80
        Krippendorff's :math:`\\alpha` threshold above which annotations are accepted.
    adjudication_floor : float, default 0.67
        Minimum :math:`\\alpha` eligible for borderline adjudication.

    Returns
    -------
    HumanCeilingReport
        Nominal component-type :math:`\\alpha`, continuum span :math:`\\alpha_U`,
        and adjudication routing status.
    """
    n_annotators = len(annotator_envelopes)
    if n_annotators < 2:
        return HumanCeilingReport(
            annotator_count=n_annotators,
            adjudication_status="pending_external_scholar_adjudication",
            acceptance_threshold=acceptance_threshold,
            adjudication_floor=adjudication_floor,
            notes="Fewer than 2 scholar envelopes provided.",
        )

    iaa = InterAnnotatorAgreement(
        acceptance_threshold=acceptance_threshold,
        adjudication_floor=adjudication_floor,
    )
    unit_ids: list[str] = []
    seen_units: set[str] = set()
    unit_anchors: dict[str, tuple[str, int, int]] = {}
    type_by_rater: list[dict[str, str]] = []
    spans: list[UnitizingSpan] = []

    def _span_iou(a: tuple[str, int, int], b: tuple[str, int, int]) -> float:
        """Compute character-span IoU between two ``(doc_id, start, end)`` spans."""
        if a[0] != b[0]:
            return 0.0
        inter = max(0, min(a[2], b[2]) - max(a[1], b[1]))
        if inter <= 0:
            return 0.0
        union = (a[2] - a[1]) + (b[2] - b[1]) - inter
        return float(inter) / float(union) if union > 0 else 0.0

    for r_idx, env in enumerate(annotator_envelopes):
        rater_id = f"scholar_{r_idx}"
        rater_types: dict[str, str] = {}
        for node in env.get("@graph", []):
            nid = str(node.get("@id") or "")
            if not nid:
                continue
            comp_type = str(node.get("@type") or "TheoryElement")
            anchor = _extract_anchor_dict(node)
            span_key: tuple[str, int, int] | None = None
            if anchor is not None:
                c_start = anchor.get("charStart")
                c_end = anchor.get("charEnd")
                doc_id = str(anchor.get("sourceDocId") or "stnb_doc")
                if (
                    c_start is not None
                    and c_end is not None
                    and int(c_end) > int(c_start)
                ):
                    span_key = (doc_id, int(c_start), int(c_end))
                    spans.append(
                        UnitizingSpan(
                            rater_id=rater_id,
                            document_id=doc_id,
                            start=int(c_start),
                            end=int(c_end),
                            label=comp_type,
                        )
                    )

            matched_unit_id = nid if nid in seen_units else None
            if matched_unit_id is None and span_key is not None:
                best_iou = 0.0
                for existing_uid, existing_span in unit_anchors.items():
                    if existing_uid in rater_types:
                        continue
                    iou = _span_iou(span_key, existing_span)
                    if iou >= 0.5 and iou > best_iou:
                        best_iou = iou
                        matched_unit_id = existing_uid

            if matched_unit_id is None:
                matched_unit_id = nid
                seen_units.add(matched_unit_id)
                unit_ids.append(matched_unit_id)
                if span_key is not None:
                    unit_anchors[matched_unit_id] = span_key

            rater_types[matched_unit_id] = comp_type
        type_by_rater.append(rater_types)

    reliability_matrix = [
        [r_map.get(uid) for uid in unit_ids] for r_map in type_by_rater
    ]
    nominal_res = iaa.krippendorff_alpha(
        reliability_matrix, level_of_measurement="nominal"
    )
    unit_res = iaa.unitizing_alpha(
        spans, document_lengths=document_lengths, label_sensitive=False
    )

    if nominal_res.n_pairable_codings < 2:
        status: Literal[
            "accepted",
            "needs_adjudication",
            "adjudicated",
            "rejected",
            "pending_external_scholar_adjudication",
        ] = "rejected"
        note = (
            "Insufficient overlapping units across scholar envelopes "
            "(n_pairable_codings < 2); rejected for gold acceptance."
        )
    elif nominal_res.meets_acceptance_threshold:
        status = "accepted"
        note = (
            f"Pre-adjudication nominal alpha={nominal_res.alpha:.4f}, "
            f"unitizing span alpha_U={unit_res.alpha_u:.4f}."
        )
    elif nominal_res.needs_adjudication:
        status = "needs_adjudication"
        note = (
            f"Pre-adjudication nominal alpha={nominal_res.alpha:.4f}, "
            f"unitizing span alpha_U={unit_res.alpha_u:.4f}."
        )
    else:
        status = "rejected"
        note = (
            f"Pre-adjudication nominal alpha={nominal_res.alpha:.4f} < "
            f"adjudication_floor={adjudication_floor:.2f}; rejected."
        )

    return HumanCeilingReport(
        nominal_alpha=nominal_res.alpha,
        unitizing_alpha_u=unit_res.alpha_u,
        annotator_count=n_annotators,
        adjudication_status=status,
        acceptance_threshold=acceptance_threshold,
        adjudication_floor=adjudication_floor,
        notes=note,
    )


def build_stnb_digraph(benchmark_path: str | Path) -> nx.DiGraph:
    """Build a NetworkX gold DiGraph directly from an STNB JSON-LD file."""
    path = Path(benchmark_path)
    if not path.is_file():
        raise FileNotFoundError(f"Benchmark file not found: {path}")
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    graph_nodes = data.get("@graph")
    if not isinstance(graph_nodes, list):
        raise TypeError(f"STNB benchmark file {path} missing '@graph' list.")

    gold_graph = nx.DiGraph()
    for item in graph_nodes:
        node_id = item.get("@id")
        if not node_id:
            continue
        node_type = item.get("@type", "TheoryElement")
        label = item.get("rdfs:label", node_id)
        formal_axiom = (
            item.get("str:formalAxiom")
            or item.get("formalAxiom")
            or item.get("formal_axiom")
            or ""
        )
        anchor = _extract_anchor_dict(item)
        gold_graph.add_node(
            node_id,
            label=label,
            name=label,
            node_type=node_type,
            formal_axiom=formal_axiom,
            anchor=dict(anchor) if anchor is not None else None,
            attributes={
                "formalAxiom": formal_axiom,
                "formal_axiom": formal_axiom,
                "textAnchor": dict(anchor) if anchor is not None else None,
                "node_type": node_type,
                "label": label,
                "name": label,
            },
        )

    for item in graph_nodes:
        node_id = item.get("@id")
        if not node_id:
            continue
        for target in _as_list(item.get("str:specializes") or item.get("specializes")):
            gold_graph.add_edge(
                target, node_id, label="specializes", relation="specializes", weight=1.0
            )
        for target in _as_list(
            item.get("str:specializedBy")
            or item.get("specializedBy")
            or item.get("str:hasSpecialization")
            or item.get("hasSpecialization")
        ):
            gold_graph.add_edge(
                node_id, target, label="specializes", relation="specializes", weight=1.0
            )
        for rel_key, _canon_rel, rel_label in _EDGE_PROPERTY_MAP:
            targets = _as_list(item.get(f"str:{rel_key}") or item.get(rel_key))
            for target in targets:
                gold_graph.add_edge(
                    node_id, target, label=rel_label, relation=rel_label, weight=1.0
                )
        for target in _as_list(
            item.get("str:empiricallyEquivalent") or item.get("empiricallyEquivalent")
        ):
            gold_graph.add_edge(
                node_id,
                target,
                label="empiricallyEquivalent",
                relation="empiricallyEquivalent",
                weight=1.0,
            )
            gold_graph.add_edge(
                target,
                node_id,
                label="empiricallyEquivalent",
                relation="empiricallyEquivalent",
                weight=1.0,
            )
    return gold_graph


def load_structuralist_benchmark(
    benchmark_path: str | Path,
    *,
    regime: Literal["full_document_haystack", "oracle_span"] = "full_document_haystack",
    source_text_path: str | Path | None = None,
    chunk_size_chars: int = 1200,
    chunk_overlap_chars: int = 150,
    verify_anchors: bool = True,
    schema: SchemaConfig | None = None,
) -> BenchmarkBundle:
    """Load an STNB DE/EN JSON-LD benchmark into a Tier-3 :class:`BenchmarkBundle`.

    Injects :data:`BOURBAKI_STNB_SCHEMA` so Layer-3/4 evaluation predicts Bourbaki
    model classes directly. Defaults to ``regime="full_document_haystack"``,
    loading the unabridged primary source text, chunking the entire document, and
    verifying every character-offset anchor against the source text.

    Parameters
    ----------
    benchmark_path : str or Path
        Filesystem path to the STNB JSON-LD file.
    regime : {"full_document_haystack", "oracle_span"}, default "full_document_haystack"
        ``"full_document_haystack"`` ingests the complete unabridged primary text;
        ``"oracle_span"`` restricts chunks to pre-isolated ``verbatimQuote`` spans.
    source_text_path : str or Path or None, optional
        Explicit path to the primary source text file for haystack mode.
    chunk_size_chars : int, default 1200
        Maximum chunk window size in characters for ``full_document_haystack``.
    chunk_overlap_chars : int, default 150
        Character overlap between consecutive haystack chunks.
    verify_anchors : bool, default True
        When ``True`` in haystack mode, validates ``full_text[charStart:charEnd] == verbatimQuote``.
    schema : SchemaConfig or None, optional
        Optional schema override; defaults to :data:`BOURBAKI_STNB_SCHEMA`.

    Returns
    -------
    BenchmarkBundle
        Complete Tier-3 bundle with :class:`TheoryAtom`s, :class:`TheoryRelation`s,
        :class:`TheoryNet`, ``BOURBAKI_STNB_SCHEMA``, and ``HumanCeilingReport``.
    """
    path = Path(benchmark_path)
    if not path.is_file():
        raise FileNotFoundError(f"STNB benchmark file not found: {path}")

    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    graph_nodes = data.get("@graph")
    if not isinstance(graph_nodes, list):
        raise TypeError(f"STNB benchmark file {path} missing '@graph' list.")

    active_schema = schema or BOURBAKI_STNB_SCHEMA
    language = str(
        data.get("language")
        or data.get("inLanguage")
        or ("de" if "_de" in path.stem else "en")
    )
    dataset_id = str(data.get("datasetId") or path.stem)

    full_text: str | None = None
    resolved_src_path: Path | None = None
    if regime == "full_document_haystack":
        resolved_src_path = _resolve_source_text_path(path, data, source_text_path)
        if resolved_src_path is None or not resolved_src_path.is_file():
            raise FileNotFoundError(
                f"STNB full_document_haystack regime requires unabridged primary source text "
                f"for '{path.name}'. Provide 'source_text_path' or use regime='oracle_span'."
            )
        full_text = resolved_src_path.read_text(encoding="utf-8")

    chunks: list[L1Chunk] = []
    documents: list[L1Document] = []
    atoms: list[TheoryAtom] = []
    relations: list[TheoryRelation] = []
    seen_chunk_ids: set[str] = set()
    anchor_mismatches: list[str] = []

    primary_doc_id = str(data.get("sourceDocId") or path.stem)
    if full_text is not None and resolved_src_path is not None:
        chunks.extend(
            _chunk_full_text(
                full_text,
                source_doc_id=primary_doc_id,
                chunk_size_chars=chunk_size_chars,
                chunk_overlap_chars=chunk_overlap_chars,
            )
        )
        documents.append(
            L1Document(
                id=primary_doc_id,
                title=str(data.get("title") or dataset_id),
                source_path=str(resolved_src_path),
                chapter_count=1,
                chunk_count=len(chunks),
                metadata={
                    "dataset": dataset_id,
                    "language": language,
                    "evaluation_regime": regime,
                    "total_chars": len(full_text),
                },
            )
        )

    for item in graph_nodes:
        node_id = str(item.get("@id") or "")
        if not node_id:
            continue
        node_type = str(item.get("@type") or "TheoryElement")
        label = str(item.get("rdfs:label") or node_id)
        formal_axiom = str(
            item.get("str:formalAxiom")
            or item.get("formalAxiom")
            or item.get("formal_axiom")
            or ""
        )
        anchor_dict = _extract_anchor_dict(item)
        text_anchor: TextAnchor | None = None
        chunk_id = chunks[0].id if chunks else f"chunk_{node_id}"

        if anchor_dict is not None:
            src_doc = str(
                anchor_dict.get("sourceDocId")
                or anchor_dict.get("source_doc_id")
                or primary_doc_id
            )
            c_start_raw = (
                anchor_dict.get("charStart")
                if anchor_dict.get("charStart") is not None
                else anchor_dict.get("char_start")
            )
            c_end_raw = (
                anchor_dict.get("charEnd")
                if anchor_dict.get("charEnd") is not None
                else anchor_dict.get("char_end")
            )
            c_start = int(c_start_raw) if c_start_raw is not None else None
            c_end = int(c_end_raw) if c_end_raw is not None else None
            quote = str(
                anchor_dict.get("verbatimQuote") or anchor_dict.get("quote") or ""
            )

            if (
                full_text is not None
                and verify_anchors
                and c_start is not None
                and c_end is not None
                and quote
                and (
                    c_start < 0
                    or c_end > len(full_text)
                    or full_text[c_start:c_end] != quote
                )
            ):
                anchor_mismatches.append(
                    f"{node_id}: [{c_start}:{c_end}] mismatch against primary text"
                )

            if full_text is not None and c_start is not None:
                # Bind to overlapping haystack chunk
                for chk in chunks:
                    chk_start = int(chk.metadata.get("char_start", 0))
                    chk_end = int(chk.metadata.get("char_end", 0))
                    if chk_start <= c_start < chk_end:
                        chunk_id = chk.id
                        break
            else:
                oracle_cid = str(
                    anchor_dict.get("chunkId")
                    or anchor_dict.get("chunk_id")
                    or f"chunk_{node_id}"
                )
                chunk_id = oracle_cid
                if oracle_cid not in seen_chunk_ids and quote:
                    seen_chunk_ids.add(oracle_cid)
                    chunks.append(
                        L1Chunk(
                            id=oracle_cid,
                            text=quote,
                            source_doc_id=src_doc,
                            sequence_index=len(chunks),
                            token_count=len(quote.split()),
                            text_anchor=TextAnchor(
                                source_doc_id=src_doc,
                                char_start=c_start,
                                char_end=c_end,
                                verbatim_quote=quote,
                            ),
                            metadata={
                                "char_start": c_start,
                                "char_end": c_end,
                                "anchored_node_id": node_id,
                                "evaluation_regime": "oracle_span",
                            },
                        )
                    )

            text_anchor = TextAnchor(
                source_doc_id=src_doc,
                char_start=c_start,
                char_end=c_end,
                verbatim_quote=quote or None,
            )

        atom_text = (
            text_anchor.verbatim_quote
            if text_anchor is not None and text_anchor.verbatim_quote
            else label
        )
        params: dict[str, Any] = {"rdfs:label": label}
        if formal_axiom:
            params["formalAxiom"] = formal_axiom
        for p_key in (
            "str:formalTypification",
            "str:formalStructure",
            "str:formalConstraint",
            "str:domainRestriction",
        ):
            if p_key in item:
                params[p_key.split(":", 1)[1]] = item[p_key]

        atoms.append(
            TheoryAtom(
                id=node_id,
                text=atom_text,
                component_type=node_type,
                source_chunk_id=chunk_id,
                confidence=1.0,
                text_anchor=text_anchor,
                parameters=params,
            )
        )

    if anchor_mismatches:
        raise ValueError(
            f"STNB anchor verification failed for {path.name}: {anchor_mismatches[:5]}"
        )

    if regime == "oracle_span" and not documents:
        doc_ids_seen = list(dict.fromkeys(c.source_doc_id for c in chunks)) or [
            primary_doc_id
        ]
        for did in doc_ids_seen:
            doc_chunks = [c for c in chunks if c.source_doc_id == did]
            documents.append(
                L1Document(
                    id=did,
                    title=str(data.get("title") or did),
                    source_path=str(path),
                    chapter_count=1,
                    chunk_count=len(doc_chunks),
                    metadata={
                        "dataset": dataset_id,
                        "language": language,
                        "evaluation_regime": "oracle_span",
                    },
                )
            )

    # Second pass: directed structuralist & dialectical edges
    atom_ids = {a.id for a in atoms}
    for item in graph_nodes:
        node_id = str(item.get("@id") or "")
        if not node_id or node_id not in atom_ids:
            continue
        for target in _as_list(item.get("str:specializes") or item.get("specializes")):
            if target in atom_ids:
                relations.append(
                    TheoryRelation(
                        id=f"rel::{target}->specializes->{node_id}",
                        source_id=target,
                        target_id=node_id,
                        relation_type="SPECIALIZES",
                        confidence=1.0,
                        scope="global",
                    )
                )
        for target in _as_list(
            item.get("str:specializedBy")
            or item.get("specializedBy")
            or item.get("str:hasSpecialization")
            or item.get("hasSpecialization")
        ):
            if target in atom_ids:
                relations.append(
                    TheoryRelation(
                        id=f"rel::{node_id}->specializes->{target}",
                        source_id=node_id,
                        target_id=target,
                        relation_type="SPECIALIZES",
                        confidence=1.0,
                        scope="global",
                    )
                )
        for rel_key, canon_rel, _rel_label in _EDGE_PROPERTY_MAP:
            for target in _as_list(item.get(f"str:{rel_key}") or item.get(rel_key)):
                if target in atom_ids:
                    relations.append(
                        TheoryRelation(
                            id=f"rel::{node_id}->{canon_rel}->{target}",
                            source_id=node_id,
                            target_id=target,
                            relation_type=canon_rel,
                            confidence=1.0,
                            scope="global",
                        )
                    )
        for target in _as_list(
            item.get("str:empiricallyEquivalent") or item.get("empiricallyEquivalent")
        ):
            if target in atom_ids:
                relations.append(
                    TheoryRelation(
                        id=f"rel::{node_id}->EMPIRICALLY_EQUIVALENT->{target}",
                        source_id=node_id,
                        target_id=target,
                        relation_type="EMPIRICALLY_EQUIVALENT",
                        confidence=1.0,
                        scope="global",
                    )
                )

    theory_net = TheoryNet(atoms=atoms, relations=relations)
    human_ceiling = _parse_human_ceiling(data) or HumanCeilingReport(
        annotator_count=0,
        adjudication_status="pending_external_scholar_adjudication",
        notes=(
            "Formal Bourbaki reconstruction anchored; external double-blind scholar "
            "IAA turnaround tracked independently."
        ),
    )

    fp = compute_bundle_fingerprint(
        dataset_id=dataset_id,
        schema_config=active_schema,
        documents=documents,
        entities=(),
        triples=(),
        atoms=atoms,
        relations=relations,
    )
    return BenchmarkBundle(
        dataset_id=dataset_id,
        tier="tier3_stnb",
        task_scope="l4_structuralist_theory_net_case_study",
        language=language,
        schema_config=active_schema,
        documents=tuple(documents),
        chunks=tuple(chunks),
        atoms=tuple(atoms),
        relations=tuple(relations),
        theory_net=theory_net,
        evaluation_regime=regime,
        document_ids=tuple(d.id for d in documents),
        human_ceiling=human_ceiling,
        dataset_fingerprint=fp,
        metadata={
            "source_text_path": str(resolved_src_path) if resolved_src_path else None,
            "benchmark_path": str(path),
            "regime": regime,
        },
    )


def load_structuralist_theory_graph(
    benchmark_path: str | Path,
    *,
    regime: Literal["full_document_haystack", "oracle_span"] = "full_document_haystack",
    source_text_path: str | Path | None = None,
) -> tuple[list[L1Chunk], em.TheoryGraph]:
    """Load an STNB benchmark into ``(chunks, epistemetrics.TheoryGraph)``."""
    bundle = load_structuralist_benchmark(
        benchmark_path,
        regime=regime,
        source_text_path=source_text_path,
    )
    tg = theory_graph_from_theory_net(
        bundle.theory_net
        or TheoryNet(atoms=list(bundle.atoms), relations=list(bundle.relations)),
        schema=bundle.schema_config,
    )
    return list(bundle.chunks), tg


__all__ = [
    "BOURBAKI_COMPONENT_DEFINITIONS",
    "BOURBAKI_RELATION_DEFINITIONS",
    "BOURBAKI_STNB_SCHEMA",
    "build_stnb_digraph",
    "compute_stnb_human_ceiling",
    "load_structuralist_benchmark",
    "load_structuralist_theory_graph",
]
