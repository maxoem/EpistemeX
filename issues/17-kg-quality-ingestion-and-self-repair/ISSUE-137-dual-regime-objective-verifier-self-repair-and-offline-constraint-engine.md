# [ISSUE-137] Dual-Regime Objective-Verifier Self-Repair, Offline Constraint Engine & Two-Phase Refutation Loop

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-137` |
| **Domain / Category** | `17-KG Quality, Ingestion & Self-Repair` — Objective Verification, Consistency & Hermeneutic Refinement |
| **Target Package(s)** | `packages/episteme-pipeline/` (`graph/validation.py`, `runtime/quality_gates.py`, `refinement/`), `packages/episteme-contracts/`, `README.md`, `docs/architecture/overview.md` |
| **Priority** | **Critical** (Core Architectural Thesis + Prevents Post-Hoc Rationalization of Extraction Errors) |
| **Status** | `Open` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Governing Suite** | [Suite 17 Index](index.md) |

---

## 1. Core Architectural Thesis & Codebase Findings

### 1.1 Central Principle: LLM Self-Repair Requires an Objective Verifier (*Prove2Me* / *LLM-Modulo*)
Empirical evidence across neuro-symbolic systems (e.g., *Prove2Me*; Wu et al., 2026 §5.2.3) shows that LLMs *can* recover and repair structured representations—**but only when guided by an objective, non-generative verifier**. Without an objective oracle, iterative LLM "self-correction" degenerates into plausible post-hoc rationalization.

Episteme realizes this via a **Dual-Regime Objective Verifier** across domains:
1. **Strict Deductive Kernel (`episteme-formal`, Suite 12):** Lean 4 / SMT verification (`Pantograph`, `leanprover/comparator`) for mathematical, analytical, and formalizable theories.
2. **Structural & Grounding Graph Oracle (`episteme-pipeline` + `epistemetrics`):** Deterministic graph-structural, logical-disjointness, $Z_1$ empirical-base reachability, `TextAnchor` verbatim/entailment grounding, `NGD` unit/numerical checks, and D-QBAF consistency checks for qualitative, empirical, and philosophical theories where formal theorem provers do not apply.

### 1.2 Three Concrete Defects in Current Code
1. **Neo4j-Only `GraphValidator` Bypassed in Default Offline Execution:** [`graph/validation.py`](../../packages/episteme-pipeline/src/episteme_pipeline/graph/validation.py) implements direct/transitive disjointness and type-constraint checks strictly as live Neo4j Cypher queries—meaning Episteme's default offline artifact execution ([`overview.md`](../../docs/architecture/overview.md#L181-L186)) runs **zero** structural consistency rule checks.
2. **"Premise Fabrication" Risk in `ClosedLoopRefinementStage`:** [`hermeneutic_refinement.md`](../../docs/workflow/post_processing/hermeneutic_refinement.md#L79-L135) handles completion (`ENTHYMEME_GAP`, `UNGROUNDED_AXIOM`) and polysemy (`POLYSEMY_COLLISION`), but lacks an upstream false-assertion / refutation gate. If Stage 6 hallucinates an unsupported `TheoryAtom`, `EnthymemeGapSubDetector` treats its lack of incoming support as an enthymeme gap and dispatches `LLMTheoryGuidedPremiseRecoverer` to *invent supporting premises* for a bad extraction (Xue & Zou, 2023 §3.3, §7.1.2).
3. **Field-Level Architectural Framing Missing in Top-Level Docs:** `README.md` and `docs/architecture/overview.md` do not yet summarize how Episteme's mechanisms directly address the core neuro-symbolic and KG-quality problems (*Representation Gap*, *Synergy Bottleneck*, *Paradigm Conflict*, *Polysemy vs. Disagreement*, and *Objective-Verifier Self-Repair*).

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Offline Graph-Pattern & Negative-Rule Constraint Engine (`GraphPatternConstraintGate`)
- Replace Neo4j-coupled [`validation.py`](../../packages/episteme-pipeline/src/episteme_pipeline/graph/validation.py) with an offline, `SchemaConfig`-driven constraint engine operating directly over `EpistemicStateView` (usable both as an `EpistemicQualityGate` in `runtime/quality_gates.py` and inside post-forward refinement):
  - **Direct & Transitive Polarity Disjointness** (`RuDiK`-style negative rules; Ortona et al., 2018; Xue & Zou, 2023 §5.2).
  - **Specialization Poset DAG Acyclicity** (detecting and isolating causal/specialization cycles; Liang et al., 2017).
  - **Obligatory Structuralist Attributes & Type Invariants** (Kontokostas et al., 2014 `DQTP`; Lajus & Suchanek, 2018).
  - **Source-Anchor Grounding Check** verifying `TextAnchor` span presence in `L1Chunk.text`.

### 2.2 Two-Phase "Verify / Refute-Before-Recover" Post-Forward Loop & Differentiated Write-Back
Upgrade `ClosedLoopRefinementStage` (Wu et al., 2026 §5.2.3) so every candidate deficit passes an Objective Grounding & Refutation Gate **before** any premise-recovery generation, enforcing three strictly differentiated write-back semantics:
1. **Extraction Error (`TextAnchor` / source-entailment fails):** Emit a `RefinementDelta` overlay with `is_retired = True` (preserving pass-0 audit history in `ArtifactCollection.history`), aborting premise invention.
2. **Genuine Theoretical Contradiction / Refutation (author *did* assert claim $a$, refuted by Lean 4, negative graph rules, or counter-evidence):** **Never delete $a$.** Preserve $a$ in the dialectical graph, write back the refuting `ATTACKS` / `UNDERCUTS` edge and/or `VerificationVerdictArtifact(status="refuted")` sidecar, and re-run local `D-QBAF` equilibrium so $\tau^*(a)$ drops organically.
3. **Grounded & Consistent Implicit Gap:** Proceed to `LLMTheoryGuidedPremiseRecoverer` / `TheoryGuidedAxiomGrounder`, validating generated recovery deltas against the Objective Verifier before committing.

### 2.3 Top-Level Documentation Mandate (`README.md` & `docs/architecture/overview.md`)
- Highlight **Dual-Regime Objective-Verifier Self-Repair** (formal Lean 4 + structural/grounding graph oracle) as a central architectural pillar in `README.md` and `docs/architecture/overview.md`.
- Add a concise **"How Episteme Resolves Core Field Challenges"** summary table mapping:
  - *Representation Gap* (L1–L3 stratified contracts + formatters + soft constrained decoding),
  - *Synergy Bottleneck* (calibrated 3-tier System 1 / System 1.5 / deterministic System 2 + closed-loop post-forward refinement),
  - *Paradigm Conflict* (non-destructive bipolar argumentation, `IntensionalMode`, `D-QBAF`, factored credibility priors),
  - *Polysemy vs. Disagreement* (Referential Topic `L2Entity` + `EntityConception` stratification + conformal split gating),
  - *Objective-Verifier Self-Repair* (Lean 4 kernel + offline structural/grounding graph oracle).

---

## 3. References

- Kontokostas, D., et al. (2014). Test-Driven Evaluation of Linked Data Quality (*RDFUnit* / DQTP). *WWW*, 747–758.
- Liang, J., Xiao, Y., Zhang, Y., Hwang, S.-W., & Wang, H. (2017). Graph-Based Wrong IsA Relation Detection in a Large-Scale Lexical Taxonomy. *AAAI*, 1178–1184.
- Ortona, S., Meduri, V. V., & Papotti, P. (2018). Robust Discovery of Positive and Negative Rules in Knowledge Bases (*RuDiK*). *IEEE ICDE*, 1168–1179.
- Wu, J., Zhao, Y., Liao, Z., & Liu, M. (2026). A Survey on Knowledge Graph-Augmented Large Language Model Reasoning. *Knowledge and Information Systems*, 68:261 (§5.2.3).
- Xue, B., & Zou, L. (2023). Knowledge Graph Quality Management: A Comprehensive Survey. *IEEE Transactions on Knowledge and Data Engineering*, 35(5), 4969–4988 (§3.3, §5.2–5.4, §7.1.2).

---

## 4. Acceptance Criteria

- [ ] `GraphPatternConstraintGate` executes 100% offline over `EpistemicStateView` (zero Neo4j dependency), enforcing direct/transitive polarity disjointness, poset acyclicity, and `TextAnchor` grounding.
- [ ] `ClosedLoopRefinementStage` runs the Objective Grounding & Refutation Gate *before* `LLMTheoryGuidedPremiseRecoverer`: ungrounded claims receive `is_retired=True` overlays, while genuine authorial contradictions retain the claim and add `ATTACKS`/`VerificationVerdict` updates for D-QBAF re-convergence.
- [ ] `README.md` and `docs/architecture/overview.md` document Dual-Regime Objective-Verifier Self-Repair and the "How Episteme Resolves Core Field Challenges" summary, passing `rtk uv run zensical build --strict`.
