# 03 — Hybrid Querying, Agents, Mounted Data & Scientific Benchmarking

> **Scope:** Compares Utopia's search & graph retrieval (`utopia-search`, `ADR 0035`), agent harness & MCP (`ADR 0014`, `0015`, `0042`, `0046`, `0063`, `0067`), lakehouse SQL & actions (`ADR 0018`, `0034`, `0036`, `0050`), and empirical benchmark suite (`scripts/bench/`) against EpistemeX's open `ISSUE-140` (Query), `ISSUE-141`–`143` & `146` (Knowledge Agents, Memory & Dialogue), `ISSUE-115` (Type-B Empirical World Models), and `Suite 15` (`ISSUE-129`–`134`, `147`).

---

## 1. Hybrid Search & Graph Retrieval (`ISSUE-140`)

EpistemeX's `ISSUE-140` (Requirements & Integration Only — Solution Open) documents two major limitations in today's `ArtifactSubgraphReader`: (1) unweighted $k$-hop BFS explodes on hub nodes with no ranking or token budget, and (2) `vector_search` queries **only `L1Chunk`** embeddings, silently returning `[]` for `L2Entity`, `EntityConception`, and `TheoryAtom`.

Utopia (`crates/utopia-search/src/lib.rs`, `crates/utopia-server/src/{retrieval,api/tools_graph}.rs`, `ADR 0035`) provides directly transferable engineering patterns:

1. **Hybrid BM25 + Dense Vector RRF (`k = 60`):**
   - **Lexical leg (`Tantivy`):** Manually tokenizes queries and builds `Occur::Should` `BooleanQuery` (bypassing `QueryParser`, which turns multi-term queries into strict phrases and destroys recall), paired with pre-fusion source/document filters (`TermSetQuery`) and synchronous manual reader reloads on commit.
   - **Dense vector leg (`pgvector` `ADR 0035`):** Builds dimension-specific partial expression HNSW indexes asynchronously (`WHERE vector_dims(col) = N`, falling back to exact scan above `2000` dims). Crucially, Utopia caught a subtle query-planner trap: parameterized dimension casts caused `sqlx`'s generic plan cache to abandon HNSW after 5 runs, and default `hnsw.scan_mem_multiplier = 1` dropped `recall@10` to `0.705` on 1% tenant subsets (`scan_mem_multiplier = 4` + `iterative_scan = relaxed_order` restored `1.0`).
   - **Deterministic RRF (`rrf_fuse_scored`):** Uses `k = 60.0` with deterministic `id.cmp` tie-breaking so hash iteration order never perturbs cutoffs—critical for EpistemeX's `Fingerprintable` determinism invariant (`ISSUE-140`).
2. **Unified Graph Tool Surface (`tools_graph.rs`):**
   - Single implementation backing both Chat and MCP: `find_entities`, `entity_facts`, `neighbors` (grouped by predicate), `timeline` (ordered by world time), `paths_between`, and `changes`, with `offset`/`next_offset` pagination and acceptance of either UUID or entity name (eliminating wasted lookup turns).
   - **Clean split between narration and machine provenance:** Chat gets inline `[n]` citations linked to verified verbatim quotes (never citing derived edges directly—citing their premises instead), while MCP returns clean text + full ledger UUIDs and origins in `structuredContent`.
3. **Utopia's Temporal Search Gaps (Do NOT Replicate in `ISSUE-140`):**
   - Utopia's `Tantivy` index is **"now"-only** (superseded chunks disappear from lexical recall even when querying historical `as_of`), chunk search takes `as_of` only (never world time `at`), and `GET /entities/{id}` lacks `at`. `ISSUE-140`'s offline `ArtifactSubgraphReader` / multi-layer query subsystem can easily avoid these gaps because EpistemeX preserves immutable `L1Chunk`s and `ArtifactEnvelope`s per run.

---

## 2. Knowledge Agents, MCP & Mounted Structured Data

### 2.1 Agent Control Loop & Harness Hygiene (`ADR 0042`, `0063` → Informs `ISSUE-141` & `ISSUE-146`)
Utopia replaced a brittle 1,100-line hand-rolled loop (whose heuristic `STALL_NUDGE` / `DONE` self-check fired 4/15 turns and hallucinated `DONE` every time) with `rig-core` hooks (`crates/utopia-server/src/api/{agent,chat_finalization,chat_context}.rs`):

- **Structural Budget & Termination Hooks:**
  - `on_completion_call` enforces `tool_choice: required` until $\ge 1$ tool executes (forcing trivial greetings through an explicit `no_evidence_needed` tool), then cuts off cleanly at turn budget (6 tool turns) *before* provider I/O.
  - **Tool-Free Finalization Turn (`Turn 7`, `chat_finalization.rs`):** Hands the final answer synthesis to an independent tool-free call fed a bounded (`<= 1 MiB`), explicitly untrusted JSON evidence bundle + resolved entities + failed tool outcomes, with at most 1 format-repair retry.
  - **Streamed Raw Markup Guard (`#937`):** Buffers streamed lines matching raw tool-control tokens (`<DSML...>`, `<｜tool▁call▁begin｜>`) outside Markdown fences so malformed model control strings never leak or auto-execute.
  - **1-Shot `ContextTooLong` Recovery (`chat_context.rs`):** Separates token-overflow errors from schema `400/422` errors; halves message history once without re-running tools.
  - **Cancellation Race Guard (`ADR 0063`):** Binds active runs to a generation ID so delayed user cancellations never abort a subsequent turn.
- **Direct fit for `ISSUE-141` / `ISSUE-146`:** While `ISSUE-146` supplies the *epistemic* Walton–Krabbe Dialogue Control Layer and `CommitmentStore`, `ISSUE-141` agents will still need `ADR 0042`-style *operational* structural hooks (explicit exit tool, tool-free synthesis turn, markup leak guard, and context-trim recovery).

### 2.2 Streamable HTTP MCP & "Nod"-Gated Writes (`ADR 0014`, `0015`, `0046`)
- **Minimal Stateless MCP (`api/mcp.rs`):** Exposes 11 read tools + 1 nod-gated write tool (`remember`) over Streamable HTTP (`application/json`, `202 Accepted` for notifications), re-checking scoped personal tokens against live role permissions on every request and withholding SQL execution (`query_data`) over MCP due to confused-deputy risk.
- **Agent Write Safety (`pending_facts`):** Because `remember` writes into an isolated `pending_facts` staging table rather than live `facts`, MCP agents can propose observations without risking unverified graph corruption—a cleaner boundary than mutating `EpistemicCurationLedger` directly.
- **Deliberate Refusal of Embedded App Runtimes (`ADR 0046`):** Utopia explicitly refuses to build an in-app plugin/container sandbox, treating MCP + RDF export as the external integration surface.

### 2.3 Mounted Structured Data (`ADR 0018`, `0036` → Blueprint for `ISSUE-115` Type-B World Models)
EpistemeX's `ISSUE-115` proposes **Type-B Empirical World Models** compiling empirical/mechanistic claims into a `TransitionGraphIR` (and explicitly banning arbitrary Python `exec()`). Yet `ISSUE-115` currently lacks an adapter for querying real external empirical datasets (CSV/Parquet/DuckDB/Postgres). Utopia's `query_engine/` + `ADR 0036` provides the exact blueprint:

1. **4-Gate Read-Only SQL Engine (`crates/utopia-server/src/query_engine/mod.rs`):**
   - **Gate 1:** Dialect-specific AST validation (`sqlparser`) admitting **exactly one `SELECT`/`WITH` query** (rejecting DDL/DML/multi-statement).
   - **Gate 2:** Outer `LIMIT` wrap (`ROW_CAP + 1` to detect truncation).
   - **Gate 3:** Read-only DB session + strict statement/poll timeouts + explicit proxy bypass on loopback.
   - **Gate 4:** Column-order-preserving JSONL serialization that keeps `> 15`-digit decimals as strings to prevent `f64` precision loss.
2. **Schema-as-Non-Extracted Context (`ADR 0036` D7):** Mounting schemas with `extract = false` (indexed for retrieval, never fed into entity/relation extraction) cut bogus column-name entities from **93 $\to$ 12** on Utopia's `wide` schema.
3. **Benchmarked Reality Check:** On Utopia's 55-column `wide` schema, blind automated schema exploration scored **0/18**; adding a 1-page Markdown conventions doc jumped accuracy to **14/18**, and seeding 27 human-confirmed concept definitions reached **17–18/18** (`scripts/bench/mappings.mjs`, `ask.mjs`). Also note Utopia's own gaps: `Databricks` and `Snowflake` drivers are only wiremock-tested (`#241/#242`), HTTP engines omit PK/FK metadata, and automated table-to-ontology alignment (`#554`/`#556`) remains unbuilt.

### 2.4 Proposed Capabilities in Utopia (Not Yet Built)
- **At-Most-Once Action Dispatch (`ADR 0050`, doc-only):** If `ISSUE-141` Knowledge Agents ever execute external non-idempotent API/simulator calls, Utopia's `ADR 0050` 5-state machine (`prepared → dispatching → response_received | outcome_unknown`, `not_sent`, `UNIQUE NULLS NOT DISTINCT` request ID, zero automatic retry) is the right safety boundary.
- **Per-Task Model Routing (`ADR 0067`, accepted/unbuilt):** EpistemeX (`PipelineBuilder` `ModelPorts` + `DecisionEngine`) is already ahead of Utopia's single workspace-wide `chat_*` endpoint here.

---

## 3. Benchmarking & Evaluation Methodology (`scripts/bench/` vs. `Suite 15`)

EpistemeX's `Suite 15` (`ISSUE-127`–`134`, `147`) is architecturally stronger than Utopia in **formal contract isolation (`RunSnapshot` SRP views), deterministic 3-pass Hungarian alignment (`OptimalBipartiteAligner`), statistical rigor (cluster block bootstrap CIs + Holm-Bonferroni + $N<20$ guard), and schema-agnostic 5-condition Graph-QA (`ISSUE-134`)**.

However, `episteme-eval` WP-3..WP-6 (`ISSUE-129`–`134`) are **not yet built**, whereas Utopia's 11+ scripts under `scripts/bench/` have already run thousands of evaluations and uncovered **seven concrete empirical failure modes** that EpistemeX should fix in `Suite 15` right now:

| # | Empirical Pitfall Discovered in Utopia (`scripts/bench/`) | Impact on Utopia's Numbers | Concrete Fix Needed in EpistemeX `Suite 15` |
|---|---|---|---|
| **1** | **Single-call judge taxonomy collapse (`judge_open.mjs`, `docs/design/prior-work.md` #8)** | Rewording 3 classes as 4 in one prompt collapsed `misworded` from **5.0% $\to$ 0.8%** on the *exact same 909 statements*; asking for error kind (`extrapolated \| contradicted`) in the same call dropped it to **2.1%**. | Enforce **strict two-pass evaluation** in `EvaluationRubric` / `NLIVerifier` / `ISSUE-129`: Pass 1 judges primary correctness/support only; Pass 2 sub-classifies errors separately without altering Pass 1. |
| **2** | **Unjudged denominator dilution (`judge_open.mjs`, `#1518`)** | Failed judge API batches or skipped items previously lowered error rates silently (allowing 100%-failed runs to "pass"). | Track `unjudged_count` explicitly in `EvaluationReport` (`ISSUE-127`/`129`), exclude from denominators, and fail any run where `evaluated == 0`. |
| **3** | **Missing zero-LLM structural numeric coverage (`figures.mjs`)** | Caught prose vs. table figure drops (`0–1/35` prose, `7–18/451` table) and exposed `reasoning_effort=low` regression (`2% → 16%` missed figures) with zero LLM cost. | Add a deterministic regex/unit numeric coverage scorer (`figures.mjs` pattern) inside `ISSUE-129`'s `LiteralMeasurementEvaluator` / `GraphHealthCheck` (move from Phase B to Phase A). |
| **4** | **Unattributed graph wins in Graph-QA (`competency.mjs`)** | Without auditing SSE tool steps (`via`: `graph \| text \| both \| none`), answers solved from raw text falsely inflate graph/ontology credit. | Add **`retrieval_channel_attribution` (`graph \| text \| both \| none`)** into `ISSUE-134` `GraphQAReasoningEvaluator` so $\Delta_{\text{L3-L2}}$ and $\Delta_{\text{RAG}}$ prove the graph actually supplied the evidence. |
| **5** | **Coupling graph correctness with LLM narration/tool-use (`temporal.mjs`, `ask.mjs`)** | Scoring only end-to-end chat conflates missing graph facts with bad agent tool calls or unit/rounding errors in prose (`sql_right` vs. `answer_right`). | Pair `ISSUE-134` end-to-end QA with a **deterministic `RetrievalView` / API-level correctness slice** (like `temporal.mjs` Ledger API vs. `--chat`) so retrieval/graph bugs are isolated from generator failures. |
| **6** | **Sample-size & temperature-0 variance traps (`recall.mjs`, `typed.mjs`, `agent.mjs`)** | At `temp = 0`: `recall.mjs` had `1σ ≈ 2.7/52` (`49/52` twice with disjoint misses); `typed.mjs` at `N=200` swung **±5–10 pp** (`70.6%` vs. `81.8%` at `N=600`); open statements had only ~60% exact set overlap across runs. | Require **`N >= 600`** for precision sampling and **`>= 2–3` runs per arm** + `Jaccard` set-overlap diagnostics in `ISSUE-132` (`run_from_stage()` & variance reporting). |
| **7** | **Empty-reply & negation substring traps (`temporal.mjs`)** | An SSE `.delta` vs. `.text` bug produced empty replies that trivially passed all 8 `expect: null` ("not present") questions; negation sentences ("no record shows X") triggered false positives on naive `not: ["X"]` checks. | In `ISSUE-134` `Abstention` / `DialecticalConflict` slices, treat empty answers as hard errors and verify negative expectations via NLI / clause polarity rather than naive substring absence. |

**One shared strength worth reinforcing:** Utopia's **Holmes no-answer-key rule** (refusing to score accuracy on pretraining-memorized texts) strongly validates `ISSUE-134`'s `ClosedBook`-stratified and post-cutoff (2025–2026) QA design, and Utopia's **multi-wave bitemporal mutation bench (`temporal.mjs`) + 13-amendment EDGAR lease bench (`lease_bench.py`)** are ready-made benchmark templates for EpistemeX's `TemporalTrajectoryView` (`ISSUE-127`/`129`).

---

## 4. Concrete Issue-by-Issue Action Matrix for EpistemeX

| EpistemeX Target | Recommended Addition / Amendment | Utopia Reference |
|---|---|---|
| **Phase 1 Ingestion (`phase1_foundation/adapters/`)** | Add HTML/DOCX/XLSX/CSV structural grid flattener (`render_grid` / `lift_tables`), `300`-token zero-overlap block chunker with heading/caption inheritance, PDF scan-vs.-CMap check, and `origin` epistemic ceilings. | `crates/utopia-ingest/src/{table,parsers,chunker}.rs`, `ADR 0040` |
| **`episteme-pipeline` Extraction & `ISSUE-139`** | Persist `ExtractionDropRecord`s (never silent `continue`), put `verbatim_quote` first, add streaming repetition-loop abort (`#1301`), and **A/B benchmark `ISSUE-139` `E01..E32` slot IDs vs. verbatim names** against `#731`'s 10–14% ID-mixup failure. | `open.rs`, `extraction_drops.rs`, `#731`, `#748`, `#1301` |
| **`ISSUE-135` (Stage-2 Polysemy & Salience)** | Add `is_named_referent` (`named=1` vs. `named=0` described-only entities), `numbers_differ` candidate blocker, and verify Stage-4 merge-redirect preserves pending pairs across transitive merges. | `ADR 0044`, `docs/pipeline.md` (Holmes), `#1104` |
| **`ISSUE-136` (Priors & Temporality)** | Upgrade from year-only integers to precision-tagged `TemporalBound`/`TemporalInterval` on nodes & edges (`valid_time`, `attested_from`/`to`, `ended_unknown`), upload-time ban, LLM-reads/code-computes + A/B/C grades, and `ADR 0071` merge-lock for `external_ids`. | `ADR 0019`, `0022`, `0045`, `0064`, `0071` |
| **`ISSUE-137` (Offline Constraint Engine)** | Run an **8-kind static `SchemaConfig` ontology self-check FIRST**; add `rules_disagree` per-rule aggregation; retain `mood` markers on L2 edges to prevent irrealis assertions. | `utopia-reason/src/ontology.rs`, `ADR 0017`, `#745` |
| **`ISSUE-111` / `115` (Suite 12 Verification & Type-B WM)** | Add `ExecutionGate` (`Identity`/`Contradiction`/`Derived`/`Answered`) + 2-revert fuse to verification cascades; ground Type-B `TransitionGraphIR` on a **4-gate read-only SQL engine** (`sqlparser`/`sqlglot`) + `extract=false` schema docs; version rules/IR (`ADR 0060`). | `execution_gate.rs`, `query_engine/mod.rs`, `ADR 0018`, `0027`, `0036`, `0060` |
| **`ISSUE-129`–`134` (`Suite 15` `episteme-eval`)** | Enforce 2-pass judge isolation, `unjudged` tracking, zero-LLM `figures.mjs` numeric check in Phase A, `via` routing attribution in `ISSUE-134`, API-vs.-agent decoupling, `N>=600` sample sizing, and multi-wave bitemporal/lease corpora. | `scripts/bench/{judge_open,figures,competency,temporal,ask,typed}.mjs`, `lease_bench.py` |
| **`ISSUE-140` (Unified Query Layer)** | Combine BM25 + dense vector RRF (`k=60`, deterministic `id.cmp` tie-break) over entities/conceptions/atoms/chunks with pre-fusion epistemic filters, avoiding Utopia's unversioned-Tantivy and missing-`at` gaps. | `utopia-search/src/lib.rs`, `ADR 0035`, `tools_graph.rs` |
| **`ISSUE-141` / `146` (Knowledge Agents & HITL)** | Pair `ISSUE-146` Walton–Krabbe dialogue control with `ADR 0042` structural hooks (`tool_choice: required`, `no_evidence_needed`, tool-free finalization turn, markup leak guard, `ContextTooLong` recovery), `consequences` preview, Streamable HTTP MCP + `pending_facts`-style nod isolation. | `agent.rs`, `chat_finalization.rs`, `mcp.rs`, `ADR 0014`, `0015`, `0028`, `0042`, `0046` |
| **Audit Export (New Optional Adapter)** | Add an offline `JsonLdProvenanceExporter` over `EpistemicStateView` emitting RDF 1.1 reification + PROV-O + explicit `FactConflict` / `AxiomViolation` (`criterion_changed`) + `DialecticalTension` / `VerificationVerdict`. | `rdf.rs`, `export_provenance_integrity.sql`, `ADR 0020`, `0062` |
