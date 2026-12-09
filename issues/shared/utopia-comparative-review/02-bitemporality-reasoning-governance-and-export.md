# 02 — Bitemporality, Symbolic Reasoning, Governance & Audit Export

> **Scope:** Compares Utopia's bitemporal engine (`ADR 0019`, `0022`, `0045`, `0064`), symbolic reasoning/rules (`utopia-reason`, `ADR 0002`, `0017`, `0032`, `0060`), governance & execution gates (`ADR 0015`, `0025`, `0027`, `0028`, `0043`), and contested RDF export (`ADR 0020`, `0062`) against EpistemeX's run/artifact model (`ADR-0021`), `D-QBAF` + `TheoryNet` (`ADR-0022`/`0023`/`0024`), Suite 12 (`ADR-0025`), Suite 17 (`ISSUE-136`/`137`/`138`), and Suite 20 (`ISSUE-144`–`146`).

---

## 1. The Bitemporal Engine (`world_axis` vs. `record_axis`)

### 1.1 Utopia's Architecture & Hard-Won Invariants
Utopia's temporal engine (`crates/utopia-store/src/{record_axis,world_axis,temporal,time_mentions}.rs`, `crates/utopia-extract/src/time.rs`, `crates/utopia-server/src/time_resolution.rs`) is its most mature engineering asset:

1. **Strict Two-Clock Separation (`ADR 0019`):**
   - **World time (`at`):** `valid_from` / `valid_to`. Omitting `at` (`NULL`) means **all moments**.
   - **Record time (`as_of`):** `recorded_at` / `invalidated_at`. Omitting `as_of` (`NULL`) means **now**.
   - **Single-site predicate builders (`record_axis.rs`, `world_axis.rs`):** After finding 54 read sites manually duplicating `invalidated_at IS NULL`, every query routes through centralized builders (`facts_held_at`, `derived_held_at`, `merge_in_effect_at`, `owner_at`, `facts_hold_at`, etc.).
   - **Index-physics discovery (`record_axis.rs`):** Compiling `as_of = None` to `IS NULL OR invalidated_at > now()` disabled PostgreSQL partial indexes (`WHERE invalidated_at IS NULL`), causing a **61.6s $\to$ 4.3s regression** on 94k facts. Utopia enforces a single-branch `invalidated_at IS NULL` when `as_of` is `None` (guarded by `a_predicate_for_now_has_no_second_branch`, though relying on an unchecked invariant that no future `invalidated_at` is ever written).
2. **UTC Precision Ladder & Temporal Kinds (`migrations/0033`, `0064`, `0114`):**
   - `WORLD_PRECISIONS = ['year', 'month', 'day', 'hour', 'minute', 'second']`, plus `'unknown'` exclusively on end bounds. DB `CHECK` constraints enforce `val = date_trunc(precision, val, 'UTC')` with explicit `IS NOT NULL` guards against SQL 3-valued logic.
   - Explicit distinction across **`eternal`** (always holds), **`event`** (`valid_from == valid_to`, expanded to `[t, t + 1 <precision>)` on read; undated events with no attestation hold at *no* moment), and **`state`** (half-open `[from, to)`, zero-length spans rejected via `empty_state_span`, `end_after_period` flag when a coarse-period closure ends at `bucket_end`).
3. **Asymmetric Unknown vs. Open Bounds & Attestation (`ADR 0022`, `0064`):**
   - Missing start (`valid_from IS NULL`) falls back to `COALESCE(valid_from, attested_from)` (never "since always").
   - Open end (`valid_to IS NULL AND valid_to_precision IS NULL`) holds forward until closed.
   - Ended at unknown date (`valid_to IS NULL AND valid_to_precision = 'unknown'`) is bounded by `attested_to` (when the document saying it ended spoke).
   - **Upload/mtime ban (`migrations/0064`):** Upload timestamps and filesystem `mtime` are wiped to `doc_time = NULL`; `attested_from` comes only from section-scoped (`headings_at()`) document dates so parallel chunk extraction resolves relative dates cleanly.
4. **Order-Independent Timeline Reconciliation (`temporal.rs`, `ADR 0022`):**
   - On `functional` / `inverse_functional` state relations, engine-derived ends (`end_derived = true`) are recomputed across the full timeline on every insert/merge/revert/delete so final graph state is **invariant to document arrival order**. Two-level advisory locking escalates at `BULK_TIMELINES = 256` to avoid PostgreSQL `max_locks_per_transaction` exhaustion.
5. **LLM-Reads / Code-Computes & 3-Grade Provenance (`ADR 0045`):**
   - **Zero natural-language calendar math in the LLM.** The LLM outputs structured `Interpretation` JSON (`shape`: `Point | Since | Until | Interval | AsOf | Duration | EndedUnknown`; `reference`: `DateParts | Anchor + Offset | NamedPeriod`; `granularity`), while deterministic Rust computes timestamps, fiscal quarters (`fiscal_year_end`), and `coarser()` precision clamping.
   - **Grade A** (explicit date in text), **Grade B** (computed from document anchor/period), **Grade C** (unanchored). **Grade A/B auto-close timelines; Grade C closes nothing** (eliminating fragile `AUTO_CLOSE_MIN_CONFIDENCE` thresholds). Evidence with `origin = 'described'` (charts/images) also never auto-closes (`described_evidence` conflict).

### 1.2 Concrete Gap & Upgrade for EpistemeX (`ISSUE-136`, `ISSUE-137`, `epistemetrics`)
EpistemeX currently has strong **run-lineage versioning** (`parent_run_id`, `ArtifactHydrator`, `ArtifactEnvelope.created_at` — analogous to `record_axis`) and `epistemetrics/dynamics.py` for multi-epoch `TheoryNet` Lakatosian metrics (with bug `DI-02` pending in `ISSUE-138`), **but lacks first-class bitemporality**:
- `ISSUE-136` proposes only `L1Document.published_year: int | None` and `TheoryAtom.temporal_bounds: tuple[int | None, int | None] | None` (year integers, no `L2Triple` / `TheoryRelation` edge bounds, no precision ladder, no `unknown`-end vs. `open`-end distinction, no `attested_from` fallback, and no LLM-reads/code-computes separation).
- **Recommended amendment to `ISSUE-136` & `ISSUE-137`:**
  1. Introduce a shared `TemporalBound(value: datetime, precision: Literal['year','month','day','hour','minute','second'], grade: Literal['A','B','C'], anchor_source: str | None)` and `TemporalInterval` (`start`, `end`, `end_kind: Literal['open','exact','after_period','ended_unknown']`, `attested_from`, `attested_to`) usable on `L1Document`, `L2Triple`, `TheoryAtom`, and `TheoryRelation`.
  2. Enforce Utopia's upload/ingest-time ban (`ingested_at` is transaction time, never `published_date` or `attested_from`).
  3. Adopt Utopia's **Interpretation AST $\to$ Python deterministic resolver** + **Grade A/B/C** gate for timeline/temporal contradiction checks in `ISSUE-137`.
- **What NOT to copy:** Utopia's `valid_to_precision = 'unknown'` filter bug (`#345`, where `valid_to IS NULL` filters still treat ended-unknown rows as live) and lack of `at` filtering in chunk search (`utopia-search`).

---

## 2. Symbolic Reasoning, Constraints & The World-Model Boundary

### 2.1 Utopia's Reasoning Stack (`utopia-reason`, `ADR 0002`, `0017`, `0032`, `0060`)
Utopia runs a crisp, 100%-offline/DB-backed deterministic symbolic layer (`R0`–`R2`):

1. **Ontology Self-Check FIRST (`utopia-reason/src/ontology.rs`):**
   - Runs before fact checking (`MAX_ANCESTRY = 32`), flagging **8 static defects** (`SymmetricAndAsymmetric`, `TransitiveAndFunctional`, `SubclassCycle`, `DisjointWithAncestor`, `InheritsDisjoint`, `InverseOfItself`, `InverseNotMutual`, `SubPropertyCycle`) plus dynamic `rules_disagree`. Rationale: validating facts against a self-contradictory ontology produces pure noise.
2. **R0 Non-Writing Consistency Checker (`lib.rs`):**
   - Surfaces **7 `axiom_violations` kinds** without mutating facts: `SelfLoop`, `Asymmetry`, `Functional`, `InverseFunctional`, `Cycle` (on transitive predicates with non-empty temporal intersection, guarded by SCC condensation + `MAX_DEPTH=12` / `MAX_CYCLES=1000` / `MAX_CYCLE_STEPS=1_000_000`), `Signature` (SQL domain/range closure), and `DerivedContradiction`.
3. **R1 Global Semi-Naive Axiom Compiler (`derive.rs`):**
   - Compiles `transitive`, `symmetric`, `inverse_of`, and `sub_property_of` simultaneously into a separate `derived_facts` table (`MAX_DEPTH=12`, `MAX_DERIVED_PER_PREDICATE=20_000`, `asserted > derived`, half-open valid-time intersection `[max(from), min(to))`, bound precision inherited from the bound-setting premise, confidence `min`).
   - **Two-tier contradiction routing (`ADR 0017`):** Derived vs. asserted clashes log `derived_contradiction` in `axiom_violations` with diagnostic hints (stale / namesake merge / low confidence); derived vs. derived clashes drop both and aggregate per rule pair into `ontology_defects` (`rules_disagree`).
4. **DNF Business Rules & Versioned Expression ASTs (`rules.rs`, `expressions.rs`, `ADR 0032`, `0060`):**
   - 1-level OR-of-ANDs (no negation-as-failure under open-world semantics), 4 conclusion kinds (`Typing` via `is_a`, `Attribute`, `Computed`, and 1-hop `join_predicate` `Relation`), bounded depth-4 JSONB UUID expression ASTs parsed from SQL-like text at write time (`CAST`, `CASE`, `date_trunc`, `+ - * /`), **refusal of closed-world aggregations** (`sum`/`count`/`avg`), and append-only `attribute_rule_versions` (`ADR 0060`) pinning every derived fact to its exact rule version.

### 2.2 Clear Capability Boundary: Why Utopia $\neq$ EpistemeX
| Capability | Utopia (`utopia-reason`) | EpistemeX (`epistemetrics`, `Suite 12`, `Suite 17`, `Suite 20`) |
|---|---|---|
| **Static ontology self-check** | **8 static defects** run before fact checks. | **Missing today.** `SchemaConfig` validates Pydantic types, not ontology-graph consistency (cycles, transitive+functional, disjoint inheritance). |
| **Offline L2 constraint engine** | `R0` runs directly on store edges. | Live `graph/validation.py` is Neo4j-only with hardcoded German edges; **`ISSUE-137` (`GraphPatternConstraintGate`)** fixes this offline. |
| **L2 property-axiom chaining** | `R1` global semi-naive closure (`derived_facts`). | **Absent** (deliberately replaced by `SchemaConfig` super-roles + `Suite 12` Lean/SMT). |
| **Multi-perspective & intensional scoping** | **None.** Single global truth plane. | `ScopeType`, `IntensionalMode`, `Perspective`, `DialecticalTension` (`ADR-0023`, `ISSUE-137`). |
| **Gradual & discrete argumentation** | **None.** Contradictions only halt/flag. | `D-QBAF` ODE solver ($\tau^*, \mathcal{V}, Z_1$), `:TheoryInference` hyperedges, Pollockian `UNDERCUTS`, planned Dung extensions (`ISSUE-144`) & Walton schemes (`ISSUE-145`). |
| **Formal verification & world models** | **None.** (Despite "world model" branding.) | Planned **Suite 12**: Lean 4/`Pantograph`/SMT (`episteme-formal`), 2×2 Hume's Fork router, Type-A D-QBAF/conformal/JEPA & Type-B declarative `TransitionGraphIR` (`episteme-worldmodel`). |
| **Known Utopia gaps** | `R3` incremental maintenance unbuilt; no write-time unit compatibility (`USD - EUR`, `ADR 0049`); fact-level `disjointWith` not checked (`ADR 0002`); derives nothing until alignment runs; `derived_facts` / `axiom_violations` overwrite provenance/status. | Suites 12, 17 (`ISSUE-135`–`139`), and 20 (`ISSUE-144`–`146`) are largely specified/open and not yet implemented. |

**Key Takeaways for EpistemeX:**
1. **Add Utopia's 8-kind static `SchemaConfig` self-check** at the front of `ISSUE-137`'s `GraphPatternConstraintGate` (and fail fast at `PipelineBuilder.build()`).
2. **Adopt Utopia's `rules_disagree` aggregation** inside `ISSUE-137` / `ClosedLoopRefinementStage`: when derived conclusions clash with each other, aggregate per rule/inference pair rather than flooding HITL review with $O(N^2)$ instance errors.
3. **Preserve `ADR-0032`'s open-world aggregation ban** in `ISSUE-115` and `ISSUE-140`: never compute `COUNT`/`SUM`/`AVG` over an open-world literature graph as an epistemic premise (restrict aggregations strictly to closed-world mounted datasets in Type-B `ISSUE-115`).
4. **Add rule/template versioning (`ADR 0060`)** to `OperationalizedScenarioArtifact` / `TransitionGraphIR` (`ISSUE-115`) and `FormalSignatureLedger` (`ISSUE-111`/`113`) so historical conclusions point to the exact rule/template version that produced them.

---

## 3. Governance, Execution Gates & Adjudication

### 3.1 What Utopia Built (`ADR 0015`, `0025`, `0027`, `0028`, `0043`)
1. **Reversibility-Gated `execution_gate.rs` (`ADR 0027`):** Even reversible graph merges cannot undo downstream reads. Utopia gates auto-merges and errata writes on 4 concrete impact holds:
   - `Hold::Identity` (touches `ADR 0071` identity-declared entities)
   - `Hold::Contradiction` (time-aware functional overlap check, avoiding false holds on chronological successions)
   - `Hold::Derived(n)` (entity participates in live `derived_facts`)
   - `Hold::Answered(n)` (entity already cited in an assistant conversation turn)
   Held actions escalate with the *exact structural hold reason* (`escalate_impact|<kind>`), separate from model uncertainty.
2. **Human-Only Precedents + 2-Revert Fuse (`ADR 0025`, `governance.rs`):**
   - Queries `audit_events` strictly with `actor_id IS NOT NULL` (humans only—preventing self-reinforcing AI loops) across `same_pair`, `same_name`, `type_pair` statistics, and `reverts`, quoting human `why` rationales (`ADR 0026`) verbatim.
   - Pure decision gate: `SUPPORTED_CONF = 0.75` when precedents agree (`>= 5` decisions, `0` reverts) vs. `AUTO_CONF = 0.85`; blocks auto-merge on any revert or cross-family type clash; trips `governance` off automatically after **2 human reverts within 7 days** (`migrations/0037`).
3. **Tool-Using "Second Look" (`ADR 0028`, `governor.rs`):** Uncertain or sensitive pairs run an investigation loop (max 6 tool calls: `facts`, `quotes`, `ledger`, `namesakes`, and **`consequences`**, which surfaces `execution_gate::impact_of()` *before* deciding) and log an explicit `agent_decisions` trace.
4. **Fail-Safe "Nod" Staging (`pending_facts` / `rejected_facts`, `ADR 0015`):** Unconfirmed writes from chat/MCP (`remember`) land in a separate `pending_facts` table—never as a flag on `facts`—and agents are permanently barred from confirming nods (`ADR 0043`).

### 3.2 Governance Failure Modes Utopia Exposes (and Lessons for EpistemeX)
- **Precedent poisoning (`ADR 0025`):** In Utopia's `govern.mjs` benchmark (`97.7%` autonomous, `96.7%` agreement, `6` wrong merges), **2 of 4 wrong merges were caused directly by careless human clicks poisoning the precedent store**. *Lesson for EpistemeX's `EpistemicCurationLedger` & `ISSUE-146`:* require explicit rationale (`why`) on overrides or treat single-click overrides as scoped exceptions unless corroborated across $\ge 2$ reviews.
- **Multi-queue governor stall:** `ADR 0043`'s PR `#699` (extending governance to low-confidence, stale, and conflict queues) was closed on 2026-09-17; Utopia's governor still runs on duplicates only.
- **Calibration blindness:** Deleting the `1-in-10` random human audit (`2026-09-14`) left Utopia with no live calibration agreement metric across batch vs. loop paths—reinforcing EpistemeX's `ConformalDecisionRecord` + uncensored `ISSUE-130` calibration holdouts.
- **What EpistemeX SHOULD adopt (`ISSUE-111`, `ISSUE-141`, Studio HITL):**
  - Port `execution_gate` into `ClosedLoopRefinementStage` / `EpistemicVerificationService` (`ISSUE-111`): escalate automated splits, merges, or retirements whenever they affect `FormalSignatureLedger`-bound nodes, high-centrality `D-QBAF` equilibrium anchors, or previously exported/answered claims.
  - Add Utopia's **2-revert circuit breaker** to automated refinement / self-repair (`ISSUE-137`).
  - Adopt the **`consequences` preview tool** inside `ISSUE-141` Knowledge Agents and Studio `StagingDrawer.tsx` (`ISSUE-012`/`133`).

---

## 4. Append-Only Ledger & Contested Audit Export (`ADR 0020`, `0062`)

Utopia's external read contract (`GET /export?format=turtle|jsonld`, `crates/utopia-server/src/rdf.rs`) solves a problem EpistemeX has not yet addressed in `Suite 15` or `Suite 16`: **how to hand a complete, self-contained, standards-compliant epistemic + contested-state export to an external auditor or downstream formal tool without requiring the live application runtime**:

1. **RDF 1.1 Reification + Present-Tense Triples (`ADR 0020`):** Rejects RDF-star (weak tooling support) and per-fact named graphs (bloat/Turtle limits). Every fact is an `rdf:Statement` carrying world time (`schema:validFrom`/`validThrough`), record time (`prov:generatedAtTime`/`invalidatedAtTime`), confidence, quote evidence, qualifiers, and `prov:wasDerivedFrom`; currently live/valid facts *also* emit plain triples. Derived facts emit `prov:wasGeneratedBy` + `prov:used` premise links.
2. **Contested State as First-Class Export Resources (`ADR 0062`):** Separates `utopia:FactConflict` (temporal/confidence/source clashes) from `utopia:AxiomViolation` (with ordered `rdf:List` `utopia:evidencePath` over asserted facts only, and automatic `criterion_changed` closure whenever the ontology mutates), while explicitly omitting internal workflow queues.
3. **3-Layer Provenance Containment (`export_provenance_integrity.sql`):** Enforces zero cross-workspace / dangling references via composite FKs, triggers, and a `REPEATABLE READ` preflight scan that aborts the entire export if even one orphan reference exists.

**Recommendation for EpistemeX:** Add an optional `JsonLdProvenanceExporter` adapter over `EpistemicStateView` / `RunSnapshot` (`episteme-contracts` DTOs) using the `ADR 0020`/`0062` vocabulary pattern—representing `L2Triple`, `:TheoryInference` hyperedges, `D-QBAF` $\tau^*$, `ExtensionPartition` (`ISSUE-144`), `DialecticalTension` (`ISSUE-137`), and `VerificationVerdict` (`ISSUE-111`) as portable, auditable JSON-LD + PROV-O without adopting Utopia's PostgreSQL coupling.
