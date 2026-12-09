# Datasets Strategy

Episteme employs a **Three-Tiered Benchmark Portfolio** (`packages/episteme-eval/src/episteme_eval/benchmarks/`) designed to balance primary community-level NLP/KG validation against schema-agnostic end-to-end Graph-QA and bilingual (DE/EN) structuralist Theory-Net case studies.

---

## Dataset Selection Principles

1. **Three-Tiered Credibility:** Separate Tier 1 component-isolated external benchmarks ($N \ge 100$, closed `SchemaConfig`), Tier 2 end-to-end schema-agnostic Graph-QA (exposing cross-stage error compounding under memorization controls), and Tier 3 specialized L4 structuralist Theory-Net reconstructions.
2. **Full-Split Integrity (Zero `limit=5` Truncation):** All Tier 1–3 adapters load full evaluation splits by default (`limit=None`).
3. **Bilingualism (DE/EN):** Support both German and English scholarly corpora, including Peldszus & Stede GraPat XML (`de/` and `en/`) and public-domain German structuralist corpora (`Freud 1915`, `Wundt 1896`).
4. **Reproducibility & Open Licensing:** Favor permissive licenses (CC-BY, MIT, BSD) or Stand-Off Annotation (Pattern A) with SHA-256 verification via `scripts/fetch_stnb_corpora.py`.

---

## Three-Tiered Dataset Portfolio Matrix

| Tier | Dataset Name | Domain & Source | Lang | Primary Target Tasks & Scope | Status | Canonical Adapter (`episteme-eval`) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Tier 1** | **SciERC** | Computer Science & AI abstracts (Luan et al., 2018) | EN | Scientific NER, intra/cross-sentence RE, coreference (`l2_ner_re_coreference`) | `Active` | `benchmarks/scierc.py` (`load_scierc`) |
| **Tier 1** | **Re-DocRED** | Wikipedia documents (Tan et al., 2022) | EN | Cross-sentence global RE & `vertexSet` consolidation (`l2_cross_sentence_re_and_coreference`) | `Active` | `benchmarks/redocred.py` (`load_redocred`) |
| **Tier 1** | **Text2KGBench / KELM-sub** | Ontology-driven KG sentences (Mihindukulasooriya et al., 2023; Han et al., 2023; Ghanem & Cruz, 2025) | EN | Stage-2 sentence ontology conformance & cross-schema transfer (`l2_stage2_ontology_conformance`) | `Active` | `benchmarks/text2kgbench.py` (`load_text2kgbench`) |
| **Tier 1** | **Arg-Microtexts** | Argumentative discourse GraPat XML (Peldszus & Stede, 2015) | DE / EN | ADU, `SUPPORTS_ARG`, `ATTACKS`, `add` hyperedges, `und` undercutters (`l3_argument_hypergraph_de_en`) | `Active` | `benchmarks/arg_microtexts.py` (`load_arg_microtexts`) |
| **Tier 1** | **AbstRCT** | Biomedical RCT abstracts (Mayer et al., 2020) | EN | Scientific `MajorClaim`/`Claim`/`Premise` argument graphs (`l3_biomedical_argument_graphs`) | `Active` | `benchmarks/abstrct.py` (`load_abstrct`) |
| **Tier 1** | **SciFact** | Biomedical claims & abstracts (Wadden et al., 2020) | EN | Claim verification & rationale grounding (`l3_claim_verification_grounding`) | `Active` | `benchmarks/scifact.py` (`load_scifact`) |
| **Tier 2** | **QASPER** | Full NLP scientific papers QA (Dasigi et al., 2021) | EN | 5-condition Graph-QA (`ClosedBook`-stratified `e2e_schema_agnostic_graph_qa`) | `Active` | `benchmarks/graph_qa_benchmarks.py` (`load_qasper`) |
| **Tier 2** | **MuSiQue** | Compositional multi-hop QA (Trivedi et al., 2022) | EN | 5-condition Graph-QA (`ClosedBook`-stratified `e2e_multi_hop_graph_qa`) | `Active` | `benchmarks/graph_qa_benchmarks.py` (`load_musique`) |
| **Tier 2** | **Post-Cutoff / Counterfactual QA** | 2025–2026 papers & entity-anonymized splits | EN | True zero-memorization Graph-QA (`e2e_zero_memorization_graph_qa`) | `Active` | `benchmarks/graph_qa_benchmarks.py` (`load_post_cutoff_or_counterfactual_qa`, `anonymize_qa_bundle_counterfactual`) |
| **Tier 3** | **STNB (Newton CPM, Freud 1915 DE, Wundt 1896 DE, Festinger & Carlsmith 1959)** | Structuralist Theory-Nets (Balzer et al., 1987; Balzer & Marcou, 1989; Westmeyer, 1989) | DE / EN | Specialized L4 Bourbaki Theory-Net case study (`full_document_haystack` default & `oracle_span`) | `Active` | `benchmarks/structuralist.py` (`load_structuralist_benchmark`, `BOURBAKI_STNB_SCHEMA`) |
| **Planned** | **External Philosophy / Lexicon Extensions** | Unpacked external corpus adapters (PhilPapers / SEP / Philosophenlexikon) | DE / EN | Future corpus adapters once licensed splits are curated | `Planned` | — |

---

## Adapter Architecture (`BenchmarkBundle`)

Every adapter in `packages/episteme-eval/src/episteme_eval/benchmarks/` returns an immutable `BenchmarkBundle` (`benchmarks/base.py`) carrying:

1. **Injected `SchemaConfig`:** Closed benchmark ontology (`SCIERC_SCHEMA`, `build_redocred_schema`, `build_text2kgbench_schema`, `ARG_MICROTEXTS_SCHEMA`, `ABSTRCT_SCHEMA`, `SCIFACT_SCHEMA`, `BOURBAKI_STNB_SCHEMA`) or `DEFAULT_SCHEMA` for schema-agnostic Graph-QA.
2. **Typed Role-View Projections:** Direct zero-`episteme-pipeline` projections via `to_grounding_view()`, `to_knowledge_graph_view()`, `to_argument_graph_view()`, and `to_theory_net_view()`.
3. **Cluster & Provenance Lineage:** `document_ids` for document/query-level cluster block bootstrapping (`StatisticalComparisonEngine`), `dataset_fingerprint` (SHA-256), and optional `HumanCeilingReport` (pre-adjudication nominal $\alpha$ and unitizing span $\alpha_U$).

---

## Contamination Prevention & Memorization Controls

* **Canonical `ClosedBook` Stratification (Tier 2):** QASPER and MuSiQue pin a canonical `ClosedBookZeroContextRetriever` mask (`canonical_closed_book_mask` + `canonical_mask_reader_fingerprint`) separating `unmemorized_subset` from `overall`.
* **Post-Cutoff & Counterfactual Splits:** `load_post_cutoff_or_counterfactual_qa` enforces `publication_year >= 2025` for post-cutoff corpora and non-empty `anonymized_entity_map` for entity-anonymized counterfactual splits.
* **Stand-Off Annotation (Pattern A):** Copyrighted 20th-century texts (e.g., `datasets/stnb_festinger_carlsmith_1959.jsonld`) distribute only formal JSON-LD graph envelopes and character offsets, verified locally via `rtk uv run python scripts/fetch_stnb_corpora.py --verify`. Public-domain German corpora (`datasets/freud_unbewusste_1915_de.txt` and `datasets/wundt_grundriss_1896_de.txt`) are bundled directly under `datasets/`.

---

## Related Documentation

* **Structuralist Theory-Net Benchmark (STNB)**: [STNB Specification & Tasks](structuralist_theory_benchmark.md)
* **Evaluation Methodology & Scaffolding**: [Evaluation Methodology](evaluation_methodology.md)
* **Evaluation Harness Architecture**: [Evaluation Harness](evaluation_harness.md)
* **Empirical Construction Metrics**: [Empirical Metrics & Validation](metrics.md)
* **Reproducibility Practices**: [Reproducibility Practices](reproducibility.md)
