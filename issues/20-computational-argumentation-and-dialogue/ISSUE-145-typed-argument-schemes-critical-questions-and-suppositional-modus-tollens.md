# [ISSUE-145] Typed Argument Schemes, Critical-Question Burden Regimes & Suppositional *Modus Tollens*

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-145` |
| **Domain / Category** | `20-Computational Argumentation & Dialogue` — Structured Argumentation, Critical Questions & Intensional Discharge |
| **Target Package(s)** | `packages/episteme-contracts/` (`schema.py`, `domain.py`), `packages/episteme-pipeline/` (`phases/phase4_argument_mining/`, `refinement/`), `packages/epistemetrics/` (`epistemic/qbaf.py`) |
| **Priority** | **High** (Enables Scheme-Level Enthymeme Detection, Differentiated CQ Defeat, *Reductio* Discharge & Fixes `DEFAULT_SCHEMA` Hardcoding) |
| **Status** | `Open` |
| **Roadmap Horizon** | Horizon 2 |
| **Governing Suite** | [Suite 20 Index](index.md) |

---

## 1. Architectural & Literature Findings

1. **Untyped Scalar Warrants Collapse Structured Argument Schemes (`domain.py#L573`):**
   - [`TheoryRelation`](../../packages/episteme-contracts/src/episteme_contracts/domain.py#L573) compresses all Toulminian/Waltonian reasoning patterns into a single float (`inferential_warrant: float = 0.75`).
   - Castagna et al. (2024, §2.1.2, §4.2, §5, pp. 1276, 1286, 1292) demonstrate that *Structure* (ASPIC+, ABA, Walton Argument Schemes + Critical Questions) and *Reason* are tightly coupled: typed Argument Schemes scaffold enthymeme completion (Jo et al., 2021) and guard LLM argumentation against vacuous/biased inferences (Bezou-Vrakatseli, 2023).
   - Crucially, Walton & Gordon (2011) distinguish **two formal defeat regimes** for Critical Questions (CQs):
     - **`initiative_shifting`:** Merely raising an unanswered CQ temporarily suspends/defeats the argument until the proponent supplies an answer.
     - **`backup_evidence`:** Raising the CQ alone does *not* defeat the argument; it must be backed by positive counter-evidence (`UNDERCUTS`) before shifting the burden.
2. **Flat `intensional_mode="suppositional"` Lacks Chain Tracking for *Modus Tollens* Discharge (`domain.py#L361-L368`, `#L446-L451`):**
   - `TheoryAtom.effective_base_prior` sets $\tilde{\tau}_0(H) = 0.0$ for `intensional_mode == "suppositional"`, preventing unconditioned *reductio* assumptions from polluting asserted beliefs.
   - However, `intensional_mode` is a flat per-node tag with **no `supposition_scope_id` linking the deductive chain** ($H \vdash P$). When a suppositional consequence $P$ collides with an `asserted` empirical or logical truth $\neg P$, forward-only `D-QBAF` cannot propagate backward via *modus tollens* ($(H \vdash P) \land \neg P \implies \neg H$) to register a refutation against $H$.
3. **Concrete Contract Bug — `TheoryRelation.polarity` Hardcodes `DEFAULT_SCHEMA` (`domain.py#L755-L770`):**
   - [`TheoryRelation.polarity`](../../packages/episteme-contracts/src/episteme_contracts/domain.py#L755-L770) performs `from episteme_contracts.schema import DEFAULT_SCHEMA` directly inside the property, ignoring custom user-supplied `SchemaConfig` instances (`AGENTS.md` §2 schema extensibility) whenever edge weights are unsigned.

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Typed Argument Schemes & Critical Questions (`episteme_contracts/schema.py` & `domain.py`)
- Add pure, optional schema specifications to `episteme_contracts/schema.py`:
  - `CriticalQuestionSpec(cq_id: str, question_template: str, burden_regime: Literal["initiative_shifting", "backup_evidence"])`
  - `ArgumentSchemeSpec(scheme_id: str, name: str, required_premise_roles: tuple[str, ...], default_warrant: float, critical_questions: tuple[CriticalQuestionSpec, ...])`
  - Register a baseline catalog of scientific/philosophical schemes on `SchemaConfig` (e.g., *Deductive Entailment*, *Empirical Corroboration / Causal Mechanism*, *Argument from Analogy*, *Authority / Exegetical Attribution*, *Reductio ad Absurdum*).
- Add optional fields on `TheoryRelation` (`domain.py`):
  - `argument_scheme_id: str | None = None`
  - `premise_roles: dict[str, str] = Field(default_factory=dict)` (mapping `atom_id -> scheme_role`)
  - `unanswered_cq_ids: tuple[str, ...] = ()`
- Enforce Walton & Gordon's (2011) dual burden semantics:
  - Unanswered **`initiative_shifting`** CQs gate admissibility (`is_admissible = False` or emit targeted `ENTHYMEME_GAP` / HITL Argument Harvesting prompts via [`ISSUE-146`](ISSUE-146-argumentation-dialogue-protocols-eqr-xai-and-argument-harvesting.md)).
  - **`backup_evidence`** CQs never penalize `TheoryRelation` unless supported by an active `UNDERCUTS` edge with non-zero evidence.
- Upgrade `EnthymemeGapSubDetector` (`episteme_pipeline/refinement/`) to detect **missing mandatory scheme premise slots** in addition to topological `in_support_degree == 0` gaps.

### 2.2 `supposition_scope_id` Chain Tracking & *Modus Tollens* Discharge
- Add optional `supposition_scope_id: str | None = None` on `TheoryAtom` and `TheoryRelation` (`episteme_contracts/domain.py`), identifying the root `suppositional` hypothesis $H$ governing a conditional/reductio chain.
- Add a deterministic post-extraction / refinement rule: when any node $P$ tagged with `supposition_scope_id == H.id` is attacked or contradicted by an `asserted` node/verdict (`LOGICAL_CONTRADICTION` or `ATTACKS` with $\tau^*(\neg P) > \tau^*(P)$), emit a derived `ATTACKS` (`REDUCTIO_DISCHARGE`) edge targeting the supposition root $H$ (preserving full provenance to the contradicting chain).

### 2.3 Fix `DEFAULT_SCHEMA` Hardcoding in `TheoryRelation`
- Add `resolve_polarity(self, schema: SchemaConfig) -> int` on `TheoryRelation` and audit callers across `epistemetrics` and `episteme-pipeline` so custom domain `SchemaConfig` relation polarities are respected everywhere (retaining `DEFAULT_SCHEMA` strictly as an explicit default argument when no schema is supplied).

---

## 3. References

- Bezou-Vrakatseli, E. (2023). Evaluation of LLM reasoning via argument schemes. *Online Handbook of Argumentation for AI*, Vol. 4.
- Castagna, F., Kökciyan, N., Sassoon, I., Parsons, S., & Sklar, E. (2024). Computational Argumentation-based Chatbots: a Survey. *Journal of Artificial Intelligence Research*, 80, 1271–1310 (§2.1.2, §4.2, §5).
- Jo, Y., Bang, S., Reed, C., & Hovy, E. (2021). Classifying Argumentative Relations Using Logical Mechanisms and Argumentation Schemes. *TACL*, 9, 721–739.
- Wagemans, J. (2016). Constructing a periodic table of arguments. *OSSA*, 1–12.
- Walton, D., & Gordon, T. F. (2011). Modeling Critical Questions as Additional Premises. *OSSA*.
- Walton, D., Reed, C., & Macagno, F. (2008). *Argumentation Schemes*. Cambridge University Press.

---

## 4. Acceptance Criteria

- [ ] `SchemaConfig` supports optional typed `ArgumentSchemeSpec`s with `initiative_shifting` vs. `backup_evidence` `CriticalQuestionSpec`s, and `TheoryRelation` stores optional `argument_scheme_id`, `premise_roles`, and `unanswered_cq_ids`.
- [ ] Unit tests verify that an unanswered `initiative_shifting` CQ suspends `TheoryRelation` admissibility until answered, while an unbacked `backup_evidence` CQ does not suppress `active_weight`.
- [ ] `EnthymemeGapSubDetector` surfaces missing required scheme slots even when another generic support edge exists (`in_support_degree > 0`).
- [ ] A *reductio ad absurdum* fixture (`H` suppositional $\vdash P$, `asserted` $\neg P$ attacks $P$) deterministically discharges a refuting `ATTACKS` edge against `H` without corrupting asserted priors along the chain.
- [ ] Custom `SchemaConfig` relation polarities resolve accurately via `TheoryRelation.resolve_polarity(schema)` without falling back to `DEFAULT_SCHEMA`.
