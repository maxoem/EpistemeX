# [ISSUE-016] Neutral Contradiction Management Workspace (3-State Belief Indicator)

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-016` |
| **Component(s)** | `packages/episteme-studio` (`frontend/src/panels/`), `packages/episteme-pipeline` |
| **Roadmap Horizon** | **Horizon 3** (Epistemic Frontiers & Scientific Research) |
| **Priority** | Medium |
| **Status** | Planned / Research |
| **Source Ref** | [requirements_glp_project.md §6.3](../shared/requirements_glp_project.md#L287-L293), [`ISSUE-137`](../17-kg-quality-ingestion-and-self-repair/ISSUE-137-dual-regime-objective-verifier-self-repair-and-offline-constraint-engine.md), [`ISSUE-144`](../20-computational-argumentation-and-dialogue/ISSUE-144-discrete-dung-extension-solvers-and-conflict-free-projections.md) |

---

## 1. Problem Statement & Motivation
In standard knowledge graphs, contradictions are treated as database errors to be resolved or purged. However, in scientific and philosophical literature, competing paradigms legitimately contradict one another without objective consensus. 

Per the philosophical doctrine of **Epistemic Contextualism**, the system must never forcibly merge or auto-resolve conflicting theoretical paradigms. Instead, the platform requires a **Neutral Contradiction Management Workspace**:
1. Managing `WIDERSPRICHT` / `ATTACKS` relationships neutrally as framework-relative assertions.
2. Formalizing an explicit 3-state belief indicator:
   $$\vec{b} = \langle \text{Belief}, \text{Disbelief}, \text{Uncertainty} \rangle$$
   ensuring that conflicting claims remain mutually observable without synthetic homogenization.

---

## 2. Functional Requirements
1. **3-State Epistemic Valuation (Derived Read Projection Over Unified `D-QBAF` + `ExtensionPartition`):**
   - Never introduce a disconnected fourth uncertainty store: compute $\langle B, D, U \rangle$ (`Belief + Disbelief + Uncertainty = 1.0`) deterministically as a UI/workspace projection from `D-QBAF` `(τ*, E_total, controversy_volatility)` and discrete `ExtensionPartition` membership ([`ISSUE-144`](../20-computational-argumentation-and-dialogue/ISSUE-144-discrete-dung-extension-solvers-and-conflict-free-projections.md))—e.g., grounded-accepted = high $B$, refuted = high $D$, symmetric preferred split / low $E_{\text{total}}$ = high $U$.
   - Tag conflicting claims with perspective/paradigm context anchors (`attributed_to`, `theory_scope`).
2. **Contradiction & `DialecticalTension` Workspace Panel**:
   - Provide a specialized view in Episteme Studio isolating conflicting subgraphs connected by `ATTACKS`, `UNDERCUTS`, `CONTRADICTS`, and `DialecticalTension` / `ControversyLocus` signals emitted by [`ISSUE-137`](../17-kg-quality-ingestion-and-self-repair/ISSUE-137-dual-regime-objective-verifier-self-repair-and-offline-constraint-engine.md).
   - Display a side-by-side claim ledger comparing the empirical grounding ($Z_1$), citation evidence, and internal coherence of each preferred extension neutrally.
3. **Dynamic Admissibility Valuation ($\kappa$)**:
   - Integrate structural correspondence scores into downstream evaluation metrics for external paradigm compatibility.

---

## 3. Acceptance Criteria
- [ ] Contradictory claims are displayed in a dedicated Contradiction Workspace without forced resolution.
- [ ] Nodes display 3-state belief distributions $\langle B, D, U \rangle$ rather than simple binary truth values.
- [ ] Paradigm boundaries are visually preserved across conflicting claim pairs.

---

## 4. Key Target Files
- [`packages/episteme-studio/frontend/src/panels/`](../../packages/episteme-studio/frontend/src/panels/)
- `packages/episteme-pipeline/src/episteme_pipeline/post_processing/`
