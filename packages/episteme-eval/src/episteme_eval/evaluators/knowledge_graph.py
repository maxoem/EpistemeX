"""Layer-2 Knowledge Graph evaluators, OWA/PCA edit-rate scorer, and health checks.

Implements:
- :class:`StrictExactTripleEvaluator` (exact ``T-F1``, ``G-F1``, strict NER/RE)
- :class:`TokenOverlapTripleScorer` (deterministic zero-embedding soft baseline)
- :class:`SemanticTripleAlignScorer` (dual-mode unthresholded + calibrated Soft F1)
- :class:`LiteratureGBSEvaluator` (optional ``[bertscore]`` exact ``G-BS`` / ``GM-GBS``)
- :class:`PolarityConcordanceEvaluator` (schema-driven polarity concordance)
- :class:`GraphEditRateScorer` (``SER``/``OR``, mandatory empty/parse/inversion rates,
  3-stage ``core_only_owa`` sieve with external ``NLIVerifier``, functional-only PCA,
  and clustered spot-sampling)
- :class:`ConsolidationClusterEvaluator` (B-Cubed and V-Measure + polysemy buckets)
- :class:`GraphHealthCheck` (zero-LLM structural health & ``S_used`` reachability)
- :class:`SchemaDefaultCollapseCheck` (zero-LLM >=95% default saturation guard)
"""

from __future__ import annotations

import math
import random
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal

import networkx as nx
import numpy as np
from episteme_contracts.domain import L1Chunk, L2Entity, L2Triple
from episteme_contracts.evaluation import (
    AlignmentStatus,
    EdgeAlignment,
    EvaluationDomain,
    EvaluationErrorBucket,
    EvaluationSliceResult,
    GraphAlignment,
    MetricValue,
    l2_triple_edge_key,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.protocols.decision import DecisionEngine
from episteme_contracts.protocols.evaluation import (
    ArgumentGraphView,
    KnowledgeGraphView,
    NLIVerifier,
)
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig
from pydantic import BaseModel, ConfigDict, Field

from episteme_eval.alignment.calibration import ThresholdCalibrationResult
from episteme_eval.alignment.scoring import normalize_text
from episteme_eval.alignment.solver import solve_unthresholded_assignment
from episteme_eval.alignment.triple_aligner import (
    OptimalBipartiteTripleAligner,
    compute_split_tolerant_node_prf,
    compute_strict_node_prf,
    compute_token_overlap_soft_f1,
)
from episteme_eval.evaluators._metrics import (
    MATCHED_ALIGNMENT_STATUSES,
    evaluator_fp,
    make_metric,
    prf_from_counts,
    prf_from_weights,
)


def _canonicalize_triple_tuple(
    subj: str,
    pred: str,
    obj: str,
    schema: SchemaConfig,
    *,
    respect_schema_mirrors: bool = True,
) -> tuple[str, str, str]:
    """Canonicalize an L2 triple while respecting only declared symmetric/inverse pairs."""
    s_norm = normalize_text(subj)
    o_norm = normalize_text(obj)
    p_norm = pred.strip().upper()
    if not respect_schema_mirrors:
        return (s_norm, p_norm, o_norm)

    sym_upper = {r.strip().upper() for r in schema.symmetric_relations}
    if p_norm in sym_upper:
        return (min(s_norm, o_norm), p_norm, max(s_norm, o_norm))

    inv_upper: dict[str, str] = {}
    for k, v in schema.inverse_relations.items():
        k_up = k.strip().upper()
        v_up = v.strip().upper()
        inv_upper[k_up] = v_up
        inv_upper.setdefault(v_up, k_up)
    inv_rel = inv_upper.get(p_norm)
    if inv_rel is not None and p_norm > inv_rel:
        return (o_norm, inv_rel, s_norm)
    return (s_norm, p_norm, o_norm)


def _multiset_intersection_count(
    pred_items: Sequence[Any], ref_items: Sequence[Any]
) -> int:
    """Count 1-to-1 exact multiset matches between two sequences."""
    c_pred = Counter(pred_items)
    c_ref = Counter(ref_items)
    return sum(min(c_pred[k], c_ref[k]) for k in (c_pred.keys() & c_ref.keys()))


class StrictExactTripleEvaluator:
    """Strict exact-match ``T-F1``, ``G-F1``, and span-level NER/RE evaluator.

    Anchors soft semantic scorers against unforgiving exact normalized
    triple/entity matching under closed ``SchemaConfig``.

    Parameters
    ----------
    schema : SchemaConfig or None, optional
        Schema governing symmetric/inverse relation normalization.
    scope : {"local", "global", "all"}, default "all"
        Triple scope filter applied when reading ``KnowledgeGraphView``.
    respect_schema_mirrors : bool, default True
        When ``True``, folds only schema-declared symmetric and inverse pairs.
    name : str, default "strict_exact_triple"
        Evaluator identifier emitted in :class:`EvaluationSliceResult`.
    """

    domain: EvaluationDomain = EvaluationDomain.KNOWLEDGE_GRAPH

    def __init__(
        self,
        *,
        schema: SchemaConfig | None = None,
        scope: Literal["local", "global", "all"] = "all",
        respect_schema_mirrors: bool = True,
        name: str = "strict_exact_triple",
    ) -> None:
        """Initialize the strict exact-match Knowledge Graph evaluator."""
        self.schema = schema or DEFAULT_SCHEMA
        self.scope: Literal["local", "global", "all"] = scope
        self.respect_schema_mirrors = bool(respect_schema_mirrors)
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "domain": self.domain.value,
            "schema_version": self.schema.version,
            "schema_fp": stable_fingerprint(self.schema.model_dump(mode="json")),
            "scope": self.scope,
            "respect_schema_mirrors": self.respect_schema_mirrors,
        }

    @staticmethod
    def _entity_key(entity: L2Entity) -> tuple[str, str, int | None, int | None]:
        """Build strict canonical entity key including span bounds when present."""
        span = entity.text_anchor
        char_start = span.char_start if span is not None else None
        char_end = span.char_end if span is not None else None
        return (
            normalize_text(entity.name),
            entity.label.strip().lower(),
            char_start,
            char_end,
        )

    async def evaluate(
        self,
        predicted: KnowledgeGraphView,
        reference: KnowledgeGraphView,
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        """Compute exact ``T-F1``, ``G-F1``, strict NER F1, and strict RE F1.

        Parameters
        ----------
        predicted : KnowledgeGraphView
            Predicted Layer-2 knowledge graph view.
        reference : KnowledgeGraphView
            Reference gold Layer-2 knowledge graph view.
        alignment : GraphAlignment or None, optional
            Optional alignment reference recorded onto the returned slice.

        Returns
        -------
        EvaluationSliceResult
            Exact-match precision, recall, F1, and whole-graph ``g_f1``.
        """
        pred_entities = {e.id: e for e in predicted.entities()}
        ref_entities = {e.id: e for e in reference.entities()}

        pred_entity_keys = [self._entity_key(e) for e in predicted.entities()]
        ref_entity_keys = [self._entity_key(e) for e in reference.entities()]
        ner_tp = _multiset_intersection_count(pred_entity_keys, ref_entity_keys)
        ner_p, ner_r, ner_f1 = prf_from_counts(
            ner_tp, len(pred_entity_keys), len(ref_entity_keys)
        )

        pred_triples = list(predicted.triples(self.scope))
        ref_triples = list(reference.triples(self.scope))

        pred_triple_keys: list[tuple[str, str, str]] = []
        pred_re_keys: list[tuple[Any, str, Any]] = []
        for t in pred_triples:
            s_ent = pred_entities.get(t.subject_id)
            o_ent = pred_entities.get(t.object_id)
            s_name = s_ent.name if s_ent is not None else t.subject_id
            o_name = o_ent.name if o_ent is not None else t.object_id
            pred_triple_keys.append(
                _canonicalize_triple_tuple(
                    s_name,
                    t.predicate,
                    o_name,
                    self.schema,
                    respect_schema_mirrors=self.respect_schema_mirrors,
                )
            )
            s_key = (
                self._entity_key(s_ent)
                if s_ent is not None
                else (normalize_text(t.subject_id), "", None, None)
            )
            o_key = (
                self._entity_key(o_ent)
                if o_ent is not None
                else (normalize_text(t.object_id), "", None, None)
            )
            pred_re_keys.append((s_key, t.predicate.strip().upper(), o_key))

        ref_triple_keys: list[tuple[str, str, str]] = []
        ref_re_keys: list[tuple[Any, str, Any]] = []
        for t in ref_triples:
            s_ent = ref_entities.get(t.subject_id)
            o_ent = ref_entities.get(t.object_id)
            s_name = s_ent.name if s_ent is not None else t.subject_id
            o_name = o_ent.name if o_ent is not None else t.object_id
            ref_triple_keys.append(
                _canonicalize_triple_tuple(
                    s_name,
                    t.predicate,
                    o_name,
                    self.schema,
                    respect_schema_mirrors=self.respect_schema_mirrors,
                )
            )
            s_key = (
                self._entity_key(s_ent)
                if s_ent is not None
                else (normalize_text(t.subject_id), "", None, None)
            )
            o_key = (
                self._entity_key(o_ent)
                if o_ent is not None
                else (normalize_text(t.object_id), "", None, None)
            )
            ref_re_keys.append((s_key, t.predicate.strip().upper(), o_key))

        t_tp = _multiset_intersection_count(pred_triple_keys, ref_triple_keys)
        t_p, t_r, t_f1 = prf_from_counts(
            t_tp, len(pred_triple_keys), len(ref_triple_keys)
        )
        g_f1 = 1.0 if Counter(pred_triple_keys) == Counter(ref_triple_keys) else 0.0

        re_tp = _multiset_intersection_count(pred_re_keys, ref_re_keys)
        re_p, re_r, re_f1 = prf_from_counts(re_tp, len(pred_re_keys), len(ref_re_keys))

        metrics: tuple[MetricValue, ...] = (
            make_metric("t_precision", self.domain, t_p, sample_size=len(pred_triples)),
            make_metric("t_recall", self.domain, t_r, sample_size=len(ref_triples)),
            make_metric("t_f1", self.domain, t_f1, sample_size=len(ref_triples)),
            make_metric("g_f1", self.domain, g_f1, sample_size=1),
            make_metric(
                "strict_ner_precision",
                self.domain,
                ner_p,
                sample_size=len(pred_entity_keys),
            ),
            make_metric(
                "strict_ner_recall",
                self.domain,
                ner_r,
                sample_size=len(ref_entity_keys),
            ),
            make_metric(
                "strict_ner_f1",
                self.domain,
                ner_f1,
                sample_size=len(ref_entity_keys),
            ),
            make_metric(
                "strict_re_precision",
                self.domain,
                re_p,
                sample_size=len(pred_re_keys),
            ),
            make_metric(
                "strict_re_recall",
                self.domain,
                re_r,
                sample_size=len(ref_re_keys),
            ),
            make_metric(
                "strict_re_f1",
                self.domain,
                re_f1,
                sample_size=len(ref_re_keys),
            ),
        )

        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name=self.scope,
            metrics=metrics,
            alignment_id=alignment.alignment_id if alignment is not None else None,
            metadata={
                "matched_triples": t_tp,
                "predicted_triples": len(pred_triple_keys),
                "reference_triples": len(ref_triple_keys),
                "matched_entities": ner_tp,
            },
        )


class TokenOverlapTripleScorer:
    """Deterministic, zero-embedding Token-Overlap Soft F1 baseline evaluator.

    Computes exact 1-to-1 full token overlap (``tau = 1.0``), partial
    (``>= 50%`` token) overlap, and unthresholded continuous token-overlap Soft
    F1 over verbalized triples (Al-Khatib et al., 2020).

    Parameters
    ----------
    schema : SchemaConfig or None, optional
        Schema governing symmetric/inverse relation normalization.
    scope : {"local", "global", "all"}, default "all"
        Triple scope filter.
    domain : EvaluationDomain, default EvaluationDomain.KNOWLEDGE_GRAPH
        Evaluation domain tag.
    name : str, default "token_overlap_triple"
        Evaluator identifier emitted in :class:`EvaluationSliceResult`.
    """

    def __init__(
        self,
        *,
        schema: SchemaConfig | None = None,
        scope: Literal["local", "global", "all"] = "all",
        domain: EvaluationDomain = EvaluationDomain.KNOWLEDGE_GRAPH,
        name: str = "token_overlap_triple",
    ) -> None:
        """Initialize the deterministic token-overlap triple scorer."""
        self.schema = schema or DEFAULT_SCHEMA
        self.scope: Literal["local", "global", "all"] = scope
        self.domain = domain
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "domain": self.domain.value,
            "schema_version": self.schema.version,
            "schema_fp": stable_fingerprint(self.schema.model_dump(mode="json")),
            "scope": self.scope,
        }

    async def evaluate(
        self,
        predicted: KnowledgeGraphView | ArgumentGraphView,
        reference: KnowledgeGraphView | ArgumentGraphView,
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        """Compute full, partial (>=50%), and continuous token-overlap F1."""
        res = compute_token_overlap_soft_f1(
            predicted,
            reference,
            schema=self.schema,
            triple_scope=self.scope,
        )
        n_ref = res.reference_count
        metrics: tuple[MetricValue, ...] = (
            make_metric(
                "full_overlap_precision",
                self.domain,
                res.full_overlap_precision,
                sample_size=res.predicted_count,
            ),
            make_metric(
                "full_overlap_recall",
                self.domain,
                res.full_overlap_recall,
                sample_size=n_ref,
            ),
            make_metric(
                "full_overlap_f1",
                self.domain,
                res.full_overlap_f1,
                sample_size=n_ref,
            ),
            make_metric(
                "half_overlap_precision",
                self.domain,
                res.half_overlap_precision,
                sample_size=res.predicted_count,
            ),
            make_metric(
                "half_overlap_recall",
                self.domain,
                res.half_overlap_recall,
                sample_size=n_ref,
            ),
            make_metric(
                "half_overlap_f1",
                self.domain,
                res.half_overlap_f1,
                sample_size=n_ref,
            ),
            make_metric(
                "continuous_token_overlap_precision",
                self.domain,
                res.continuous_precision,
                sample_size=res.predicted_count,
            ),
            make_metric(
                "continuous_token_overlap_recall",
                self.domain,
                res.continuous_recall,
                sample_size=n_ref,
            ),
            make_metric(
                "continuous_token_overlap_f1",
                self.domain,
                res.continuous_f1,
                sample_size=n_ref,
            ),
        )
        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name=self.scope,
            metrics=metrics,
            alignment_id=alignment.alignment_id if alignment is not None else None,
            metadata=res.model_dump(mode="json"),
        )


def _score_edge_alignment_entries(
    entries: Sequence[EdgeAlignment],
    *,
    scope: Literal["local", "global", "all"],
    continuous: bool,
) -> tuple[float, float, float, int, int, int]:
    """Compute P/R/F1 from thresholded or unthresholded :class:`EdgeAlignment` records."""
    scoped = [
        e for e in entries if scope == "all" or e.scope is None or e.scope == scope
    ]
    pred_count = sum(1 for e in scoped if e.pred_edge_key is not None)
    ref_count = sum(1 for e in scoped if e.ref_edge_key is not None)

    matched = [
        e
        for e in scoped
        if e.pred_edge_key is not None
        and e.ref_edge_key is not None
        and (
            (continuous and e.similarity > 0.0)
            or (not continuous and e.status in MATCHED_ALIGNMENT_STATUSES)
        )
    ]
    weight_sum = sum(max(0.0, float(e.similarity)) for e in matched)
    p, r, f1 = prf_from_weights(weight_sum, pred_count, ref_count)
    return p, r, f1, len(matched), pred_count, ref_count


class SemanticTripleAlignScorer:
    """Dual-mode Hungarian Soft F1 scorer consuming :class:`GraphAlignment`.

    Reports both:
    - **Unthresholded Continuous Soft F1** from ``unthresholded_edge_alignments``
      (maximizing ``sum max(0, S_ij)`` without pre-pruning pairs in ``(0, tau)``),
    - **Calibrated Thresholded Soft F1** and discrete thresholded PRF across both
      graph-consistent (``pi_V``-gated) and standalone contextualized triple modes,
      optionally stratified by ``scope`` (``"local"``, ``"global"``, ``"all"``).

    Parameters
    ----------
    aligner : OptimalBipartiteTripleAligner or None, optional
        Fallback aligner invoked when :meth:`evaluate` receives ``alignment=None``.
    scope : {"local", "global", "all"}, default "all"
        Triple scope filter.
    calibration_result : ThresholdCalibrationResult or None, optional
        Optional ROC-AUC calibration provenance attached to slice metadata.
    domain : EvaluationDomain, default EvaluationDomain.KNOWLEDGE_GRAPH
        Evaluation domain tag.
    name : str, default "semantic_triple_align"
        Evaluator identifier emitted in :class:`EvaluationSliceResult`.
    """

    def __init__(
        self,
        *,
        aligner: OptimalBipartiteTripleAligner | None = None,
        scope: Literal["local", "global", "all"] = "all",
        calibration_result: ThresholdCalibrationResult | None = None,
        domain: EvaluationDomain = EvaluationDomain.KNOWLEDGE_GRAPH,
        name: str = "semantic_triple_align",
    ) -> None:
        """Initialize the alignment-backed semantic triple scorer."""
        self.aligner = aligner
        self.scope: Literal["local", "global", "all"] = scope
        self.calibration_result = calibration_result
        self.domain = domain
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "domain": self.domain.value,
            "scope": self.scope,
            "aligner": (
                self.aligner.fingerprint() if self.aligner is not None else None
            ),
            "calibration": (
                self.calibration_result.model_dump(mode="json")
                if self.calibration_result is not None
                else None
            ),
        }

    async def evaluate(
        self,
        predicted: KnowledgeGraphView | ArgumentGraphView,
        reference: KnowledgeGraphView | ArgumentGraphView,
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        """Compute graph-consistent, standalone, and continuous Soft F1 metrics."""
        active_alignment = alignment
        if active_alignment is None:
            if self.aligner is None:
                raise ValueError(
                    "SemanticTripleAlignScorer requires a GraphAlignment or an "
                    "injected OptimalBipartiteTripleAligner."
                )
            active_alignment = await self.aligner.align(predicted, reference)

        scoped_thresh = [
            e
            for e in active_alignment.edge_alignments
            if self.scope == "all" or e.scope is None or e.scope == self.scope
        ]
        tp_disc = sum(
            1
            for e in scoped_thresh
            if e.pred_edge_key is not None
            and e.ref_edge_key is not None
            and e.status in MATCHED_ALIGNMENT_STATUSES
        )
        n_pred_disc = sum(1 for e in scoped_thresh if e.pred_edge_key is not None)
        n_ref_disc = sum(1 for e in scoped_thresh if e.ref_edge_key is not None)
        disc_p, disc_r, disc_f1 = prf_from_counts(tp_disc, n_pred_disc, n_ref_disc)

        gc_soft_p, gc_soft_r, gc_soft_f1, _, _, _ = _score_edge_alignment_entries(
            active_alignment.edge_alignments, scope=self.scope, continuous=False
        )
        gc_cont_p, gc_cont_r, gc_cont_f1, _, _, _ = _score_edge_alignment_entries(
            active_alignment.unthresholded_edge_alignments,
            scope=self.scope,
            continuous=True,
        )
        st_soft_p, st_soft_r, st_soft_f1, _, _, _ = _score_edge_alignment_entries(
            active_alignment.standalone_edge_alignments,
            scope=self.scope,
            continuous=False,
        )
        st_cont_p, st_cont_r, st_cont_f1, _, _, _ = _score_edge_alignment_entries(
            active_alignment.unthresholded_standalone_edge_alignments,
            scope=self.scope,
            continuous=True,
        )

        node_strict = compute_strict_node_prf(active_alignment)
        node_split = compute_split_tolerant_node_prf(active_alignment)

        metrics: tuple[MetricValue, ...] = (
            make_metric(
                "thresholded_precision",
                self.domain,
                disc_p,
                sample_size=n_pred_disc,
            ),
            make_metric(
                "thresholded_recall", self.domain, disc_r, sample_size=n_ref_disc
            ),
            make_metric("thresholded_f1", self.domain, disc_f1, sample_size=n_ref_disc),
            make_metric(
                "soft_precision", self.domain, gc_soft_p, sample_size=n_pred_disc
            ),
            make_metric("soft_recall", self.domain, gc_soft_r, sample_size=n_ref_disc),
            make_metric("soft_f1", self.domain, gc_soft_f1, sample_size=n_ref_disc),
            make_metric(
                "continuous_soft_precision",
                self.domain,
                gc_cont_p,
                sample_size=n_pred_disc,
            ),
            make_metric(
                "continuous_soft_recall",
                self.domain,
                gc_cont_r,
                sample_size=n_ref_disc,
            ),
            make_metric(
                "continuous_soft_f1", self.domain, gc_cont_f1, sample_size=n_ref_disc
            ),
            make_metric(
                "standalone_soft_precision",
                self.domain,
                st_soft_p,
                sample_size=n_pred_disc,
            ),
            make_metric(
                "standalone_soft_recall",
                self.domain,
                st_soft_r,
                sample_size=n_ref_disc,
            ),
            make_metric(
                "standalone_soft_f1", self.domain, st_soft_f1, sample_size=n_ref_disc
            ),
            make_metric(
                "standalone_continuous_soft_precision",
                self.domain,
                st_cont_p,
                sample_size=n_pred_disc,
            ),
            make_metric(
                "standalone_continuous_soft_recall",
                self.domain,
                st_cont_r,
                sample_size=n_ref_disc,
            ),
            make_metric(
                "standalone_continuous_soft_f1",
                self.domain,
                st_cont_f1,
                sample_size=n_ref_disc,
            ),
            make_metric(
                "node_strict_f1",
                self.domain,
                node_strict.f1,
                sample_size=node_strict.reference_count,
            ),
            make_metric(
                "node_split_tolerant_f1",
                self.domain,
                node_split.f1,
                sample_size=node_split.reference_count,
            ),
        )

        meta: dict[str, Any] = {
            "scope": self.scope,
            "node_strict_prf": node_strict.model_dump(mode="json"),
            "node_split_tolerant_prf": node_split.model_dump(mode="json"),
        }
        if self.calibration_result is not None:
            meta["calibration"] = self.calibration_result.model_dump(mode="json")
        if self.scope == "all":
            scope_breakdown: dict[str, dict[str, float]] = {}
            for sub_scope in ("local", "global"):
                sp, sr, sf, _, _, _ = _score_edge_alignment_entries(
                    active_alignment.edge_alignments,
                    scope=sub_scope,
                    continuous=False,
                )
                cp, cr, cf, _, _, _ = _score_edge_alignment_entries(
                    active_alignment.unthresholded_edge_alignments,
                    scope=sub_scope,
                    continuous=True,
                )
                scope_breakdown[sub_scope] = {
                    "soft_precision": sp,
                    "soft_recall": sr,
                    "soft_f1": sf,
                    "continuous_soft_f1": cf,
                    "continuous_soft_precision": cp,
                    "continuous_soft_recall": cr,
                }
            meta["scope_breakdown"] = scope_breakdown

        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name=self.scope,
            metrics=metrics,
            alignment_id=active_alignment.alignment_id,
            metadata=meta,
        )


class LiteratureGBSEvaluator:
    """Exact token-level ``G-BS`` and graph-level ``GM-GBS`` evaluator (``[bertscore]``).

    Implements the published ExplaGraphs / PiVe / Ghanem & Cruz (2025)
    token-level BERTScore graph matching protocol over verbalized triples
    strictly for apples-to-apples T2KG paper comparisons.

    Parameters
    ----------
    model_type : str, default "roberta-large"
        Backbone model passed to ``bert_score.score`` when ``bertscore_fn`` is omitted.
    lang : str, default "en"
        Language code passed to ``bert_score.score``.
    gm_threshold : float, default 0.95
        Threshold above which ``G-BS > gm_threshold`` yields ``GM-GBS = 1.0``.
    scope : {"local", "global", "all"}, default "all"
        Triple scope filter.
    bertscore_fn : Callable or None, optional
        Optional injectable scorer ``(cands, refs) -> Sequence[float]`` returning
        per-pair BERTScore F1 values (used for offline deterministic testing).
    name : str, default "literature_gbs"
        Evaluator identifier emitted in :class:`EvaluationSliceResult`.
    """

    domain: EvaluationDomain = EvaluationDomain.KNOWLEDGE_GRAPH

    def __init__(
        self,
        *,
        model_type: str = "roberta-large",
        lang: str = "en",
        gm_threshold: float = 0.95,
        scope: Literal["local", "global", "all"] = "all",
        bertscore_fn: Callable[[Sequence[str], Sequence[str]], Sequence[float]]
        | None = None,
        name: str = "literature_gbs",
    ) -> None:
        """Initialize the optional BERTScore literature G-BS / GM-GBS evaluator."""
        self.model_type = model_type
        self.lang = lang
        self.gm_threshold = float(gm_threshold)
        self.scope: Literal["local", "global", "all"] = scope
        self.bertscore_fn = bertscore_fn
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "domain": self.domain.value,
            "model_type": self.model_type,
            "lang": self.lang,
            "gm_threshold": self.gm_threshold,
            "scope": self.scope,
        }

    def _compute_pair_f1_scores(self, cands: list[str], refs: list[str]) -> list[float]:
        """Compute per-pair token-level BERTScore F1 via injected fn or ``bert_score``."""
        if self.bertscore_fn is not None:
            return [float(x) for x in self.bertscore_fn(cands, refs)]
        try:
            from bert_score import score as bert_score_fn  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ImportError(
                "LiteratureGBSEvaluator requires the optional 'episteme-eval[bertscore]' "
                "extra (`bert-score>=0.3.13`) or an explicit `bertscore_fn`."
            ) from exc
        _, _, f1_tensor = bert_score_fn(
            cands, refs, model_type=self.model_type, lang=self.lang, verbose=False
        )
        return [float(val) for val in f1_tensor.tolist()]

    async def evaluate(
        self,
        predicted: KnowledgeGraphView,
        reference: KnowledgeGraphView,
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        """Compute exact 1-to-1 ``G-BS`` and ``GM-GBS`` over verbalized triples."""
        pred_names = {e.id: e.name for e in predicted.entities()}
        ref_names = {e.id: e.name for e in reference.entities()}

        pred_verb = [
            f"{pred_names.get(t.subject_id, t.subject_id)} {t.predicate} {pred_names.get(t.object_id, t.object_id)}"
            for t in predicted.triples(self.scope)
        ]
        ref_verb = [
            f"{ref_names.get(t.subject_id, t.subject_id)} {t.predicate} {ref_names.get(t.object_id, t.object_id)}"
            for t in reference.triples(self.scope)
        ]

        n_pred = len(pred_verb)
        n_ref = len(ref_verb)
        if n_pred == 0 and n_ref == 0:
            p_gbs, r_gbs, g_bs = 1.0, 1.0, 1.0
        elif n_pred == 0 or n_ref == 0:
            p_gbs, r_gbs, g_bs = 0.0, 0.0, 0.0
        else:
            cands: list[str] = []
            refs: list[str] = []
            for pv in pred_verb:
                for rv in ref_verb:
                    cands.append(pv)
                    refs.append(rv)
            flat_f1 = self._compute_pair_f1_scores(cands, refs)
            sim_mat = np.asarray(flat_f1, dtype=np.float64).reshape((n_pred, n_ref))
            matches = solve_unthresholded_assignment(sim_mat)
            weight_sum = sum(score for _, _, score in matches)
            p_gbs, r_gbs, g_bs = prf_from_weights(weight_sum, n_pred, n_ref)

        gm_gbs = 1.0 if g_bs > self.gm_threshold else 0.0
        metrics: tuple[MetricValue, ...] = (
            make_metric("g_bs_precision", self.domain, p_gbs, sample_size=n_pred),
            make_metric("g_bs_recall", self.domain, r_gbs, sample_size=n_ref),
            make_metric("g_bs", self.domain, g_bs, sample_size=n_ref),
            make_metric("gm_gbs", self.domain, gm_gbs, sample_size=1),
        )
        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name=self.scope,
            metrics=metrics,
            alignment_id=alignment.alignment_id if alignment is not None else None,
            metadata={"gm_threshold": self.gm_threshold},
        )


def _compute_alignment_polarity_stats(
    edge_alignments: Sequence[EdgeAlignment],
    schema: SchemaConfig,
    *,
    scope: Literal["local", "global", "all"] = "all",
) -> tuple[float, float, float, int, int]:
    """Compute ``(polarity_accuracy, polarity_conflict_rate, coverage_recall, matched, ref_total)``."""
    scoped = [
        e
        for e in edge_alignments
        if scope == "all" or e.scope is None or e.scope == scope
    ]
    ref_total = sum(1 for e in scoped if e.ref_edge_key is not None)
    matched = [
        e
        for e in scoped
        if e.pred_edge_key is not None
        and e.ref_edge_key is not None
        and e.status in MATCHED_ALIGNMENT_STATUSES
    ]
    if not matched:
        cov = 1.0 if ref_total == 0 else 0.0
        acc = 1.0 if ref_total == 0 else 0.0
        return acc, 0.0, cov, 0, ref_total

    concordant = 0
    conflicts = 0
    for entry in matched:
        p_pol = schema.get_relation_polarity(entry.pred_relation or "")
        r_pol = schema.get_relation_polarity(entry.ref_relation or "")
        if entry.polarity_concordant is True or (
            entry.polarity_concordant is None and p_pol == r_pol
        ):
            concordant += 1
        elif p_pol != 0 and r_pol != 0 and p_pol == -r_pol:
            conflicts += 1

    n_matched = len(matched)
    acc = float(concordant) / float(n_matched)
    conflict_rate = float(conflicts) / float(n_matched)
    cov = float(n_matched) / float(ref_total) if ref_total > 0 else 1.0
    return acc, conflict_rate, cov, n_matched, ref_total


class PolarityConcordanceEvaluator:
    """Evaluates schema-driven polarity agreement and conflict rates over ``GraphAlignment``."""

    domain: EvaluationDomain = EvaluationDomain.KNOWLEDGE_GRAPH

    def __init__(
        self,
        *,
        schema: SchemaConfig | None = None,
        aligner: OptimalBipartiteTripleAligner | None = None,
        scope: Literal["local", "global", "all"] = "all",
        name: str = "polarity_concordance",
    ) -> None:
        """Initialize the schema-driven polarity concordance evaluator."""
        self.schema = schema or DEFAULT_SCHEMA
        self.aligner = aligner
        self.scope: Literal["local", "global", "all"] = scope
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "domain": self.domain.value,
            "schema_version": self.schema.version,
            "schema_fp": stable_fingerprint(self.schema.model_dump(mode="json")),
            "aligner": (
                self.aligner.fingerprint() if self.aligner is not None else None
            ),
            "scope": self.scope,
        }

    async def evaluate(
        self,
        predicted: KnowledgeGraphView,
        reference: KnowledgeGraphView,
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        """Compute polarity accuracy, conflict rate, and aligned edge coverage."""
        active_alignment = alignment
        if active_alignment is None:
            if self.aligner is None:
                raise ValueError(
                    "PolarityConcordanceEvaluator requires a GraphAlignment or aligner."
                )
            active_alignment = await self.aligner.align(predicted, reference)

        acc, conflict, cov, n_matched, n_ref = _compute_alignment_polarity_stats(
            active_alignment.edge_alignments, self.schema, scope=self.scope
        )
        metrics: tuple[MetricValue, ...] = (
            make_metric("polarity_accuracy", self.domain, acc, sample_size=n_matched),
            make_metric(
                "polarity_conflict_rate",
                self.domain,
                conflict,
                higher_is_better=False,
                sample_size=n_matched,
            ),
            make_metric(
                "aligned_edge_coverage_recall",
                self.domain,
                cov,
                sample_size=n_ref,
            ),
        )
        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name=self.scope,
            metrics=metrics,
            alignment_id=active_alignment.alignment_id,
        )


class SpotSampleResult(BaseModel):
    """Stratified Stage-C cluster spot-sample for OWA manual/oracle auditing."""

    model_config = ConfigDict(frozen=True)

    sampled_edge_keys: tuple[str, ...]
    strata_counts: dict[str, int] = Field(default_factory=dict)
    strata_weights: dict[str, float] = Field(default_factory=dict)
    total_population: int = 0

    @staticmethod
    def wilson_precision_ci(
        hits: int, total: int, *, z: float = 1.96
    ) -> tuple[float, float]:
        """Compute Wilson score confidence interval independent of total KG size (Gao et al., 2019)."""
        if total <= 0:
            return 0.0, 1.0
        p_hat = float(hits) / float(total)
        z2 = z * z
        denom = 1.0 + z2 / float(total)
        center = (p_hat + z2 / (2.0 * float(total))) / denom
        half_width = (
            z
            * math.sqrt(
                (p_hat * (1.0 - p_hat) + z2 / (4.0 * float(total))) / float(total)
            )
            / denom
        )
        return round(max(0.0, center - half_width), 6), round(
            min(1.0, center + half_width), 6
        )


class GraphEditRateScorer:
    """CWA/OWA/PCA-stratified Spurious Error Rate (``SER``) and Omission Rate (``OR``) scorer.

    Rejects mixed-denominator ``Hall_Rate = h/n`` and ``O(n!)`` OEP. Always
    emits ``empty_prediction_rate``, ``schema_parse_failure_rate``, and
    ``directionality_inversion_rate`` next to ``SER`` and ``OR``.

    In ``completeness_regime="core_only_owa"`` mode, executes:
    - **Stage A (Decorrelated Source-Span Grounding Sieve):** deterministic
      substring check + external frozen :class:`NLIVerifier` with counterfactual
      entity/polarity swap (strictly forbidding the evaluated pipeline's
      ``DecisionEngine``).
    - **Stage B (Functional-Predicate PCA):** restricts local closure conflicts
      strictly to ``SchemaConfig.functional_relations``; grounded edges on
      many-to-many predicates or uncovered subjects become
      ``GROUNDED_OWA_SURPLUS`` without inflating ``SER``.
    - **Stage C (Stratified Spot-Sampling):** ``stratified_spot_sample(...)``.
    """

    domain: EvaluationDomain = EvaluationDomain.KNOWLEDGE_GRAPH

    def __init__(
        self,
        *,
        schema: SchemaConfig | None = None,
        aligner: OptimalBipartiteTripleAligner | None = None,
        completeness_regime: Literal[
            "exhaustive_cwa", "core_only_owa"
        ] = "exhaustive_cwa",
        nli_verifier: NLIVerifier | None = None,
        source_chunks: Sequence[L1Chunk] = (),
        nli_entailment_threshold: float = 0.5,
        nli_contradiction_threshold: float = 0.5,
        require_counterfactual_margin: bool = True,
        scope: Literal["local", "global", "all"] = "all",
        name: str = "graph_edit_rate",
    ) -> None:
        """Initialize the CWA/OWA graph edit-rate and hallucination sieve scorer."""
        if nli_verifier is not None and (
            isinstance(nli_verifier, DecisionEngine)
            or type(nli_verifier).__module__.startswith("episteme_pipeline.decision")
        ):
            raise ValueError(
                "Circular validation forbidden: GraphEditRateScorer Stage-A sieve "
                "must use an external frozen NLIVerifier, never the pipeline's DecisionEngine."
            )
        self.schema = schema or DEFAULT_SCHEMA
        self.aligner = aligner
        self.completeness_regime: Literal["exhaustive_cwa", "core_only_owa"] = (
            completeness_regime
        )
        self.nli_verifier = nli_verifier
        self.source_chunks = tuple(source_chunks)
        self.nli_entailment_threshold = float(nli_entailment_threshold)
        self.nli_contradiction_threshold = float(nli_contradiction_threshold)
        self.require_counterfactual_margin = bool(require_counterfactual_margin)
        self.scope: Literal["local", "global", "all"] = scope
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "domain": self.domain.value,
            "schema_version": self.schema.version,
            "schema_fp": stable_fingerprint(self.schema.model_dump(mode="json")),
            "aligner": (
                self.aligner.fingerprint() if self.aligner is not None else None
            ),
            "completeness_regime": self.completeness_regime,
            "nli_verifier": (
                self.nli_verifier.fingerprint()
                if self.nli_verifier is not None
                else None
            ),
            "nli_entailment_threshold": self.nli_entailment_threshold,
            "nli_contradiction_threshold": self.nli_contradiction_threshold,
            "require_counterfactual_margin": self.require_counterfactual_margin,
            "scope": self.scope,
        }

    def _gather_premise_texts(
        self,
        triple: L2Triple,
        subj_ent: L2Entity | None,
        obj_ent: L2Entity | None,
        chunk_by_id: Mapping[str, L1Chunk],
    ) -> list[str]:
        """Collect candidate source context snippets for Stage-A grounding."""
        texts: list[str] = []
        if triple.source_chunk_id and triple.source_chunk_id in chunk_by_id:
            texts.append(chunk_by_id[triple.source_chunk_id].text)
        for ent in (subj_ent, obj_ent):
            if ent is None:
                continue
            for cid in ent.source_chunk_ids:
                if cid in chunk_by_id:
                    texts.append(chunk_by_id[cid].text)
            if ent.text_anchor and ent.text_anchor.verbatim_quote:
                texts.append(ent.text_anchor.verbatim_quote)
            if ent.textual_envelope:
                texts.append(ent.textual_envelope)
        if not texts and self.source_chunks:
            texts.extend(c.text for c in self.source_chunks)
        return [t for t in dict.fromkeys(texts) if t.strip()]

    def _passes_stage_a_grounding(
        self,
        triple: L2Triple,
        subj_name: str,
        obj_name: str,
        premise_texts: Sequence[str],
    ) -> bool:
        """Run Stage-A deterministic substring check and external counterfactual NLI sieve."""
        if not premise_texts:
            return False
        combined_norm = normalize_text(" ".join(premise_texts))
        subj_norm = normalize_text(subj_name)
        obj_norm = normalize_text(obj_name)
        if not subj_norm or not obj_norm:
            return False
        if subj_norm not in combined_norm or obj_norm not in combined_norm:
            return False

        if self.nli_verifier is None:
            return True

        pred_clean = triple.predicate.replace("_", " ").lower()
        hyp = f"{subj_name} {pred_clean} {obj_name}."
        sym_upper = {r.strip().upper() for r in self.schema.symmetric_relations}
        if triple.predicate.strip().upper() in sym_upper:
            cf_hyp = f"{subj_name} does not {pred_clean} {obj_name}."
        else:
            cf_hyp = f"{obj_name} {pred_clean} {subj_name}."

        best_premise = " ".join(premise_texts[:3])
        scores = self.nli_verifier.predict_nli(
            [(best_premise, hyp), (best_premise, cf_hyp)]
        )
        if len(scores) < 2:
            return False
        ent_prob, _, contra_prob = scores[0]
        cf_ent_prob, _, _ = scores[1]
        if ent_prob < self.nli_entailment_threshold:
            return False
        if contra_prob >= self.nli_contradiction_threshold:
            return False
        return not (self.require_counterfactual_margin and ent_prob <= cf_ent_prob)

    def stratified_spot_sample(
        self,
        predicted: KnowledgeGraphView,
        *,
        sample_per_stratum: int = 5,
        confidence_bins: Sequence[float] = (0.0, 0.5, 0.8, 1.01),
        seed: int = 42,
    ) -> SpotSampleResult:
        """Draw a Stage-C stratified sample grouped by ``(predicate, confidence_bin)``."""
        triples = list(predicted.triples(self.scope))
        strata: dict[str, list[str]] = {}
        for t in triples:
            bin_label = "bin_other"
            for idx in range(len(confidence_bins) - 1):
                lo, hi = confidence_bins[idx], confidence_bins[idx + 1]
                if lo <= t.confidence < hi:
                    bin_label = f"[{lo:.2f},{hi:.2f})"
                    break
            key = f"{t.predicate.strip().upper()}::{bin_label}"
            strata.setdefault(key, []).append(l2_triple_edge_key(t))

        rng = random.Random(seed)
        sampled: list[str] = []
        strata_counts: dict[str, int] = {}
        strata_weights: dict[str, float] = {}
        total_pop = len(triples)
        for s_key in sorted(strata):
            pool = sorted(strata[s_key])
            strata_counts[s_key] = len(pool)
            strata_weights[s_key] = (
                float(len(pool)) / float(total_pop) if total_pop > 0 else 0.0
            )
            k = min(sample_per_stratum, len(pool))
            chosen = rng.sample(pool, k) if k > 0 else []
            sampled.extend(sorted(chosen))

        return SpotSampleResult(
            sampled_edge_keys=tuple(sampled),
            strata_counts=strata_counts,
            strata_weights=strata_weights,
            total_population=total_pop,
        )

    async def evaluate(
        self,
        predicted: KnowledgeGraphView,
        reference: KnowledgeGraphView,
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        """Evaluate ``SER``, ``OR``, parse/empty/inversion rates, and OWA/PCA buckets."""
        active_alignment = alignment
        if active_alignment is None:
            if self.aligner is None:
                raise ValueError(
                    "GraphEditRateScorer requires a GraphAlignment or an injected aligner."
                )
            active_alignment = await self.aligner.align(predicted, reference)

        pred_triples = list(predicted.triples(self.scope))
        ref_triples = list(reference.triples(self.scope))
        pred_entities = {e.id: e for e in predicted.entities()}
        n_pred = len(pred_triples)
        n_ref = len(ref_triples)

        empty_prediction_rate = 1.0 if n_pred == 0 else 0.0
        allowed_preds = {r.strip().upper() for r in self.schema.relation_types}
        parse_failures = sum(
            1
            for t in pred_triples
            if not t.subject_id.strip()
            or not t.object_id.strip()
            or (allowed_preds and t.predicate.strip().upper() not in allowed_preds)
        )
        schema_parse_failure_rate = (
            float(parse_failures) / float(n_pred) if n_pred > 0 else 0.0
        )

        scoped_edges = [
            e
            for e in active_alignment.edge_alignments
            if self.scope == "all" or e.scope is None or e.scope == self.scope
        ]
        unmatched_pred_entries = [
            e
            for e in scoped_edges
            if e.pred_edge_key is not None
            and e.status not in MATCHED_ALIGNMENT_STATUSES
        ]
        omitted_ref_entries = [
            e
            for e in scoped_edges
            if e.ref_edge_key is not None and e.status == AlignmentStatus.OMITTED
        ]

        total_pred_edges = sum(1 for e in scoped_edges if e.pred_edge_key is not None)
        total_ref_edges = sum(1 for e in scoped_edges if e.ref_edge_key is not None)

        owa_surplus_keys: list[str] = []
        confirmed_error_keys: list[str] = []
        pca_conflict_keys: list[str] = []

        if self.completeness_regime == "core_only_owa" and unmatched_pred_entries:
            pred_triple_by_key = {l2_triple_edge_key(t): t for t in pred_triples}
            chunk_by_id = {c.id: c for c in self.source_chunks}
            functional_upper = {
                r.strip().upper() for r in self.schema.functional_relations
            }
            ref_covered_functional: set[tuple[str, str]] = {
                (t.subject_id, t.predicate.strip().upper())
                for t in ref_triples
                if t.predicate.strip().upper() in functional_upper
            }

            for entry in unmatched_pred_entries:
                edge_key = entry.pred_edge_key or ""
                triple = pred_triple_by_key.get(edge_key)
                if triple is None:
                    confirmed_error_keys.append(edge_key)
                    continue
                subj_ent = pred_entities.get(triple.subject_id)
                obj_ent = pred_entities.get(triple.object_id)
                subj_name = subj_ent.name if subj_ent is not None else triple.subject_id
                obj_name = obj_ent.name if obj_ent is not None else triple.object_id
                premises = self._gather_premise_texts(
                    triple, subj_ent, obj_ent, chunk_by_id
                )
                if not self._passes_stage_a_grounding(
                    triple, subj_name, obj_name, premises
                ):
                    confirmed_error_keys.append(edge_key)
                    continue

                pred_upper = triple.predicate.strip().upper()
                ref_subj_id = active_alignment.ref_id_for_pred(triple.subject_id)
                if (
                    pred_upper in functional_upper
                    and ref_subj_id is not None
                    and (ref_subj_id, pred_upper) in ref_covered_functional
                ):
                    pca_conflict_keys.append(edge_key)
                else:
                    owa_surplus_keys.append(edge_key)

            spurious_count = len(confirmed_error_keys) + len(pca_conflict_keys)
        else:
            spurious_count = len(unmatched_pred_entries)
            confirmed_error_keys = [
                e.pred_edge_key or "" for e in unmatched_pred_entries
            ]

        ser = (
            float(spurious_count) / float(total_pred_edges)
            if total_pred_edges > 0
            else 0.0
        )
        omission_rate = (
            float(len(omitted_ref_entries)) / float(total_ref_edges)
            if total_ref_edges > 0
            else 0.0
        )
        owa_surplus_rate = (
            float(len(owa_surplus_keys)) / float(total_pred_edges)
            if total_pred_edges > 0
            else 0.0
        )

        pol_acc, pol_conflict, cov_recall, n_matched, _ = (
            _compute_alignment_polarity_stats(
                active_alignment.edge_alignments, self.schema, scope=self.scope
            )
        )

        metrics: list[MetricValue] = [
            make_metric(
                "spurious_error_rate",
                self.domain,
                ser,
                higher_is_better=False,
                sample_size=total_pred_edges,
            ),
            make_metric(
                "omission_rate",
                self.domain,
                omission_rate,
                higher_is_better=False,
                sample_size=total_ref_edges,
            ),
            make_metric(
                "empty_prediction_rate",
                self.domain,
                empty_prediction_rate,
                higher_is_better=False,
                sample_size=1,
            ),
            make_metric(
                "schema_parse_failure_rate",
                self.domain,
                schema_parse_failure_rate,
                higher_is_better=False,
                sample_size=n_pred,
            ),
            make_metric(
                "directionality_inversion_rate",
                self.domain,
                active_alignment.directionality_inversion_rate,
                higher_is_better=False,
                sample_size=total_pred_edges,
            ),
            make_metric(
                "polarity_accuracy", self.domain, pol_acc, sample_size=n_matched
            ),
            make_metric(
                "polarity_conflict_rate",
                self.domain,
                pol_conflict,
                higher_is_better=False,
                sample_size=n_matched,
            ),
            make_metric(
                "aligned_edge_coverage_recall",
                self.domain,
                cov_recall,
                sample_size=total_ref_edges,
            ),
        ]
        if self.completeness_regime == "core_only_owa":
            metrics.append(
                make_metric(
                    "owa_surplus_rate",
                    self.domain,
                    owa_surplus_rate,
                    higher_is_better=True,
                    sample_size=total_pred_edges,
                )
            )

        buckets: list[EvaluationErrorBucket] = []
        if confirmed_error_keys:
            buckets.append(
                EvaluationErrorBucket(
                    bucket="confirmed_extraction_error",
                    count=len(confirmed_error_keys),
                    description="Unmatched predictions failing alignment (CWA) or Stage-A grounding sieve (OWA).",
                )
            )
        if pca_conflict_keys:
            buckets.append(
                EvaluationErrorBucket(
                    bucket="pca_functional_conflict",
                    count=len(pca_conflict_keys),
                    description="Stage-B functional-predicate conflicts against covered gold subjects.",
                )
            )
        if owa_surplus_keys:
            buckets.append(
                EvaluationErrorBucket(
                    bucket="grounded_owa_surplus",
                    count=len(owa_surplus_keys),
                    description="Grounded predictions on non-functional or gold-uncovered subjects.",
                )
            )
        if omitted_ref_entries:
            buckets.append(
                EvaluationErrorBucket(
                    bucket="omitted_reference_edge",
                    count=len(omitted_ref_entries),
                    description="Gold reference edges omitted from predictions.",
                )
            )

        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name=f"{self.scope}:{self.completeness_regime}",
            metrics=tuple(metrics),
            error_buckets=tuple(buckets),
            alignment_id=active_alignment.alignment_id,
            metadata={
                "completeness_regime": self.completeness_regime,
                "grounded_owa_surplus_keys": owa_surplus_keys,
                "confirmed_extraction_error_keys": confirmed_error_keys,
                "pca_functional_conflict_keys": pca_conflict_keys,
                "n_ref_triples": n_ref,
            },
        )


def _invert_clusters(
    clusters: Mapping[str, frozenset[str]],
) -> tuple[dict[str, str], dict[str, set[str]]]:
    """Invert ``cluster_id -> members`` into ``member -> cluster_id`` and clean sets."""
    member_to_cluster: dict[str, str] = {}
    clean_clusters: dict[str, set[str]] = {}
    for cid, members in sorted(clusters.items()):
        c_set = set(members) if members else {cid}
        clean_clusters[cid] = c_set
        for m in sorted(c_set):
            member_to_cluster[m] = cid
    return member_to_cluster, clean_clusters


def _conditional_entropy(
    row_clusters: dict[str, set[str]],
    col_clusters: dict[str, set[str]],
    universe: set[str],
) -> float:
    """Compute conditional entropy ``H(row | col)`` in nats over ``universe``."""
    n = len(universe)
    if n == 0:
        return 0.0
    total = 0.0
    for c_members in col_clusters.values():
        col_sub = c_members & universe
        n_col = len(col_sub)
        if n_col == 0:
            continue
        for r_members in row_clusters.values():
            inter = len(col_sub & r_members)
            if inter > 0:
                total -= (float(inter) / float(n)) * math.log(
                    float(inter) / float(n_col)
                )
    return total


def _cluster_entropy(clusters: dict[str, set[str]], universe: set[str]) -> float:
    """Compute Shannon entropy ``H(clusters)`` in nats over ``universe``."""
    n = len(universe)
    if n == 0:
        return 0.0
    ent = 0.0
    for members in clusters.values():
        cnt = len(members & universe)
        if cnt > 0:
            p = float(cnt) / float(n)
            ent -= p * math.log(p)
    return ent


class ConsolidationClusterEvaluator:
    """Evaluates Stage-4 entity consolidation and Stage-5 ``EntityConception`` polysemy splits.

    Computes exact B-Cubed Precision/Recall/F1 (Bagga & Baldwin, 1998) and
    V-Measure (Rosenberg & Hirschberg, 2007), emitting ``false_merge`` and
    ``polysemy_collapse`` error buckets.
    """

    domain: EvaluationDomain = EvaluationDomain.KNOWLEDGE_GRAPH

    def __init__(
        self,
        *,
        beta: float = 1.0,
        name: str = "consolidation_cluster",
    ) -> None:
        """Initialize the B-Cubed and V-Measure consolidation evaluator."""
        self.beta = float(beta)
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "domain": self.domain.value,
            "beta": self.beta,
        }

    async def evaluate(
        self,
        predicted: KnowledgeGraphView,
        reference: KnowledgeGraphView,
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        """Score equivalence clusters and conception polysemy preservation."""
        pred_raw = dict(predicted.equivalence_clusters())
        ref_raw = dict(reference.equivalence_clusters())

        if not pred_raw:
            pred_raw = {e.id: frozenset({e.id}) for e in predicted.entities()}
        if not ref_raw:
            ref_raw = {e.id: frozenset({e.id}) for e in reference.entities()}

        p_map, p_clusters = _invert_clusters(pred_raw)
        r_map, r_clusters = _invert_clusters(ref_raw)

        universe = set(p_map.keys()) | set(r_map.keys())
        # Ensure unclustered members appear as singletons in the opposite partition
        for m in universe:
            if m not in p_map:
                cid = f"__singleton_pred::{m}"
                p_map[m] = cid
                p_clusters[cid] = {m}
            if m not in r_map:
                cid = f"__singleton_ref::{m}"
                r_map[m] = cid
                r_clusters[cid] = {m}

        if not universe:
            b3_p = b3_r = b3_f1 = 1.0
            homogeneity = completeness = v_measure = 1.0
        else:
            p_scores: list[float] = []
            r_scores: list[float] = []
            for m in universe:
                pc = p_clusters[p_map[m]]
                rc = r_clusters[r_map[m]]
                inter = len(pc & rc)
                p_scores.append(float(inter) / float(len(pc)))
                r_scores.append(float(inter) / float(len(rc)))
            b3_p = sum(p_scores) / float(len(universe))
            b3_r = sum(r_scores) / float(len(universe))
            b3_f1 = (2.0 * b3_p * b3_r / (b3_p + b3_r)) if (b3_p + b3_r) > 0.0 else 0.0

            h_r = _cluster_entropy(r_clusters, universe)
            h_p = _cluster_entropy(p_clusters, universe)
            h_r_given_p = _conditional_entropy(r_clusters, p_clusters, universe)
            h_p_given_r = _conditional_entropy(p_clusters, r_clusters, universe)
            homogeneity = 1.0 if h_r == 0.0 else max(0.0, 1.0 - h_r_given_p / h_r)
            completeness = 1.0 if h_p == 0.0 else max(0.0, 1.0 - h_p_given_r / h_p)
            if homogeneity + completeness > 0.0:
                v_measure = (
                    (1.0 + self.beta)
                    * homogeneity
                    * completeness
                    / (self.beta * homogeneity + completeness)
                )
            else:
                v_measure = 0.0

        false_merge_clusters = [
            cid
            for cid, members in p_clusters.items()
            if len({r_map[m] for m in members}) > 1
        ]

        # Polysemy collapse: distinct gold conceptions or homonymous gold entities
        # collapsed into a single predicted entity with insufficient conceptions.
        pred_entities = list(predicted.entities())
        ref_entities = list(reference.entities())
        pred_by_norm: dict[str, list[L2Entity]] = {}
        for ent in pred_entities:
            pred_by_norm.setdefault(normalize_text(ent.name), []).append(ent)

        ref_concs_by_entity: dict[str, set[str]] = {}
        for conc in reference.conceptions():
            ref_concs_by_entity.setdefault(conc.entity_id, set()).add(
                conc.perspective.strip().lower()
            )
        ref_by_norm: dict[str, list[L2Entity]] = {}
        for ent in ref_entities:
            ref_by_norm.setdefault(normalize_text(ent.name), []).append(ent)
            for conc in ent.conceptions:
                ref_concs_by_entity.setdefault(ent.id, set()).add(
                    conc.perspective.strip().lower()
                )

        pred_concs_by_entity: dict[str, set[str]] = {}
        for conc in predicted.conceptions():
            pred_concs_by_entity.setdefault(conc.entity_id, set()).add(
                conc.perspective.strip().lower()
            )
        for ent in pred_entities:
            for conc in ent.conceptions:
                pred_concs_by_entity.setdefault(ent.id, set()).add(
                    conc.perspective.strip().lower()
                )

        polysemy_collapse_count = 0
        for norm_name, r_group in ref_by_norm.items():
            if not norm_name:
                continue
            p_group = pred_by_norm.get(norm_name, [])
            if not p_group:
                continue
            expected_senses = len(r_group)
            for r_ent in r_group:
                expected_senses = max(
                    expected_senses, len(ref_concs_by_entity.get(r_ent.id, set()))
                )
            observed_senses = len(p_group) + sum(
                max(0, len(pred_concs_by_entity.get(pe.id, set())) - 1)
                for pe in p_group
            )
            if expected_senses > 1 and observed_senses < expected_senses:
                polysemy_collapse_count += expected_senses - observed_senses

        # Also detect distinct gold entities merged into one cluster when gold conceptions differ
        for members in p_clusters.values():
            distinct_gold_clusters = {r_map[m] for m in members}
            if len(distinct_gold_clusters) > 1:
                # If distinct gold clusters had conceptions or same normalized surface name
                gold_names = {
                    normalize_text(e.name)
                    for e in ref_entities
                    if e.id in distinct_gold_clusters
                }
                if len(gold_names) == 1 and "" not in gold_names:
                    polysemy_collapse_count = max(
                        polysemy_collapse_count, len(distinct_gold_clusters) - 1
                    )

        metrics: tuple[MetricValue, ...] = (
            make_metric(
                "bcubed_precision", self.domain, b3_p, sample_size=len(universe)
            ),
            make_metric("bcubed_recall", self.domain, b3_r, sample_size=len(universe)),
            make_metric("bcubed_f1", self.domain, b3_f1, sample_size=len(universe)),
            make_metric(
                "v_measure_homogeneity",
                self.domain,
                homogeneity,
                sample_size=len(universe),
            ),
            make_metric(
                "v_measure_completeness",
                self.domain,
                completeness,
                sample_size=len(universe),
            ),
            make_metric("v_measure", self.domain, v_measure, sample_size=len(universe)),
            make_metric(
                "false_merge_count",
                self.domain,
                float(len(false_merge_clusters)),
                higher_is_better=False,
                unit="count",
                sample_size=len(p_clusters),
            ),
            make_metric(
                "polysemy_collapse_count",
                self.domain,
                float(polysemy_collapse_count),
                higher_is_better=False,
                unit="count",
                sample_size=len(ref_entities),
            ),
        )
        buckets: list[EvaluationErrorBucket] = []
        if false_merge_clusters:
            buckets.append(
                EvaluationErrorBucket(
                    bucket="false_merge",
                    count=len(false_merge_clusters),
                    description="Predicted consolidation clusters merging distinct gold entities.",
                )
            )
        if polysemy_collapse_count > 0:
            buckets.append(
                EvaluationErrorBucket(
                    bucket="polysemy_collapse",
                    count=polysemy_collapse_count,
                    description="Distinct gold EntityConception senses collapsed into a single representation.",
                )
            )

        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name="consolidation",
            metrics=metrics,
            error_buckets=tuple(buckets),
            alignment_id=alignment.alignment_id if alignment is not None else None,
            metadata={
                "false_merge_cluster_ids": sorted(false_merge_clusters),
                "universe_size": len(universe),
            },
        )


class GraphHealthCheck:
    """Zero-LLM structural graph health & ``S_used`` reachability check (Phase A).

    Computes ``connected_components``, ``largest_component_ratio``,
    ``isolated_node_rate``, ``self_loop_rate``, ``distinct_predicate_count``,
    ``generic_relation_rate``, and conclusion/query reachability ``s_used``
    using pure ``networkx`` (Kabal et al., 2026; Haurel et al., 2026).
    """

    def __init__(
        self,
        *,
        domain: EvaluationDomain = EvaluationDomain.KNOWLEDGE_GRAPH,
        generic_predicates: Sequence[str] = ("RELATED_TO",),
        query_node_ids: Sequence[str] = (),
        scope: Literal["local", "global", "all"] = "all",
        name: str = "graph_health_check",
    ) -> None:
        """Initialize the zero-LLM structural graph health check."""
        self.domain = domain
        self.generic_predicates = tuple(
            sorted({p.strip().upper() for p in generic_predicates if p.strip()})
        )
        self.query_node_ids = tuple(query_node_ids)
        self.scope: Literal["local", "global", "all"] = scope
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "domain": self.domain.value,
            "generic_predicates": list(self.generic_predicates),
            "query_node_ids": list(self.query_node_ids),
            "scope": self.scope,
        }

    def evaluate_unsupervised(
        self, predicted: KnowledgeGraphView | ArgumentGraphView
    ) -> EvaluationSliceResult:
        """Compute structural health metrics and ``S_used`` reachability without a reference."""
        g = nx.MultiDiGraph()
        edge_predicates: list[str] = []
        edge_endpoints: list[tuple[str, str]] = []
        conclusion_roots: set[str] = set()

        if isinstance(predicted, KnowledgeGraphView):
            for ent in predicted.entities():
                g.add_node(ent.id)
            for triple in predicted.triples(self.scope):
                pred_up = triple.predicate.strip().upper()
                g.add_node(triple.subject_id)
                g.add_node(triple.object_id)
                g.add_edge(triple.subject_id, triple.object_id, predicate=pred_up)
                edge_predicates.append(pred_up)
                edge_endpoints.append((triple.subject_id, triple.object_id))
        else:
            for atom in predicted.atoms():
                g.add_node(atom.id)
                ctype = atom.component_type.strip().lower()
                if any(tok in ctype for tok in ("claim", "hypothesis", "conclusion")):
                    conclusion_roots.add(atom.id)
            for rel in predicted.relations():
                if self.scope != "all" and rel.scope != self.scope:
                    continue
                pred_up = rel.relation_type.strip().upper()
                g.add_node(rel.target_id)
                for p_id in rel.effective_premise_ids:
                    g.add_node(p_id)
                    g.add_edge(p_id, rel.target_id, predicate=pred_up)
                    edge_predicates.append(pred_up)
                    edge_endpoints.append((p_id, rel.target_id))

        n_nodes = g.number_of_nodes()
        n_edges = g.number_of_edges()

        if n_nodes == 0:
            n_components = 0
            largest_ratio = 0.0
            isolated_rate = 0.0
        else:
            undirected = g.to_undirected()
            comps = list(nx.connected_components(undirected))
            n_components = len(comps)
            largest_size = max((len(c) for c in comps), default=0)
            largest_ratio = float(largest_size) / float(n_nodes)
            isolated = sum(1 for _, deg in g.degree() if deg == 0)
            isolated_rate = float(isolated) / float(n_nodes)

        self_loops = sum(1 for u, v in edge_endpoints if u == v)
        self_loop_rate = float(self_loops) / float(n_edges) if n_edges > 0 else 0.0
        distinct_predicates = len(set(edge_predicates))
        generic_count = sum(1 for p in edge_predicates if p in self.generic_predicates)
        generic_rate = float(generic_count) / float(n_edges) if n_edges > 0 else 0.0

        # S_used: query/conclusion reachability (fraction of nodes + edges reachable
        # backward from explicit query nodes, conclusion sinks, or claim roots)
        if n_nodes == 0:
            s_used = 0.0
        else:
            seeds = {nid for nid in self.query_node_ids if nid in g}
            if not seeds:
                sinks = {
                    nid
                    for nid in g.nodes()
                    if g.out_degree(nid) == 0 and g.in_degree(nid) > 0
                }
                seeds = sinks | (conclusion_roots & set(g.nodes()))
            if not seeds:
                # Cyclic or edge-free fallback: count nodes participating in edges
                reachable_nodes = {nid for nid in g.nodes() if g.degree(nid) > 0}
            else:
                rev_g = g.reverse(copy=False)
                reachable_nodes = set(seeds)
                for seed in seeds:
                    reachable_nodes.update(nx.descendants(rev_g, seed))
            reachable_edges = sum(
                1
                for u, v in edge_endpoints
                if u in reachable_nodes and v in reachable_nodes
            )
            s_used = float(len(reachable_nodes) + reachable_edges) / float(
                n_nodes + n_edges
            )

        metrics: tuple[MetricValue, ...] = (
            make_metric(
                "connected_components",
                self.domain,
                float(n_components),
                higher_is_better=False,
                unit="count",
                sample_size=n_nodes,
            ),
            make_metric(
                "largest_component_ratio",
                self.domain,
                largest_ratio,
                sample_size=n_nodes,
            ),
            make_metric(
                "isolated_node_rate",
                self.domain,
                isolated_rate,
                higher_is_better=False,
                sample_size=n_nodes,
            ),
            make_metric(
                "self_loop_rate",
                self.domain,
                self_loop_rate,
                higher_is_better=False,
                sample_size=n_edges,
            ),
            make_metric(
                "distinct_predicate_count",
                self.domain,
                float(distinct_predicates),
                unit="count",
                sample_size=n_edges,
            ),
            make_metric(
                "generic_relation_rate",
                self.domain,
                generic_rate,
                higher_is_better=False,
                sample_size=n_edges,
            ),
            make_metric("s_used", self.domain, s_used, sample_size=n_nodes + n_edges),
        )
        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name="health",
            metrics=metrics,
            metadata={
                "num_nodes": n_nodes,
                "num_edges": n_edges,
            },
        )


class SchemaDefaultCollapseCheck:
    """Zero-LLM attribute null and default-saturation detector (Phase A).

    Monitors ``modal_prior``, ``scope_type``, ``epistemic_status``,
    ``intensional_mode``, ``attributed_to``, and ``inferential_warrant`` (plus
    L2 entity/triple defaults) to catch silent prompt regressions when any
    field collapses to ``>= collapse_threshold`` (default ``95%``).
    """

    def __init__(
        self,
        *,
        domain: EvaluationDomain = EvaluationDomain.ARGUMENT_HYPERGRAPH,
        collapse_threshold: float = 0.95,
        min_items: int = 1,
        name: str = "schema_default_collapse_check",
    ) -> None:
        """Initialize the schema default-value collapse check."""
        self.domain = domain
        self.collapse_threshold = float(collapse_threshold)
        self.min_items = int(min_items)
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "domain": self.domain.value,
            "collapse_threshold": self.collapse_threshold,
            "min_items": self.min_items,
        }

    def evaluate_unsupervised(
        self, predicted: KnowledgeGraphView | ArgumentGraphView
    ) -> EvaluationSliceResult:
        """Compute per-field null/default saturation rates and collapse flags."""
        field_rates: dict[str, float] = {}
        collapsed_fields: list[str] = []
        buckets: list[EvaluationErrorBucket] = []

        def _record(field_name: str, hits: int, total: int) -> None:
            """Record field saturation rate and flag if >= collapse_threshold."""
            if total < self.min_items or total == 0:
                field_rates[field_name] = 0.0
                return
            rate = float(hits) / float(total)
            field_rates[field_name] = round(rate, 6)
            if rate >= self.collapse_threshold:
                collapsed_fields.append(field_name)
                buckets.append(
                    EvaluationErrorBucket(
                        bucket=f"default_collapse:{field_name}",
                        count=hits,
                        description=f"Field '{field_name}' saturated at {rate:.1%} (>= {self.collapse_threshold:.0%}).",
                    )
                )

        if isinstance(predicted, ArgumentGraphView):
            atoms = list(predicted.atoms())
            rels = list(predicted.relations())
            n_atoms = len(atoms)
            n_rels = len(rels)
            _record(
                "modal_prior",
                sum(1 for a in atoms if abs(a.modal_prior - 0.6) <= 1e-9),
                n_atoms,
            )
            _record(
                "scope_type",
                sum(1 for a in atoms if a.scope_type is None),
                n_atoms,
            )
            _record(
                "epistemic_status",
                sum(1 for a in atoms if a.epistemic_status is None),
                n_atoms,
            )
            _record(
                "intensional_mode",
                sum(1 for a in atoms if a.intensional_mode == "asserted"),
                n_atoms,
            )
            _record(
                "attributed_to",
                sum(1 for a in atoms if not a.attributed_to),
                n_atoms,
            )
            _record(
                "inferential_warrant",
                sum(1 for r in rels if abs(r.inferential_warrant - 0.75) <= 1e-9),
                n_rels,
            )
            sample_size = n_atoms + n_rels
        else:
            entities = list(predicted.entities())
            triples = list(predicted.triples("all"))
            n_ent = len(entities)
            n_tr = len(triples)
            _record(
                "entity_description_null",
                sum(1 for e in entities if not e.description),
                n_ent,
            )
            _record(
                "entity_confidence_null",
                sum(1 for e in entities if e.confidence is None),
                n_ent,
            )
            if n_ent > 0:
                top_lbl_cnt = Counter(e.label for e in entities).most_common(1)[0][1]
                _record("entity_label_collapse", top_lbl_cnt, n_ent)
            _record(
                "triple_confidence_default",
                sum(1 for t in triples if abs(t.confidence - 1.0) <= 1e-9),
                n_tr,
            )
            if n_tr > 0:
                top_pred_cnt = Counter(t.predicate for t in triples).most_common(1)[0][
                    1
                ]
                _record("triple_predicate_collapse", top_pred_cnt, n_tr)
            sample_size = n_ent + n_tr

        max_sat = max(field_rates.values(), default=0.0)
        metrics: tuple[MetricValue, ...] = (
            make_metric(
                "schema_default_collapse_count",
                self.domain,
                float(len(collapsed_fields)),
                higher_is_better=False,
                unit="count",
                threshold=0.0,
                sample_size=sample_size,
            ),
            make_metric(
                "max_default_saturation",
                self.domain,
                max_sat,
                higher_is_better=False,
                sample_size=sample_size,
            ),
        )
        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name="default_collapse",
            metrics=metrics,
            error_buckets=tuple(buckets),
            metadata={
                "field_default_rates": field_rates,
                "collapsed_fields": collapsed_fields,
                "collapse_threshold": self.collapse_threshold,
            },
        )


__all__ = [
    "ConsolidationClusterEvaluator",
    "GraphEditRateScorer",
    "GraphHealthCheck",
    "LiteratureGBSEvaluator",
    "PolarityConcordanceEvaluator",
    "SchemaDefaultCollapseCheck",
    "SemanticTripleAlignScorer",
    "SpotSampleResult",
    "StrictExactTripleEvaluator",
    "TokenOverlapTripleScorer",
]
