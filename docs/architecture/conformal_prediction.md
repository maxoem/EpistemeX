# Conformal Prediction & Calibrated Decision Routing

This document explains how Episteme uses **Split Conformal Prediction** to turn uncertain neural probability scores into statistically rigorous decision sets, and how those sets drive System 1 / System 2 routing across the pipeline.

*For runtime usage in cross-document fusion, see [Stage 7: Cross-Document Argument Fusion](../workflow/5_inter_document_argument_web/index.md). For entity consolidation, see [Stage 4: Latent Entity Consolidation](../workflow/3b_consolidation/index.md). For API details, see [Decision Engines Reference](../reference/decision.md) and [Contracts Reference](../reference/contracts.md).*

---

## Intuition: Why Fixed Probability Cutoffs Fail

Throughout the pipeline, a fast **System 1 Decision Engine** ([`DecisionEngine`](../reference/contracts.md) in `packages/episteme-contracts/src/episteme_contracts/protocols/decision.py`) evaluates candidate graph operations before we spend tokens on a heavy **System 2 Generative LLM**. For example:

- **Entity Consolidation (`Stage 4: entity_consolidation`)**: Given two similar concepts (e.g., *"Transzendentale Apperzeption"* and *"Reines Selbstbewusstsein"*), are they identical (`IDENTICAL_MERGE`), is one a sub-concept of the other (`HIERARCHICAL_SUBSUMPTION`), or are they distinct (`DISTINCT_SEPARATE`)?
- **Cross-Document Argument Fusion (`Stage 7: cross_doc_fusion`)**: Given a cluster of argument nodes from different texts, do they express the same claim (`EQUIVALENT_FUSION`), opposing positions (`COMPETING_THEORIES`), or parallel domain applications (`DISTINCT_APPLICATIONS`)?

### The Problem with a Fixed Threshold (e.g., $\hat{P} \ge 0.80$)

Relying on a raw softmax cutoff like $\hat{P}(y \mid X) \ge 0.80$ creates three practical failure modes:

1. **Miscalibration Across Domains**: A neural model that outputs $0.82$ on modern English analytic philosophy may be right $90\%$ of the time, whereas the same $0.82$ score on 18th-century German prose may be right only $60\%$ of the time.
2. **Blindness to Competing Alternatives**: A top-1 score alone does not tell us how probabilities are distributed across the remaining choices. A distribution of $\{0.78, 0.11, 0.11\}$ (one clear winner) is very different from $\{0.52, 0.46, 0.02\}$ (the model is torn between two competing interpretations).
3. **Irreversible Graph Corruption**: False merges in Stage 4 (`entity_consolidation`) or Stage 7 (`cross_doc_fusion`) collapse distinct concepts or opposing arguments into a single node, corrupting downstream TheoryNet structures and D-QBAF gradual semantics.

### The Conformal Solution: Predict a Set, Not Just a Point

Instead of picking a single label and hoping its score is calibrated, `ConformalCalibrator` (`packages/episteme-pipeline/src/episteme_pipeline/decision/conformal.py`) returns a **prediction set** $C(X) \subseteq \mathcal{Y}$ containing *all* labels that are statistically plausible at a user-chosen confidence level $1 - \alpha$ (default $\alpha = 0.05$, i.e., $95\%$ coverage):

- **If $|C(X)| = 1$ (Singleton Set)**: Only one label is plausible (e.g., $C(X) = \{\text{"IDENTICAL\_MERGE"}\}$). System 1 can safely take the action immediately (**Fast-Exit**).
- **If $|C(X)| > 1$ (Ambiguous Set)**: Multiple labels are plausible (e.g., $C(X) = \{\text{"IDENTICAL\_MERGE"}, \text{"HIERARCHICAL\_SUBSUMPTION"}\}$). The calibrator blocks automatic merging and flags the case for System 2 reasoning or active-learning review.

---

## How Split Conformal Prediction Works

Split Conformal Prediction (Vovk et al., 2005; Angelopoulos & Bates, 2021) requires no assumptions about the model architecture or probability distribution—only that calibration examples and test examples are exchangeable.

### Step 1: Measure "Surprise" on Calibration Data (Non-Conformity Scores)

Given a held-out calibration dataset $\mathcal{D}_{\text{cal}} = \{(x_1, y_1), \dots, (x_n, y_n)\}$ of $n$ labeled examples where $y_i \in \mathcal{Y}$ is the known ground-truth label, the model outputs a probability distribution $\hat{P}(Y \mid x_i)$ over all options. The **non-conformity score** $s_i$ measures how "surprised" the model is by $y_i$:

$$s_i = 1 - \hat{P}(y_i \mid x_i)$$

### Step 2: Compute the Empirical Quantile Cutoff ($\hat{q}$)

Given a target error rate $\alpha \in (0, 1)$, `ConformalCalibrator.calibrate()` sorts the $n$ non-conformity scores $s_{(1)} \le s_{(2)} \le \dots \le s_{(n)}$ and selects the finite-sample corrected quantile $\hat{q}$:

$$k = \lceil (n + 1)(1 - \alpha) \rceil, \qquad \hat{q} = \begin{cases} s_{(k)} & \text{if } k \le n \\ 1.0 & \text{if } k > n \end{cases}$$

### Step 3: Form the Prediction Set $C(X)$ at Runtime

When a new input $X_{n+1}$ arrives at runtime, `ConformalCalibrator.predict_set()` includes every candidate option $y \in \mathcal{Y}$ whose predicted probability is at least $1 - \hat{q}$:

$$C(X_{n+1}) = \left\{ y \in \mathcal{Y} \;\middle|\; 1 - \hat{P}(y \mid X_{n+1}) \le \hat{q} \right\} = \left\{ y \in \mathcal{Y} \;\middle|\; \hat{P}(y \mid X_{n+1}) \ge 1 - \hat{q} \right\}$$

By the conformal coverage theorem, the true label $Y_{n+1}$ lies inside $C(X_{n+1})$ with probability at least $1 - \alpha$:

$$P\big(Y_{n+1} \in C(X_{n+1})\big) \ge 1 - \alpha$$

!!! note "Uncalibrated Fallback (Adaptive Prediction Sets / APS)"
    If no calibrated quantile $\hat{q}$ has been fitted yet for the requested task or language (`get_q_hat(...) is None`), `predict_set()` falls back to greedy cumulative probability mass accumulation until cumulative probability reaches $1 - \alpha$. If rounding under a strict threshold would leave $C(X)$ empty, `predict_set()` retains the top-1 argmax label so a valid probability distribution never produces an empty set.

---

## Mondrian Calibration: Stratifying by Task and Language

Score distributions vary significantly across pipeline stages and languages:

- A 3-way entity merge check (`p3b_merge`) behaves differently from a 4-way argument relation classifier (`p4_arc`) or a 5-point modal strength rating (`modality`).
- Historical German texts (`de`) exhibit higher lexical variance and lower raw model confidence than contemporary English analytic papers (`en`).

### Stratified Quantiles ($\hat{q}_{t, \ell}$)

Episteme implements **Mondrian Split Conformal Prediction** (Vovk et al., 2005) by partitioning calibration scores into strata defined by `(task_id, language)`:

- **Tasks (`task_id`)**: `p1_relevance`, `p2_linking`, `p3_rerank`, `p3b_merge`, `p4_acc`, `p4_arc`, `p5_fusion`, `modality`
- **Languages (`language`)**: `de`, `en`

### Hierarchical Lookup Order (`get_q_hat`)

`ConformalCalibrator.get_q_hat(task_id, language)` resolves the cutoff from most specific to most general:

1. **Exact `(task_id, language)`** — e.g., `("p3b_merge", "de")`
2. **Task-only `(task_id, None)`** — e.g., `("p3b_merge", None)`
3. **Language-only `(None, language)`** — e.g., `(None, "de")`
4. **Global `self.q_hat`** — or `None` (triggering the APS cumulative mass fallback)

### Reproducibility & Manifest Lineage

`ConformalCalibrator` implements [`Fingerprintable`](../reference/contracts.md) (`episteme_contracts.fingerprint.Fingerprintable`). Its `fingerprint()` method exports the full calibration state—including `alpha`, every stratum's `q_hat`, calibration sample count `n_cal`, and `dataset_sha256`—into `RunManifest.method_fingerprints`. Whenever calibration quantiles change, `ManifestTracker.choose_reuse_source()` (`episteme_pipeline/runtime/manifest_tracker.py`) detects the fingerprint change and invalidates stale downstream stages (see [Invalidation and Resume](invalidation_and_resume.md)).

---

## Runtime Triage & Stateless Stochastic Auditing

At runtime, `ConformalCalibrator` and [`ObservableDecisionEngine`](../reference/decision.md) (`episteme_pipeline/decision/observable.py`) combine prediction set size with deterministic auditing:

```mermaid
flowchart TD
    A["Candidate Decision Input X"] --> B["System 1 DecisionEngine Scoring"]
    B --> C["ConformalCalibrator.predict_set(score, task_id, language)"]
    C --> D{"Prediction Set Size |C(X)|"}
    D -->|"|C(X)| = 1"| E{"Stateless PRF Audit?<br/>u(X) < p_audit"}
    D -->|"|C(X)| > 1"| F["Ambiguous Prediction Set<br/>Abort Merge / Flag Active Learning / Escalate"]
    E -->|"No"| G["Fast-Exit: Commit System 1 Decision"]
    E -->|"Yes"| H["Escalate / Tag audited=True for Calibration Drift Monitoring"]
```

### Triage Outcomes

1. **Unambiguous Singleton ($|C(X)| = 1$) $\implies$ `fast_exit`**:
   `ConformalCalibrator.triage()` returns `"fast_exit"` when `len(prediction_set) == 1`, allowing System 1 to commit without invoking a generative LLM.
2. **Multi-Label Ambiguity ($|C(X)| > 1$) $\implies$ `escalate_to_system2` / `active_learning`**:
   Multiple labels exceed $1 - \hat{q}$. The cascade refuses to blindly merge or fuse nodes and routes the item to System 2 or active learning (`TriageDecision` in `episteme_pipeline/decision/cascade.py`).

### Counter-Free Stateless Stochastic Auditing (`_should_audit`)

Even when System 1 is confident, `ObservableDecisionEngine._should_audit()` samples a small fraction (`stochastic_audit_rate`, default $p_{\text{audit}} = 0.02$) and marks telemetry events with `audited=True`. Rather than using mutable counters or unseeded `random.random()`, it computes a stateless **HMAC-SHA256 Pseudo-Random Function (PRF)** keyed by `seed` over `(task_namespace, state_hash)`:

$$u(X) = \frac{\text{int}\big(\text{HMAC}_{\text{SHA256}}(\text{key}=\text{seed},\; \text{msg}=\text{task}_{\text{namespace}} \mathbin{\Vert} \text{state\_hash})[:16],\; 16\big)}{2^{64}} \in [0, 1)$$

$$\text{Audit}(X) = \mathbb{I}\big[u(X) < p_{\text{audit}}\big]$$

---

## Concrete Pipeline Integration Points

### Stage 4: Borderline Entity Pair Verification (`entity_consolidation`)

In `Phase3bLatentConsolidationRunner` (`episteme_pipeline/phases/phase3b_consolidation/__init__.py`), entity pairs with cosine similarity in the borderline band $[0.75, 0.88)$ are passed to `BorderlinePairVerifier.verify()` (`clustering.py`):

- **Candidate Options**: `["IDENTICAL_MERGE", "HIERARCHICAL_SUBSUMPTION", "DISTINCT_SEPARATE"]`
- **Mondrian Stratum**: `task_id="p3b_merge"`, `language=language or self.language`
- **Decision Rule**: A borderline pair is approved as a candidate merge edge (`action_taken="merge_approved"`) iff:
  1. $C(X) = \{\text{"IDENTICAL\_MERGE"}\}$, **or**
  2. The top-1 choice is `"IDENTICAL_MERGE"`, $|C(X)| \le 1$, and calibrated empirical accuracy meets `confidence_threshold` (default $0.80$). Otherwise the pair is rejected (`action_taken="merge_aborted"`) and stamped with `-1.0` before `clique_constrained_components` runs.

### Stage 7: Cross-Document Theory Cluster Verification (`cross_doc_fusion`)

In `Phase5ArgumentWebRunner` (`episteme_pipeline/phases/phase5_fusion/argument_web.py`), cross-document candidate clusters are verified by `InterDocumentClusterVerifier.verify()` (`argument_clustering.py`):

- **Candidate Options**: `["EQUIVALENT_FUSION", "COMPETING_THEORIES", "DISTINCT_APPLICATIONS"]`
- **Mondrian Stratum**: `task_id="p5_fusion"`, `language=language or self.language`
- **Decision Rule & Telemetry**:
  - **Confirmed (`is_confirmed=True`)**: By default (`require_singleton_prediction_set=True`), $C(X) = \{\text{"EQUIVALENT\_FUSION"}\}$ ($|C(X)| = 1$) **and** `empirical_accuracy >= confidence_threshold` (default $0.85$).
  - **Gating Event (`DecisionGatingTriggered`)**: Emits `action_taken="active_learning"` when $|C(X)| > 1$, `"fast_exit"` when confirmed, or `"rejected"` otherwise.

### Inter-Stage Monitoring (`ConformalCalibrationGate`)

`ConformalCalibrationGate` (`episteme_pipeline/runtime/quality_gates.py`) attaches to `entity_discovery`, `global_relations`, `entity_consolidation`, `argument_mining`, and `cross_doc_fusion` to monitor empirical empty-set ($|C(X)| = 0$) and ambiguous-set ($|C(X)| > 1$) rates across each stage.

---

## Compositional Conformal Risk Control & Global Epistemic Risk Budget ($\alpha_{\text{global}}$)

If each of $M$ sequential stages commits decisions independently at error rate $\alpha = 0.05$, the cumulative family-wise error rate degrades as $1 - (1 - \alpha)^M$. Episteme therefore enforces a **Global Epistemic Risk Budget ($\alpha_{\text{global}}$)** managed by [`DecisionEngineConfig`](../reference/config.md) and `ConformalCalibrator.allocate_risk_budget()`:

$$\alpha_m = \alpha_{\text{global}} \cdot \frac{w_m}{\sum_{k=1}^M w_k}, \qquad \sum_{m=1}^M \alpha_m \le \alpha_{\text{global}}$$

By the union bound (Bonferroni inequality / Conformal Risk Control, Angelopoulos et al., 2022), the sequence-level probability that *any* decision gate errs is strictly bounded by $\alpha_{\text{global}}$:

$$P\left(\bigcup_{m=1}^M \mathcal{E}_m\right) \le \sum_{m=1}^M P(\mathcal{E}_m) \le \sum_{m=1}^M \alpha_m \le \alpha_{\text{global}}$$

- **Irreversible Structural Gates** (e.g., Stage 4 `entity_consolidation`) receive tight risk weights ($w_{\text{p3b}} = 0.10 \implies \alpha_{\text{p3b}} = 0.005$ at $\alpha_{\text{global}} = 0.05$).
- **Reversible Soft Gates** (e.g., Stage 6 `argument_mining`) tolerate slightly larger allocations ($w_{\text{p4}} = 0.25 \implies \alpha_{\text{p4}} = 0.0125$).
- At composition time, `PipelineFactory` invokes `config.sync_allocated_risk_budgets()` to propagate per-stage $\alpha_m$ budgets into each stage's configuration model.

---

## References

- Angelopoulos, A. N., & Bates, S. (2021). *A Gentle Introduction to Conformal Prediction and Distribution-Free Uncertainty Quantification*. arXiv:2107.07511.
- Angelopoulos, A. N., Bates, S., Candès, E. J., Jordan, M. I., & Wainwright, M. J. (2022). *Learn then test: Calibrating predictive algorithms to achieve risk control*.
- Bansal, N., Blum, A., & Chawla, S. (2004). *Correlation clustering*. Machine Learning, 56(1), 89-113.
- Vovk, V., Gammerman, A., & Shafer, G. (2005). *Algorithmic Learning in a Random World*. Springer.
- [ADR-0005: Two-Pass Fusion Strategy](../adr/0005-two-pass-fusion-strategy.md) | [ADR-0018: Core Decision Engine Architecture](../adr/0018-decision-engine-architecture-and-contracts.md)
