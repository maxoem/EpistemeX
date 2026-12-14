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

### 1.2 Four Concrete Defects in Current Code & Documentation
1. **Neo4j-Only `GraphValidator` Bypassed in Default Offline Execution & Legacy Schema Drift:** [`graph/validation.py`](../../packages/episteme-pipeline/src/episteme_pipeline/graph/validation.py#L16-L25) implements direct/transitive disjointness and type-constraint checks strictly as live Neo4j Cypher queries—meaning Episteme's default offline artifact execution ([`overview.md`](../../docs/architecture/overview.md#L181-L186)) runs **zero** structural consistency rule checks—and hardcodes unregistered German/legacy edge labels (`BESTAETIGT`, `WIDERSPRICHT`, `Z1_SUPPORTS`), violating the single-source schema invariant (`AGENTS.md` §2). Moreover, un-scoped transitive disjointness (`check_transitive_disjointness`) falsely treats cross-perspective scientific disagreements and `suppositional` *reductio* proofs as data-quality errors, while ignoring intra-node/edge property-graph attribute conflicts (Kropshofer & Wöß, 2026 §7.5).
2. **"Premise Fabrication" & Circular LLM Validation Risk in `ClosedLoopRefinementStage`:** [`hermeneutic_refinement.md`](../../docs/workflow/post_processing/hermeneutic_refinement.md#L79-L135) handles completion (`ENTHYMEME_GAP`, `UNGROUNDED_AXIOM`) and polysemy (`POLYSEMY_COLLISION`), but lacks an upstream false-assertion / refutation gate. If Stage 6 hallucinates an unsupported `TheoryAtom`, `EnthymemeGapSubDetector` treats its lack of incoming support as an enthymeme gap and dispatches `LLMTheoryGuidedPremiseRecoverer` to *invent supporting premises* for a bad extraction (Xue & Zou, 2023 §3.3, §7.1.2). Using the *same* LLM family to self-check its own quote entailment also introduces a circular quality dependency (Marchesin et al., 2025; Kropshofer & Wöß, 2026 §7.1.3).
3. **Field-Level Architectural Framing Missing in Top-Level Docs:** `README.md` and `docs/architecture/overview.md` do not yet summarize how Episteme's mechanisms directly address the core neuro-symbolic and KG-quality problems (*Representation Gap*, *Synergy Bottleneck*, *Paradigm Conflict*, *Polysemy vs. Disagreement*, and *Objective-Verifier Self-Repair*).
4. **Legacy Post-Processing Documentation Drift:** [`docs/workflow/post_processing/index.md#L44-L61`](../../docs/workflow/post_processing/index.md#L44-L61) still documents legacy `PhaseRunner[Phase4ArtifactsView]`, direct Neo4j `upsert_argument_components` mutations inside runners, and `a.plausibility`, contradicting `PostForwardStage` and `ProjectionCoordinator` isolation in [`overview.md`](../../docs/architecture/overview.md#L174-L186).

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Offline Graph-Pattern, Property-Graph & Scoped Negative-Rule Constraint Engine (`GraphPatternConstraintGate`)
- Replace Neo4j-coupled [`validation.py`](../../packages/episteme-pipeline/src/episteme_pipeline/graph/validation.py) (removing hardcoded legacy `BESTAETIGT` / `WIDERSPRICHT` / `Z1_SUPPORTS` literals) with an offline, `SchemaConfig`-driven constraint engine operating directly over `EpistemicStateView` (usable both as an `EpistemicQualityGate` in `runtime/quality_gates.py` and inside post-forward refinement):
  - **Stratum-Scoped Direct & Transitive Polarity Disjointness (`RuDiK` + `QSE` Guarded):** Restrict polarity-disjointness error checks strictly to **identical `(perspective, intensional_mode="asserted", conception_id, temporal_bounds)` strata** (Ortona et al., 2018; Xue & Zou, 2023 §5.2). Cross-perspective/cross-theory transitive tensions on target node `C` are **never** treated as data-quality halt/deletion errors; instead they emit non-destructive `DialecticalTension` / `ControversyLocus` signals for Studio/Agent investigation ([`ISSUE-140`](../18-graph-information-extraction-and-querying/ISSUE-140-modular-graph-information-extraction-and-query-requirements.md), [`ISSUE-016`](../06-discovery-and-querying/ISSUE-016-neutral-contradiction-management-workspace.md)). `suppositional` chains are preserved for *reductio* discharge ([`ISSUE-145`](../20-computational-argumentation-and-dialogue/ISSUE-145-typed-argument-schemes-critical-questions-and-suppositional-modus-tollens.md)). Any mined negative rules must satisfy *QSE* `(support, confidence)` thresholds to prevent spurious shapes (Rabbani et al., 2023; Kropshofer & Wöß, 2026 §4.3).
  - **Property-Graph Intra-Node & Intra-Edge Attribute Invariants (Kropshofer & Wöß, 2026 §7.5):** Enforce deterministic property consistency checks:
    - Hume's Fork attribute clash (`epistemic_status == "Analytisch"` paired with empirical `measurements`),
    - Attribution/mode mismatch (`intensional_mode == "asserted"` with foreign `attributed_to`, or `"attributed"` with `attributed_to is None`),
    - Temporal inversion/anachronism (`valid_from_year > valid_until_year`, or `published_year < valid_from_year`),
    - Parallel edges `(u, v)` within the same perspective carrying incompatible `scope_type` or conflicting parameter values.
  - **Specialization Poset DAG Acyclicity** (detecting and isolating causal/specialization cycles; Liang et al., 2017).
  - **Obligatory Structuralist Attributes & Type Invariants** (Kontokostas et al., 2014 `DQTP`; Lajus & Suchanek, 2018).
  - **Source-Anchor Grounding Check** verifying `TextAnchor` span presence in `L1Chunk.text`.

### 2.2 Two-Phase "Verify / Refute-Before-Recover" Post-Forward Loop & Decorrelated Counterfactual Gate
Upgrade `ClosedLoopRefinementStage` (Wu et al., 2026 §5.2.3) so every candidate deficit passes an **Objective Grounding & Refutation Gate** *before* any premise-recovery generation:
- **Anti-Circularity Counterfactual Grounding Check (*KG-OBS* + Decorrelated NLI):** To avoid circular LLM self-validation (Marchesin et al., 2025; Kropshofer & Wöß, 2026 §7.1.3), span-entailment verification must NOT rely solely on the extractor LLM repeating itself. Combine `TextAnchor` slice presence with an orthogonal non-generative NLI / `DecisionEngine` or cross-family verifier running **entity-masked counterfactual endpoint/polarity swaps** (Yuan et al., 2026: `[X] --r--> [Y]` vs. swapped/negated foils `[Y] --r--> [X]` / `[X] --¬r--> [Y]`, requiring differential margin $\ge \gamma$).
- **Three Strictly Differentiated Write-Back Semantics:**
  1. **Extraction Error (`TextAnchor` / counterfactual span-entailment fails):** Emit a `RefinementDelta` overlay with `is_retired = True` (preserving pass-0 audit history in `ArtifactCollection.history`), aborting premise invention.
  2. **Genuine Theoretical Contradiction / Refutation (author *did* assert claim $a$, refuted by Lean 4, negative graph rules, or counter-evidence):** **Never delete $a$.** Preserve $a$ in the verified dialectical graph ($G_{\text{verified}}$), write back the refuting `ATTACKS` / `UNDERCUTS` edge and/or `VerificationVerdictArtifact(status="refuted")` sidecar, and re-run local `D-QBAF` equilibrium + discrete Dung extension projection ([`ISSUE-144`](../20-computational-argumentation-and-dialogue/ISSUE-144-discrete-dung-extension-solvers-and-conflict-free-projections.md)) so $\tau^*(a)$ drops and extensions update organically.
  3. **Grounded & Consistent Implicit Gap:** Proceed to `LLMTheoryGuidedPremiseRecoverer` / `TheoryGuidedAxiomGrounder`, validating generated recovery deltas against the Objective Verifier before committing.

### 2.3 Top-Level Documentation Mandate & Drift Remediation (`README.md`, `docs/architecture/overview.md` & `docs/workflow/post_processing/index.md`)
- Highlight **Dual-Regime Objective-Verifier Self-Repair** (formal Lean 4 + structural/grounding graph oracle) as a central architectural pillar in `README.md` and `docs/architecture/overview.md`.
- Reconcile [`docs/workflow/post_processing/index.md`](../../docs/workflow/post_processing/index.md) with `PostForwardStage` and `ProjectionCoordinator` isolation (`[NO LEGACY]`), removing stale `PhaseRunner` / direct Neo4j `upsert_argument_components` / `a.plausibility` references.
- Add a concise **"How Episteme Resolves Core Field Challenges"** summary table mapping:
  - *Representation Gap* (L1–L3 stratified contracts + formatters + soft constrained decoding),
  - *Synergy Bottleneck* (calibrated 3-tier System 1 / System 1.5 / deterministic System 2 + closed-loop post-forward refinement),
  - *Paradigm Conflict* (non-destructive bipolar argumentation, `IntensionalMode`, `D-QBAF`, factored credibility priors),
  - *Polysemy vs. Disagreement* (Referential Topic `L2Entity` + `EntityConception` stratification + conformal split gating),
  - *Objective-Verifier Self-Repair* (Lean 4 kernel + offline structural/grounding graph oracle).

---

## 3. References

- Kontokostas, D., et al. (2014). Test-Driven Evaluation of Linked Data Quality (*RDFUnit* / DQTP). *WWW*, 747–758.
- Kropshofer, J., & Wöß, W. (2026). Knowledge Graph Quality Revisited: Recent Methods, Emerging Trends, and Open Challenges. *Applied Computing Review*, 26(3), 34–49 (§4.3, §7.1.3, §7.5).
- Liang, J., Xiao, Y., Zhang, Y., Hwang, S.-W., & Wang, H. (2017). Graph-Based Wrong IsA Relation Detection in a Large-Scale Lexical Taxonomy. *AAAI*, 1178–1184.
- Marchesin, S., Silvello, G., & Alonso, O. (2025). Large Language Models and Data Quality for Knowledge Graphs. *IPM*, 62(6), 104281.
- Ortona, S., Meduri, V. V., & Papotti, P. (2018). Robust Discovery of Positive and Negative Rules in Knowledge Bases (*RuDiK*). *IEEE ICDE*, 1168–1179.
- Rabbani, K., Lissandrini, M., & Hose, K. (2023). Extraction of Validating Shapes from Very Large Knowledge Graphs (*SHACTOR / QSE*). *PVLDB*, 16(5), 1023–1032.
- Wu, J., Zhao, Y., Liao, Z., & Liu, M. (2026). A Survey on Knowledge Graph-Augmented Large Language Model Reasoning. *Knowledge and Information Systems*, 68:261 (§5.2.3).
- Xue, B., & Zou, L. (2023). Knowledge Graph Quality Management: A Comprehensive Survey. *IEEE Transactions on Knowledge and Data Engineering*, 35(5), 4969–4988 (§3.3, §5.2–5.4, §7.1.2).
- Yuan, J., et al. (2026). Optimizing knowledge bias: An adaptive correction method for open knowledge graph construction (*KG-OBS*). *Neurocomputing*, 667, 132262.

---

## 4. Acceptance Criteria

- [ ] `GraphPatternConstraintGate` executes 100% offline over `EpistemicStateView` (zero Neo4j dependency, zero legacy hardcoded `BESTAETIGT`/`WIDERSPRICHT`/`Z1_SUPPORTS` literals), enforcing stratum-scoped polarity disjointness (emitting cross-perspective tensions as `DialecticalTension` rather than errors), property-graph intra-node/edge attribute invariants, poset acyclicity, QSE `(support, confidence)` rule gating, and `TextAnchor` grounding.
- [ ] `ClosedLoopRefinementStage` runs the decorrelated Objective Grounding & Refutation Gate (with entity-masked counterfactual endpoint/polarity swaps) *before* `LLMTheoryGuidedPremiseRecoverer`: ungrounded claims receive `is_retired=True` overlays, while genuine authorial contradictions retain the claim and add `ATTACKS`/`VerificationVerdict` updates for D-QBAF + Dung extension re-convergence.
- [ ] `README.md`, `docs/architecture/overview.md`, and `docs/workflow/post_processing/index.md` document Dual-Regime Objective-Verifier Self-Repair and align with `PostForwardStage` / `ProjectionCoordinator`, passing `rtk uv run zensical build --strict`.
