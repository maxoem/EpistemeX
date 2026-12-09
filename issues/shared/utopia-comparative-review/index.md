# Comparative Architectural Review: Utopia vs. EpistemeX

> **Scope:** Research-relevant domain logic, extraction & ingestion pipelines, temporality, identity resolution, symbolic reasoning, world models, governance, querying, agent execution, and scientific evaluation. All Utopia web/UI layers are intentionally excluded.
>
> **Verification Standard:** All architectural claims, benchmark numbers, ADR references, and implemented-vs.-proposed statuses in this review are verified directly against source files, migrations, benchmark scripts, and decision records in `/Users/maxoehm/Projects/utopia/` and `/Users/maxoehm/EpistemeX/`.

---

## 1. Executive Summary & Paradigm Reality Check

Before adopting any pattern from **Utopia** (`deeplethe/utopia`), we must refute a surface-level naming misconception:

- **Utopia is NOT a "world model" in the scientific, causal, or neuro-symbolic sense.** Despite marketing itself as *"the enterprise world model"*, Utopia has **zero** forward dynamical simulation, **zero** counterfactual rollout engine, **zero** causal/SCM modeling, **zero** theorem proving (Lean/SMT), **zero** defeasible argumentation (D-QBAF or Dung extensions), and **zero** intensional/perspectival epistemic scoping. In substance, Utopia is an **append-only, bitemporal enterprise knowledge governance, open-to-typed alignment, and Ontology2SQL substrate** written in Rust + PostgreSQL (`pgvector` + embedded `Tantivy`).
- **EpistemeX is NOT an enterprise operational data substrate.** EpistemeX is a **scientific epistemology, defeasible argumentation (`D-QBAF`, `Dung`, `TheoryNet`), and neuro-symbolic formal/empirical verification engine** (`episteme-contracts`, `epistemetrics`, `episteme-pipeline`, `episteme-eval`, plus planned `episteme-formal` and `episteme-worldmodel`).

Because the two systems solve overlapping data-engineering problems from **opposite ends of the stack**, comparing them yields unusually sharp, non-overlapping lessons.

### Direct Answers to the Core Questions

1. **What does Utopia have that EpistemeX is missing (and should have)?**
   - **Real Document & Table Ingestion (`utopia-ingest`):** Structural HTML/DOCX/XLSX/CSV grid rendering (`lift_tables` / `render_grid`), block-based 300-token zero-overlap chunking with heading/caption inheritance, `lopdf` scan-vs.-broken-CMap detection, and explicit source-origin epistemic tiers (`stated | ocr | transcribed | described`). EpistemeX currently defines `bbox`/`table_id`/`table_row` fields on `TextAnchor`, yet only implements `TexAdapter`, `MarkdownAdapter`, and `PlainTextAdapter`.
   - **True Bitemporal Infrastructure (`world_axis` vs. `record_axis`):** Dual-clock modeling (`valid_from`/`valid_to` vs. `recorded_at`/`invalidated_at`), UTC precision-ladder truncation constraints, explicit `unknown` vs. `open` end semantics with `attested_from`/`attested_to`, order-independent functional timeline reconciliation, and **LLM-reads / code-computes** symbolic temporal normalization with 3-grade provenance (`A/B/C`). EpistemeX's `ISSUE-136` currently proposes only integer-year `published_year` and `(valid_from_year, valid_until_year)` on `L1Document` / `TheoryAtom` (omitting `L2Triple` and `TheoryRelation` edges and sub-year precision).
   - **Ontology Self-Check First & Zero-LLM Drop/Numeric Telemetry:** An 8-kind static ontology self-check run *before* fact-level checking (`utopia-reason/src/ontology.rs`), explicit `extraction_drops` persistence (15 reason codes vs. EpistemeX's silent relation drops in `ner_extractor.py`), and `figures.mjs` structural non-LLM numeric coverage auditing.
   - **Operational Governance & Safety Rails:** Reversibility/downstream-impact `execution_gate` (`Identity`, `Contradiction`, `Derived`, `Answered`), human-only precedent memory (`actor_id IS NOT NULL`), a 2-revert-in-7-days auto-trip circuit breaker, tool-using "Second Look" adjudication, and fail-safe `pending_facts` isolation ("nod" model).
   - **Hybrid Retrieval & Mounted Structured Data:** Embedded BM25 (`Tantivy`) + `pgvector` HNSW with RRF and pre-fusion filters (`utopia-search`), plus a 4-gate read-only SQL execution engine (`sqlparser` single-query AST, outer `LIMIT`, session/timeout isolation, column-order-preserving JSONL) with `extract=false` schema indexing (`ADR 0036` D7).

2. **What approaches does Utopia use that EpistemeX is missing?**
   - **Schema-Late "Open Graph + Ontology-as-a-View" (`ADR 0044`):** Extracting verbatim statements (`predicate_id = NULL`, `phrase` as written, role-word `statement_qualifiers`, `mood` blockers) first, and projecting typed ontology facts downstream via deterministic, basis-fingerprinted materialization. *(Crucial caveat: Utopia's pure-LLM version blew its own token budget by 3–8×; see Tier 3.)*
   - **"Model Reads, Code Computes" for Ambiguous Semantics (`ADR 0045`):** Rather than asking an LLM to compute dates or apply arithmetic, the LLM emits an uncomputed structural interpretation AST and deterministic code resolves intervals, precision truncation, and fiscal boundaries.
   - **Failure-First Benchmark Engineering (`scripts/bench/`):** Fresh-DB-per-arm isolation, separate-pass judge verification to stop taxonomy collapse, explicit `unjudged` denominator exclusion, `via`-routing attribution to prove the graph actually helped, and separating retrieval/SQL correctness from LLM narration/tool-use.

3. **What problems can Utopia solve that EpistemeX cannot — and vice versa?**
   - **Utopia solves today (EpistemeX cannot):**
     1. *Point-in-time bitemporal legal/financial/HR timelines* (e.g., 13 EDGAR Blackbaud lease amendments, "who held role X on date T, and what did we believe on date S?").
     2. *Structured table ingestion from real enterprise formats* (HTML earnings releases, DOCX/XLSX/CSV grids) without losing headers or collapsing rows.
     3. *Federated querying across documents + graph + live SQL/lakehouse tables* (`postgres`, `mysql`, `trino`, `clickhouse`, `databricks`, `snowflake`) and *stateless Streamable HTTP MCP* with per-request role intersection.
     4. *Zero-LLM deductive L2 property-axiom forward chaining* (`transitive`, `symmetric`, `inverse_of`, `sub_property_of`) and deterministic business-rule expression ASTs with append-only rule-definition versioning (`ADR 0060`).
   - **EpistemeX solves (or designs to solve) that Utopia cannot:**
     1. *Multi-perspective, intensional, and scientific theory modeling:* `ScopeType`, `IntensionalMode` (`asserted`, `hypothetical`, `attributed`, `historical`, `counterfactual`), `EntityConception` polysemy stratification (`ADR-0023`/`0024`), and Sneed/Balzer structuralist `TheoryNet` ($TS_{\text{local}}, TS_{\text{edge}}$, specialization posets). Utopia collapses everything into a single consensual world state.
     2. *Defeasible & multi-premise dialectical evaluation:* Bipartite `:TheoryInference` hyperedges, continuous `D-QBAF` equilibrium solvers ($\tau^*$, controversy volatility $\mathcal{V}$, $Z_1$ grounding), Pollockian `UNDERCUTS` / Toulmin `BACKS`, and planned discrete Dung extensions (`ISSUE-144`) + Walton Argument Schemes (`ISSUE-145`).
     3. *Formal deductive verification & causal/inductive world models (`Suite 12`):* Opt-in Lean 4 / `Pantograph` + SMT checking (`episteme-formal`), 2×2 Hume's Fork routing, and Type-A/Type-B world models (`episteme-worldmodel`).
     4. *Calibrated System-1/System-2 cost gating & closed-loop hermeneutic refinement:* Sub-second conformal cascades (`DecisionEngine` / `Jev`) and bounded $\text{L4/L3} \to \text{L2/L1}$ deficit recovery (`ClosedLoopRefinementStage`, `ADR-0024`).

4. **Where is Utopia more efficient or elegant — and where did it fail empirically?**
   - **More elegant / efficient:**
     - *Fail-safe physical table separation* (`pending_facts` and `derived_facts` separated from `facts`, so forgetting a filter hides rows rather than leaking unconfirmed/derived data).
     - *Single-branch SQL `record_axis` compilation* (`invalidated_at IS NULL` for `as_of = None` preserving partial indexes: `61.6s → 4.3s` on 94k facts).
     - *Repetition-loop stream termination* (`#1301`) + *quote-first, named-sides JSON contracts* (`#731`, `#748`).
     - *Basis-fingerprinted incremental re-alignment* with `REPEATABLE READ` + `FOR SHARE` concurrency validation (`ADR 0053`).
     - *Contested RDF 1.1 + PROV-O export* with cross-KB composite FK + trigger + preflight SQL containment (`ADR 0020`, `0062`).
   - **Where Utopia failed empirically (do NOT copy blindly):**
     - *Token cost floor of schema-late LLM alignment:* `19k–48k` tokens/doc on short 270-token Re-DocRED articles (**3–8× worse** than Utopia's 6k budget target), with warm-KB caching saving only **13–18%** because new open phrase signatures keep appearing linearly.
     - *Write-time greedy `profile_embedding` identity resolution (`resolution.rs`):* Mixes topical passage similarity with entity identity; relies on brittle CJK/EN suffix lists; Utopia's own unbuilt `ADR 0041` Cuts 3–4 planned to replace it.
     - *Single-truth consensus assumptions:* Removing `1-in-10` random human audits (`2026-09-14`) left Utopia blind on batch-vs.-loop agreement; human precedent poisoning directly caused 2 of 4 wrong benchmark merges; `PR #699` (multi-queue governor) stalled and was closed (`2026-09-17`).

---

## 2. Honest Strategic Critique: EpistemeX's "Design-to-Execution Overhang"

Objective assessment of both codebases exposes an uncomfortable asymmetry that EpistemeX must confront directly:

1. **Utopia optimizes ruthlessly by deleting failed ideas on live benchmarks.** Its 75 decision records (`docs/decisions/`) document repeated empirical reversals: deleting write-time typed extraction (`#736`), deleting heuristic `STALL_NUDGE` agent loops (`ADR 0042`), deleting `reasoning_effort = low` after table figures missed jumped from `2%` to `16%`, deleting random `1-in-10` holds, and dropping `200`-sample judges after seeing `±5–10 pp` noise. Virtually all of Utopia's core architecture (outside `ADR 0034`/`0050` actions and `ADR 0067` model routing) is **live, tested Rust/SQL code** measured against real SEC filings, 13 EDGAR lease amendments, Re-DocRED, and TPC-H/wide SQL schemas.
2. **EpistemeX has world-class formal theory and clean modular contracts (`episteme-contracts`, `epistemetrics`, 5-service `ArtifactExecutionEngine`), but carries a severe specification-to-implementation overhang.** Suites `12`, `15` (WP-3..6), `17`, `18`, `19`, and `20` specify hundreds of pages of sophisticated architecture—Lean 4 verification, Graph-JEPA, 5-condition Graph-QA, LLM-Modulo self-repair, MDL/Schurz/Thagard metrics, Dung extensions, Walton schemes, Walton–Krabbe dialogue games—while **Phase-A foundational hygiene remains broken or unbuilt in live code**:
   - **Ingestion:** No PDF, table, or figure parser exists (`phase1_foundation/adapters/` has only `TexAdapter`, `MarkdownAdapter`, `PlainTextAdapter`), even though `TextAnchor` already defines `bbox`, `table_id`, `table_row`, `table_col`.
   - **Extraction:** `ner_extractor.py` still silently drops relation triples (`if subj_id is None or obj_id is None: continue`), and Stage 2/6 default confidence thresholds sit at `0.0`.
   - **Constraint checking:** Live `graph/validation.py` runs only against optional Neo4j using hardcoded legacy German edge names (`BESTAETIGT`, `WIDERSPRICHT`, `Z1_SUPPORTS`); default offline runs perform **zero** structural validation until `ISSUE-137` ships.
   - **Evaluation & Math:** `episteme-eval` has only WP-1/WP-2 (`ISSUE-127`/`128`) implemented; WP-3..6 (`ISSUE-129`–`134`) are still pending while legacy `episteme_pipeline/evaluation/` contains documented defects (`build_graph=True` disconnected store, regex-stub baseline); live `epistemetrics` bugs (`MC-01`, `TN-01`/`TN-03`, `DI-02`) remain open until `ISSUE-138`/`144`.

**Core Strategic Lesson:** Before implementing Horizon 3 ambitions (Graph-JEPA, full Walton–Krabbe dialogues, HippoRAG), EpistemeX should lock in **Utopia's empirical discipline**: finish `episteme-eval` WP-3..6 + `ISSUE-135`/`137` + real PDF/table ingestion + zero-LLM drop/numeric diagnostics, and measure every architectural bet on real, fresh-run corpora before writing the next spec suite.

---

## 3. Master 10-Domain Comparative Matrix

| # | Domain | Utopia (Verified Status) | EpistemeX (Verified Status) | Who Leads & Key Lesson |
|---|---|---|---|---|
| **1** | **Extraction & Schema Strategy** | `[IMPLEMENTED]` Schema-late **open graph** (`layer='open'`, verbatim phrase, quote-first, named sides, `mood` blocker) + 2-stage dual-vote alignment + basis-fingerprinted materialization (`ADR 0044`, `0053`). **Token cost: 19k–48k/doc.** | `[IMPLEMENTED]` Schema-first `SchemaConfig` + `StructuredLLM` + System-1 `DecisionEngine`/Jev cascades. `[PLANNED]` `ISSUE-139` soft `E01..E32` decoding, `ISSUE-135` gloss/salience. | **Split lead.** Utopia's quote-first + drop ledger + `mood` + open fallback are stronger; EpistemeX's System-1 Jev/conformal cascade avoids Utopia's 3–8× LLM token blowup. |
| **2** | **Document & Table Ingestion** | `[IMPLEMENTED]` Structural HTML/DOCX/XLSX/CSV grid rendering (`lift_tables`/`render_grid`), 300-token zero-overlap block chunker, `lopdf` scan/CMap detector, MinerU/Ark OCR, diarized audio, `origin` ceilings, `statements` push (`ADR 0054`). *(PDF text tables still unstructured.)* | `[IMPLEMENTED]` `TexAdapter` (Pandoc), `MarkdownAdapter`, `PlainTextAdapter`. `TextAnchor` has table/bbox fields, **no parser exists**. `[ABSENT]` PDF/table/OCR/push-API ingestion. | **Utopia decisively leads.** EpistemeX urgently needs structural table rendering & PDF ingestion before claiming multimodal/table grounding. |
| **3** | **Entity Resolution & Identity** | `[IMPLEMENTED]` `known_as` bitemporal name facts (`ADR 0041`), `numbers_differ`, `name_vector` second-look, merge-redirect, reversible `entity_merges`, source-declared identities (`ADR 0071`). *(Greedy `profile_embedding` & suffix lists remain; Cuts 3–4 unbuilt.)* | `[IMPLEMENTED]` Dense linking + `CanonicalizationArtifact` + `PercolationQualityGate` + `ConformalCalibrationGate` + `EntityConception` polysemy stratification (`ADR-0023`/`0024`) + `EpistemicCurationLedger`. `[PLANNED]` `ISSUE-135` 2-level polysemy guard, `ISSUE-136` `external_ids`. | **Split lead.** EpistemeX leads on polysemy (`EntityConception`) & conformal gating; Utopia leads on `named=0` generic-noun suppression, `numbers_differ`, merge-redirect, and `ADR 0071` identity locking. |
| **4** | **Temporality & Evolution** | `[IMPLEMENTED]` Full **bitemporal engine** (`at` vs. `as_of`), UTC precision CHECKs, `unknown` vs. `open` end + `attested_from`/`to`, order-independent functional timelines, **LLM-reads/code-computes** + A/B/C grades (`ADR 0019`, `0022`, `0045`, `0064`). | `[IMPLEMENTED]` Run-lineage versioning (`parent_run_id`, incremental `ArtifactHydrator`, `ADR-0021`), coarse `historical` mode. `[PLANNED]` `ISSUE-136` year-only `published_year` + `(valid_from_year, valid_until_year)` on `TheoryAtom` only. `[ABSENT]` Edge/sub-year bitemporality. | **Utopia decisively leads.** EpistemeX `ISSUE-136` should adopt Utopia's precision-tagged, attestation-backed, code-computed temporal model. |
| **5** | **Symbolic Reasoning & Constraints** | `[IMPLEMENTED]` **8-kind ontology self-check first**, R0 non-writing fact checks, R1 semi-naive axiom compiler (`transitive`/`symmetric`/`inverse`/`subProperty`), DNF business rules + 1-hop joins + versioned ASTs (`ADR 0002`, `0032`, `0060`). *(R3 & unit checking unbuilt.)* | `[IMPLEMENTED]` Neo4j-only `GraphValidator` (hardcoded German edges), `SafeFormulaEvaluator`, `QualityGate`s. `[PLANNED]` `ISSUE-137` offline `GraphPatternConstraintGate`, `ISSUE-138` MDL/Schurz/Thagard. `[ABSENT]` Static `SchemaConfig` self-check & L2 forward-chaining. | **Complementary.** Utopia leads on L2 ontology self-checks, R0/R1 axiom materialization, and rule versioning; EpistemeX `ISSUE-137` is richer on multi-perspective pattern constraints & MDL. |
| **6** | **Argumentation & Multi-Perspective Epistemology** | `[ABSENT]` Single-truth consensual fact graph; zero argumentation graphs, zero `IntensionalMode`, zero perspectives, zero undercutting or formal theory-net modeling. | `[IMPLEMENTED]` `ScopeType`, `IntensionalMode`, `:TheoryInference` hyperedges, `D-QBAF` ODE solver ($\tau^*, \mathcal{V}, Z_1$), `TheoryNet` tenability ($TS_{\text{local}}, TS_{\text{edge}}$). `[PLANNED]` `ISSUE-144` Dung extensions, `ISSUE-145` Walton schemes/*reductio*. | **EpistemeX overwhelmingly leads.** Core scientific differentiator; do not dilute with Utopia's single-truth model. |
| **7** | **World Models & Formal Verification** | `[ABSENT]` Marketing label only; no simulation, no SCM/JEPA, no theorem proving/SMT. | `[IMPLEMENTED]` `FormalSignatureLedger`, `PostForwardStage` extension slots. `[PLANNED]` **Suite 12** (`episteme-formal` Lean 4/`Pantograph`/SMT + `episteme-worldmodel` Type-A D-QBAF/conformal/JEPA & Type-B declarative `TransitionGraphIR` + 2×2 Hume's Fork router). | **EpistemeX overwhelmingly leads** (though Suite 12 remains unbuilt beyond contracts). |
| **8** | **Governance, Adjudication & Audit Export** | `[IMPLEMENTED]` `execution_gate` (`Identity`/`Contradiction`/`Derived`/`Answered`), human-only precedent ledger, 2-revert fuse, Second Look (`ADR 0025`, `0027`, `0028`), `pending_facts` nod (`ADR 0015`), RDF 1.1/PROV-O contested export + 3-layer KB containment (`ADR 0020`, `0062`). | `[IMPLEMENTED]` `EpistemicCurationLedger`, `FormalSignatureLedger`, immutable `RunManifest` + `ArtifactCollection.history` + `UsageTelemetryObserver`. `[PLANNED]` Suite 16 HITL staging, `ISSUE-146` EQR/Harvesting, `ISSUE-111` verification service. `[ABSENT]` Precedent/fuse governance & RDF/PROV-O export. | **Utopia leads operationally** on active governance safety gates, nod staging, and external audit export; EpistemeX has stronger immutable run/cost lineage. |
| **9** | **Querying, Agents, MCP & Mounted Data** | `[IMPLEMENTED]` Tantivy + pgvector HNSW RRF (`ADR 0035`), Rig 0.42 hook loop + markup guard + Turn-7 finalization (`ADR 0042`), Streamable HTTP MCP (`ADR 0014`, `0046`), 6-engine 4-gate read-only SQL + `extract=false` schema (`ADR 0018`, `0036`). *(ADR 0050 actions & 0067 routing unbuilt.)* | `[IMPLEMENTED]` Offline `ArtifactSubgraphReader` (`L1Chunk`-vector-only) + `TheorySubgraphQuery` + linear Stage-2 `EpisodicWorkingMemoryManager`. `[OPEN]` `ISSUE-140` query, `ISSUE-141`–`143` agents/memory, `ISSUE-146` dialogue. `[ABSENT]` Hybrid BM25+vector, MCP, SQL mounting. | **Utopia decisively leads in code.** Provides concrete, battle-tested blueprints for `ISSUE-140`, `141`, and `115` empirical data mounting. |
| **10** | **Evaluation & Benchmarking** | `[IMPLEMENTED]` 11+ live harnesses (`recall`, `figures`, `judge_open`, `typed`, `temporal`, `lease_bench`, `timewords`, `competency`, `mappings`/`ask`, `govern`/`agent`), empirical variance bounds, two-pass judge isolation. | `[IMPLEMENTED]` `episteme-eval` WP-1/WP-2 (`RunSnapshotLoader`, 7 SRP role views, 3-pass Hungarian `OptimalBipartiteAligner`). `[PLANNED]` WP-3..6 (`ISSUE-129`–`134`, `147`: NLI `core_only_owa`, 5-condition Graph-QA, bootstrap CIs, unsupervised profiling). | **Complementary.** EpistemeX's hexagonal alignment & statistical design (`Suite 15`) are deeper theoretically; Utopia's harnesses are running today and uncovered critical judge/QA pitfalls EpistemeX hasn't hit yet. |

---

## 4. Prioritized Recommendations

### Tier 1 — High-ROI Immediate Amendments (Apply to Active Phase-A / Horizon-1 Issues Now)

1. **Add Structural Drop Telemetry, Quote-First Contracts & Repetition Guards (`episteme-pipeline` / `ISSUE-139`)**
   - Persist explicit `ExtractionDropRecord` artifacts (analogous to Utopia's 15-code `extraction_drops`) instead of silent `continue` drops in `ner_extractor.py`.
   - Enforce **quote-first** field ordering in extraction schemas and streaming repetition-loop termination (`#1301`) for temp-0 local/open-weight models.
   - **Empirical warning for `ISSUE-139` (`E01..E32`):** Utopia measured `10–14%` misworded statements when using integer IDs in dense passages vs. `2–7%` with verbatim names (`#731`). Before committing `ISSUE-139`'s `E01..E32` slot IDs across the pipeline, run a controlled A/B bench comparing `ExistingNodeRef(id=E01..E32)` against `ExistingNodeRef(surface_name=...)` resolved deterministically via a chunk-local alias table.

2. **Strengthen `ISSUE-135` & `ISSUE-136` Entity Resolution Guards**
   - Add an explicit `is_named_referent: bool` (`named = 1` vs. described-only `named = 0`) distinction in Stage-2 extraction so generic roles/phrases ("the company", "patients", "the opposition") remain document-scoped and never become cross-document resolution hubs.
   - Add Utopia's `numbers_differ` blocking guard before candidate pairing (`"Experiment 1"` vs. `"Experiment 2"` at cosine `0.94`) and verify that `CanonicalizationArtifact` / Stage-4 merge logic implements **pending-pair redirect** rather than dropping unmerged pairs on transitive merges.
   - Support deterministic source-declared identities (`ADR 0071`) for `ISSUE-136`'s `external_ids` (`doi`, `orcid`, `wikidata`, `gnd`) with human-gated merge escalation (`escalate_identity`).

3. **Put an 8-Kind Static `SchemaConfig` Self-Check FIRST in `ISSUE-137`**
   - Before `GraphPatternConstraintGate` validates `L2Triple` or `TheoryRelation` instances, run a pure in-memory static check on `SchemaConfig` catching subclass cycles, sub-property cycles, `disjointWith` ancestor inheritance conflicts, `inverse_of` asymmetry/self-inverses, and `transitive + functional` violations (`utopia-reason/src/ontology.rs`). Replace legacy German edge names in `graph/validation.py` immediately.

4. **Upgrade `ISSUE-136` Temporality Beyond Year-Only Integers**
   - Extend temporal metadata from `TheoryAtom`-only integer years to precision-tagged bounds (`year..second` + `unknown` end) on both `TheoryAtom` and temporalized `L2Triple` / `TheoryRelation` edges, separating `valid_time` from `attested_from`/`attested_to` (`document.published_date` vs. `ingested_at`).
   - Adopt Utopia's **LLM-reads / code-computes** split (`Interpretation` AST → Python calendar/fiscal resolution) paired with **3-grade provenance (`A/B/C`)** instead of relying on scalar confidence thresholds for temporal anchoring.

5. **Patch `Suite 15` (`ISSUE-129`–`134`) Before WP-3..6 Implementation**
   - **Two-pass judge isolation:** Never combine primary correctness/grounding verdict with error sub-typing (`extrapolated | contradicted`) or expand 3→4 classes inside one prompt (`5.0% → 0.8%` collapse observed in `judge_open.mjs`).
   - **Track `unjudged` separately** from denominators and fail hard if `n == 0` (`#1518`).
   - **Add a zero-LLM structural numeric coverage scorer** (`figures.mjs` equivalent) into `LiteralMeasurementEvaluator` / `GraphHealthCheck`.
   - **Add `via` routing attribution (`graph | text | both | none`)** into `ISSUE-134` Graph-QA so `TheoryGraph L3/L4` lifts aren't falsely credited when the LLM answered purely from `DenseChunkRAG` passages.
   - **Decouple graph-state accuracy from agent narration** (`temporal.mjs` Ledger API vs. `--chat`; `ask.mjs` `sql_right` vs. `answer_right`), and size noisy judge/recall benchmarks using measured variance floors (`>= 600` items for precision judging; `>= 2–3` runs per arm).

6. **Build Real Structural PDF/Table Ingestion (`episteme-pipeline` Phase 1)**
   - Implement an HTML/Markdown/DOCX/CSV/XLSX structural grid flattener (`lift_tables`/`render_grid` pattern) and a `300`-token zero-overlap block chunker inheriting heading breadcrumbs and table captions (`text-splitter`/PyMuPDF/`lopdf`-style scan vs. broken-CMap detection), populating `TextAnchor`'s currently unused `table_id`/`table_row`/`table_col`/`bbox` fields and assigning epistemic reliability ceilings by `origin` (`stated | ocr | transcribed | described`).

### Tier 2 — Horizon 2 Architectural Adaptations (Inform Open Suites 18–19 & Suite 12)

1. **Hybrid Retrieval (`ISSUE-140`):** Pair dense vector search (over entities, conceptions, and atoms—fixing `ArtifactSubgraphReader`'s `L1Chunk`-only limit) with BM25 lexical search via RRF (`k=60`, deterministic tie-breaking, pre-fusion epistemic/perspective filters).
2. **Reversibility-Gated Governance (`ISSUE-111` / `ISSUE-141` / Studio HITL):** Implement an `ExecutionGate` inspecting downstream impact (`Identity`, `Contradiction`, `Derived/Equilibrium`, `Answered/Exported`) before automated merges, refinements, or agent commits; enforce human-only precedent logs, a 2-revert circuit breaker, and a tool-using Second Look with a `consequences` preview.
3. **4-Gate Mounted Structured Data for Type-B Empirical World Models (`ISSUE-115`):** Ground empirical claims against external SQL/DuckDB/Parquet datasets using Utopia's 4-gate read-only query executor (`sqlglot`/`sqlparser` single-SELECT AST, outer `LIMIT`, timeout/read-only isolation, decimal-preserving JSONL) + `extract=false` schema-doc indexing instead of LLM-generated Python `exec()`.
4. **Agent Harness & MCP Discipline (`ISSUE-141` / `ISSUE-146`):** Enforce structural `on_completion_call` / tool-required hooks, explicit `no_evidence_needed` exits, a tool-free finalization turn over bounded untrusted evidence JSON, raw tool-markup guards, `ContextTooLong` halving recovery, and a Streamable HTTP MCP surface with "nod"-isolated staging (`pending_facts` equivalent) for agent writes.
5. **Optional Zero-LLM L2 Axiom Materialization & Contested Export (`ADR 0020` / `0062`):** If L2 property inference is needed alongside `D-QBAF`, materialize it into a physically separate sidecar collection (`asserted > derived`, valid-time intersection) and add a JSON-LD/RDF 1.1 + PROV-O contested-state export adapter (`FactConflict` vs. `AxiomViolation`).

### Tier 3 — Explicitly Reject / Do NOT Copy from Utopia

1. **Pure Generative-LLM Schema-Late Alignment (`ADR 0044` pure-LLM cost):** Measuring `19k–48k` tokens/doc (`3–8×` over budget) with only `13–18%` warm-KB savings proves pure LLM post-hoc alignment is economically broken at scale. Keep EpistemeX's **System-1 `DecisionEngine`/Jev conformal gating**, borrowing only Utopia's verbatim `surface_predicate` fallback for out-of-vocabulary relations (`ISSUE-139`).
2. **Single-Truth Consensual Graph Model:** Utopia cannot represent competing scientific paradigms, hypothetical/counterfactual suppositions (`IntensionalMode`), `EntityConception` polysemy splits, `UNDERCUTS`, or Dung extensions.
3. **Greedy Write-Time `profile_embedding` Entity Resolution & Hardcoded Suffix Lists (`resolution.rs`):** Utopia itself plans to retire these (`ADR 0041` Cuts 3–4); EpistemeX's `ISSUE-135` gloss+envelope + conformal two-level polysemy guard is architecturally cleaner.
4. **Mutable `axiom_violations`, Unversioned `fact_derivations`, & Dropping Calibration Sampling:** Keep EpistemeX's immutable `ArtifactEnvelope` history and uncensored calibration holds (`ISSUE-130`); never copy Utopia's removal of `1-in-10` auditing.
5. **Monolithic Postgres-Coupled Runtime:** Preserve EpistemeX's offline-first `episteme-contracts` / `EpistemicStateView` hexagonal isolation (`AGENTS.md`).

---

## 5. Companion Analysis Documents

- **[01 — Extraction, Ontology, Identity & Ingestion](./01-extraction-ontology-identity-and-ingestion.md):** Deep-dive on `ADR 0044`/`0041`/`0051`/`0053`/`0054`/`0061`/`0070`/`0071`/`0073`, schema-late token cost reality, quote-first vs. `ISSUE-139` IDs, `named=0` described-only entities, merge-redirect, and structural table/PDF ingestion.
- **[02 — Bitemporality, Symbolic Reasoning, Governance & Export](./02-bitemporality-reasoning-governance-and-export.md):** Deep-dive on `world_axis`/`record_axis` index physics, LLM-reads/code-computes + A/B/C time grades (`ISSUE-136`), 8-kind ontology self-checks + R0/R1/business rules (`ISSUE-137`/`115`), `execution_gate` + 2-revert fuse, and contested RDF/PROV-O export containment.
- **[03 — Hybrid Querying, Agents, Lakehouse & Benchmarking](./03-querying-agents-lakehouse-and-benchmarking.md):** Deep-dive on `Tantivy`+`pgvector` RRF (`ISSUE-140`), Rig hook loops + MCP + 4-gate SQL mounting (`ISSUE-141`/`146`/`115`), Utopia's 11 benchmark harnesses vs. `Suite 15` (`ISSUE-129`–`134`, `147`), and an **issue-by-issue action matrix**.
