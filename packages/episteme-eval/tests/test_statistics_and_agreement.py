"""Unit and analytical tests for cluster bootstrap CIs, Krippendorff's alpha, and Pareto frontiers."""

from __future__ import annotations

import numpy as np
import pytest
from episteme_contracts.evaluation import (
    CostLatencyProfile,
    EvaluationDomain,
    EvaluationJudgment,
    EvaluationReport,
    EvaluationSliceResult,
    MetricValue,
    ProvenanceBinding,
)
from episteme_eval.orchestration.comparison import ComparisonCommensurabilityError
from episteme_eval.statistics import (
    CalibrationClusterStats,
    ClusterMetricSeries,
    ConfusionClusterStats,
    InterAnnotatorAgreement,
    ParetoEfficiencyEvaluator,
    ParetoRunPoint,
    PRFClusterStats,
    RatioClusterStats,
    StatisticalComparisonEngine,
    UnitizingSpan,
    aggregate_multi_seed_runs,
    compute_cluster_bootstrap_ci,
    compute_krippendorff_alpha,
    compute_paired_cluster_randomization,
    compute_pairwise_cohens_kappa,
    compute_unitizing_alpha_u,
    holm_bonferroni,
    mcnemar_test,
)


def test_cluster_bootstrap_preserves_intradoc_correlation_over_naive_item_resampling() -> (
    None
):
    """Verify cluster block bootstrap yields wider CIs than naive item-level resampling on correlated docs."""
    # 25 documents, each with 10 perfectly correlated items (+0.5 vs -0.5 across docs)
    doc_means = {f"doc_{i}": (0.9 if i % 2 == 0 else 0.1) for i in range(25)}
    doc_items = list(doc_means.values())
    naive_items = [val for val in doc_items for _ in range(10)]

    cluster_ci = compute_cluster_bootstrap_ci(
        doc_items,
        lambda xs: float(np.mean(xs)),
        resamples=2000,
        method="cluster_bootstrap",
        seed=42,
    )
    naive_ci = compute_cluster_bootstrap_ci(
        naive_items,
        lambda xs: float(np.mean(xs)),
        resamples=2000,
        method="cluster_bootstrap",
        seed=42,
    )
    cluster_width = cluster_ci.upper - cluster_ci.lower
    naive_width = naive_ci.upper - naive_ci.lower
    assert cluster_ci.low_power is False
    assert cluster_width > naive_width * 2.0


def test_pooled_sufficient_statistics_for_micro_f1_ece_mcc_and_ser() -> None:
    """Verify pooled sufficient statistics differ from naive per-doc ratio averaging."""
    # Doc 1 has 100 items (TP=90, FP=10, FN=0 -> F1=0.9474)
    # Doc 2 has 2 items (TP=0, FP=1, FN=1 -> F1=0.0)
    # Macro avg of F1s = 0.4737, whereas pooled micro-F1 = 180 / (180 + 11 + 1) = 0.9375!
    base_prf = (
        PRFClusterStats(cluster_id="d0", tp=90, fp=10, fn=0),
        PRFClusterStats(cluster_id="d1", tp=0, fp=1, fn=1),
        *(PRFClusterStats(cluster_id=f"d{i}", tp=8, fp=2, fn=2) for i in range(2, 22)),
    )
    cand_prf = (
        PRFClusterStats(cluster_id="d0", tp=95, fp=5, fn=0),
        PRFClusterStats(cluster_id="d1", tp=1, fp=0, fn=1),
        *(PRFClusterStats(cluster_id=f"d{i}", tp=10, fp=0, fn=1) for i in range(2, 22)),
    )

    engine = StatisticalComparisonEngine(resamples=500, seed=42)
    base_f1 = ClusterMetricSeries(
        metric_name="micro_f1",
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        stat_kind="micro_f1",
        prf_clusters=base_prf,
    )
    cand_f1 = ClusterMetricSeries(
        metric_name="micro_f1",
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        stat_kind="micro_f1",
        prf_clusters=cand_prf,
    )
    base_ser = ClusterMetricSeries(
        metric_name="ser",
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        higher_is_better=False,
        stat_kind="ser",
        prf_clusters=base_prf,
    )
    cand_ser = ClusterMetricSeries(
        metric_name="ser",
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        higher_is_better=False,
        stat_kind="ser",
        prf_clusters=cand_prf,
    )
    base_mcc = ClusterMetricSeries(
        metric_name="mcc",
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
        stat_kind="mcc",
        confusion_clusters=tuple(
            ConfusionClusterStats(
                cluster_id=f"d{i}",
                labels=("A", "B"),
                matrix=((4, 2), (2, 4)),
            )
            for i in range(22)
        ),
    )
    cand_mcc = ClusterMetricSeries(
        metric_name="mcc",
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
        stat_kind="mcc",
        confusion_clusters=tuple(
            ConfusionClusterStats(
                cluster_id=f"d{i}",
                labels=("A", "B"),
                matrix=((6, 0), (0, 6)),
            )
            for i in range(22)
        ),
    )
    base_ece = ClusterMetricSeries(
        metric_name="ece",
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
        higher_is_better=False,
        stat_kind="ece",
        calibration_clusters=tuple(
            CalibrationClusterStats(
                cluster_id=f"d{i}",
                pairs=((0.95, 0), (0.90, 0), (0.85, 1)),
            )
            for i in range(22)
        ),
    )
    cand_ece = ClusterMetricSeries(
        metric_name="ece",
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
        higher_is_better=False,
        stat_kind="ece",
        calibration_clusters=tuple(
            CalibrationClusterStats(
                cluster_id=f"d{i}",
                pairs=((0.95, 1), (0.90, 1), (0.85, 1)),
            )
            for i in range(22)
        ),
    )

    est_base_f1 = engine.estimate_metric_ci(base_f1)
    assert est_base_f1.value == pytest.approx(500.0 / 592.0, abs=1e-4)
    assert est_base_f1.low_power is False
    assert est_base_f1.ci is not None
    assert est_base_f1.ci.method == "bca_bootstrap"

    comp = engine.compare_cluster_series(
        [base_f1, base_ser, base_mcc, base_ece],
        [cand_f1, cand_ser, cand_mcc, cand_ece],
        baseline_run_id="base_r",
        candidate_run_id="cand_r",
        dataset_id="synth_pool",
    )
    assert len(comp.deltas) == 4
    by_name = {d.metric_name: d for d in comp.deltas}
    assert by_name["micro_f1"].winner == "candidate"
    assert by_name["ser"].winner == "candidate"
    assert by_name["ser"].delta < 0.0
    assert by_name["mcc"].winner == "candidate"
    assert by_name["ece"].winner == "candidate"
    assert by_name["ece"].adjusted_p_value is not None
    assert by_name["ece"].adjusted_p_value < 0.05


def test_n_lt_20_low_power_guardrail_disables_bca_and_notes_pmin() -> None:
    """Verify N < 20 triggers low_power=True, suppresses BCa, and notes p_min=2^(1-N)."""
    engine = StatisticalComparisonEngine(
        resamples=1000,
        bootstrap_method="bca_bootstrap",
        seed=42,
    )
    base_scores = {f"doc_{i}": 0.40 for i in range(5)}
    cand_scores = {f"doc_{i}": 0.90 for i in range(5)}
    base_series = ClusterMetricSeries(
        metric_name="soft_f1",
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        macro_scores=base_scores,
    )
    cand_series = ClusterMetricSeries(
        metric_name="soft_f1",
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        macro_scores=cand_scores,
    )

    ci_metric = engine.estimate_metric_ci(cand_series)
    assert ci_metric.low_power is True
    assert ci_metric.ci is not None
    assert ci_metric.ci.method == "cluster_bootstrap"  # BCa suppressed!

    rand = compute_paired_cluster_randomization(
        list(base_scores.values()),
        list(cand_scores.values()),
        lambda xs: float(np.mean(xs)),
    )
    assert rand.exact is True
    assert rand.permutations == 32
    assert rand.min_achievable_p_value == pytest.approx(2.0 ** (1 - 5), abs=1e-6)
    assert rand.p_value == pytest.approx(0.0625, abs=1e-6)
    assert rand.low_power is True
    assert "0.0625" in rand.note

    comp = engine.compare_cluster_series(
        [base_series],
        [cand_series],
        baseline_run_id="r_base",
        candidate_run_id="r_cand",
        dataset_id="stnb_n5",
    )
    delta = comp.deltas[0]
    assert delta.low_power is True
    assert delta.winner == "inconclusive (low_power)"
    assert delta.ci is not None
    assert delta.ci.method == "cluster_bootstrap"
    assert "0.0625" in comp.summary


def test_holm_bonferroni_mcnemar_commensurability_and_multi_seed() -> None:
    """Verify Holm-Bonferroni ordering, McNemar exact/chi2, commensurability, and multi-seed."""
    adj = holm_bonferroni([0.04, 0.01, 0.03, 0.20])
    assert adj == pytest.approx([0.09, 0.04, 0.09, 0.20], abs=1e-6)

    # Exact McNemar when discordant < 25
    mc_exact = mcnemar_test(
        [1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
    )
    assert mc_exact.exact is True
    assert mc_exact.winner == "candidate"
    assert mc_exact.p_value < 0.05

    # Asymptotic chi2 McNemar when discordant >= 25
    mc_chi2 = mcnemar_test([0] * 30 + [1] * 10, [1] * 30 + [1] * 10)
    assert mc_chi2.exact is False
    assert mc_chi2.winner == "candidate"

    engine = StatisticalComparisonEngine(resamples=200)
    s_kg = ClusterMetricSeries(
        metric_name="relation_f1",
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        macro_scores={"d1": 0.5, "d2": 0.6},
    )
    s_tn = ClusterMetricSeries(
        metric_name="poset_f1",
        domain=EvaluationDomain.THEORY_NET,
        macro_scores={"d1": 0.5, "d2": 0.6},
    )
    with pytest.raises(ComparisonCommensurabilityError):
        engine.compare_cluster_series(
            [s_kg],
            [s_tn],
            baseline_run_id="a",
            candidate_run_id="b",
            dataset_id="d",
        )

    # Multi-seed aggregation (k=3)
    reports = [
        EvaluationReport(
            evaluation_id=f"eval_{s}",
            dataset_id="scierc",
            provenance=ProvenanceBinding(run_id=f"run_seed_{s}"),
            cost_profile=CostLatencyProfile(
                wall_clock_seconds=10.0 + s,
                billed_prompt_tokens=100,
                cached_prompt_tokens=300,
                cached_llm_hits=12,
                estimated_billed_cost_usd=0.01,
                estimated_total_cost_usd=0.04,
            ),
            slices=(
                EvaluationSliceResult(
                    evaluator_name="strict_exact",
                    evaluator_fingerprint="fp",
                    domain=EvaluationDomain.KNOWLEDGE_GRAPH,
                    metrics=(
                        MetricValue(
                            name="triple_f1",
                            domain=EvaluationDomain.KNOWLEDGE_GRAPH,
                            value=0.70 + 0.02 * s,
                        ),
                    ),
                ),
            ),
        )
        for s in (1, 2, 3)
    ]
    summary = aggregate_multi_seed_runs(reports)
    assert summary.seed_count == 3
    assert summary.low_seed_count is False
    assert summary.metrics[0].mean == pytest.approx(0.74, abs=1e-6)
    assert summary.metrics[0].std_dev == pytest.approx(0.02, abs=1e-6)
    assert summary.cost_summary.mean_cache_hit_ratio == pytest.approx(0.75, abs=1e-6)

    # Ratio cluster stats check
    ratio_s = ClusterMetricSeries(
        metric_name="custom_ratio",
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        stat_kind="ratio",
        ratio_clusters=(
            RatioClusterStats(cluster_id="c1", numerator=3.0, denominator=4.0),
            RatioClusterStats(cluster_id="c2", numerator=1.0, denominator=4.0),
        ),
    )
    assert engine.estimate_metric_ci(ratio_s).value == pytest.approx(0.5, abs=1e-6)


def test_krippendorff_alpha_matches_2011_textbook_worked_examples() -> None:
    """Verify Krippendorff (2011) worked examples within <= 1e-4 across scales."""
    # Example 1: Krippendorff (2011) Section A (2 raters, 12 units, binary nominal -> 0.0952)
    ex_binary = [
        [0, 1, 0, 0, 0, 0, 0, 0, 1, 0, None, None],
        [1, 1, 1, 0, 0, 1, 0, 0, 0, 0, 0, None],
    ]
    res_bin = compute_krippendorff_alpha(ex_binary, level_of_measurement="nominal")
    assert res_bin.n_pairable_units == 10
    assert res_bin.n_pairable_codings == 20
    assert res_bin.alpha == pytest.approx(0.095238, abs=1e-4)

    # Example 2: Krippendorff (2011) Section C (4 raters, 12 units with missingness)
    ex_multi = [
        [1, 2, 3, 3, 2, 1, 4, 1, 2, None, None, None],
        [1, 2, 3, 3, 2, 2, 4, 1, 2, 5, None, 3],
        [None, 3, 3, 3, 2, 3, 4, 2, 2, 5, 1, None],
        [1, 2, 3, 3, 2, 4, 4, 1, 2, 5, 1, None],
    ]
    res_nom = compute_krippendorff_alpha(ex_multi, level_of_measurement="nominal")
    res_ord = compute_krippendorff_alpha(ex_multi, level_of_measurement="ordinal")
    res_int = compute_krippendorff_alpha(ex_multi, level_of_measurement="interval")
    res_rat = compute_krippendorff_alpha(ex_multi, level_of_measurement="ratio")

    assert res_nom.n_pairable_units == 11
    assert res_nom.n_pairable_codings == 40
    # Krippendorff (2011) Section C exact analytical reference values:
    # nominal = 0.743421, ordinal = 0.815388, interval = 0.849107, ratio = 0.797403
    assert res_nom.alpha == pytest.approx(0.743421, abs=1e-4)
    assert res_ord.alpha == pytest.approx(0.815388, abs=1e-4)
    assert res_int.alpha == pytest.approx(0.849107, abs=1e-4)
    assert res_rat.alpha == pytest.approx(0.797403, abs=1e-4)
    assert res_nom.needs_adjudication is True
    assert res_ord.meets_acceptance_threshold is True

    # Pairwise Cohen's kappa
    kappa = compute_pairwise_cohens_kappa(ex_multi, rater_ids=("r1", "r2", "r3", "r4"))
    assert kappa.n_pairs == 6
    assert 0.0 <= kappa.mean_kappa <= 1.0


def test_inter_annotator_agreement_judgments_and_unitizing_alpha_u() -> None:
    """Verify EvaluationJudgment matrix pivoting and continuum span alpha_U."""
    iaa = InterAnnotatorAgreement(acceptance_threshold=0.80, adjudication_floor=0.67)
    judgments = [
        EvaluationJudgment(
            artifact_ref="a1",
            rubric_id="rub1",
            criterion="grounding",
            level="high",
            score=1.0,
            reviewer_id="s1",
        ),
        EvaluationJudgment(
            artifact_ref="a1",
            rubric_id="rub1",
            criterion="grounding",
            level="high",
            score=1.0,
            reviewer_id="s2",
        ),
        EvaluationJudgment(
            artifact_ref="a2",
            rubric_id="rub1",
            criterion="grounding",
            level="low",
            score=0.0,
            reviewer_id="s1",
        ),
        EvaluationJudgment(
            artifact_ref="a2",
            rubric_id="rub1",
            criterion="grounding",
            level="low",
            score=0.0,
            reviewer_id="s2",
        ),
    ]
    res = iaa.from_judgments(judgments, level_of_measurement="nominal")
    assert res.alpha == pytest.approx(1.0, abs=1e-6)
    assert res.meets_acceptance_threshold is True

    # Identical spans -> alpha_U == 1.0
    identical_spans = [
        UnitizingSpan(
            rater_id="s1", document_id="doc1", start=10, end=50, label="ActualModel"
        ),
        UnitizingSpan(
            rater_id="s2", document_id="doc1", start=10, end=50, label="ActualModel"
        ),
    ]
    u_id = compute_unitizing_alpha_u(identical_spans, document_lengths={"doc1": 200})
    assert u_id.alpha_u == pytest.approx(1.0, abs=1e-6)
    assert u_id.mean_pairwise_span_iou == pytest.approx(1.0, abs=1e-6)

    # Disjoint spans -> alpha_U <= 0.0
    disjoint_spans = [
        UnitizingSpan(rater_id="s1", document_id="doc1", start=10, end=50),
        UnitizingSpan(rater_id="s2", document_id="doc1", start=100, end=140),
    ]
    u_dis = compute_unitizing_alpha_u(disjoint_spans, document_lengths={"doc1": 200})
    assert u_dis.alpha_u < 0.0
    assert u_dis.mean_pairwise_span_iou == pytest.approx(0.0, abs=1e-6)


def test_pareto_efficiency_evaluator_frontier_and_report_projection() -> None:
    """Verify exact Pareto frontier identification, ranking, hypervolume, and report wiring."""
    evaluator = ParetoEfficiencyEvaluator()
    pts = [
        ParetoRunPoint(
            run_id="cheap_fast",
            label="Cheap",
            primary_metric_name="soft_f1",
            primary_score=0.70,
            estimated_cost_usd=0.01,
            wall_clock_seconds=2.0,
            peak_memory_mb=120.0,
        ),
        ParetoRunPoint(
            run_id="balanced",
            label="Balanced",
            primary_metric_name="soft_f1",
            primary_score=0.85,
            estimated_cost_usd=0.05,
            wall_clock_seconds=5.0,
            peak_memory_mb=200.0,
        ),
        ParetoRunPoint(
            run_id="dominated",
            label="Dominated",
            primary_metric_name="soft_f1",
            primary_score=0.80,
            estimated_cost_usd=0.10,
            wall_clock_seconds=8.0,
            peak_memory_mb=250.0,
        ),
        ParetoRunPoint(
            run_id="accurate_costly",
            label="Accurate",
            primary_metric_name="soft_f1",
            primary_score=0.92,
            estimated_cost_usd=0.20,
            wall_clock_seconds=12.0,
            peak_memory_mb=320.0,
        ),
    ]
    report = evaluator.evaluate_points(pts)
    assert set(report.frontier_run_ids) == {"cheap_fast", "balanced", "accurate_costly"}
    assert report.best_accuracy_run_id == "accurate_costly"
    assert report.lowest_cost_run_id == "cheap_fast"
    assert report.hypervolume_2d > 0.0
    dom_entry = next(e for e in report.entries if e.point.run_id == "dominated")
    assert dom_entry.is_pareto_optimal is False
    assert dom_entry.front_rank == 2
    assert "balanced" in dom_entry.dominated_by
    assert "cheap_fast->balanced" in report.marginal_cost_per_accuracy

    sl = evaluator.to_slice_result(report)
    assert sl.domain == EvaluationDomain.SYSTEM_PERFORMANCE
    assert sl.metrics[0].name == "pareto_frontier_size"
    assert sl.metrics[0].value == 3.0


def test_agreement_empty_zero_pairable_and_label_sensitive_determinism() -> None:
    """Verify empty/zero-pairable alpha never falsely passes and alpha_U is deterministic."""
    empty_res = compute_krippendorff_alpha([])
    assert empty_res.alpha == 0.0
    assert empty_res.meets_acceptance_threshold is False
    assert empty_res.degenerate_marginals is True

    disjoint_res = compute_krippendorff_alpha([["A", None], [None, "B"]])
    assert disjoint_res.n_pairable_codings == 0
    assert disjoint_res.alpha == 0.0
    assert disjoint_res.meets_acceptance_threshold is False

    # Label-sensitive alpha_U: matching vs. differing labels on identical character spans
    same_lbl = [
        UnitizingSpan(
            rater_id="s1", document_id="doc1", start=0, end=40, label="ActualModel"
        ),
        UnitizingSpan(
            rater_id="s2", document_id="doc1", start=0, end=40, label="ActualModel"
        ),
    ]
    diff_lbl = [
        UnitizingSpan(
            rater_id="s1", document_id="doc1", start=0, end=40, label="ActualModel"
        ),
        UnitizingSpan(
            rater_id="s2", document_id="doc1", start=0, end=40, label="PotentialModel"
        ),
    ]
    u_same = compute_unitizing_alpha_u(
        same_lbl, document_lengths={"doc1": 100}, label_sensitive=True
    )
    u_diff = compute_unitizing_alpha_u(
        diff_lbl, document_lengths={"doc1": 100}, label_sensitive=True
    )
    assert u_same.mean_pairwise_span_iou == pytest.approx(1.0, abs=1e-6)
    assert u_diff.mean_pairwise_span_iou == pytest.approx(0.0, abs=1e-6)

    # Multi-document missing raters: s3 only annotates doc2 with s2; doc1 only has s1 & s2
    multi_doc = [
        UnitizingSpan(rater_id="s1", document_id="doc1", start=10, end=50),
        UnitizingSpan(rater_id="s2", document_id="doc1", start=10, end=50),
        UnitizingSpan(rater_id="s2", document_id="doc2", start=5, end=25),
        UnitizingSpan(rater_id="s3", document_id="doc2", start=5, end=25),
    ]
    u_multi = compute_unitizing_alpha_u(
        multi_doc, document_lengths={"doc1": 100, "doc2": 100}
    )
    assert u_multi.alpha_u == pytest.approx(1.0, abs=1e-6)
    assert u_multi.mean_pairwise_span_iou == pytest.approx(1.0, abs=1e-6)


def test_pareto_commensurability_missing_memory_and_multi_seed_slices() -> None:
    """Verify Pareto rejects mixed metrics, excludes partial RAM, and multi-seed keeps slices."""
    evaluator = ParetoEfficiencyEvaluator()
    with pytest.raises(ComparisonCommensurabilityError):
        evaluator.evaluate_points(
            [
                ParetoRunPoint(
                    run_id="r1",
                    label="A",
                    primary_metric_name="soft_f1",
                    primary_score=0.8,
                ),
                ParetoRunPoint(
                    run_id="r2",
                    label="B",
                    primary_metric_name="poset_f1",
                    primary_score=0.9,
                ),
            ]
        )

    partial_ram = evaluator.evaluate_points(
        [
            ParetoRunPoint(
                run_id="with_ram",
                label="Measured",
                primary_metric_name="soft_f1",
                primary_score=0.80,
                estimated_cost_usd=0.05,
                wall_clock_seconds=5.0,
                peak_memory_mb=128.0,
            ),
            ParetoRunPoint(
                run_id="missing_ram",
                label="Unmeasured",
                primary_metric_name="soft_f1",
                primary_score=0.75,
                estimated_cost_usd=0.06,
                wall_clock_seconds=6.0,
                peak_memory_mb=None,
            ),
        ]
    )
    assert "peak_memory_mb" not in partial_ram.objectives
    assert partial_ram.frontier_run_ids == ("with_ram",)

    # Multi-seed aggregation preserves distinct slice_names and completion token counts
    reports = [
        EvaluationReport(
            evaluation_id=f"ev_{s}",
            dataset_id="qasper",
            provenance=ProvenanceBinding(run_id=f"run_{s}"),
            cost_profile=CostLatencyProfile(
                wall_clock_seconds=4.0,
                billed_prompt_tokens=100,
                billed_completion_tokens=40,
                cached_prompt_tokens=50,
                cached_completion_tokens=10,
                cached_llm_hits=2,
            ),
            slices=(
                EvaluationSliceResult(
                    evaluator_name="graph_qa",
                    evaluator_fingerprint="fp",
                    domain=EvaluationDomain.EXTRINSIC_RETRIEVAL,
                    slice_name="overall",
                    metrics=(
                        MetricValue(
                            name="theory_graph_accuracy",
                            domain=EvaluationDomain.EXTRINSIC_RETRIEVAL,
                            value=0.70 + 0.05 * s,
                        ),
                    ),
                ),
                EvaluationSliceResult(
                    evaluator_name="graph_qa",
                    evaluator_fingerprint="fp",
                    domain=EvaluationDomain.EXTRINSIC_RETRIEVAL,
                    slice_name="unmemorized_subset",
                    metrics=(
                        MetricValue(
                            name="theory_graph_accuracy",
                            domain=EvaluationDomain.EXTRINSIC_RETRIEVAL,
                            value=0.50 + 0.05 * s,
                        ),
                    ),
                ),
            ),
        )
        for s in (1, 2, 3)
    ]
    ms = aggregate_multi_seed_runs(reports)
    by_slice = {m.slice_name: m for m in ms.metrics}
    assert set(by_slice.keys()) == {"overall", "unmemorized_subset"}
    assert by_slice["overall"].mean == pytest.approx(0.80, abs=1e-6)
    assert by_slice["unmemorized_subset"].mean == pytest.approx(0.60, abs=1e-6)
    assert ms.cost_summary.mean_billed_completion_tokens == pytest.approx(
        40.0, abs=1e-6
    )
    assert ms.cost_summary.mean_cached_completion_tokens == pytest.approx(
        10.0, abs=1e-6
    )
