# [ISSUE-138] MDL Compression, Schurz Unification & Thagard Coherence Implementation + Anomaly Post-Processing

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-138` |
| **Domain / Category** | `17-KG Quality, Ingestion & Self-Repair` — Reference-Free Epistemic Metrics & Structural Anomaly Detection |
| **Target Package(s)** | `packages/epistemetrics/` (`src/epistemetrics/epistemic/`), `packages/episteme-pipeline/` (`refinement/` or `post_processing/`) |
| **Priority** | **High** (Unblocks `ISSUE-129` `ReferenceFreeVirtueEvaluator` & Adds Zero-LLM MDL Anomaly Signals) |
| **Status** | `Open` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Prerequisites** | Formal mathematical fixes specified in [`ISSUE-081`](../11-epistemetrics-formal-concept/metatheoretical/ISSUE-081-UNIFICATION.md), [`ISSUE-089`](../11-epistemetrics-formal-concept/epistemic_coherence/ISSUE-089-CONSISTENCY.md), [`ISSUE-090`](../11-epistemetrics-formal-concept/epistemic_coherence/ISSUE-090-ELEGANCE-AND-ECONOMY.md); live-code Suite 11 blockers (`MC-01`, `TN-01`/`TN-03`, `DI-02`, `Cross-P2-02` in [Suite 11 Index](../11-epistemetrics-formal-concept/index.md)) |
| **Governing Suite** | [Suite 17 Index](index.md) |

---

## 1. Codebase & Literature Findings

1. **Missing Implementations in `packages/epistemetrics/src/epistemetrics/`:**
   - Auditing all 28 source files in `packages/epistemetrics/src/epistemetrics/` revealed that although `packages/epistemetrics/README.md` and `ARCHITECTURE_DECISIONS.md` describe Schurzian unification (`philosophy.py`) and Thagardian coherence (`coherence.py`), **neither module is implemented in `src/epistemetrics/`**. Currently `src/epistemetrics/epistemic/` contains only `qbaf.py`, `model_evaluation.py`, `poset_evaluation.py`, `reduction_evaluation.py`, and `dynamics.py`.
   - This directly blocks [`ISSUE-129`](../15-scientific-evaluation-and-benchmarking/resolved/ISSUE-129-domain-evaluators-kg-argumentation-theorynet-and-calibration.md#L52)'s `ReferenceFreeVirtueEvaluator` from computing Schurzian unification, MDL parsimony, and Thagardian coherence.
2. **MDL Summarization for KG Anomaly & Missing-Link Discovery (`KGist`, Xue & Zou, 2023 §5.4):**
   - Belth et al. (2020, `KGist`) demonstrate that Minimum Description Length (MDL) motif compression naturally unifies **parsimony evaluation** with **problem discovery**: edges that cannot be compressed by recurring structural motifs carry high residual bit-cost ("surprise"), flagging likely extraction errors or missing motif links without LLM calls.

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Implement Corrected Virtue Metrics in `packages/epistemetrics/src/epistemetrics/epistemic/`
- **Two-Part MDL Compression Ratio (`CR_MDL`):** Implement the closed-form MDL formulation resolving [`ISSUE-090`](../11-epistemetrics-formal-concept/epistemic_coherence/ISSUE-090-ELEGANCE-AND-ECONOMY.md) (weighted by irreducible content elements $c(a) = |Ce(a)|$, normalized against null encoding $|B|$, separating intra-core deductive edges $R_{\text{core}}$ from empirical mapping edges $R_{\text{map}}$).
- **Schurzian Axiomatic Unification (`U_ax` / `U_weighted`):** Implement the corrected unification score resolving [`ISSUE-081`](../11-epistemetrics-formal-concept/metatheoretical/ISSUE-081-UNIFICATION.md) (correct edge orientation, quotienting over canonical equivalence classes, excluding internal intermediate lemma bloat and refuted predictions, weighting by cluster diversity).
- **Thagardian Explanatory Coherence & Logical Consistency:** Implement `consistency_logical(T)` per [`ISSUE-089`](../11-epistemetrics-formal-concept/epistemic_coherence/ISSUE-089-CONSISTENCY.md) alongside Thagard ECHO coherence energy (`ISSUE-093`).

### 2.2 Per-Edge / Per-Node MDL Surprise Signal for Post-Processing
- Expose deterministic per-edge and per-node residual bit-cost diagnostics (`mdl_residual_cost`) from `epistemetrics` (pure NetworkX/NumPy, leaf-isolated).
- Wire optional MDL anomaly surfacing into `episteme-pipeline` post-processing / `ClosedLoopRefinementStage` (`ISSUE-137`) to flag anomalous high-surprise edges and missing motif completions for inspection or verification without LLM overhead.

### 2.3 Upstream Live-Code Suite 11 Blocker Checklist (Required Before `ISSUE-129` Virtue/Dynamics Scoring)
Resolving only `ISSUE-081`, `089`, and `090` leaves active bugs in live `epistemetrics` / `episteme-pipeline` code that directly distort downstream refinement and `ISSUE-129` (`ReferenceFreeVirtueEvaluator` / `DiachronicDynamicsEvaluator`):
- **`MC-01` ([`ISSUE-103`](../11-epistemetrics-formal-concept/structural_topology/ISSUE-103-MODULARITY-CLUSTERING.md)):** Signed polarity handling for Louvain/Leiden community detection (`hermeneutic_refinement.md#L66`) so mutual `ATTACKS` opponents are not merged into one theoretical community.
- **`TN-01` & `TN-03` ([`ISSUE-094`](../11-epistemetrics-formal-concept/epistemic_coherence/ISSUE-094-TENABILITY.md)):** Fix vacuous `Tenability = 1.0` on missing parameters/lawless theories and cross-dimensional `zip()` parameter subtraction in `TenabilitySolver` (`solvers.py`).
- **`DI-02` ([`ISSUE-083`](../11-epistemetrics-formal-concept/theory_dynamics/ISSUE-083-DEGENERATION-INDEX.md)):** Fix inverted Lakatosian degeneration index and fabricated `anom_resolved = max(1, ...)` clamping in `epistemetrics/epistemic/dynamics.py`.
- **`Cross-P2-02` ([`ISSUE-095`](../11-epistemetrics-formal-concept/ISSUE-095-EPISTEMIC-COHERENCE-CROSS-CUTTING.md)):** Reconcile `:EXPLAINS` ($A \to B$) vs. upward evidential support orientation in `qbaf.py` so hypotheses receive corroboration from explained observations.

---

## 3. References

- Belth, C., Zheng, X., Vreeken, J., & Koutra, D. (2020). What is Normal, What is Strange, and What is Missing in a Knowledge Graph: Unified Characterization via Inductive Summarization (*KGist*). *The Web Conference (WWW)*, 1115–1126.
- Grünwald, P. (2005). Introducing the Minimum Description Length Principle. *Advances in Minimum Description Length*. MIT Press.
- Schurz, G. (2014). *Philosophy of Science: A Unified Approach*. Routledge.
- Thagard, P. (1989). Explanatory Coherence. *Behavioral and Brain Sciences*, 12(3), 435–467.
- Xue, B., & Zou, L. (2023). Knowledge Graph Quality Management: A Comprehensive Survey. *IEEE Transactions on Knowledge and Data Engineering*, 35(5), 4969–4988 (§5.4).

---

## 4. Acceptance Criteria

- [ ] `packages/epistemetrics/src/epistemetrics/epistemic/` implements tested, mathematically bounded MDL Compression Ratio (`CR_MDL`), Schurzian Unification (`U_weighted`), Logical Consistency, and Thagardian Coherence, maintaining strict leaf-package isolation (`test_package_boundaries.py`).
- [ ] `ISSUE-129`'s `ReferenceFreeVirtueEvaluator` consumes these functions directly with zero `NotImplementedError` or stub fallbacks.
- [ ] MDL residual bit-cost reliably assigns higher surprise scores to injected out-of-pattern noisy edges than to recurring motif-consistent edges on synthetic `TheoryGraph` fixtures.
- [ ] Live-code Suite 11 blockers (`MC-01`, `TN-01`/`TN-03`, `DI-02`, `Cross-P2-02`) are resolved and regression-tested before `ISSUE-129` consumes `epistemetrics` evaluators.
