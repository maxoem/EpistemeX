# [ISSUE-130] Neuro-Symbolic Evaluators: Conformal Cascade Coverage, Opt-In Lean 4 Verification & World Models

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-130` |
| **Domain / Category** | `15-Scientific Evaluation & Benchmarking` (`WP-4A` Phase A: Conformal Cascades \| `WP-4` Phase B: Suite 12 Neuro-Symbolic) |
| **Target Package(s)** | `packages/episteme-eval/` (`evaluators/conformal.py` *[Phase A]*, `evaluators/verification.py` *[Phase B]*), `packages/episteme-contracts/` (`evaluation.py`) |
| **Priority** | **High** (Phase A evaluates active Stage 2–7 conformal cascades; Phase B gates [Suite 12](../12-neuro-symbolic-world-models-and-lean/EXECUTION-PLAN.md)) |
| **Status** | `Open` *(Phase A: `ConformalCascadeEvaluator` ready now \| Phase B: Lean 4 & World-Model evaluators deferred pending Suite 12)* |
| **Roadmap Horizon** | Phase A (Horizon 1) & Phase B (Horizon 2) |
| **Prerequisites** | [ISSUE-127](ISSUE-127-evaluation-contracts-typed-scopes-and-package-extraction.md), [ISSUE-128](ISSUE-128-run-scope-hydration-bipartite-alignment-ledger-and-caching.md) |
| **Governing ADR & Plan** | [ADR-0027 Proposal](ADR-0027-PROPOSAL-contract-driven-hexagonal-evaluation-and-benchmark-architecture.md) \| [Suite 12 ADR-0025](../12-neuro-symbolic-world-models-and-lean/ADR-0025-PROPOSAL-epistemic-commit-cascade-and-world-models.md) \| [Execution Plan (`WP-4`)](EXECUTION-PLAN.md) |

---

## 1. Architectural Problem Statement

Episteme already relies on calibrated System-1 / System-2 conformal cascades (`ConformalCalibrator`, `TriageDecision`, `ObservableDecisionEngine`) across Stages 2, 3, 4, 6, and 7, and **Suite 12 (`ISSUE-111`–`ISSUE-115`)** will introduce opt-in Lean 4 formal verification (`packages/episteme-formal/`), inductive triage + exact D-QBAF counterfactuals (`packages/episteme-worldmodel/`), and declarative `TransitionGraphIR` empirical world models.

Currently, **zero evaluation infrastructure exists** for these subsystems, creating three major scientific risks:

1. **Censored Cascade Bias During Benchmarking:** In production cascades, items fast-accepted by System 1 / Mode 1 never reach System 2 / Mode 2 (`LeanFormalEvaluator`). While `ISSUE-114` uses Inverse Propensity Weighting (`propensity_score`) for offline recalibration, evaluating benchmark accuracy solely on escalated items or IPW estimates suffers from severe selection bias if System 1 is overconfident on out-of-distribution inputs.
2. **Propositional Skeleton Vacuity in Autoformalization:** As highlighted in Suite 12 (`ISSUE-113`, citing Bourigault et al., 2026), LLMs frequently emit vacuous Lean 4 definitions (`opaque P : Prop; axiom h : P -> Q`) that compile cleanly in the Lean kernel yet capture zero internal predicate or mathematical structure.
3. **No Automated Runner for Suite 12's Stage-0 Go/No-Go Gate:** [`Suite 12 EXECUTION-PLAN.md#L34-L42`](../12-neuro-symbolic-world-models-and-lean/EXECUTION-PLAN.md#L34-L42) requires measuring formalizability precision, non-triviality rate, Blind Read-Back drift (`< 15%`), MCS clash rate, and cost-per-verified-claim against a deterministic **Z3/FOL + D-QBAF** baseline before committing to Phase 2/3 implementation.

---

## 2. Evaluator Design, Role Views & Concrete Deliverables

All evaluators implement `Evaluator[CascadeView, ...]` (or `UnsupervisedEvaluator`) consuming **`CascadeView`** (hydrated by `RunSnapshotLoader` from `RunManifest.decision_metrics`, persisted `ConformalDecisionRecord` logs produced by `ISSUE-127`, and optional Phase B Suite 12 sidecar `VERIFICATION_VERDICT` / `OPERATIONALIZED_SCENARIO` summaries defined in `episteme-contracts`—so `episteme-eval` core scores verdicts without requiring `elan`/Lean 4 or PyTorch to be installed!).

### 2.1 Phase A (Horizon 1 — Active Pipeline Cascades): `ConformalCascadeEvaluator` (`CascadeView`)

Evaluates split and Mondrian conformal prediction guarantees across all currently active pipeline cascades (Stages 2–7):

- **Uncensored Holdout & Topic-Disjoint Calibration Mode:** Requires **document/topic-disjoint calibration-vs-test splits** (to preserve exchangeability and prevent optimistic coverage bounds) and supports pairing a cascade run against a **100%-Oracle / 100%-System-2 Reference Split** (`UncensoredCascadeReference`) so false-accept errors inside fast-exited singletons ($|C(X)| = 1, \hat{Y} \ne Y^*$) are measured directly without censoring bias.
- **Metrics Computed:**
  - **Empirical Miscoverage Rate ($\hat{R}$)** vs. allocated Bonferroni/stage target $\alpha_k$, paired with **document-cluster block bootstrap 95% bounds** for correlated item-level decisions within documents (reserving exact finite-sample **Clopper-Pearson binomial bounds** strictly for independent 1-item-per-document subsamples or document-level miscoverage rates). Explicitly reports conditional-on-$D_{\text{cal}}$ scope (noting calibration-set variance $\text{Beta}(n_{\text{cal}}+1-\ell, \ell)$; Vovk, 2012; Angelopoulos & Bates, 2023).
  - **Worst-Stratum Mondrian Coverage Gap:** $\max_{g \in \mathcal{G}_{\text{min}}} \max(0, \hat{R}_g - \alpha_g)$ across language (`DE` vs. `EN`) and task/relation strata having sufficient support $n_g \ge n_{\min}$ (flagging underpowered strata with `low_power = True` so tiny-sample noise does not dominate the max).
  - **Cascade Efficiency Profile:** Singleton Fast-Exit Rate ($\Pr[|C(X)| = 1 \land \text{fast\_exit}]$), Ambiguous Escalation Rate ($\Pr[|C(X)| > 1]$), OOD Empty-Set Rate ($\Pr[|C(X)| = 0]$), and **IPW vs. Uncensored Estimation Bias** $|\hat{R}_{\text{IPW}} - \hat{R}_{\text{uncensored}}|$.

### 2.2 Phase B (Horizon 2 — Deferred Pending Suite 12 Contracts): `FormalVerificationEvaluator` (`CascadeView`)

Evaluates opt-in Lean 4 / LogiKEy formalization and deductive verification quality (`ISSUE-113`), cleanly separating *kernel compilation* from *semantic faithfulness*:

- **Formalizability Gate & `EpistemicNodeRouter` Confusion Matrix (`DecisionEngine` / `EpistemicNodeRouter`):** Emits a full $K \times K$ `ConfusionMatrixResult` + `matthews_corrcoef` (via `ClassificationConfusionEvaluator`) on routing the 2×2 Hume's Fork (`FORMAL_CASCADE`, `EMPIRICAL_WORLD`, `BRIDGE_SYNTHESIS`, `DQBAF_ONLY`) and rejecting open-textured qualitative/hermeneutic prose—plus a $2 \times 2$ `ReasoningFaithfulnessMatrix` flagging routing decisions backed by ungrounded premises.
- **Non-Triviality Structural Rate:** Fraction of kernel-accepted formalizations passing AST structural depth invariants (requiring bound variables, quantifiers, or typed `FormalSignatureLedger` predicates rather than degenerate `opaque P : Prop` propositional wrappers).
- **Blind Read-Back Semantic Faithfulness:** Cross-family natural-language back-translation equivalence rate and drift rate (`target < 0.15` per Suite 12 Stage 0).
- **TCB Integrity & Deductive Verdict Metrics:** `leanprover/comparator` held-out `FormalSignatureLedger` pass rate (banning `sorry`, `axiom` smuggling, and `native_decide`), Consistency-Cone Clash Rate ($\Gamma \vdash \bot$ triggering MCS pre-repair), SMT `unknown -> unverified` abstention rate, and **Lean Kernel Wall-Clock Seconds per Certified Atom**.

### 2.3 Phase B (Horizon 2 — Deferred Pending Suite 12 Contracts): `EmpiricalWorldModelEvaluator` (`CascadeView` + `TheoryNetView`)

Evaluates Suite 12 Type-A counterfactuals (`ISSUE-112`) and Type-B declarative empirical operationalization (`ISSUE-115`):

- **`TransitionGraphIR` Replay & Reachability Accuracy:** Deterministic zero-token execution verification of `OperationalizedScenarioArtifact` graphs against gold empirical outcomes (`Corpus B1` & `Regime B2`).
- **Mode-1 4-Class Triage & Duhem-Quine Confusion Matrices:** Full $4 \times 4$ `ConfusionMatrixResult` (`entailed`, `sketch_verified`, `consistent_independent`, `refuted`) for Mode-1 triage and $3 \times 3$ confusion matrix + Macro-$F_1$ distinguishing `ENTHYMEME_GAP` vs. `BRIDGE_DEFECT` ($H_{\text{bridge}}$) vs. `EMPIRICAL_FALSIFICATION` ($H_{\text{world}}$).
- **Counterfactual Sensitivity Rank Correlation:** Spearman's $\rho$ and Kendall's $\tau$ comparing Mode-1 inductive triage incompatibility risk $E_{\text{WM}}$ against exact `epistemetrics` D-QBAF axiom-retraction rollouts.
- **Stage-0 Baseline Harness Adapter (`episteme-eval[formal]`):** Reusable runner comparing Lean 4 cascade runs side-by-side against a deterministic **Z3/FOL + exact `epistemetrics` D-QBAF** baseline on the 15–20 DE/EN Theory-Net validation spike corpus.

---

## 3. References

- Angelopoulos, A. N., & Bates, S. (2023). Conformal Prediction: A Gentle Introduction. *Foundations and Trends in Machine Learning*, 16(4), 494–591.
- Bourigault, C., et al. (2026). *Faithfulness and Degeneracy in LLM Autoformalization*.
- Vovk, V., Gammerman, A., & Shafer, G. (2005). *Algorithmic Learning in a Random World*. Springer.

---

## 4. Acceptance Criteria

### Phase A (Horizon 1 — Active Stage 2–7 Cascades)
- [ ] `ConformalCascadeEvaluator` hydrates persisted `ConformalDecisionRecord` logs + `RunManifest.decision_metrics` into `CascadeView` and computes marginal and Mondrian stratum miscoverage $\hat{R}$, document-cluster bounds (plus exact Clopper-Pearson on independent 1-per-doc subsamples, with `low_power` / $n_g \ge n_{\min}$ stratum support guards), singleton efficiency, and IPW-vs-uncensored bias on existing Stage 2–7 conformal cascades offline over document/topic-disjoint calibration-vs-test splits, with optional Suite 12 sidecar fields safely defaulting to empty/None.

### Phase B (Horizon 2 — Suite 12 Lean 4 & World-Model Gate)
- [ ] `FormalVerificationEvaluator` deterministically rejects vacuous `opaque P : Prop; P -> Q` formalizations in its Non-Triviality metric even when `kernel_accepted = True`, emits `ConfusionMatrixResult` + `ReasoningFaithfulnessMatrix` for `EpistemicNodeRouter`, and reports Blind Read-Back drift and `comparator` TCB pass rates.
- [ ] `EmpiricalWorldModelEvaluator` scores `TransitionGraphIR` scenarios, Duhem-Quine & Mode-1 4-class triage confusion matrices, and exact D-QBAF counterfactual rank correlation without requiring `episteme-formal` or PyTorch when run on persisted verdict/scenario contracts.
- [ ] Includes a turnkey CLI/manifest workflow (`episteme-eval spike-stage0`) directly executing Suite 12's Stage-0 Go/No-Go validation matrix against the Z3 + D-QBAF baseline.
