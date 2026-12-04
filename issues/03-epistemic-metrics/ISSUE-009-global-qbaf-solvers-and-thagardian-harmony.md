# [ISSUE-009] Global QBAF Gradual Semantics Solvers & Thagardian Harmony (ECHO)

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-009` |
| **Component(s)** | `packages/epistemetrics` (`graph/algorithms/`), `packages/episteme-studio` |
| **Roadmap Horizon** | **Horizon 2** (Scalability, Benchmarking & Dialectical Modeling) |
| **Priority** | High |
| **Status** | Open |
| **Source Ref** | [requirements_glp_project.md §3.3](../shared/requirements_glp_project.md#L151-L162), [ADR 0011](../../docs/adr/0011-declarative-graph-metrics-and-qbaf-semantics.md), [docs/roadmap.md Horizon 2](../../docs/roadmap.md#L160-L175), [Suite 11 Audit](../11-epistemetrics-formal-concept/index.md), [`ISSUE-138`](../17-kg-quality-ingestion-and-self-repair/ISSUE-138-mdl-compression-virtue-implementation-and-anomaly-post-processing.md), [`ISSUE-144`](../20-computational-argumentation-and-dialogue/ISSUE-144-discrete-dung-extension-solvers-and-conflict-free-projections.md) |

> [!WARNING]
> **Mathematical & Architectural Supersession Notice ([Suite 11 Audit](../11-epistemetrics-formal-concept/index.md#L102-L108)):**
> The unclipped ECHO update equation (`a_i(t+1) = a_i(t)(1 - θ) + net_i(max - a_i(t))`) and `H = ∑ w_ij a_i a_j` written in §2 below are **mathematically defective** (`NA-01` decays every DAG node to `0.0`; `NA-03` diverges when `|net_i| > 2 - θ`; `SC-01` awards `+1.0` maximal harmony to completely falsified theories). Corrected `[0, 1]` D-QBAF semantics (`qbaf.py`) and Thagard coherence fixes are governed by [`ISSUE-091`](../11-epistemetrics-formal-concept/epistemic_coherence/ISSUE-091-NODE-ACTIVATION.md), [`ISSUE-093`](../11-epistemetrics-formal-concept/epistemic_coherence/ISSUE-093-SYSTEM-COHERENCE.md), and [`ISSUE-138`](../17-kg-quality-ingestion-and-self-repair/ISSUE-138-mdl-compression-virtue-implementation-and-anomaly-post-processing.md), while discrete conflict-free extension enumeration is tracked in [`ISSUE-144`](../20-computational-argumentation-and-dialogue/ISSUE-144-discrete-dung-extension-solvers-and-conflict-free-projections.md).

---

## 1. Problem Statement & Motivation
Under [ADR 0011](../../docs/adr/0011-declarative-graph-metrics-and-qbaf-semantics.md), Episteme Studio supports *local* gradual strength semantics (`compute_local_gradual_strength`) over bounded neighborhoods upstream of a single focus node.

However, full dialectical theory evaluation requires global network solvers:
1. **Global Gradual Argumentation Semantics (QBAF)**: Iterative global convergence over arbitrary directed, cyclic graphs $Q = \langle A, R^-, R^+, w \rangle$. Requires implementing Eulerian semantics, quadratic energy models, and categorization models to compute equilibrium justification degrees $\tau(a)$ for all arguments simultaneously.
2. **Thagardian Coherence (ECHO Solver)**: Paul Thagard's Explanatory Coherence Model computes system harmony $H$ via connectionist constraint relaxation over positive (`COHERES_WITH`, `EXPLAINS`) and negative (`INCOHERENT_WITH`, `CONTRADICTS`) constraints, settling node activations $a_i \in [-1, 1]$.

---

## 2. Functional Requirements
1. **Epistemetrics Solvers**:
   - `qbaf_gradual.py`:
     - Implement DF-QuAD and Euler-based gradual semantics with user-configurable damping ($\alpha$) and belief decay ($\theta$).
     - Guarantee convergence on cyclic networks using Banach fixed-point contraction mappings.
   - `thagard_echo.py`:
     - Implement Thagardian network relaxation updating activations $a_i(t+1) = a_i(t)(1 - \theta) + \text{net}_i( \max - a_i(t) )$.
     - Compute global System Harmony $H = \sum_{i, j} w_{ij} a_i a_j$.
2. **Studio Integration & Visualization**:
   - Add `qbaf_global` and `thagard_harmony` descriptors to [`metric_service.py`](../../packages/episteme-studio/src/episteme_studio/services/metric_service.py).
   - In Episteme Studio, display settled node activations with multi-channel color gradients (blue for belief, red for disbelief) and visualize mutual coherence loops on the canvas.
   - Expose discrete conflict-free Dung extension views ([`ISSUE-144`](../20-computational-argumentation-and-dialogue/ISSUE-144-discrete-dung-extension-solvers-and-conflict-free-projections.md)) alongside continuous `D-QBAF` equilibria.

---

## 3. Acceptance Criteria
- [ ] Global QBAF solver converges deterministically on benchmark cyclic argumentation topologies.
- [ ] Thagard ECHO solver calculates System Harmony $H$ and outputs stable activation vectors.
- [ ] Users can trigger global QBAF and ECHO from the Studio Metrics Drawer and inspect edge contribution flows.
- [ ] Unit tests in `packages/epistemetrics/tests/` verify mathematical convergence bounds.

---

## 4. Key Target Files
- `packages/epistemetrics/src/epistemetrics/epistemic/`
- [`packages/episteme-studio/src/episteme_studio/services/metric_service.py`](../../packages/episteme-studio/src/episteme_studio/services/metric_service.py)
- [`packages/episteme-studio/frontend/src/panels/MetricsDrawer.tsx`](../../packages/episteme-studio/frontend/src/panels/MetricsDrawer.tsx)
