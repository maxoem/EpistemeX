"""Dual-mode 3-pass exact Kuhn-Munkres triple/hyperedge aligner and token-overlap anchor.

Implements :class:`OptimalBipartiteTripleAligner` over :class:`KnowledgeGraphView`
and :class:`ArgumentGraphView` with:

- Schema-declared symmetric and inverse relation deduplication plus asymmetric
  ``directionality_inversion_rate`` tracking (Akrami et al., 2020; Xue & Zou, 2023).
- Pass 1 (``pi_V`` nodes) using lexicographic cardinality-prioritized
  ``linear_sum_assignment``, HITL :class:`EpistemicCurationLedger` overrides, and
  deterministic non-LLM ``SPLIT_PARTITION`` (Recall capped at 1.0 per gold node).
- Signed 2-hop enthymeme equivalence over unanchored implicit enthymeme atoms
  strictly enforcing ``+ o + -> +`` and ``+ o - -> -`` (forbidding ``- o -``).
- Dual-mode Pass 2a (``pi_E`` first-order edges/hyperedges) and Pass 2b
  (``pi_E^(2)`` higher-order ``UNDERCUTS``/``BACKS`` with ``target_kind="edge"``)
  in both graph-consistent and standalone contextualized triple modes, plus
  unthresholded continuous assignments and a zero-embedding Token-Overlap Soft F1 anchor.
- Pass 3 (:class:`AttributeAgreementMatrix`) over ``intensional_mode``,
  ``attributed_to``, ``scope_type``, ``epistemic_status``, and ``measurements``.
"""

from __future__ import annotations

import logging
import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
from episteme_contracts.curation import EpistemicCurationLedger
from episteme_contracts.domain import (
    L2Entity,
    L2Triple,
    TextAnchor,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.evaluation import (
    AlignmentStatus,
    AttributeAgreementMatrix,
    AttributeFieldAgreement,
    EdgeAlignment,
    EvaluationDomain,
    GraphAlignment,
    NodeAlignment,
    l2_triple_edge_key,
)
from episteme_contracts.fingerprint import (
    Fingerprintable,
    extract_public_attributes,
    stable_fingerprint,
)
from episteme_contracts.protocols.evaluation import (
    ArgumentGraphView,
    KnowledgeGraphView,
    NLIVerifier,
)
from episteme_contracts.protocols.models import EmbeddingModel
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig
from pydantic import BaseModel, ConfigDict

from episteme_eval.alignment.cache import GraphAlignmentCache
from episteme_eval.alignment.calibration import (
    DEFAULT_CALIBRATION_FIXTURE_VERSION,
    CalibrationFixtureVersion,
    CalibrationLanguage,
    ThresholdCalibrationResult,
    calibrate_aligner_thresholds,
)
from episteme_eval.alignment.scoring import (
    compute_pairwise_text_cosine_map,
    normalize_text,
    score_node_pair,
    score_standalone_edge_components,
    token_jaccard,
)
from episteme_eval.alignment.solver import (
    solve_cardinality_prioritized_assignment,
    solve_unthresholded_assignment,
)

logger = logging.getLogger(__name__)


def _resolve_model_metadata_attr(obj: Any, name: str) -> Any:
    """Resolve an attribute on ``obj`` via public attrs or class MRO without ``getattr``."""
    pub = extract_public_attributes(obj)
    if name in pub:
        return pub[name]
    obj_type = type(obj)
    for cls in obj_type.__mro__:
        if name not in cls.__dict__:
            continue
        descr = cls.__dict__[name]
        is_descr = any("__get__" in dcls.__dict__ for dcls in type(descr).__mro__)
        if is_descr:
            try:
                return descr.__get__(obj, obj_type)
            except AttributeError:
                return None
        return descr
    return None


def _span_iou(anchor_a: TextAnchor | None, anchor_b: TextAnchor | None) -> float | None:
    """Compute character-span IoU when both anchors expose valid character bounds."""
    if anchor_a is None or anchor_b is None:
        return None
    if (
        anchor_a.char_start is None
        or anchor_a.char_end is None
        or anchor_b.char_start is None
        or anchor_b.char_end is None
    ):
        return None
    if (
        anchor_a.char_end <= anchor_a.char_start
        or anchor_b.char_end <= anchor_b.char_start
    ):
        return None
    if (
        anchor_a.source_doc_id
        and anchor_b.source_doc_id
        and anchor_a.source_doc_id != anchor_b.source_doc_id
    ):
        return 0.0
    inter_start = max(anchor_a.char_start, anchor_b.char_start)
    inter_end = min(anchor_a.char_end, anchor_b.char_end)
    inter = max(0, inter_end - inter_start)
    union_start = min(anchor_a.char_start, anchor_b.char_start)
    union_end = max(anchor_a.char_end, anchor_b.char_end)
    union = max(0, union_end - union_start)
    return float(inter) / float(union) if union > 0 else 0.0


def _span_containment(
    child_anchor: TextAnchor | None,
    parent_anchor: TextAnchor | None,
) -> float:
    """Compute fraction of ``child_anchor`` character span contained inside ``parent_anchor``."""
    if child_anchor is None or parent_anchor is None:
        return 0.0
    if (
        child_anchor.char_start is None
        or child_anchor.char_end is None
        or parent_anchor.char_start is None
        or parent_anchor.char_end is None
    ):
        return 0.0
    child_len = child_anchor.char_end - child_anchor.char_start
    parent_len = parent_anchor.char_end - parent_anchor.char_start
    if child_len <= 0 or parent_len <= 0:
        return 0.0
    if (
        child_anchor.source_doc_id
        and parent_anchor.source_doc_id
        and child_anchor.source_doc_id != parent_anchor.source_doc_id
    ):
        return 0.0
    inter_start = max(child_anchor.char_start, parent_anchor.char_start)
    inter_end = min(child_anchor.char_end, parent_anchor.char_end)
    inter = max(0, inter_end - inter_start)
    return float(inter) / float(child_len)


def _format_measurements(atom: TheoryAtom) -> str | None:
    """Create canonical comparable summary string for ``atom.measurements``."""
    if not atom.measurements:
        return None
    parts = sorted(
        f"{m.dimension.strip().lower()}={str(m.value).strip().lower()}[{(m.unit or '').strip().lower()}]"
        for m in atom.measurements
    )
    return ";".join(parts)


def _is_implicit_enthymeme_atom(atom: TheoryAtom) -> bool:
    """Return ``True`` strictly for unanchored implicit enthymeme atoms."""
    if atom.text_anchor is not None:
        return False
    if atom.parameters.get("is_implicit_enthymeme") is True:
        return True
    if atom.parameters.get("implicit") is True:
        return True
    if "enthymeme" in atom.id.lower():
        return True
    return atom.resolver_type == "enthymeme_recovery"


def _compose_2hop_polarity(p1: int, p2: int) -> int | None:
    """Compose signed polarities across a 2-hop enthymeme chain.

    Permits ``+ o + -> +``, ``+ o - -> -``, and ``- o + -> -``.
    Strictly forbids ``- o -`` (returns ``None``).
    """
    if p1 == 1 and p2 == 1:
        return 1
    if (p1 == 1 and p2 == -1) or (p1 == -1 and p2 == 1):
        return -1
    return None


@dataclass(frozen=True, slots=True)
class _NormalizedNode:
    """Uniform node representation across L2 entities and L3 theory atoms."""

    node_id: str
    name: str
    node_type: str
    text_anchor: TextAnchor | None
    attributes: dict[str, str | None] = field(default_factory=dict)
    is_implicit_enthymeme: bool = False


@dataclass(frozen=True, slots=True)
class _NormalizedEdge:
    """Uniform edge/hyperedge representation for Pass 2a and Pass 2b alignment."""

    edge_key: str
    mirror_dedup_key: str
    premise_ids: tuple[str, ...]
    target_id: str
    target_kind: Literal["node", "edge"]
    relation_type: str
    original_relation_type: str
    polarity: int
    verbalized: str
    premise_text: str
    target_text: str
    is_symmetric: bool
    scope: Literal["local", "global"] | None = None
    attributes: dict[str, str | None] = field(default_factory=dict)
    consumed_constituent_keys: tuple[str, ...] = ()


class PRFSummary(BaseModel):
    """Precision, Recall, and F1 summary derived from a :class:`GraphAlignment`."""

    model_config = ConfigDict(frozen=True)

    precision: float
    recall: float
    f1: float
    matched_count: int
    predicted_count: int
    reference_count: int


class TokenOverlapAnchorResult(BaseModel):
    """Deterministic zero-embedding Token-Overlap Soft F1 anchor metrics."""

    model_config = ConfigDict(frozen=True)

    full_overlap_precision: float
    full_overlap_recall: float
    full_overlap_f1: float
    half_overlap_precision: float
    half_overlap_recall: float
    half_overlap_f1: float
    continuous_precision: float
    continuous_recall: float
    continuous_f1: float
    matched_full: int
    matched_half: int
    predicted_count: int
    reference_count: int


def compute_strict_node_prf(alignment: GraphAlignment) -> PRFSummary:
    """Compute strict 1-to-1 node Precision/Recall/F1 excluding ``SPLIT_PARTITION``.

    Parameters
    ----------
    alignment : GraphAlignment
        Computed graph alignment artifact.

    Returns
    -------
    PRFSummary
        Strict 1-to-1 precision, recall, and F1 over Pass-1 node alignments.
    """
    strict_statuses = {
        AlignmentStatus.EXACT,
        AlignmentStatus.SOFT_MATCH,
        AlignmentStatus.CURATED_MATCH,
    }
    matched_preds = {
        entry.pred_id
        for entry in alignment.node_alignments
        if entry.pred_id is not None
        and entry.ref_id is not None
        and entry.status in strict_statuses
    }
    matched_refs = {
        entry.ref_id
        for entry in alignment.node_alignments
        if entry.pred_id is not None
        and entry.ref_id is not None
        and entry.status in strict_statuses
    }
    pred_ids = {
        entry.pred_id
        for entry in alignment.node_alignments
        if entry.pred_id is not None
    }
    ref_ids = {
        entry.ref_id for entry in alignment.node_alignments if entry.ref_id is not None
    }
    n_pred = len(pred_ids)
    n_ref = len(ref_ids)
    prec = (
        float(len(matched_preds)) / float(n_pred)
        if n_pred > 0
        else (1.0 if n_ref == 0 else 0.0)
    )
    rec = (
        float(len(matched_refs)) / float(n_ref)
        if n_ref > 0
        else (1.0 if n_pred == 0 else 0.0)
    )
    f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 0.0 else 0.0
    return PRFSummary(
        precision=round(prec, 6),
        recall=round(rec, 6),
        f1=round(f1, 6),
        matched_count=len(matched_refs),
        predicted_count=n_pred,
        reference_count=n_ref,
    )


def compute_split_tolerant_node_prf(alignment: GraphAlignment) -> PRFSummary:
    """Compute split-tolerant node Precision/Recall/F1 with Recall capped at 1 per gold node.

    Excludes ``SPLIT_PARTITION`` predictions from false positives in Precision
    (``P_split = (|M_strict| + |SPLIT_PARTITION|) / |V_pred|``) while capping
    each unique reference node's Recall contribution strictly at ``1``
    (``R_split <= 1.0``).

    Parameters
    ----------
    alignment : GraphAlignment
        Computed graph alignment artifact.

    Returns
    -------
    PRFSummary
        Split-tolerant precision, recall, and F1 summary.
    """
    strict_statuses = {
        AlignmentStatus.EXACT,
        AlignmentStatus.SOFT_MATCH,
        AlignmentStatus.CURATED_MATCH,
    }
    credit_preds = {
        entry.pred_id
        for entry in alignment.node_alignments
        if entry.pred_id is not None
        and entry.ref_id is not None
        and entry.status in (strict_statuses | {AlignmentStatus.SPLIT_PARTITION})
    }
    covered_refs = {
        entry.ref_id
        for entry in alignment.node_alignments
        if entry.pred_id is not None
        and entry.ref_id is not None
        and entry.status in (strict_statuses | {AlignmentStatus.SPLIT_PARTITION})
    }
    pred_ids = {
        entry.pred_id
        for entry in alignment.node_alignments
        if entry.pred_id is not None
    }
    ref_ids = {
        entry.ref_id for entry in alignment.node_alignments if entry.ref_id is not None
    }
    n_pred = len(pred_ids)
    n_ref = len(ref_ids)
    prec = (
        float(len(credit_preds)) / float(n_pred)
        if n_pred > 0
        else (1.0 if n_ref == 0 else 0.0)
    )
    rec = (
        min(1.0, float(len(covered_refs)) / float(n_ref))
        if n_ref > 0
        else (1.0 if n_pred == 0 else 0.0)
    )
    f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 0.0 else 0.0
    return PRFSummary(
        precision=round(prec, 6),
        recall=round(rec, 6),
        f1=round(f1, 6),
        matched_count=len(covered_refs),
        predicted_count=n_pred,
        reference_count=n_ref,
    )


def _canonicalize_relation_and_endpoints(
    premise_ids: tuple[str, ...],
    relation_type: str,
    target_id: str,
    schema: SchemaConfig,
) -> tuple[tuple[str, ...], str, str, bool]:
    """Normalize schema-declared symmetric and inverse relation mirrors."""
    sym_upper = {s.strip().upper() for s in schema.symmetric_relations}
    inv_upper: dict[str, str] = {}
    for k, v in schema.inverse_relations.items():
        k_up = k.strip().upper()
        v_up = v.strip().upper()
        inv_upper[k_up] = v_up
        inv_upper.setdefault(v_up, k_up)
    rel_norm = relation_type.strip().upper()
    is_sym = rel_norm in sym_upper

    if is_sym and len(premise_ids) == 1:
        p0 = premise_ids[0]
        if p0 > target_id:
            return (target_id,), rel_norm, p0, True
        return (p0,), rel_norm, target_id, True

    inv_rel = inv_upper.get(rel_norm)
    if inv_rel is not None and len(premise_ids) == 1 and rel_norm > inv_rel:
        return (target_id,), inv_rel, premise_ids[0], False
    return premise_ids, rel_norm, target_id, is_sym


def _extract_view_nodes_and_edges(
    view: KnowledgeGraphView | ArgumentGraphView,
    schema: SchemaConfig,
    *,
    triple_scope: Literal["local", "global", "all"] = "all",
    deduplicate_mirrors: bool = True,
    deduplicate_exact: bool = False,
) -> tuple[
    list[_NormalizedNode],
    list[_NormalizedEdge],
    dict[str, _NormalizedNode],
    dict[str, str],
]:
    """Extract uniform normalized nodes, edges, and mirror aliases from a role view."""
    nodes: list[_NormalizedNode] = []
    node_map: dict[str, _NormalizedNode] = {}

    raw_edges: list[dict[str, Any]] = []
    if isinstance(view, KnowledgeGraphView):
        for ent in view.entities():
            assert isinstance(ent, L2Entity)
            n = _NormalizedNode(
                node_id=ent.id,
                name=ent.name,
                node_type=ent.label,
                text_anchor=ent.text_anchor,
                attributes={},
            )
            nodes.append(n)
            node_map[n.node_id] = n
        for triple in view.triples(triple_scope):
            assert isinstance(triple, L2Triple)
            raw_edges.append(
                {
                    "id": l2_triple_edge_key(triple),
                    "premise_ids": (triple.subject_id,),
                    "target_id": triple.object_id,
                    "relation_type": triple.predicate,
                    "polarity": schema.get_relation_polarity(triple.predicate),
                    "undercuts_relation_id": None,
                    "scope": triple.scope,
                }
            )
    else:
        for atom in view.atoms():
            assert isinstance(atom, TheoryAtom)
            n = _NormalizedNode(
                node_id=atom.id,
                name=atom.text,
                node_type=atom.component_type,
                text_anchor=atom.text_anchor,
                attributes={
                    "intensional_mode": atom.intensional_mode,
                    "attributed_to": atom.attributed_to,
                    "scope_type": atom.scope_type,
                    "epistemic_status": atom.epistemic_status,
                    "measurements": _format_measurements(atom),
                },
                is_implicit_enthymeme=_is_implicit_enthymeme_atom(atom),
            )
            nodes.append(n)
            node_map[n.node_id] = n
        for rel in view.relations():
            assert isinstance(rel, TheoryRelation)
            if triple_scope != "all" and rel.scope != triple_scope:
                continue
            raw_edges.append(
                {
                    "id": rel.relation_id,
                    "premise_ids": rel.effective_premise_ids,
                    "target_id": rel.target_id,
                    "relation_type": rel.relation_type,
                    "polarity": schema.resolve_edge_polarity(
                        rel.relation_type,
                        weight_support=rel.weight_support,
                        weight_attack=rel.weight_attack,
                        weight=rel.weight,
                    ),
                    "undercuts_relation_id": rel.undercuts_relation_id,
                    "scope": rel.scope,
                }
            )

    raw_edge_ids = {item["id"] for item in raw_edges}
    first_order_raw: list[dict[str, Any]] = []
    higher_order_raw: list[dict[str, Any]] = []
    for item in raw_edges:
        is_higher = (
            item["undercuts_relation_id"] is not None
            or item["target_id"] in raw_edge_ids
        )
        if is_higher:
            higher_order_raw.append(item)
        else:
            first_order_raw.append(item)

    def _node_display(nid: str) -> str:
        """Return display name for node ``nid``, falling back to ``nid``."""
        node = node_map.get(nid)
        return node.name if node is not None else nid

    edges: list[_NormalizedEdge] = []
    seen_mirror_to_raws: dict[str, set[tuple[Any, ...]]] = {}
    first_key_by_mirror: dict[str, str] = {}
    mirror_aliases: dict[str, str] = {}
    key_counts: Counter[str] = Counter()
    first_order_verbal_by_id: dict[str, str] = {}
    first_order_key_by_id: dict[str, str] = {}

    for item in first_order_raw:
        orig_premises = tuple(item["premise_ids"])
        orig_rel = str(item["relation_type"])
        orig_tgt = str(item["target_id"])
        norm_premises, norm_rel, norm_tgt, is_sym = (
            _canonicalize_relation_and_endpoints(
                orig_premises, orig_rel, orig_tgt, schema
            )
        )

        exact_sig = (orig_premises, orig_rel.strip().upper(), orig_tgt, "node")
        mirror_sig = f"node::{','.join(norm_premises)}::{norm_rel}::{norm_tgt}"

        prior_raws = seen_mirror_to_raws.get(mirror_sig)
        if prior_raws is not None:
            if deduplicate_exact:
                continue
            if deduplicate_mirrors and exact_sig not in prior_raws:
                prior_raws.add(exact_sig)
                if item["id"] and mirror_sig in first_key_by_mirror:
                    mirror_aliases[item["id"]] = first_key_by_mirror[mirror_sig]
                continue
        seen_mirror_to_raws.setdefault(mirror_sig, set()).add(exact_sig)

        base_key = item["id"] or mirror_sig
        dup_idx = key_counts[base_key]
        key_counts[base_key] += 1
        edge_key = base_key if dup_idx == 0 else f"{base_key}#dup{dup_idx}"
        first_key_by_mirror.setdefault(mirror_sig, edge_key)

        premise_text = " & ".join(_node_display(pid) for pid in norm_premises)
        target_text = _node_display(norm_tgt)
        verbal = f"{premise_text} --{norm_rel}--> {target_text}"
        first_order_verbal_by_id[item["id"]] = verbal
        first_order_key_by_id[item["id"]] = edge_key

        raw_scope = str(item.get("scope", "local"))
        norm_scope: Literal["local", "global"] | None = (
            "local"
            if raw_scope == "local"
            else ("global" if raw_scope == "global" else None)
        )

        edges.append(
            _NormalizedEdge(
                edge_key=edge_key,
                mirror_dedup_key=mirror_sig,
                premise_ids=norm_premises,
                target_id=norm_tgt,
                target_kind="node",
                relation_type=norm_rel,
                original_relation_type=orig_rel.strip().upper(),
                polarity=int(item["polarity"]),
                verbalized=verbal,
                premise_text=premise_text,
                target_text=target_text,
                is_symmetric=is_sym,
                scope=norm_scope,
                attributes={
                    "scope": raw_scope,
                    "relation_type": norm_rel,
                    "polarity": str(int(item["polarity"])),
                },
            )
        )

    for item in higher_order_raw:
        orig_premises = tuple(item["premise_ids"])
        orig_rel = str(item["relation_type"]).strip().upper()
        raw_tgt_edge_id = str(item["undercuts_relation_id"] or item["target_id"])
        resolved_tgt_key = first_order_key_by_id.get(raw_tgt_edge_id, raw_tgt_edge_id)
        mirror_sig = f"edge::{','.join(orig_premises)}::{orig_rel}::{resolved_tgt_key}"
        exact_sig = (orig_premises, orig_rel, resolved_tgt_key, "edge")
        prior_raws = seen_mirror_to_raws.get(mirror_sig)
        if deduplicate_exact and prior_raws is not None:
            continue
        seen_mirror_to_raws.setdefault(mirror_sig, set()).add(exact_sig)

        base_key = item["id"] or mirror_sig
        dup_idx = key_counts[base_key]
        key_counts[base_key] += 1
        edge_key = base_key if dup_idx == 0 else f"{base_key}#dup{dup_idx}"

        premise_text = " & ".join(_node_display(pid) for pid in orig_premises)
        target_text = first_order_verbal_by_id.get(raw_tgt_edge_id, raw_tgt_edge_id)
        verbal = f"{premise_text} --{orig_rel}--> ({target_text})"
        raw_scope = str(item.get("scope", "local"))
        norm_scope = (
            "local"
            if raw_scope == "local"
            else ("global" if raw_scope == "global" else None)
        )
        edges.append(
            _NormalizedEdge(
                edge_key=edge_key,
                mirror_dedup_key=mirror_sig,
                premise_ids=orig_premises,
                target_id=resolved_tgt_key,
                target_kind="edge",
                relation_type=orig_rel,
                original_relation_type=orig_rel,
                polarity=int(item["polarity"]),
                verbalized=verbal,
                premise_text=premise_text,
                target_text=target_text,
                is_symmetric=False,
                scope=norm_scope,
                attributes={
                    "scope": raw_scope,
                    "relation_type": orig_rel,
                    "polarity": str(int(item["polarity"])),
                },
            )
        )

    return nodes, edges, node_map, mirror_aliases


def compute_token_overlap_soft_f1(
    predicted: KnowledgeGraphView | ArgumentGraphView,
    reference: KnowledgeGraphView | ArgumentGraphView,
    *,
    schema: SchemaConfig | None = None,
    triple_scope: Literal["local", "global", "all"] = "all",
) -> TokenOverlapAnchorResult:
    """Compute zero-embedding Token-Overlap Soft F1 anchors via 1-to-1 assignment.

    Evaluates verbalized ``(premises, relation, target)`` triples using exact
    Kuhn-Munkres bipartite matching at three granularities: full token overlap
    (``tau = 1.0``), ``>= 50%`` token overlap (``tau = 0.5``), and unthresholded
    continuous token-overlap Soft F1.

    Parameters
    ----------
    predicted : KnowledgeGraphView or ArgumentGraphView
        Predicted graph role view.
    reference : KnowledgeGraphView or ArgumentGraphView
        Reference gold graph role view.
    schema : SchemaConfig or None, optional
        Schema governing symmetric/inverse relation normalization.
    triple_scope : {"local", "global", "all"}, default "all"
        Optional scope filter applied when extracting triples/relations.

    Returns
    -------
    TokenOverlapAnchorResult
        Full-overlap, half-overlap, and continuous token-overlap P/R/F1 scores.
    """
    active_schema = schema or DEFAULT_SCHEMA
    _, pred_edges, _, _ = _extract_view_nodes_and_edges(
        predicted,
        active_schema,
        triple_scope=triple_scope,
        deduplicate_mirrors=True,
        deduplicate_exact=False,
    )
    _, ref_edges, _, _ = _extract_view_nodes_and_edges(
        reference,
        active_schema,
        triple_scope=triple_scope,
        deduplicate_mirrors=True,
        deduplicate_exact=True,
    )

    n_pred = len(pred_edges)
    n_ref = len(ref_edges)
    if n_pred == 0 and n_ref == 0:
        return TokenOverlapAnchorResult(
            full_overlap_precision=1.0,
            full_overlap_recall=1.0,
            full_overlap_f1=1.0,
            half_overlap_precision=1.0,
            half_overlap_recall=1.0,
            half_overlap_f1=1.0,
            continuous_precision=1.0,
            continuous_recall=1.0,
            continuous_f1=1.0,
            matched_full=0,
            matched_half=0,
            predicted_count=0,
            reference_count=0,
        )
    if n_pred == 0 or n_ref == 0:
        return TokenOverlapAnchorResult(
            full_overlap_precision=0.0,
            full_overlap_recall=0.0,
            full_overlap_f1=0.0,
            half_overlap_precision=0.0,
            half_overlap_recall=0.0,
            half_overlap_f1=0.0,
            continuous_precision=0.0,
            continuous_recall=0.0,
            continuous_f1=0.0,
            matched_full=0,
            matched_half=0,
            predicted_count=n_pred,
            reference_count=n_ref,
        )

    sim = np.zeros((n_pred, n_ref), dtype=np.float64)
    for i, pe in enumerate(pred_edges):
        for j, re_edge in enumerate(ref_edges):
            if pe.target_kind != re_edge.target_kind:
                continue
            p_sim = token_jaccard(pe.premise_text, re_edge.premise_text)
            t_sim = token_jaccard(pe.target_text, re_edge.target_text)
            if (
                pe.is_symmetric
                and re_edge.is_symmetric
                and len(pe.premise_ids) == 1
                and len(re_edge.premise_ids) == 1
            ):
                p_swap = token_jaccard(pe.target_text, re_edge.premise_text)
                t_swap = token_jaccard(pe.premise_text, re_edge.target_text)
                if math.sqrt(p_swap * t_swap) > math.sqrt(p_sim * t_sim):
                    p_sim, t_sim = p_swap, t_swap
            if p_sim <= 0.0 or t_sim <= 0.0:
                continue
            r_sim = token_jaccard(pe.relation_type, re_edge.relation_type)
            sim[i, j] = 0.4 * p_sim + 0.4 * t_sim + 0.2 * r_sim

    full_matches = solve_cardinality_prioritized_assignment(sim, threshold=1.0 - 1e-9)
    half_matches = solve_cardinality_prioritized_assignment(sim, threshold=0.5)
    cont_matches = solve_unthresholded_assignment(sim)

    def _prf(count_or_sum: float) -> tuple[float, float, float]:
        """Compute rounded (precision, recall, F1) from matched count or weight sum."""
        p = count_or_sum / float(n_pred)
        r = count_or_sum / float(n_ref)
        f = (2.0 * p * r / (p + r)) if (p + r) > 0.0 else 0.0
        return round(p, 6), round(r, 6), round(f, 6)

    fp_full, fr_full, ff_full = _prf(float(len(full_matches)))
    fp_half, fr_half, ff_half = _prf(float(len(half_matches)))
    cont_sum = sum(score for _, _, score in cont_matches)
    fp_cont, fr_cont, ff_cont = _prf(cont_sum)

    return TokenOverlapAnchorResult(
        full_overlap_precision=fp_full,
        full_overlap_recall=fr_full,
        full_overlap_f1=ff_full,
        half_overlap_precision=fp_half,
        half_overlap_recall=fr_half,
        half_overlap_f1=ff_half,
        continuous_precision=fp_cont,
        continuous_recall=fr_cont,
        continuous_f1=ff_cont,
        matched_full=len(full_matches),
        matched_half=len(half_matches),
        predicted_count=n_pred,
        reference_count=n_ref,
    )


class OptimalBipartiteTripleAligner:
    """Dual-mode 3-pass exact 1-to-1 Kuhn-Munkres aligner for L2 and L3 graphs.

    Implements :class:`~episteme_contracts.protocols.evaluation.GraphAligner` and
    :class:`~episteme_contracts.fingerprint.Fingerprintable`.

    Parameters
    ----------
    domain : EvaluationDomain, default EvaluationDomain.KNOWLEDGE_GRAPH
        Target graph domain (``KNOWLEDGE_GRAPH`` or ``ARGUMENT_HYPERGRAPH``).
    schema : SchemaConfig or None, optional
        Schema configuration governing symmetric/inverse relations and polarities.
    embedding_model : EmbeddingModel or None, optional
        Optional dense embedding model used in Pass 1 and Pass 2 similarity.
    nli_verifier : NLIVerifier or None, optional
        Optional external frozen 3-class NLI verifier confirming ``SPLIT_PARTITION``.
    node_sim_threshold : float, default 0.55
        Minimum similarity threshold ``tau_node`` for Pass-1 node matching.
    edge_sim_threshold : float, default 0.55
        Minimum similarity threshold ``tau_edge`` for Pass-2 edge/hyperedge matching.
    exact_match_threshold : float, default 0.99
        Threshold above which exact normalized matches emit ``AlignmentStatus.EXACT``.
    borderline_margin : float, default 0.0
        Optional margin below threshold tagging unmatched non-duplicate candidates
        as ``AlignmentStatus.BORDERLINE``.
    enable_split_partition : bool, default True
        Whether to detect deterministic span-partitioned ``SPLIT_PARTITION`` siblings.
    split_span_containment_threshold : float, default 0.85
        Minimum character-span containment ratio for ``SPLIT_PARTITION`` detection.
    nli_entailment_threshold : float, default 0.50
        Minimum NLI entailment probability when ``nli_verifier`` is provided.
    enable_enthymeme_2hop : bool, default True
        Whether to enable signed 2-hop transitive equivalence across unanchored
        implicit enthymeme atoms (forbidding ``- o -``).
    curation_ledger : EpistemicCurationLedger or None, optional
        Optional HITL ledger enforcing ``must_link`` and ``cannot_link`` overrides.
    cache : GraphAlignmentCache or None, optional
        Optional ``FingerprintExcluded`` disk cache for ``GraphAlignment`` artifacts.
    calibration_version : str, default "uncalibrated"
        Version tag of the active calibration fixture/configuration. Defaults
        to ``"uncalibrated"`` when thresholds are passed directly instead of
        via :meth:`calibrated`.
    calibration_language : {"en", "de", "all"} or None, optional
        Language slice used to calibrate thresholds via :meth:`calibrated`, or
        ``None`` for uncalibrated aligners.
    triple_scope : {"local", "global", "all"}, default "all"
        Triple/relation scope filter passed to ``view.triples(triple_scope)``.
    ignore_node_types : bool, default False
        When ``True``, forwards ``ignore_node_types=True`` to
        :func:`score_node_pair` so node category labels do not affect similarity.
    """

    def __init__(
        self,
        *,
        domain: EvaluationDomain = EvaluationDomain.KNOWLEDGE_GRAPH,
        schema: SchemaConfig | None = None,
        embedding_model: EmbeddingModel | None = None,
        nli_verifier: NLIVerifier | None = None,
        node_sim_threshold: float = 0.55,
        edge_sim_threshold: float = 0.55,
        exact_match_threshold: float = 0.99,
        borderline_margin: float = 0.0,
        enable_split_partition: bool = True,
        split_span_containment_threshold: float = 0.85,
        nli_entailment_threshold: float = 0.50,
        enable_enthymeme_2hop: bool = True,
        curation_ledger: EpistemicCurationLedger | None = None,
        cache: GraphAlignmentCache | None = None,
        calibration_version: str = "uncalibrated",
        calibration_language: CalibrationLanguage | None = None,
        triple_scope: Literal["local", "global", "all"] = "all",
        ignore_node_types: bool = False,
    ) -> None:
        """Initialize the 3-pass Kuhn-Munkres bipartite triple/hyperedge aligner."""
        self.domain = domain
        self.schema = schema or DEFAULT_SCHEMA
        self.embedding_model = embedding_model
        self.nli_verifier = nli_verifier
        self.node_sim_threshold = float(node_sim_threshold)
        self.edge_sim_threshold = float(edge_sim_threshold)
        self.exact_match_threshold = float(exact_match_threshold)
        self.borderline_margin = float(borderline_margin)
        self.enable_split_partition = bool(enable_split_partition)
        self.split_span_containment_threshold = float(split_span_containment_threshold)
        self.nli_entailment_threshold = float(nli_entailment_threshold)
        self.enable_enthymeme_2hop = bool(enable_enthymeme_2hop)
        self.curation_ledger = curation_ledger
        self.cache = cache
        self.calibration_version = calibration_version
        self.calibration_language: CalibrationLanguage | None = calibration_language
        self.triple_scope: Literal["local", "global", "all"] = triple_scope
        self.ignore_node_types = bool(ignore_node_types)
        logger.debug(
            "Initialized %s with calibration_version=%s calibration_language=%s "
            "node_threshold=%.4f edge_threshold=%.4f",
            type(self).__name__,
            self.calibration_version,
            self.calibration_language,
            self.node_sim_threshold,
            self.edge_sim_threshold,
        )

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable aligner configuration fingerprint."""
        emb_fp: Any = None
        if self.embedding_model is not None:
            if isinstance(self.embedding_model, Fingerprintable):
                emb_fp = self.embedding_model.fingerprint()
            else:
                model_name = _resolve_model_metadata_attr(
                    self.embedding_model, "model_name"
                ) or _resolve_model_metadata_attr(self.embedding_model, "model")
                emb_dim = _resolve_model_metadata_attr(
                    self.embedding_model, "dimension"
                ) or _resolve_model_metadata_attr(self.embedding_model, "embed_dim")
                emb_fp = {
                    "class": type(self.embedding_model).__name__,
                    "model_name": str(model_name) if model_name is not None else None,
                    "dimension": emb_dim,
                }
        nli_fp: Any = (
            self.nli_verifier.fingerprint() if self.nli_verifier is not None else None
        )
        return {
            "class": type(self).__name__,
            "domain": self.domain.value,
            "schema_version": self.schema.version,
            "triple_scope": self.triple_scope,
            "ignore_node_types": self.ignore_node_types,
            "symmetric_relations": sorted(self.schema.symmetric_relations),
            "inverse_relations": dict(sorted(self.schema.inverse_relations.items())),
            "node_sim_threshold": self.node_sim_threshold,
            "edge_sim_threshold": self.edge_sim_threshold,
            "exact_match_threshold": self.exact_match_threshold,
            "borderline_margin": self.borderline_margin,
            "enable_split_partition": self.enable_split_partition,
            "split_span_containment_threshold": self.split_span_containment_threshold,
            "nli_entailment_threshold": self.nli_entailment_threshold,
            "enable_enthymeme_2hop": self.enable_enthymeme_2hop,
            "calibration_version": self.calibration_version,
            "calibration_language": self.calibration_language,
            "embedding_model": emb_fp,
            "nli_verifier": nli_fp,
        }

    @classmethod
    async def calibrated(
        cls,
        *,
        domain: EvaluationDomain = EvaluationDomain.KNOWLEDGE_GRAPH,
        schema: SchemaConfig | None = None,
        embedding_model: EmbeddingModel | None = None,
        nli_verifier: NLIVerifier | None = None,
        curation_ledger: EpistemicCurationLedger | None = None,
        cache: GraphAlignmentCache | None = None,
        fixture_path: str | None = None,
        language: CalibrationLanguage = "all",
        fixture_version: CalibrationFixtureVersion = DEFAULT_CALIBRATION_FIXTURE_VERSION,
        ignore_node_types: bool = False,
    ) -> tuple[
        OptimalBipartiteTripleAligner,
        ThresholdCalibrationResult,
        ThresholdCalibrationResult,
    ]:
        """Instantiate an aligner calibrated on the topic-disjoint ROC-AUC fixture.

        Parameters
        ----------
        domain : EvaluationDomain, default EvaluationDomain.KNOWLEDGE_GRAPH
            Target graph domain.
        schema : SchemaConfig or None, optional
            Schema configuration governing symmetric/inverse relations.
        embedding_model : EmbeddingModel or None, optional
            Optional dense embedding model used during calibration and alignment.
        nli_verifier : NLIVerifier or None, optional
            Optional NLI verifier for ``SPLIT_PARTITION`` confirmation.
        curation_ledger : EpistemicCurationLedger or None, optional
            Optional HITL curation ledger.
        cache : GraphAlignmentCache or None, optional
            Optional alignment artifact cache.
        fixture_path : str or None, optional
            Optional override filesystem path to a calibration JSON fixture.
        language : {"en", "de", "all"}, default "all"
            Language slice used for threshold calibration.
        fixture_version : {"v1", "v2"}, default "v2"
            Packaged calibration fixture version used when ``fixture_path`` is ``None``.
        ignore_node_types : bool, default False
            Whether to treat node category labels neutrally during scoring.

        Returns
        -------
        tuple of (OptimalBipartiteTripleAligner, ThresholdCalibrationResult, ThresholdCalibrationResult)
            Calibrated aligner plus node and edge calibration diagnostics.
        """
        node_cal, edge_cal = await calibrate_aligner_thresholds(
            embedding_model=embedding_model,
            fixture_path=fixture_path,
            language=language,
            fixture_version=fixture_version,
        )
        logger.info(
            "Calibrated %s using fixture_version=%s language=%s "
            "node_threshold=%.4f (roc_auc=%.4f, hard_negative_fpr=%s) "
            "edge_threshold=%.4f (roc_auc=%.4f, hard_negative_fpr=%s)",
            cls.__name__,
            node_cal.fixture_version,
            node_cal.language,
            node_cal.threshold,
            node_cal.roc_auc,
            node_cal.hard_negative_fpr,
            edge_cal.threshold,
            edge_cal.roc_auc,
            edge_cal.hard_negative_fpr,
        )
        aligner = cls(
            domain=domain,
            schema=schema,
            embedding_model=embedding_model,
            nli_verifier=nli_verifier,
            node_sim_threshold=node_cal.threshold,
            edge_sim_threshold=edge_cal.threshold,
            curation_ledger=curation_ledger,
            cache=cache,
            calibration_version=node_cal.fixture_version,
            calibration_language=node_cal.language,
            ignore_node_types=ignore_node_types,
        )
        return aligner, node_cal, edge_cal

    async def _embed_texts(self, texts: Sequence[str]) -> dict[str, list[float]]:
        """Batch-embed unique non-empty strings when ``self.embedding_model`` is active."""
        if self.embedding_model is None:
            return {}
        unique = list(dict.fromkeys(t for t in texts if t))
        if not unique:
            return {}
        vecs = await self.embedding_model.aget_text_embedding_batch(unique)
        return {txt: list(vec) for txt, vec in zip(unique, vecs, strict=True)}

    def _compute_node_similarity(
        self,
        pred_node: _NormalizedNode,
        ref_node: _NormalizedNode,
        cos_map: Mapping[tuple[str, str], float],
        *,
        has_embeddings: bool,
    ) -> tuple[float, dict[str, float]]:
        """Compute composite node similarity in ``[0.0, 1.0]`` with component breakdown."""
        anchor_iou = _span_iou(pred_node.text_anchor, ref_node.text_anchor)
        emb_sim = cos_map.get((pred_node.name, ref_node.name), 0.0)
        return score_node_pair(
            pred_node.name,
            ref_node.name,
            pred_type=pred_node.node_type,
            ref_type=ref_node.node_type,
            emb_sim=emb_sim,
            anchor_iou=anchor_iou,
            has_embeddings=has_embeddings,
            ignore_node_types=self.ignore_node_types,
        )

    def _curation_node_masks(
        self,
        pred_nodes: Sequence[_NormalizedNode],
        ref_nodes: Sequence[_NormalizedNode],
    ) -> tuple[set[tuple[int, int]], set[tuple[int, int]]]:
        """Extract Pass-1 must-link and cannot-link index masks from ``curation_ledger``."""
        if self.curation_ledger is None:
            return set(), set()
        must_link: set[tuple[int, int]] = set()
        cannot_link: set[tuple[int, int]] = set()
        for i, pn in enumerate(pred_nodes):
            for j, rn in enumerate(ref_nodes):
                if self.curation_ledger.is_cannot_link(
                    pn.node_id, rn.node_id, pn.name, rn.name
                ):
                    cannot_link.add((i, j))
                elif self.curation_ledger.is_must_link(
                    pn.node_id, rn.node_id, pn.name, rn.name
                ):
                    must_link.add((i, j))
        return must_link, cannot_link

    def _curation_edge_masks(
        self,
        pred_edges: Sequence[_NormalizedEdge],
        ref_edges: Sequence[_NormalizedEdge],
    ) -> tuple[set[tuple[int, int]], set[tuple[int, int]]]:
        """Extract edge must-link/cannot-link masks from ``curation_ledger``."""
        if self.curation_ledger is None:
            return set(), set()
        must_link: set[tuple[int, int]] = set()
        cannot_link: set[tuple[int, int]] = set()
        for i, pe in enumerate(pred_edges):
            for j, re_edge in enumerate(ref_edges):
                if self.curation_ledger.is_cannot_link(
                    pe.edge_key, re_edge.edge_key, pe.verbalized, re_edge.verbalized
                ):
                    cannot_link.add((i, j))
                elif self.curation_ledger.is_must_link(
                    pe.edge_key, re_edge.edge_key, pe.verbalized, re_edge.verbalized
                ):
                    must_link.add((i, j))
        return must_link, cannot_link

    def _align_nodes(
        self,
        pred_nodes: Sequence[_NormalizedNode],
        ref_nodes: Sequence[_NormalizedNode],
        cos_map: Mapping[tuple[str, str], float],
        *,
        has_embeddings: bool,
    ) -> tuple[list[NodeAlignment], dict[str, str], dict[str, str]]:
        """Execute Pass-1 exact 1-to-1 Kuhn-Munkres node alignment plus ``SPLIT_PARTITION``."""
        n_pred = len(pred_nodes)
        n_ref = len(ref_nodes)
        sim_mat = np.zeros((n_pred, n_ref), dtype=np.float64)
        breakdowns: dict[tuple[int, int], dict[str, float]] = {}

        for i, pn in enumerate(pred_nodes):
            for j, rn in enumerate(ref_nodes):
                score, bd = self._compute_node_similarity(
                    pn, rn, cos_map, has_embeddings=has_embeddings
                )
                sim_mat[i, j] = score
                breakdowns[(i, j)] = bd

        must_link, cannot_link = self._curation_node_masks(pred_nodes, ref_nodes)
        matches = solve_cardinality_prioritized_assignment(
            sim_mat,
            threshold=self.node_sim_threshold,
            curated_must_link=must_link,
            curated_cannot_link=cannot_link,
        )

        matched_pred_idx: dict[int, tuple[int, float]] = {
            ri: (ci, sim) for ri, ci, sim in matches
        }
        matched_ref_idx: dict[int, int] = {ci: ri for ri, ci, _ in matches}

        alignments: list[NodeAlignment] = []
        pred_to_ref: dict[str, str] = {}
        ref_to_pred: dict[str, str] = {}
        assigned_anchors_by_ref: dict[int, list[TextAnchor]] = {}

        for ri, (ci, sim_val) in sorted(matched_pred_idx.items()):
            pn = pred_nodes[ri]
            rn = ref_nodes[ci]
            if (ri, ci) in must_link:
                status = AlignmentStatus.CURATED_MATCH
            elif sim_val >= self.exact_match_threshold and (
                normalize_text(pn.name) == normalize_text(rn.name)
            ):
                status = AlignmentStatus.EXACT
            else:
                status = AlignmentStatus.SOFT_MATCH
            alignments.append(
                NodeAlignment(
                    pred_id=pn.node_id,
                    ref_id=rn.node_id,
                    similarity=round(sim_val, 6),
                    status=status,
                    component_breakdown=breakdowns.get((ri, ci), {}),
                )
            )
            pred_to_ref[pn.node_id] = rn.node_id
            ref_to_pred[rn.node_id] = pn.node_id
            if pn.text_anchor is not None:
                assigned_anchors_by_ref.setdefault(ci, []).append(pn.text_anchor)

        # Deterministic non-LLM SPLIT_PARTITION detection for unmatched predictions
        split_candidates: list[tuple[int, int, float]] = []
        unmatched_pred_indices = [i for i in range(n_pred) if i not in matched_pred_idx]
        if self.enable_split_partition:
            for ri in unmatched_pred_indices:
                pn = pred_nodes[ri]
                if pn.text_anchor is None:
                    continue
                best_ref_idx: int | None = None
                best_containment = 0.0
                for ci in sorted(matched_ref_idx):
                    if (ri, ci) in cannot_link:
                        continue
                    rn = ref_nodes[ci]
                    primary_anchor = pred_nodes[matched_ref_idx[ci]].text_anchor
                    if (
                        primary_anchor is not None
                        and rn.text_anchor is not None
                        and (_span_iou(primary_anchor, rn.text_anchor) or 0.0)
                        >= self.split_span_containment_threshold
                    ):
                        # Primary match already covers the full gold span
                        continue
                    containment = _span_containment(pn.text_anchor, rn.text_anchor)
                    if containment < self.split_span_containment_threshold:
                        continue
                    # Ensure sibling does not duplicate an existing assigned span
                    sibling_anchors = assigned_anchors_by_ref.get(ci, [])
                    is_dup_span = any(
                        (_span_iou(pn.text_anchor, sib) or 0.0)
                        >= self.split_span_containment_threshold
                        for sib in sibling_anchors
                    )
                    if is_dup_span:
                        continue
                    if containment > best_containment:
                        best_containment = containment
                        best_ref_idx = ci
                if best_ref_idx is not None:
                    split_candidates.append((ri, best_ref_idx, best_containment))

        nli_accepted: set[int] = set()
        if split_candidates and self.nli_verifier is not None:
            pairs = [
                (ref_nodes[ci].name, pred_nodes[ri].name)
                for ri, ci, _ in split_candidates
            ]
            probs = self.nli_verifier.predict_nli(pairs)
            for (ri, _, _), (p_entail, _p_neut, _p_contra) in zip(
                split_candidates, probs, strict=True
            ):
                if p_entail >= self.nli_entailment_threshold:
                    nli_accepted.add(ri)
        else:
            nli_accepted = {ri for ri, _, _ in split_candidates}

        split_by_pred: dict[int, tuple[int, float]] = {}
        for ri, ci, cont in split_candidates:
            if ri not in nli_accepted:
                continue
            pn_anchor = pred_nodes[ri].text_anchor
            if pn_anchor is None:
                continue
            sibling_anchors = assigned_anchors_by_ref.get(ci, [])
            is_dup_sibling = any(
                (_span_iou(pn_anchor, sib) or 0.0)
                >= self.split_span_containment_threshold
                for sib in sibling_anchors
            )
            if is_dup_sibling:
                continue
            split_by_pred[ri] = (ci, cont)
            assigned_anchors_by_ref.setdefault(ci, []).append(pn_anchor)

        for ri in unmatched_pred_indices:
            pn = pred_nodes[ri]
            if ri in split_by_pred:
                ci, cont = split_by_pred[ri]
                rn = ref_nodes[ci]
                alignments.append(
                    NodeAlignment(
                        pred_id=pn.node_id,
                        ref_id=rn.node_id,
                        similarity=round(cont, 6),
                        status=AlignmentStatus.SPLIT_PARTITION,
                        component_breakdown={"span_containment": round(cont, 6)},
                    )
                )
                pred_to_ref[pn.node_id] = rn.node_id
                continue

            status = AlignmentStatus.SPURIOUS
            best_unmatched_sim = 0.0
            if self.borderline_margin > 0.0 and n_ref > 0:
                unmatched_ref_sims = [
                    float(sim_mat[ri, j])
                    for j in range(n_ref)
                    if j not in matched_ref_idx and (ri, j) not in cannot_link
                ]
                if unmatched_ref_sims:
                    best_unmatched_sim = max(unmatched_ref_sims)
                    if (
                        self.node_sim_threshold - self.borderline_margin
                        <= best_unmatched_sim
                        < self.node_sim_threshold
                    ):
                        status = AlignmentStatus.BORDERLINE
            alignments.append(
                NodeAlignment(
                    pred_id=pn.node_id,
                    ref_id=None,
                    similarity=round(best_unmatched_sim, 6),
                    status=status,
                )
            )

        for ci in range(n_ref):
            if ci not in matched_ref_idx:
                alignments.append(
                    NodeAlignment(
                        pred_id=None,
                        ref_id=ref_nodes[ci].node_id,
                        similarity=0.0,
                        status=AlignmentStatus.OMITTED,
                    )
                )

        return alignments, pred_to_ref, ref_to_pred

    def _synthesize_2hop_enthymeme_edges(
        self,
        pred_nodes: Sequence[_NormalizedNode],
        pred_edges: Sequence[_NormalizedEdge],
        ref_edges: Sequence[_NormalizedEdge],
        pred_to_ref: Mapping[str, str],
    ) -> list[_NormalizedEdge]:
        """Synthesize signed 2-hop equivalence bridges across unanchored implicit enthymemes."""
        if not self.enable_enthymeme_2hop:
            return []
        node_by_id = {n.node_id: n for n in pred_nodes}
        implicit_ids = {n.node_id for n in pred_nodes if n.is_implicit_enthymeme}
        if not implicit_ids:
            return []

        first_order_binary = [
            e
            for e in pred_edges
            if e.target_kind == "node" and len(e.premise_ids) == 1 and e.polarity != 0
        ]
        incoming_to_implicit: dict[str, list[_NormalizedEdge]] = {}
        outgoing_from_implicit: dict[str, list[_NormalizedEdge]] = {}
        for edge in first_order_binary:
            src = edge.premise_ids[0]
            tgt = edge.target_id
            if tgt in implicit_ids and src not in implicit_ids:
                incoming_to_implicit.setdefault(tgt, []).append(edge)
            if src in implicit_ids and tgt not in implicit_ids:
                outgoing_from_implicit.setdefault(src, []).append(edge)

        ref_lookup: set[tuple[str, str, int]] = {
            (re_edge.premise_ids[0], re_edge.target_id, re_edge.polarity)
            for re_edge in ref_edges
            if re_edge.target_kind == "node" and len(re_edge.premise_ids) == 1
        }

        synthesized: list[_NormalizedEdge] = []
        seen_bridge_keys: set[str] = set()
        for mid in sorted(implicit_ids):
            for e_in in incoming_to_implicit.get(mid, ()):
                for e_out in outgoing_from_implicit.get(mid, ()):
                    src = e_in.premise_ids[0]
                    tgt = e_out.target_id
                    if src == tgt:
                        continue
                    composed_pol = _compose_2hop_polarity(e_in.polarity, e_out.polarity)
                    if composed_pol is None:
                        continue
                    ref_src = pred_to_ref.get(src)
                    ref_tgt = pred_to_ref.get(tgt)
                    if ref_src is None or ref_tgt is None:
                        continue
                    if (ref_src, ref_tgt, composed_pol) not in ref_lookup:
                        continue

                    bridge_key = f"enthymeme-2hop::{e_in.edge_key}>>{e_out.edge_key}"
                    if bridge_key in seen_bridge_keys:
                        continue
                    seen_bridge_keys.add(bridge_key)
                    rel_label = (
                        self.schema.default_support_relation()
                        if composed_pol > 0
                        else self.schema.default_attack_relation()
                    )
                    src_name = node_by_id[src].name if src in node_by_id else src
                    tgt_name = node_by_id[tgt].name if tgt in node_by_id else tgt
                    synthesized.append(
                        _NormalizedEdge(
                            edge_key=bridge_key,
                            mirror_dedup_key=f"2hop::{src}::{composed_pol}::{tgt}",
                            premise_ids=(src,),
                            target_id=tgt,
                            target_kind="node",
                            relation_type=rel_label,
                            original_relation_type=rel_label,
                            polarity=composed_pol,
                            verbalized=f"{src_name} --{rel_label}--> {tgt_name}",
                            premise_text=src_name,
                            target_text=tgt_name,
                            is_symmetric=False,
                            attributes={
                                "scope": "local",
                                "relation_type": rel_label,
                                "polarity": str(composed_pol),
                            },
                            consumed_constituent_keys=(e_in.edge_key, e_out.edge_key),
                        )
                    )
        return synthesized

    def _relation_label_similarity(
        self,
        pe: _NormalizedEdge,
        re_edge: _NormalizedEdge,
        cos_map: Mapping[tuple[str, str], float],
    ) -> float:
        """Compute predicate similarity accounting for schema polarity compatibility."""
        if pe.relation_type == re_edge.relation_type:
            return 1.0
        lex = token_jaccard(pe.relation_type, re_edge.relation_type)
        emb = cos_map.get((pe.relation_type, re_edge.relation_type), 0.0)
        base = max(lex, emb)
        if (
            pe.polarity != 0
            and re_edge.polarity != 0
            and pe.polarity != re_edge.polarity
        ):
            return 0.0
        if pe.polarity != 0 and pe.polarity == re_edge.polarity:
            return max(0.5, base)
        return base

    def _graph_consistent_edge_similarity(
        self,
        pe: _NormalizedEdge,
        re_edge: _NormalizedEdge,
        *,
        pred_to_ref: Mapping[str, str],
        pass2a_edge_pred_to_ref: Mapping[str, str],
        cos_map: Mapping[tuple[str, str], float],
    ) -> float:
        """Compute Pass-2a or Pass-2b similarity gated by upstream alignments."""
        if pe.target_kind != re_edge.target_kind:
            return 0.0

        mapped_premises = {
            pred_to_ref[pid] for pid in pe.premise_ids if pid in pred_to_ref
        }
        ref_premises = set(re_edge.premise_ids)
        if not mapped_premises or not ref_premises:
            return 0.0

        if pe.target_kind == "node":
            mapped_target = pred_to_ref.get(pe.target_id)
            direct_target_ok = mapped_target == re_edge.target_id
            direct_union = mapped_premises | ref_premises
            direct_prem_jacc = (
                float(len(mapped_premises & ref_premises)) / float(len(direct_union))
                if direct_union
                else 0.0
            )
            direct_ok = direct_target_ok and direct_prem_jacc > 0.0

            swap_ok = False
            if (
                not direct_ok
                and pe.is_symmetric
                and re_edge.is_symmetric
                and len(pe.premise_ids) == 1
                and len(re_edge.premise_ids) == 1
            ):
                swap_ok = (
                    mapped_target == re_edge.premise_ids[0]
                    and pred_to_ref.get(pe.premise_ids[0]) == re_edge.target_id
                )
            if not direct_ok and not swap_ok:
                return 0.0
            endpoint_score = 1.0 if swap_ok else (0.5 * direct_prem_jacc + 0.5)
        else:
            mapped_target_edge = pass2a_edge_pred_to_ref.get(pe.target_id)
            if mapped_target_edge != re_edge.target_id:
                return 0.0
            union_p = mapped_premises | ref_premises
            prem_jacc = (
                float(len(mapped_premises & ref_premises)) / float(len(union_p))
                if union_p
                else 0.0
            )
            if prem_jacc <= 0.0:
                return 0.0
            endpoint_score = 0.5 * prem_jacc + 0.5

        rel_sim = self._relation_label_similarity(pe, re_edge, cos_map)
        if (
            pe.polarity != 0
            and re_edge.polarity != 0
            and pe.polarity != re_edge.polarity
        ):
            return 0.0
        verbal_sim = (
            1.0
            if pe.verbalized == re_edge.verbalized
            else token_jaccard(pe.verbalized, re_edge.verbalized)
        )
        verbal_sim = max(
            verbal_sim,
            cos_map.get((pe.verbalized, re_edge.verbalized), 0.0),
        )
        return float(
            max(
                0.0,
                min(1.0, 0.45 * endpoint_score + 0.40 * rel_sim + 0.15 * verbal_sim),
            )
        )

    def _standalone_edge_similarity(
        self,
        pe: _NormalizedEdge,
        re_edge: _NormalizedEdge,
        cos_map: Mapping[tuple[str, str], float],
    ) -> float:
        """Compute contextualized triple similarity independent of Pass-1 entity linking."""
        if pe.target_kind != re_edge.target_kind:
            return 0.0
        if (
            pe.polarity != 0
            and re_edge.polarity != 0
            and pe.polarity != re_edge.polarity
        ):
            return 0.0

        def _text_sim(txt_a: str, txt_b: str) -> float:
            """Compute max(token Jaccard, cosine similarity) for text pairs."""
            lex = token_jaccard(txt_a, txt_b)
            emb = cos_map.get((txt_a, txt_b), 0.0)
            return max(lex, emb)

        prem_sim = _text_sim(pe.premise_text, re_edge.premise_text)
        tgt_sim = _text_sim(pe.target_text, re_edge.target_text)

        # Reject reversed asymmetric binary edges explicitly
        if (
            not (pe.is_symmetric and re_edge.is_symmetric)
            and pe.target_kind == "node"
            and len(pe.premise_ids) == 1
            and len(re_edge.premise_ids) == 1
        ):
            p_norm = normalize_text(pe.premise_text)
            t_norm = normalize_text(pe.target_text)
            rp_norm = normalize_text(re_edge.premise_text)
            rt_norm = normalize_text(re_edge.target_text)
            if (
                p_norm
                and t_norm
                and p_norm != t_norm
                and p_norm == rt_norm
                and t_norm == rp_norm
            ):
                return 0.0

        if (
            pe.is_symmetric
            and re_edge.is_symmetric
            and len(pe.premise_ids) == 1
            and len(re_edge.premise_ids) == 1
        ):
            swap_p = _text_sim(pe.target_text, re_edge.premise_text)
            swap_t = _text_sim(pe.premise_text, re_edge.target_text)
            if math.sqrt(swap_p * swap_t) > math.sqrt(prem_sim * tgt_sim):
                prem_sim, tgt_sim = swap_p, swap_t

        rel_sim = self._relation_label_similarity(pe, re_edge, cos_map)
        verbal_sim = _text_sim(pe.verbalized, re_edge.verbalized)
        return score_standalone_edge_components(prem_sim, tgt_sim, rel_sim, verbal_sim)

    def _emit_edge_alignments(
        self,
        *,
        pred_edges: Sequence[_NormalizedEdge],
        ref_edges: Sequence[_NormalizedEdge],
        sim_mat: np.ndarray,
        matches: Sequence[tuple[int, int, float]],
        must_link: set[tuple[int, int]],
        cannot_link: set[tuple[int, int]],
        thresholded: bool,
    ) -> list[EdgeAlignment]:
        """Convert bipartite index assignments into typed :class:`EdgeAlignment` records."""
        matched_pred: dict[int, tuple[int, float]] = {
            ri: (ci, sim) for ri, ci, sim in matches
        }
        matched_ref: set[int] = {ci for _, ci, _ in matches}
        results: list[EdgeAlignment] = []

        for ri, (ci, sim_val) in sorted(matched_pred.items()):
            pe = pred_edges[ri]
            re_edge = ref_edges[ci]
            if (ri, ci) in must_link:
                status = AlignmentStatus.CURATED_MATCH
            elif (
                sim_val >= self.exact_match_threshold
                and pe.relation_type == re_edge.relation_type
                and normalize_text(pe.verbalized) == normalize_text(re_edge.verbalized)
            ):
                status = AlignmentStatus.EXACT
            else:
                status = AlignmentStatus.SOFT_MATCH
            pol_ok: bool | None = (
                pe.polarity == re_edge.polarity
                if (pe.polarity != 0 or re_edge.polarity != 0)
                else True
            )
            results.append(
                EdgeAlignment(
                    pred_edge_key=pe.edge_key,
                    ref_edge_key=re_edge.edge_key,
                    pred_premise_ids=pe.premise_ids,
                    pred_target_id=pe.target_id,
                    ref_premise_ids=re_edge.premise_ids,
                    ref_target_id=re_edge.target_id,
                    target_kind=pe.target_kind,
                    pred_relation=pe.relation_type,
                    ref_relation=re_edge.relation_type,
                    similarity=round(sim_val, 6),
                    polarity_concordant=pol_ok,
                    scope=pe.scope or re_edge.scope,
                    status=status,
                )
            )

        for ri, pe in enumerate(pred_edges):
            if ri in matched_pred:
                continue
            status = AlignmentStatus.SPURIOUS
            best_sim = 0.0
            if thresholded and self.borderline_margin > 0.0 and len(ref_edges) > 0:
                unmatched_scores = [
                    float(sim_mat[ri, j])
                    for j in range(len(ref_edges))
                    if j not in matched_ref and (ri, j) not in cannot_link
                ]
                if unmatched_scores:
                    best_sim = max(unmatched_scores)
                    if (
                        self.edge_sim_threshold - self.borderline_margin
                        <= best_sim
                        < self.edge_sim_threshold
                    ):
                        status = AlignmentStatus.BORDERLINE
            results.append(
                EdgeAlignment(
                    pred_edge_key=pe.edge_key,
                    ref_edge_key=None,
                    pred_premise_ids=pe.premise_ids,
                    pred_target_id=pe.target_id,
                    ref_premise_ids=(),
                    ref_target_id=None,
                    target_kind=pe.target_kind,
                    pred_relation=pe.relation_type,
                    ref_relation=None,
                    similarity=round(best_sim, 6),
                    polarity_concordant=None,
                    scope=pe.scope,
                    status=status,
                )
            )

        for ci, re_edge in enumerate(ref_edges):
            if ci not in matched_ref:
                results.append(
                    EdgeAlignment(
                        pred_edge_key=None,
                        ref_edge_key=re_edge.edge_key,
                        pred_premise_ids=(),
                        pred_target_id=None,
                        ref_premise_ids=re_edge.premise_ids,
                        ref_target_id=re_edge.target_id,
                        target_kind=re_edge.target_kind,
                        pred_relation=None,
                        ref_relation=re_edge.relation_type,
                        similarity=0.0,
                        polarity_concordant=None,
                        scope=re_edge.scope,
                        status=AlignmentStatus.OMITTED,
                    )
                )

        return results

    def _compute_directionality_inversion_rate(
        self,
        pred_edges: Sequence[_NormalizedEdge],
        ref_edges: Sequence[_NormalizedEdge],
        edge_alignments: Sequence[EdgeAlignment],
        pred_to_ref: Mapping[str, str],
    ) -> float:
        """Compute fraction of asymmetric binary predicted edges matching a reversed ref edge."""
        asymmetric_pred = [
            pe
            for pe in pred_edges
            if not pe.is_symmetric
            and pe.target_kind == "node"
            and len(pe.premise_ids) == 1
        ]
        if not asymmetric_pred:
            return 0.0

        matched_pred_keys = {
            ea.pred_edge_key
            for ea in edge_alignments
            if ea.pred_edge_key is not None
            and ea.ref_edge_key is not None
            and ea.status
            in {
                AlignmentStatus.EXACT,
                AlignmentStatus.SOFT_MATCH,
                AlignmentStatus.CURATED_MATCH,
            }
        }
        ref_by_endpoints: set[tuple[str, str, str]] = {
            (re_edge.premise_ids[0], re_edge.relation_type, re_edge.target_id)
            for re_edge in ref_edges
            if not re_edge.is_symmetric
            and re_edge.target_kind == "node"
            and len(re_edge.premise_ids) == 1
        }
        ref_name_by_endpoints: set[tuple[str, str, str]] = {
            (
                normalize_text(re_edge.premise_text),
                re_edge.relation_type,
                normalize_text(re_edge.target_text),
            )
            for re_edge in ref_edges
            if not re_edge.is_symmetric
            and re_edge.target_kind == "node"
            and len(re_edge.premise_ids) == 1
        }

        inverted = 0
        for pe in asymmetric_pred:
            if pe.edge_key in matched_pred_keys:
                continue
            p0 = pe.premise_ids[0]
            t0 = pe.target_id
            mapped_p = pred_to_ref.get(p0)
            mapped_t = pred_to_ref.get(t0)
            id_reversed = (
                mapped_p is not None
                and mapped_t is not None
                and (mapped_t, pe.relation_type, mapped_p) in ref_by_endpoints
            )
            name_reversed = (
                normalize_text(pe.target_text),
                pe.relation_type,
                normalize_text(pe.premise_text),
            ) in ref_name_by_endpoints
            if id_reversed or name_reversed:
                inverted += 1

        return round(float(inverted) / float(len(asymmetric_pred)), 6)

    def _compute_attribute_agreement(
        self,
        *,
        pred_nodes: Sequence[_NormalizedNode],
        ref_nodes: Sequence[_NormalizedNode],
        pred_edges: Sequence[_NormalizedEdge],
        ref_edges: Sequence[_NormalizedEdge],
        node_alignments: Sequence[NodeAlignment],
        edge_alignments: Sequence[EdgeAlignment],
    ) -> AttributeAgreementMatrix:
        """Execute Pass-3 property-graph attribute agreement matrix."""
        pred_node_map = {n.node_id: n for n in pred_nodes}
        ref_node_map = {n.node_id: n for n in ref_nodes}
        pred_edge_map = {e.edge_key: e for e in pred_edges}
        ref_edge_map = {e.edge_key: e for e in ref_edges}

        matched_statuses = {
            AlignmentStatus.EXACT,
            AlignmentStatus.SOFT_MATCH,
            AlignmentStatus.CURATED_MATCH,
        }

        node_field_names = (
            "intensional_mode",
            "attributed_to",
            "scope_type",
            "epistemic_status",
            "measurements",
        )
        node_stats: dict[str, list[int]] = {f: [0, 0] for f in node_field_names}
        node_residuals: dict[str, Counter[str]] = {
            f: Counter() for f in node_field_names
        }

        matched_ref_nodes: set[str] = set()
        for entry in node_alignments:
            if (
                entry.pred_id is None
                or entry.ref_id is None
                or entry.status not in matched_statuses
            ):
                continue
            matched_ref_nodes.add(entry.ref_id)
            pn = pred_node_map.get(entry.pred_id)
            rn = ref_node_map.get(entry.ref_id)
            if pn is None or rn is None:
                continue
            for field_name in node_field_names:
                p_val = pn.attributes.get(field_name)
                r_val = rn.attributes.get(field_name)
                if p_val is None and r_val is None:
                    continue
                node_stats[field_name][1] += 1
                p_norm = (p_val or "<none>").strip().lower()
                r_norm = (r_val or "<none>").strip().lower()
                if p_norm == r_norm:
                    node_stats[field_name][0] += 1
                else:
                    node_residuals[field_name][f"{r_norm}->{p_norm}"] += 1

        edge_field_names = ("relation_type", "polarity", "scope")
        edge_stats: dict[str, list[int]] = {f: [0, 0] for f in edge_field_names}
        edge_residuals: dict[str, Counter[str]] = {
            f: Counter() for f in edge_field_names
        }
        matched_ref_edges: set[str] = set()

        for entry in edge_alignments:
            if (
                entry.pred_edge_key is None
                or entry.ref_edge_key is None
                or entry.status not in matched_statuses
            ):
                continue
            matched_ref_edges.add(entry.ref_edge_key)
            pe = pred_edge_map.get(entry.pred_edge_key)
            re_edge = ref_edge_map.get(entry.ref_edge_key)
            if pe is None or re_edge is None:
                continue
            for field_name in edge_field_names:
                p_val = pe.attributes.get(field_name)
                r_val = re_edge.attributes.get(field_name)
                if p_val is None and r_val is None:
                    continue
                edge_stats[field_name][1] += 1
                p_norm = (p_val or "<none>").strip().lower()
                r_norm = (r_val or "<none>").strip().lower()
                if p_norm == r_norm:
                    edge_stats[field_name][0] += 1
                else:
                    edge_residuals[field_name][f"{r_norm}->{p_norm}"] += 1

        node_fields = {
            f: AttributeFieldAgreement(
                field_name=f,
                exact_agreement_rate=round(
                    node_stats[f][0] / float(node_stats[f][1]), 6
                ),
                matched_count=node_stats[f][0],
                total_compared=node_stats[f][1],
                residual_counts=dict(node_residuals[f]),
            )
            for f in node_field_names
            if node_stats[f][1] > 0
        }
        edge_fields = {
            f: AttributeFieldAgreement(
                field_name=f,
                exact_agreement_rate=round(
                    edge_stats[f][0] / float(edge_stats[f][1]), 6
                ),
                matched_count=edge_stats[f][0],
                total_compared=edge_stats[f][1],
                residual_counts=dict(edge_residuals[f]),
            )
            for f in edge_field_names
            if edge_stats[f][1] > 0
        }

        total_matched_attrs = sum(
            v.matched_count for v in (*node_fields.values(), *edge_fields.values())
        )
        total_compared_attrs = sum(
            v.total_compared for v in (*node_fields.values(), *edge_fields.values())
        )
        overall = (
            round(total_matched_attrs / float(total_compared_attrs), 6)
            if total_compared_attrs > 0
            else 1.0
        )

        total_ref_items = len(ref_nodes) + len(ref_edges)
        total_matched_ref_items = len(matched_ref_nodes) + len(matched_ref_edges)
        coverage_recall = (
            round(total_matched_ref_items / float(total_ref_items), 6)
            if total_ref_items > 0
            else 1.0
        )
        return AttributeAgreementMatrix(
            aligned_coverage_recall=coverage_recall,
            node_fields=node_fields,
            edge_fields=edge_fields,
            overall_agreement=overall,
        )

    @staticmethod
    def _view_fingerprint(
        nodes: Sequence[_NormalizedNode],
        edges: Sequence[_NormalizedEdge],
    ) -> str:
        """Compute deterministic content fingerprint for cache keying."""
        return stable_fingerprint(
            {
                "nodes": [
                    {
                        "id": n.node_id,
                        "name": n.name,
                        "type": n.node_type,
                        "anchor": (
                            n.text_anchor.model_dump(mode="json")
                            if n.text_anchor is not None
                            else None
                        ),
                        "attrs": n.attributes,
                    }
                    for n in nodes
                ],
                "edges": [
                    {
                        "key": e.edge_key,
                        "premises": list(e.premise_ids),
                        "rel": e.relation_type,
                        "target": e.target_id,
                        "kind": e.target_kind,
                        "attrs": e.attributes,
                    }
                    for e in edges
                ],
            }
        )

    @staticmethod
    def _filter_p2a_with_bridges(
        pred_p2a_with_bridges: Sequence[_NormalizedEdge],
        ref_p2a: Sequence[_NormalizedEdge],
        p2a_sim: np.ndarray,
        matches: Sequence[tuple[int, int, float]],
        must_p2a: set[tuple[int, int]],
        cannot_p2a: set[tuple[int, int]],
    ) -> tuple[
        list[_NormalizedEdge],
        np.ndarray,
        list[tuple[int, int, float]],
        set[tuple[int, int]],
        set[tuple[int, int]],
        dict[str, str],
    ]:
        """Retain matched 2-hop enthymeme bridges, suppress consumed constituents, drop unmatched bridges."""
        matched_bridge_indices = {
            ri
            for ri, _, _ in matches
            if pred_p2a_with_bridges[ri].consumed_constituent_keys
        }
        matched_non_bridge_keys = {
            pred_p2a_with_bridges[ri].edge_key
            for ri, _, _ in matches
            if not pred_p2a_with_bridges[ri].consumed_constituent_keys
        }
        consumed_keys: set[str] = set()
        bridge_aliases: dict[str, str] = {}
        for ri in sorted(matched_bridge_indices):
            bridge = pred_p2a_with_bridges[ri]
            for const_key in bridge.consumed_constituent_keys:
                if const_key not in matched_non_bridge_keys:
                    consumed_keys.add(const_key)
                    bridge_aliases[const_key] = bridge.edge_key

        keep_p2a_indices = [
            idx
            for idx, pe in enumerate(pred_p2a_with_bridges)
            if (pe.edge_key not in consumed_keys)
            and (not pe.consumed_constituent_keys or idx in matched_bridge_indices)
        ]
        remap_p2a = {
            old_idx: new_idx for new_idx, old_idx in enumerate(keep_p2a_indices)
        }
        filtered_pred = [pred_p2a_with_bridges[idx] for idx in keep_p2a_indices]
        filtered_sim = (
            p2a_sim[keep_p2a_indices, :]
            if keep_p2a_indices and len(ref_p2a) > 0
            else np.zeros((len(filtered_pred), len(ref_p2a)), dtype=np.float64)
        )
        filtered_matches = [
            (remap_p2a[ri], ci, s) for ri, ci, s in matches if ri in remap_p2a
        ]
        filtered_must = {(remap_p2a[ri], ci) for ri, ci in must_p2a if ri in remap_p2a}
        filtered_cannot = {
            (remap_p2a[ri], ci) for ri, ci in cannot_p2a if ri in remap_p2a
        }
        return (
            filtered_pred,
            filtered_sim,
            filtered_matches,
            filtered_must,
            filtered_cannot,
            bridge_aliases,
        )

    async def align(
        self,
        predicted: KnowledgeGraphView | ArgumentGraphView,
        reference: KnowledgeGraphView | ArgumentGraphView,
        *,
        run_id: str = "",
        dataset_id: str = "",
    ) -> GraphAlignment:
        """Compute canonical dual-mode 3-pass bipartite :class:`GraphAlignment`.

        Parameters
        ----------
        predicted : KnowledgeGraphView or ArgumentGraphView
            Predicted role view.
        reference : KnowledgeGraphView or ArgumentGraphView
            Reference gold role view.
        run_id : str, default ""
            Evaluated run identifier.
        dataset_id : str, default ""
            Reference dataset identifier.

        Returns
        -------
        GraphAlignment
            Immutable bipartite alignment artifact with Pass-1 nodes, Pass-2a/2b
            graph-consistent and standalone edges, unthresholded assignments,
            Pass-3 attribute agreement, and ``directionality_inversion_rate``.
        """
        pred_nodes, pred_edges_raw, _, mirror_aliases = _extract_view_nodes_and_edges(
            predicted,
            self.schema,
            triple_scope=self.triple_scope,
            deduplicate_mirrors=True,
            deduplicate_exact=False,
        )
        ref_nodes, ref_edges, _, _ = _extract_view_nodes_and_edges(
            reference,
            self.schema,
            triple_scope=self.triple_scope,
            deduplicate_mirrors=True,
            deduplicate_exact=True,
        )

        aligner_fp_dict = self.fingerprint()
        aligner_fp = stable_fingerprint(aligner_fp_dict)
        ledger_fp = None
        if self.curation_ledger is not None:
            ledger_data = self.curation_ledger.model_dump(mode="json")
            ledger_data["must_link_entities"] = sorted(
                ledger_data["must_link_entities"]
            )
            ledger_data["cannot_link_entities"] = sorted(
                ledger_data["cannot_link_entities"]
            )
            ledger_fp = stable_fingerprint(ledger_data)
        pred_fp = self._view_fingerprint(pred_nodes, pred_edges_raw)
        ref_fp = self._view_fingerprint(ref_nodes, ref_edges)
        cache_key = GraphAlignmentCache.compute_cache_key(
            pred_fp, ref_fp, aligner_fp, ledger_fp
        )

        if self.cache is not None:
            cached = self.cache.get(cache_key)
            if cached is not None:
                return cached

        pred_texts: list[str] = [n.name for n in pred_nodes]
        ref_texts: list[str] = [n.name for n in ref_nodes]
        if self.embedding_model is not None:
            for e in pred_edges_raw:
                pred_texts.extend(
                    (e.verbalized, e.premise_text, e.target_text, e.relation_type)
                )
            for e in ref_edges:
                ref_texts.extend(
                    (e.verbalized, e.premise_text, e.target_text, e.relation_type)
                )
        emb_map = await self._embed_texts([*pred_texts, *ref_texts])
        has_embeddings = bool(emb_map)
        cos_map = compute_pairwise_text_cosine_map(pred_texts, ref_texts, emb_map)

        # Pass 1: Node alignment (pi_V) + SPLIT_PARTITION
        node_alignments, pred_to_ref, _ = self._align_nodes(
            pred_nodes, ref_nodes, cos_map, has_embeddings=has_embeddings
        )

        # Optional 2-hop signed enthymeme equivalence bridges
        bridge_edges = self._synthesize_2hop_enthymeme_edges(
            pred_nodes, pred_edges_raw, ref_edges, pred_to_ref
        )
        if bridge_edges and self.embedding_model is not None:
            bridge_texts = [
                txt
                for b in bridge_edges
                for txt in (
                    b.verbalized,
                    b.premise_text,
                    b.target_text,
                    b.relation_type,
                )
            ]
            extra_emb = await self._embed_texts(bridge_texts)
            emb_map.update(extra_emb)
            cos_map.update(
                compute_pairwise_text_cosine_map(bridge_texts, ref_texts, emb_map)
            )

        # Partition edges into Pass 2a (target_kind="node") and Pass 2b (target_kind="edge")
        pred_p2a_base = [e for e in pred_edges_raw if e.target_kind == "node"]
        pred_p2b = [e for e in pred_edges_raw if e.target_kind == "edge"]
        ref_p2a = [e for e in ref_edges if e.target_kind == "node"]
        ref_p2b = [e for e in ref_edges if e.target_kind == "edge"]

        # For graph-consistent Pass 2a, evaluate bridge edges alongside first-order edges,
        # and filter constituent 2-hop edges independently for thresholded vs. unthresholded passes.
        pred_p2a_with_bridges = [*pred_p2a_base, *bridge_edges]
        p2a_sim = np.zeros((len(pred_p2a_with_bridges), len(ref_p2a)), dtype=np.float64)
        for i, pe in enumerate(pred_p2a_with_bridges):
            for j, re_edge in enumerate(ref_p2a):
                p2a_sim[i, j] = self._graph_consistent_edge_similarity(
                    pe,
                    re_edge,
                    pred_to_ref=pred_to_ref,
                    pass2a_edge_pred_to_ref={},
                    cos_map=cos_map,
                )

        must_p2a, cannot_p2a = self._curation_edge_masks(pred_p2a_with_bridges, ref_p2a)
        p2a_matches = solve_cardinality_prioritized_assignment(
            p2a_sim,
            threshold=self.edge_sim_threshold,
            curated_must_link=must_p2a,
            curated_cannot_link=cannot_p2a,
        )
        p2a_unthresh_matches = solve_unthresholded_assignment(
            p2a_sim,
            curated_must_link=must_p2a,
            curated_cannot_link=cannot_p2a,
        )

        (
            filtered_pred_p2a,
            filtered_p2a_sim,
            filtered_p2a_matches,
            filtered_must_p2a,
            filtered_cannot_p2a,
            bridge_aliases,
        ) = self._filter_p2a_with_bridges(
            pred_p2a_with_bridges,
            ref_p2a,
            p2a_sim,
            p2a_matches,
            must_p2a,
            cannot_p2a,
        )
        (
            unthresh_pred_p2a,
            unthresh_p2a_sim,
            filtered_p2a_unthresh,
            unthresh_must_p2a,
            unthresh_cannot_p2a,
            _,
        ) = self._filter_p2a_with_bridges(
            pred_p2a_with_bridges,
            ref_p2a,
            p2a_sim,
            p2a_unthresh_matches,
            must_p2a,
            cannot_p2a,
        )

        p2a_alignments = self._emit_edge_alignments(
            pred_edges=filtered_pred_p2a,
            ref_edges=ref_p2a,
            sim_mat=filtered_p2a_sim,
            matches=filtered_p2a_matches,
            must_link=filtered_must_p2a,
            cannot_link=filtered_cannot_p2a,
            thresholded=True,
        )
        p2a_unthresh_alignments = self._emit_edge_alignments(
            pred_edges=unthresh_pred_p2a,
            ref_edges=ref_p2a,
            sim_mat=unthresh_p2a_sim,
            matches=filtered_p2a_unthresh,
            must_link=unthresh_must_p2a,
            cannot_link=unthresh_cannot_p2a,
            thresholded=False,
        )

        # Map Pass-2a matched pred_edge_key -> ref_edge_key for Pass-2b higher-order gating
        pass2a_edge_pred_to_ref: dict[str, str] = {
            ea.pred_edge_key: ea.ref_edge_key
            for ea in p2a_alignments
            if ea.pred_edge_key is not None
            and ea.ref_edge_key is not None
            and ea.status
            in {
                AlignmentStatus.EXACT,
                AlignmentStatus.SOFT_MATCH,
                AlignmentStatus.CURATED_MATCH,
            }
        }

        # Pass 2b: Higher-order edges (UNDERCUTS / BACKS, target_kind="edge")
        p2b_sim = np.zeros((len(pred_p2b), len(ref_p2b)), dtype=np.float64)
        for i, pe in enumerate(pred_p2b):
            for j, re_edge in enumerate(ref_p2b):
                p2b_sim[i, j] = self._graph_consistent_edge_similarity(
                    pe,
                    re_edge,
                    pred_to_ref=pred_to_ref,
                    pass2a_edge_pred_to_ref=pass2a_edge_pred_to_ref,
                    cos_map=cos_map,
                )
        must_p2b, cannot_p2b = self._curation_edge_masks(pred_p2b, ref_p2b)
        p2b_matches = solve_cardinality_prioritized_assignment(
            p2b_sim,
            threshold=self.edge_sim_threshold,
            curated_must_link=must_p2b,
            curated_cannot_link=cannot_p2b,
        )
        p2b_unthresh_matches = solve_unthresholded_assignment(
            p2b_sim,
            curated_must_link=must_p2b,
            curated_cannot_link=cannot_p2b,
        )
        p2b_alignments = self._emit_edge_alignments(
            pred_edges=pred_p2b,
            ref_edges=ref_p2b,
            sim_mat=p2b_sim,
            matches=p2b_matches,
            must_link=must_p2b,
            cannot_link=cannot_p2b,
            thresholded=True,
        )
        p2b_unthresh_alignments = self._emit_edge_alignments(
            pred_edges=pred_p2b,
            ref_edges=ref_p2b,
            sim_mat=p2b_sim,
            matches=p2b_unthresh_matches,
            must_link=must_p2b,
            cannot_link=cannot_p2b,
            thresholded=False,
        )

        # Standalone contextualized triple alignment (decoupled from Pass-1 entity linking)
        standalone_sim = np.zeros(
            (len(pred_edges_raw), len(ref_edges)), dtype=np.float64
        )
        for i, pe in enumerate(pred_edges_raw):
            for j, re_edge in enumerate(ref_edges):
                standalone_sim[i, j] = self._standalone_edge_similarity(
                    pe, re_edge, cos_map
                )
        must_stand, cannot_stand = self._curation_edge_masks(pred_edges_raw, ref_edges)
        stand_matches = solve_cardinality_prioritized_assignment(
            standalone_sim,
            threshold=self.edge_sim_threshold,
            curated_must_link=must_stand,
            curated_cannot_link=cannot_stand,
        )
        stand_unthresh_matches = solve_unthresholded_assignment(
            standalone_sim,
            curated_must_link=must_stand,
            curated_cannot_link=cannot_stand,
        )
        standalone_alignments = self._emit_edge_alignments(
            pred_edges=pred_edges_raw,
            ref_edges=ref_edges,
            sim_mat=standalone_sim,
            matches=stand_matches,
            must_link=must_stand,
            cannot_link=cannot_stand,
            thresholded=True,
        )
        standalone_unthresh_alignments = self._emit_edge_alignments(
            pred_edges=pred_edges_raw,
            ref_edges=ref_edges,
            sim_mat=standalone_sim,
            matches=stand_unthresh_matches,
            must_link=must_stand,
            cannot_link=cannot_stand,
            thresholded=False,
        )

        combined_edge_alignments = (*p2a_alignments, *p2b_alignments)
        combined_unthresh_alignments = (
            *p2a_unthresh_alignments,
            *p2b_unthresh_alignments,
        )

        dir_inversion_rate = self._compute_directionality_inversion_rate(
            pred_edges_raw,
            ref_edges,
            combined_edge_alignments,
            pred_to_ref,
        )

        attr_matrix = self._compute_attribute_agreement(
            pred_nodes=pred_nodes,
            ref_nodes=ref_nodes,
            pred_edges=[*filtered_pred_p2a, *pred_p2b],
            ref_edges=ref_edges,
            node_alignments=node_alignments,
            edge_alignments=combined_edge_alignments,
        )

        edge_key_aliases = {**mirror_aliases, **bridge_aliases}

        alignment = GraphAlignment(
            alignment_id=f"align::{cache_key[:16]}",
            run_id=run_id,
            dataset_id=dataset_id,
            domain=self.domain,
            aligner_fingerprint=aligner_fp,
            curation_ledger_fingerprint=ledger_fp,
            node_alignments=tuple(node_alignments),
            edge_alignments=combined_edge_alignments,
            standalone_edge_alignments=tuple(standalone_alignments),
            unthresholded_edge_alignments=combined_unthresh_alignments,
            unthresholded_standalone_edge_alignments=tuple(
                standalone_unthresh_alignments
            ),
            attribute_agreement=attr_matrix,
            directionality_inversion_rate=dir_inversion_rate,
            edge_key_aliases=edge_key_aliases,
        )
        if self.cache is not None:
            self.cache.put(cache_key, alignment)
        return alignment


__all__ = [
    "OptimalBipartiteTripleAligner",
    "PRFSummary",
    "TokenOverlapAnchorResult",
    "compute_split_tolerant_node_prf",
    "compute_strict_node_prf",
    "compute_token_overlap_soft_f1",
]
