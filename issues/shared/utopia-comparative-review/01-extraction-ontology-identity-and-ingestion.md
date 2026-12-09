# 01 — Extraction, Ontology, Identity & Document Ingestion

> **Scope:** Compares Utopia's open-extraction + schema-late alignment (`ADR 0044`, `0051`, `0053`, `0061`, `0070`, `0071`, `0073`), entity resolution (`ADR 0041`), and `utopia-ingest` against EpistemeX's Stage 1–5 pipeline, `SchemaConfig`, `EntityConception` (`ADR-0023`/`0024`), and planned `ISSUE-135`, `ISSUE-136`, and `ISSUE-139`.

---

## 1. Schema-Late Open Graph vs. Schema-First Constrained Decoding

### 1.1 How Utopia Works (`ADR 0044`, `0053`, `0061`, `0073`)
Utopia executed a hard architectural pivot on 2026-09-16 (`#731`, `#735`, `#736`): it **deleted write-time ontology binding completely** and split extraction into three layers (`crates/utopia-extract/src/open.rs`, `crates/utopia-server/src/{extraction_open,type_alignment,phrase_alignment}.rs`, `crates/utopia-store/src/materialize.rs`):

1. **Open Graph (`facts.layer = 'open'`, `predicate_id = NULL`):** Extraction runs at `temperature = 0` with **zero ontology, zero document date, and zero date math** in the prompt. It stores the document's exact wording (`phrase`), `known_as` name facts, `statement_qualifiers` (role word + `(fact_id, role, chunk_id)` per `ADR 0070`), and verbatim `time_mentions`.
2. **Ontology (Human-Signed Contract):** Cold-starts empty (or loads 5 built-in packs: `schema.org`, `W3C Org`, `PROV-O`, `FOAF`, `IOF Core`; single-file OWL; or bilingual `scenario_packs` per `ADR 0073` containing aligner-ready definitions and accepted `competency_questions`).
3. **Typed Graph (`facts.layer = 'typed'`):** Projected downstream by a two-stage alignment pipeline + deterministic `materialize.rs`:
   - **Stage 1 — Kind-Word $\to$ Class (`type_alignment.rs`):** Batched (20 kind words/call, glossary written once per batch), top-10 embedding shortlist (or full list if $\le 60$ classes), **dual-vote agreement with reversed candidate order** to cancel LLM position bias, projecting onto `entities.type_id` without overwriting `type_source = 'human'`.
   - **Stage 2 — `(phrase, subject_class?, object_class?, object_is_value)` $\to$ Property (`phrase_alignment.rs`):** Enforces structural domain/range filtering across the class-hierarchy closure (explicitly stating `fits by inheritance: <child> is a subclass of <ancestor>` in the prompt—without that explicit line, models returned `null`, `#801`/`#807`). Unbound endpoints admit *only* properties with undeclared domain/range (preventing a generic `value` attribute from swallowing NVDA cash-flow rows, which previously sank judge accuracy to `59%`). Also runs dual-vote reversed-order agreement, handles `state` single-date `marks` (`start | end | none` + `end_after_period`), and supports deterministic `declared_relation` binding for pushed `statements` (`#1242`).
   - **Basis Fingerprinting (`ADR 0053`):** Replaced fragile timestamp staleness checks. Every agent binding stores a SHA-256 `basis` over endpoint ancestor closures, `object_is_value`, and the candidate shortlist + each candidate's `updated_at`. Kind-word alignment reads inside `REPEATABLE READ, READ ONLY` and locks candidates `FOR SHARE` on write, discarding stale LLM replies if the ontology changed mid-flight. Human decisions carry no `basis`, are never overwritten, and commit with `materialize_typed` in the **same DB transaction** (`ADR 0051`).
   - **Implication Rules & Hardened Errata (`ADR 0044` d3/d7):** Aligner proposes implication rules (e.g., `"British film"` $\to$ `country_of_origin`), `read_phrases` caches per-phrase answers once, and an Errata Agent reviews typed facts per doc—hardened after early runs retracted valid facts so retractions/revisions require **both a structural flag (`domain`, `range`, `name_absent`, `no_date`) AND an independent second vote** (isolated prompt without pass-1 reasons).

### 1.2 Empirical Evidence & The Hidden Cost Failure Mode
Utopia's measurements expose both why open extraction wins on grounding and why pure-LLM post-hoc alignment fails on cost:

- **Grounding win (`10 Re-DocRED docs`, calibrated judge):** Open compact prompt achieved **98.6% stated, 1.4% misworded, 0% not-stated** (`0/333` hallucinations across two open prompts) vs. write-time ontology prompting at **74.4–79.8% stated, 15.8–16.7% misworded, 4.4–9.0% not-stated** (where closed relation lists forced models to hallucinate, e.g., typing awards as genres). Across `16/18` rollout corpus-rounds, `not_stated <= 2%`.
- **Token-cost blowup (`100 Re-DocRED docs`, `2026-09-25` & `2026-09-30`):** Utopia's schema-late target was `<= 6,000` tokens/doc. Actual cost was **31k–48k tokens/doc** on a fresh KB and **25k–42k** on a warm KB (only **13–18% amortization**, because batch 2 introduced ~9–10 new open phrase signatures per short 270-token document, each costing ~1.4k tokens across two bias-mitigating votes, while entity adjudication *grew* from 102 to 208 calls). Disabling thinking (`none`) still cost **19k–22k tokens/doc** (**3–3.7× over target**) while degrading recall/precision stability. Utopia explicitly admits general prompting cannot close this gap.
- **Reasoning cap trap:** Setting `reasoning_effort = low` reduced chunk latency (`150s → 115s`) but cut statements (`885 → 729`), spiked missed table figures (`2% → 16%`), doubled ungrounded quotes (`46 → 107`), and nearly doubled misworded statements (`3.7% → 6.9%`).
- **Ontology edit fanout:** Because `basis` hashes candidate lists, editing one ontology property can reopen prior `none` agent decisions on that side of the KB, triggering 2 LLM votes per reopened signature.

### 1.3 Synthesis for EpistemeX (`SchemaConfig`, `DecisionEngine`, `ISSUE-139`)
- **Do NOT copy** Utopia's pure-LLM dual-vote post-hoc alignment loop; EpistemeX's **conformal System-1 `DecisionEngine` (`Jev`)** + `SchemaConfig` already solves high-throughput typed classification at `70–500ms` without burning `19k–48k` tokens/doc.
- **DO adopt** Utopia's **open-fallback preservation** inside `ISSUE-139`: when `ISSUE-139`'s `OpenWorldNewNode` or an out-of-vocabulary relation/predicate appears, retain a nullable canonical `predicate_id` + verbatim `surface_predicate` + verbatim `quote` instead of forcing an `OTHER`/`RELATED_TO` schema distortion or silently dropping the edge.
- **DO adopt** Utopia's **schema-alignment anti-bias tactics** wherever EpistemeX *does* use LLMs for schema mapping or type disambiguation: explicit inheritance explanations (`fits by inheritance`), dual-order or option-name (never letter-ID) selection, and `basis`-style SHA-256 invalidation hashes.

---

## 2. Extraction Contract Hygiene & Drop Telemetry

| Mechanism | Utopia (`crates/utopia-extract/src/open.rs`, `extraction_drops.rs`) | EpistemeX (`episteme-pipeline`, `ISSUE-135`, `ISSUE-139`) | Assessment & Action |
|---|---|---|---|
| **Quote positioning** | **Quote-first** (`s: [quote, subject, phrase, ...]`). Putting quote in slot 0 reduced prose `misworded` (`9% → 6%`) and prose failing standalone readability (`11% → 5%`) on NVDA (`#748`). | `TextAnchor.verbatim_quote` exists, but extraction schemas do not universally enforce quote-first ordering before claim fields. | **Adopt:** Put `verbatim_quote` first in extraction Pydantic schemas (`ISSUE-135` / Stage 2 & Stage 6). |
| **Entity referencing in dense chunks** | **Named sides (`subject`, `object` strings), zero integer IDs.** Testing integer IDs caused **10–14% misworded** vs. **2–7%** with names on dense passages (`#731`). | `ner_extractor.py` uses free-form IDs (`subject_id`) causing typo drops; **`ISSUE-139` proposes `E01..E32` integer/slot IDs** inside `ExistingNodeRef`. | **Urgent Warning:** `ISSUE-139`'s `E01..E32` slot IDs risk repeating Utopia's `#731` ID-mixup bug on dense scientific prose. Benchmark `E01..E32` vs. exact surface-name enum values before committing. |
| **Generic / common nouns** | **`named = 1` vs. `named = 0` (`create_described`)**: entities like "the company", "patients", "各部门" have `description` and **no `known_as` name fact**, preventing generic-noun hub collapse across docs (`#736`, `#743`). | `_stable_entity_id(label, name)` collapses identical strings; `ISSUE-135` adds salience & `local_gloss`, but **lacks an explicit `named` vs. `described-only` gate**. | **Adopt in `ISSUE-135`:** Add `is_named_referent: bool` so non-named contextual roles stay document/chunk-scoped and never enter global resolution. |
| **Irrealis / conditional mood** | **`qualifiers["mood"]`** captures verbatim words (`will`, `should`, `expected to`, `要`), excluding reporting verbs (`said`); alignment **never materializes** mood-tagged statements as typed facts (`#745`). | `TheoryAtom` has `IntensionalMode` (`hypothetical`, `attributed`, `counterfactual`), **but L2 triples (`L2Triple`) lack mood/modality gating**. | **Adopt:** Propagate `mood`/irrealis markers onto `L2Triple` / `ISSUE-137` so planned/hypothetical claims aren't treated as factual L2 assertions. |
| **Drop observability** | **15 explicit reason codes** persisted in `extraction_drops` (`truncated_reply`, `malformed_item`, `quote_not_in_chunk`, `subject_not_declared`, `object_is_value`, `attr_datatype`, etc.). | `ner_extractor.py` **silently discards** missing-ID relations (`if subj_id is None or obj_id is None: continue`). | **Adopt Immediately:** Emit structured `ExtractionDropRecord` sidecar artifacts on every Stage 2/3/6 drop. |
| **Streaming & loop defense** | Streamed responses with silence-based 300s read timeout, `max_tokens = 65536`, and **5-repeat byte-period (`>= 30` bytes) loop abort** (`#1301`) + prefix repair (`repair_truncated_compact`), saving ~60% wasted tokens on `qwen3-8b` loops. | `StructuredLLM` (`llm/structured.py`) handles JSON sanitization & retries, **no streaming repetition-loop breaker** documented. | **Adopt:** Add streaming repetition-loop guard and truncated-prefix salvage to `StructuredLLM` (especially for local/open-weight models). |

---

## 3. Identity & Entity Resolution (`ADR 0041`, `0071` vs. `ADR-0023`/`0024`, `ISSUE-135`)

### 3.1 Where Utopia Is Stronger
1. **Names as Bitemporal Claims (`ADR 0041`):** Retiring static `entities.aliases` in favor of `known_as` value facts gives every alias verbatim quote provenance, world validity (`when` a company changed its name), and record time.
2. **"Three Holes, One Corpus" (`docs/pipeline.md`):** On *Sherlock Holmes*, fixing one bug exposed the next (`14 → 37 → 47 → 57` merges):
   - Type-compatibility checks must explicitly allow same-type pairs (`person × person`).
   - Alias recall must index historical aliases after merges (otherwise merging `Holmes` destroys the bridge between `Mr. Holmes` and `Sherlock Holmes`).
   - **Merge-Redirect Invariant:** When merging `A → B`, pending candidate pairs involving `A` must be **redirected to `B`**, never marked closed/superseded (because containment recall only fires on creation). EpistemeX should verify `CanonicalizationArtifact` / Stage 4 preserves this transitivity.
3. **`numbers_differ` Blocking Guard (`#1104`):** Suppresses candidate pairs like `migration 394` vs. `migration 395` (`0.94` embedding cosine) whenever embedded numerals differ. High-value, zero-cost addition for EpistemeX Stage 2/4 (`Experiment 1` vs. `Experiment 2`, `Phase I` vs. `Phase II`, `Theorem 3.1` vs. `Theorem 3.2`).
4. **Source-Declared Identities (`ADR 0071`):** When an authoritative feed declares `names = "identity"` (analogous to EpistemeX `ISSUE-136`'s `external_ids`: `doi`, `orcid`, `wikidata`, `gnd`, `sep`), exact matching bypasses probabilistic embeddings, skips `name_vectors`, and **blocks automatic LLM merges** (`escalate_identity`), stopping small models from merging distinct sub-items (e.g., methods into files).

### 3.2 Where Utopia Falls Short (and EpistemeX Leads)
- **Utopia's unbuilt `ADR 0041` Cuts 3–4 / `ADR 0044` Cut 4:** Despite elegant design docs, `crates/utopia-store/src/resolution.rs` **still executes greedy write-time `resolve_mention`** using `profile_embedding` (`SIM_ATTACH = 0.55`, `SIM_NEW = 0.35`), hardcoded CJK/EN suffix lists (`GENERIC_SUFFIXES_CJK`, `GENERIC_WORDS_EN`), and `name_shape` (blind to Chinese names). As Utopia admits, `profile_embedding` mixes passage topic with entity identity.
- **EpistemeX's Polysemy & Conformal Lead:** Utopia relies on `disjointWith` + manual/LLM splits for homonyms (`"张伟"`), having no concept of **perspective-isolated sense stratification**. EpistemeX's `EntityConception` (`ADR-0023`), spherical dispersion splitting (`ADR-0024`), and `ISSUE-135`'s fused `local_gloss + envelope` embedding with conformal two-level polysemy gating (`SAME_SENSE_DIFFERENT_ASPECT` vs. `INCOMPATIBLE_POLYSEMOUS_SENSE`) are mathematically cleaner and strictly superior for scientific terminology (*"force"* in Newtonian vs. institutional theory).

---

## 4. Document, Table & Multimodal Ingestion (`utopia-ingest` vs. EpistemeX Stage 1)

This is **EpistemeX's single largest engineering deficit**. Currently, `episteme-contracts` defines `bbox`, `page`, `table_id`, `table_row`, `table_col`, `figure_id`, and `formula_id` on `TextAnchor`, and `epistemetrics/grounding.py` has scoring hooks for them—**yet `phase1_foundation/adapters/` implements only `TexAdapter` (Pandoc), `MarkdownAdapter`, and `PlainTextAdapter`**.

Utopia's `crates/utopia-ingest/src/` offers a battle-tested, pure-structural (zero-vocabulary-list) blueprint:

1. **Structural Grid Rendering (`table.rs::lift_tables`, `parsers.rs::render_grid` / `render_records`):**
   - Renders HTML/DOCX/XLSX/CSV tables *before* Markdown conversion by resolving `colspan`, pruning spacer columns, re-attaching detached currency/sign cells (`$`, `)`), inheriting stacked headers across page-break continuations, and folding structural `Section` rows (` › `) into row labels.
   - Emits one self-contained row per line under real column headers. On NVDA earnings filings, this cut chunk count (`52 → 32`) and eliminated **all headerless table chunks** (`0`).
   - *Important reality check:* Utopia admits **PDF text layers still carry no table structure** (only scanned PDFs routed through MinerU arrive as pipe tables). For EpistemeX's scientific PDF corpus, pairing PyMuPDF/Docling/MinerU layout extraction with Utopia's structural `render_grid` line serializer solves both text and scanned PDFs.
2. **300-Token Zero-Overlap Block Chunker (`chunker.rs`):**
   - `BUDGET_TOKENS = 300` (`cl100k`), **zero overlap**, never splits a table row, ignores horizontal rules (`Kind::Rule`) as page breaks so split tables rejoin, and injects context structurally via **heading breadcrumbs** + up to `CAPTION_RUN_MAX = 5` caption paragraphs attached to every table chunk + repeated headers on continuation chunks.
   - *Measured lesson:* Raising Utopia's chunk budget to `1,000` tokens dropped NVDA recall from `45/52` to `36/52` because LLM extraction output completeness degrades on dense chunks.
   - *Known gap in Utopia:* `300` `cl100k` tokens shrinks Chinese prose context substantially relative to 1,200 chars and remains unmeasured.
3. **Scan vs. Broken-CMap PDF Detection (`parsers.rs`):**
   - Inspects PDF content streams (`lopdf` glyph operators `Tj`/`TJ`/`'`/`"`) to separate true image scans (routed to OCR) from text PDFs with corrupt CMaps (hard error instead of silent OCR or garbage extraction).
4. **Origin-Aware Epistemic Ceilings (`ADR 0040`):**
   - Every chunk records `origin ∈ {stated, ocr, transcribed, described}` plus origin-specific byte/time `anchor` metadata and never mixes origins inside one chunk. Crucially, `described` chunks (images/charts) carry an epistemic ceiling: they cannot auto-close timelines (`temporal.rs`). EpistemeX should adopt identical `origin`-based credibility ceilings inside `ISSUE-136`.
5. **Structured Direct-Push Bypass (`ADR 0054` `statements` source):**
   - Allows external tools/pipelines to push pre-parsed `{external_id, doc_time, deleted, e, s, n}` payloads verbatim through the exact same resolution, evidence, qualifier, and drop pipeline while bypassing chunking/LLM extraction (and skipping embeddings `#1375`). Directly useful for EpistemeX when ingesting pre-parsed benchmarks (`SciERC`, `Re-DocRED`, `Text2KGBench`) or structured scientific catalogs.
