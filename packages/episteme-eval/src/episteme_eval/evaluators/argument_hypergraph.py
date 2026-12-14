"""Layer-3 bipolar argument hypergraph evaluator (ADU, ASPIC+, hyperedge, D-QBAF, scope)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Any

import numpy as np
from episteme_contracts.domain import TheoryAtom, TheoryNet, TheoryRelation
from episteme_contracts.evaluation import (
    AlignmentStatus,
    EvaluationDomain,
    EvaluationSliceResult,
    GraphAlignment,
    MetricValue,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.protocols.evaluation import ArgumentGraphView
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig
from epistemetrics.adapters.contracts import theory_graph_from_theory_net
from epistemetrics.epistemic.qbaf import solve_continuous_qbaf
from scipy.stats import spearmanr

from episteme_eval.alignment.scoring import normalize_text
from episteme_eval.alignment.solver import solve_unthresholded_assignment
from episteme_eval.alignment.triple_aligner import (
    OptimalBipartiteTripleAligner,
    compute_split_tolerant_node_prf,
    compute_strict_node_prf,
)
from episteme_eval.evaluators._metrics import (
    MATCHED_ALIGNMENT_STATUSES,
    evaluator_fp,
    make_metric,
    prf_from_counts,
    prf_from_weights,
)


def _is_implicit_enthymeme(atom: TheoryAtom) -> bool:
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


def _resolve_gold_roles(
    ref_atoms: Sequence[TheoryAtom],
    ref_relations: Sequence[TheoryRelation],
    schema: SchemaConfig,
) -> dict[str, str]:
    """Classify gold atoms as ``'premise'`` or ``'claim'`` strictly on reference topology."""
    ref_rel_ids = {r.relation_id for r in ref_relations}
    in_support_degree: Counter[str] = Counter()
    for rel in ref_relations:
        is_higher = (
            rel.undercuts_relation_id is not None or rel.target_id in ref_rel_ids
        )
        if is_higher:
            continue
        pol = schema.resolve_edge_polarity(
            rel.relation_type,
            weight_support=rel.weight_support,
            weight_attack=rel.weight_attack,
            weight=rel.weight,
        )
        if pol > 0:
            in_support_degree[rel.target_id] += 1

    roles: dict[str, str] = {}
    for atom in ref_atoms:
        ctype = atom.component_type.strip().lower()
        if ctype == "premise":
            roles[atom.id] = "premise"
        elif ctype in {"claim", "majorclaim", "conclusion"}:
            roles[atom.id] = "claim"
        elif in_support_degree[atom.id] == 0:
            roles[atom.id] = "premise"
        else:
            roles[atom.id] = "claim"
    return roles


def _compute_qbaf_taus(
    atoms: Sequence[TheoryAtom],
    relations: Sequence[TheoryRelation],
    schema: SchemaConfig,
    *,
    recompute: bool,
) -> dict[str, float]:
    """Compute or extract converged D-QBAF ``tau*`` degrees for ``atoms``."""
    if not atoms:
        return {}
    if not recompute and all(a.equilibrium_strength is not None for a in atoms):
        return {
            a.id: float(a.equilibrium_strength)
            for a in atoms
            if a.equilibrium_strength is not None
        }
    tg = theory_graph_from_theory_net(
        TheoryNet(atoms=list(atoms), relations=list(relations)),
        schema=schema,
    )
    res = solve_continuous_qbaf(tg)
    return {aid: float(deg) for aid, deg in res.degrees.items()}


class ArgumentHypergraphEvaluator:
    """Evaluates Layer-3 ADUs, ASPIC+ attack strata, hyperedges, D-QBAF ``tau*``, and scope.

    Implements :class:`~episteme_contracts.protocols.evaluation.Evaluator` over
    :class:`~episteme_contracts.protocols.evaluation.ArgumentGraphView` and consumes
    the shared 3-pass :class:`GraphAlignment`.

    Parameters
    ----------
    schema : SchemaConfig or None, optional
        Schema configuration governing relation polarities.
    aligner : OptimalBipartiteTripleAligner or None, optional
        Fallback aligner invoked when :meth:`evaluate` receives ``alignment=None``.
    acceptability_threshold : float, default 0.5
        Threshold ``tau* >= acceptability_threshold`` defining top-claim
        acceptability for D-QBAF concordance.
    recompute_qbaf : bool, default True
        Whether to solve continuous D-QBAF equilibrium directly from graph
        structure rather than trusting pre-populated ``equilibrium_strength``.
    name : str, default "argument_hypergraph"
        Evaluator identifier emitted in :class:`EvaluationSliceResult`.
    """

    domain: EvaluationDomain = EvaluationDomain.ARGUMENT_HYPERGRAPH

    def __init__(
        self,
        *,
        schema: SchemaConfig | None = None,
        aligner: OptimalBipartiteTripleAligner | None = None,
        acceptability_threshold: float = 0.5,
        recompute_qbaf: bool = True,
        name: str = "argument_hypergraph",
    ) -> None:
        """Initialize the Layer-3 bipolar argument hypergraph evaluator."""
        self.schema = schema or DEFAULT_SCHEMA
        self.aligner = aligner
        self.acceptability_threshold = float(acceptability_threshold)
        self.recompute_qbaf = bool(recompute_qbaf)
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
            "acceptability_threshold": self.acceptability_threshold,
            "recompute_qbaf": self.recompute_qbaf,
        }

    async def evaluate(
        self,
        predicted: ArgumentGraphView,
        reference: ArgumentGraphView,
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        """Evaluate ADUs, ASPIC+ strata, hyperedges, D-QBAF ``tau*``, and scope."""
        active_alignment = alignment
        if active_alignment is None:
            if self.aligner is None:
                raise ValueError(
                    "ArgumentHypergraphEvaluator requires a GraphAlignment or an "
                    "injected OptimalBipartiteTripleAligner."
                )
            active_alignment = await self.aligner.align(predicted, reference)

        pred_atoms = list(predicted.atoms())
        ref_atoms = list(reference.atoms())
        pred_rels = list(predicted.relations())
        ref_rels = list(reference.relations())
        pred_atom_map = {a.id: a for a in pred_atoms}
        ref_atom_map = {a.id: a for a in ref_atoms}

        # 1. ADU Identification F1 (exact normalized + strict bipartite soft + split-tolerant)
        pred_norm_texts = Counter(normalize_text(a.text) for a in pred_atoms)
        ref_norm_texts = Counter(normalize_text(a.text) for a in ref_atoms)
        adu_exact_tp = sum(
            min(pred_norm_texts[k], ref_norm_texts[k])
            for k in (pred_norm_texts.keys() & ref_norm_texts.keys())
        )
        adu_ex_p, adu_ex_r, adu_ex_f1 = prf_from_counts(
            adu_exact_tp, len(pred_atoms), len(ref_atoms)
        )
        adu_strict = compute_strict_node_prf(active_alignment)
        adu_split = compute_split_tolerant_node_prf(active_alignment)

        # 2. Overall ARC stance + Gold-role-stratified ASPIC+ attacks
        def _stance_prf(rel_label: str) -> tuple[float, float, float]:
            """Compute P/R/F1 for a specific ARC relation label via edge_alignments."""
            upper = rel_label.strip().upper()
            n_p = sum(
                1
                for e in active_alignment.edge_alignments
                if e.pred_edge_key is not None
                and (e.pred_relation or "").strip().upper() == upper
            )
            n_r = sum(
                1
                for e in active_alignment.edge_alignments
                if e.ref_edge_key is not None
                and (e.ref_relation or "").strip().upper() == upper
            )
            tp = sum(
                1
                for e in active_alignment.edge_alignments
                if e.pred_edge_key is not None
                and e.ref_edge_key is not None
                and e.status in MATCHED_ALIGNMENT_STATUSES
                and (e.pred_relation or "").strip().upper() == upper
                and (e.ref_relation or "").strip().upper() == upper
            )
            return prf_from_counts(tp, n_p, n_r)

        _, _, supp_f1 = _stance_prf("SUPPORTS_ARG")
        _, _, att_f1 = _stance_prf("ATTACKS")
        und_p, und_r, und_f1 = _stance_prf("UNDERCUTS")

        arc_tp = sum(
            1
            for e in active_alignment.edge_alignments
            if e.pred_edge_key is not None
            and e.ref_edge_key is not None
            and e.status in MATCHED_ALIGNMENT_STATUSES
            and (e.pred_relation or "").strip().upper()
            == (e.ref_relation or "").strip().upper()
        )
        arc_n_p = sum(
            1 for e in active_alignment.edge_alignments if e.pred_edge_key is not None
        )
        arc_n_r = sum(
            1 for e in active_alignment.edge_alignments if e.ref_edge_key is not None
        )
        _, _, arc_overall_f1 = prf_from_counts(arc_tp, arc_n_p, arc_n_r)

        # ASPIC+ stratification strictly by reference structural role (via pi_V)
        gold_roles = _resolve_gold_roles(ref_atoms, ref_rels, self.schema)
        ref_rel_ids = {r.relation_id for r in ref_rels}
        pred_rel_ids = {r.relation_id for r in pred_rels}

        gold_undermining_keys: set[str] = set()
        gold_rebuttal_keys: set[str] = set()
        gold_undercutting_keys: set[str] = set()
        for rel in ref_rels:
            pol = self.schema.resolve_edge_polarity(
                rel.relation_type,
                weight_support=rel.weight_support,
                weight_attack=rel.weight_attack,
                weight=rel.weight,
            )
            if pol >= 0:
                continue
            if rel.undercuts_relation_id is not None or rel.target_id in ref_rel_ids:
                gold_undercutting_keys.add(rel.relation_id)
            elif gold_roles.get(rel.target_id) == "premise":
                gold_undermining_keys.add(rel.relation_id)
            else:
                gold_rebuttal_keys.add(rel.relation_id)

        pred_undermining_keys: set[str] = set()
        pred_rebuttal_keys: set[str] = set()
        pred_undercutting_keys: set[str] = set()
        for rel in pred_rels:
            pol = self.schema.resolve_edge_polarity(
                rel.relation_type,
                weight_support=rel.weight_support,
                weight_attack=rel.weight_attack,
                weight=rel.weight,
            )
            if pol >= 0:
                continue
            if rel.undercuts_relation_id is not None or rel.target_id in pred_rel_ids:
                pred_undercutting_keys.add(rel.relation_id)
            else:
                mapped_target = active_alignment.ref_id_for_pred(rel.target_id)
                if (
                    mapped_target is not None
                    and gold_roles.get(mapped_target) == "premise"
                ):
                    pred_undermining_keys.add(rel.relation_id)
                elif mapped_target is not None:
                    pred_rebuttal_keys.add(rel.relation_id)

        def _aspic_stratum_prf(
            pred_keys: set[str], gold_keys: set[str], *, target_kind: str
        ) -> tuple[float, float, float]:
            """Compute ASPIC+ attack stratum P/R/F1 over aligned edges."""
            tp = 0
            for entry in active_alignment.edge_alignments:
                if entry.target_kind != target_kind:
                    continue
                if entry.status not in MATCHED_ALIGNMENT_STATUSES:
                    continue
                if entry.pred_edge_key is None or entry.ref_edge_key is None:
                    continue
                if entry.pred_edge_key in pred_keys and entry.ref_edge_key in gold_keys:
                    tp += 1
            return prf_from_counts(tp, len(pred_keys), len(gold_keys))

        um_p, um_r, um_f1 = _aspic_stratum_prf(
            pred_undermining_keys, gold_undermining_keys, target_kind="node"
        )
        reb_p, reb_r, reb_f1 = _aspic_stratum_prf(
            pred_rebuttal_keys, gold_rebuttal_keys, target_kind="node"
        )
        uc_p, uc_r, uc_f1 = _aspic_stratum_prf(
            pred_undercutting_keys, gold_undercutting_keys, target_kind="edge"
        )

        # 3. Enthymeme Recovery slice
        pred_enth = {a.id for a in pred_atoms if _is_implicit_enthymeme(a)}
        ref_enth = {a.id for a in ref_atoms if _is_implicit_enthymeme(a)}
        enth_tp = sum(
            1
            for entry in active_alignment.node_alignments
            if entry.pred_id in pred_enth
            and entry.ref_id in ref_enth
            and entry.status
            in (MATCHED_ALIGNMENT_STATUSES | {AlignmentStatus.SPLIT_PARTITION})
        )
        enth_p, enth_r, enth_f1 = prf_from_counts(
            enth_tp, len(pred_enth), len(ref_enth)
        )

        # 4. Linked-Premise Hyperedge Jaccard F1
        pred_multi = [
            r
            for r in pred_rels
            if r.undercuts_relation_id is None
            and r.target_id not in pred_rel_ids
            and len(r.effective_premise_ids) >= 2
        ]
        ref_multi = [
            r
            for r in ref_rels
            if r.undercuts_relation_id is None
            and r.target_id not in ref_rel_ids
            and len(r.effective_premise_ids) >= 2
        ]
        if not pred_multi and not ref_multi:
            pred_multi = [
                r
                for r in pred_rels
                if r.undercuts_relation_id is None and r.target_id not in pred_rel_ids
            ]
            ref_multi = [
                r
                for r in ref_rels
                if r.undercuts_relation_id is None and r.target_id not in ref_rel_ids
            ]

        if not pred_multi and not ref_multi:
            hyp_p = hyp_r = hyp_f1 = 1.0
        elif not pred_multi or not ref_multi:
            hyp_p = hyp_r = hyp_f1 = 0.0
        else:
            hyp_sim = np.zeros((len(pred_multi), len(ref_multi)), dtype=np.float64)
            for i, ph in enumerate(pred_multi):
                mapped_tgt = active_alignment.ref_id_for_pred(ph.target_id)
                if mapped_tgt is None:
                    continue
                mapped_prems = {
                    active_alignment.ref_id_for_pred(pid) or f"__unmatched::{pid}"
                    for pid in ph.effective_premise_ids
                }
                for j, rh in enumerate(ref_multi):
                    if mapped_tgt != rh.target_id:
                        continue
                    ref_prems = set(rh.effective_premise_ids)
                    union = mapped_prems | ref_prems
                    hyp_sim[i, j] = (
                        float(len(mapped_prems & ref_prems)) / float(len(union))
                        if union
                        else 0.0
                    )
            hyp_matches = solve_unthresholded_assignment(hyp_sim)
            hyp_weight_sum = sum(score for _, _, score in hyp_matches)
            hyp_p, hyp_r, hyp_f1 = prf_from_weights(
                hyp_weight_sum, len(pred_multi), len(ref_multi)
            )

        # 5. Aligned D-QBAF tau* Equilibrium Concordance
        pred_taus = _compute_qbaf_taus(
            pred_atoms, pred_rels, self.schema, recompute=self.recompute_qbaf
        )
        ref_taus = _compute_qbaf_taus(
            ref_atoms, ref_rels, self.schema, recompute=self.recompute_qbaf
        )

        aligned_node_pairs = [
            (entry.pred_id, entry.ref_id)
            for entry in active_alignment.node_alignments
            if entry.pred_id is not None
            and entry.ref_id is not None
            and entry.status in MATCHED_ALIGNMENT_STATUSES
            and entry.pred_id in pred_taus
            and entry.ref_id in ref_taus
        ]
        claim_pairs = [
            (pid, rid)
            for pid, rid in aligned_node_pairs
            if gold_roles.get(rid) == "claim"
        ]
        eval_tau_pairs = claim_pairs if len(claim_pairs) >= 2 else aligned_node_pairs

        if eval_tau_pairs:
            p_vec = np.asarray(
                [pred_taus[pid] for pid, _ in eval_tau_pairs], dtype=np.float64
            )
            r_vec = np.asarray(
                [ref_taus[rid] for _, rid in eval_tau_pairs], dtype=np.float64
            )
            qbaf_mae = float(np.mean(np.abs(p_vec - r_vec)))
            if len(eval_tau_pairs) < 2 or (
                np.std(p_vec) <= 1e-12 and np.std(r_vec) <= 1e-12
            ):
                spearman_rho = 1.0 if qbaf_mae <= 1e-6 else 0.0
            elif np.std(p_vec) <= 1e-12 or np.std(r_vec) <= 1e-12:
                spearman_rho = 0.0
            else:
                rho_raw = float(spearmanr(p_vec, r_vec).statistic)
                spearman_rho = 0.0 if np.isnan(rho_raw) else rho_raw

            pred_acc_idx = {
                idx
                for idx, val in enumerate(p_vec)
                if val >= self.acceptability_threshold
            }
            ref_acc_idx = {
                idx
                for idx, val in enumerate(r_vec)
                if val >= self.acceptability_threshold
            }
            _, _, accept_f1 = prf_from_counts(
                len(pred_acc_idx & ref_acc_idx), len(pred_acc_idx), len(ref_acc_idx)
            )
        else:
            qbaf_mae = 0.0 if (not pred_atoms and not ref_atoms) else 1.0
            spearman_rho = 1.0 if (not pred_atoms and not ref_atoms) else 0.0
            accept_f1 = 1.0 if (not pred_atoms and not ref_atoms) else 0.0

        # 6. Perspectival & 4-Class IntensionalMode Scope Accuracy
        mode_pairs = [
            (pred_atom_map[entry.pred_id], ref_atom_map[entry.ref_id])
            for entry in active_alignment.node_alignments
            if entry.pred_id is not None
            and entry.ref_id is not None
            and entry.status in MATCHED_ALIGNMENT_STATUSES
            and entry.pred_id in pred_atom_map
            and entry.ref_id in ref_atom_map
        ]
        if mode_pairs:
            mode_hits = sum(
                1 for pa, ra in mode_pairs if pa.intensional_mode == ra.intensional_mode
            )
            mode_acc = float(mode_hits) / float(len(mode_pairs))
        else:
            mode_acc = 1.0 if (not pred_atoms and not ref_atoms) else 0.0

        attr_pairs = [
            (pa, ra)
            for pa, ra in mode_pairs
            if ra.intensional_mode in {"attributed", "historical"}
            or ra.attributed_to is not None
        ]
        if attr_pairs:
            attr_hits = sum(
                1
                for pa, ra in attr_pairs
                if normalize_text(pa.attributed_to or "")
                == normalize_text(ra.attributed_to or "")
            )
            attr_acc = float(attr_hits) / float(len(attr_pairs))
        else:
            attr_acc = 1.0

        metrics: tuple[MetricValue, ...] = (
            make_metric(
                "adu_exact_precision",
                self.domain,
                adu_ex_p,
                sample_size=len(pred_atoms),
            ),
            make_metric(
                "adu_exact_recall", self.domain, adu_ex_r, sample_size=len(ref_atoms)
            ),
            make_metric(
                "adu_exact_f1", self.domain, adu_ex_f1, sample_size=len(ref_atoms)
            ),
            make_metric(
                "adu_soft_precision",
                self.domain,
                adu_strict.precision,
                sample_size=adu_strict.predicted_count,
            ),
            make_metric(
                "adu_soft_recall",
                self.domain,
                adu_strict.recall,
                sample_size=adu_strict.reference_count,
            ),
            make_metric(
                "adu_soft_f1",
                self.domain,
                adu_strict.f1,
                sample_size=adu_strict.reference_count,
            ),
            make_metric(
                "adu_split_tolerant_f1",
                self.domain,
                adu_split.f1,
                sample_size=adu_split.reference_count,
            ),
            make_metric(
                "arc_overall_f1", self.domain, arc_overall_f1, sample_size=arc_n_r
            ),
            make_metric("supports_arg_f1", self.domain, supp_f1, sample_size=arc_n_r),
            make_metric("attacks_f1", self.domain, att_f1, sample_size=arc_n_r),
            make_metric("undercuts_f1", self.domain, und_f1, sample_size=arc_n_r),
            make_metric(
                "aspic_undermining_precision",
                self.domain,
                um_p,
                sample_size=len(pred_undermining_keys),
            ),
            make_metric(
                "aspic_undermining_recall",
                self.domain,
                um_r,
                sample_size=len(gold_undermining_keys),
            ),
            make_metric(
                "aspic_undermining_f1",
                self.domain,
                um_f1,
                sample_size=len(gold_undermining_keys),
            ),
            make_metric(
                "aspic_rebuttal_precision",
                self.domain,
                reb_p,
                sample_size=len(pred_rebuttal_keys),
            ),
            make_metric(
                "aspic_rebuttal_recall",
                self.domain,
                reb_r,
                sample_size=len(gold_rebuttal_keys),
            ),
            make_metric(
                "aspic_rebuttal_f1",
                self.domain,
                reb_f1,
                sample_size=len(gold_rebuttal_keys),
            ),
            make_metric(
                "aspic_undercutting_precision",
                self.domain,
                uc_p if (pred_undercutting_keys or gold_undercutting_keys) else und_p,
                sample_size=len(pred_undercutting_keys),
            ),
            make_metric(
                "aspic_undercutting_recall",
                self.domain,
                uc_r if (pred_undercutting_keys or gold_undercutting_keys) else und_r,
                sample_size=len(gold_undercutting_keys),
            ),
            make_metric(
                "aspic_undercutting_f1",
                self.domain,
                uc_f1 if (pred_undercutting_keys or gold_undercutting_keys) else und_f1,
                sample_size=len(gold_undercutting_keys),
            ),
            make_metric(
                "enthymeme_recovery_precision",
                self.domain,
                enth_p,
                sample_size=len(pred_enth),
            ),
            make_metric(
                "enthymeme_recovery_recall",
                self.domain,
                enth_r,
                sample_size=len(ref_enth),
            ),
            make_metric(
                "enthymeme_recovery_f1",
                self.domain,
                enth_f1,
                sample_size=len(ref_enth),
            ),
            make_metric(
                "linked_hyperedge_jaccard_precision",
                self.domain,
                hyp_p,
                sample_size=len(pred_multi),
            ),
            make_metric(
                "linked_hyperedge_jaccard_recall",
                self.domain,
                hyp_r,
                sample_size=len(ref_multi),
            ),
            make_metric(
                "linked_hyperedge_jaccard_f1",
                self.domain,
                hyp_f1,
                sample_size=len(ref_multi),
            ),
            make_metric(
                "qbaf_tau_spearman_rho",
                self.domain,
                spearman_rho,
                sample_size=len(eval_tau_pairs),
            ),
            make_metric(
                "qbaf_tau_mae",
                self.domain,
                qbaf_mae,
                higher_is_better=False,
                sample_size=len(eval_tau_pairs),
            ),
            make_metric(
                "qbaf_top_claim_acceptability_f1",
                self.domain,
                accept_f1,
                sample_size=len(eval_tau_pairs),
            ),
            make_metric(
                "intensional_mode_accuracy",
                self.domain,
                mode_acc,
                sample_size=len(mode_pairs),
            ),
            make_metric(
                "attribution_accuracy",
                self.domain,
                attr_acc,
                sample_size=len(attr_pairs),
            ),
        )

        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name="argument_hypergraph",
            metrics=metrics,
            alignment_id=active_alignment.alignment_id,
            metadata={
                "gold_undermining_count": len(gold_undermining_keys),
                "gold_rebuttal_count": len(gold_rebuttal_keys),
                "gold_undercutting_count": len(gold_undercutting_keys),
                "evaluated_tau_pairs": len(eval_tau_pairs),
                "pred_taus": {k: round(v, 6) for k, v in pred_taus.items()},
                "ref_taus": {k: round(v, 6) for k, v in ref_taus.items()},
            },
        )


__all__ = ["ArgumentHypergraphEvaluator"]
