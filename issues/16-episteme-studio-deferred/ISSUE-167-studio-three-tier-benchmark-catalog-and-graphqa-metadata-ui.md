# [ISSUE-167] Three-Tier Benchmark Catalog UI (`GraphQABenchmarkReference`, Tier Taxonomy & Portfolio Validation)

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-167` |
| **Domain / Category** | `16-Episteme Studio` — Three-Tier Benchmark Portfolio UI |
| **Target Package(s)** | `packages/episteme-studio/src/episteme_studio/` (`domain/evaluation.py`, `adapters/evaluation/benchmark_catalog.py`) + `packages/episteme-studio/frontend/src/panels/evaluation/catalog/` (`BenchmarkCatalogPage.tsx`, `BenchmarkRegistryTable.tsx`, `BenchmarkDetailView.tsx`, `BenchmarkDataViewer.tsx`, `PreFlightLinterRail.tsx`) |
| **Priority** | **Medium** *(Closes the open three-tier portfolio catalog UI criterion in `ISSUE-133`)* |
| **Status** | `Open` |
| **Prerequisites** | Suite 15 (`ISSUE-132`, `ISSUE-134`), [ISSUE-133](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md) |
| **Related Issues** | [ISSUE-160](resolved/ISSUE-160-studio-suite15-scorecard-and-graphqa-contract-alignment.md), [ISSUE-162](resolved/ISSUE-162-studio-stage-ablation-workbench-and-job-execution.md) |

---

## 1. Problem Statement

The Studio backend ([`benchmark_catalog.py`](../../packages/episteme-studio/src/episteme_studio/adapters/evaluation/benchmark_catalog.py)) now discovers, previews, and validates resources across all three Suite 15 tiers (`tier1_external`: SciERC, Re-DocRED, Text2KGBench, SciFact, Arg-Microtexts XML, AbstRCT BRAT; `tier2_graph_qa`: `*.graphqa.json` `GraphQABenchmarkReference`; `tier3_stnb`: STNB JSON-LD + competency YAML) including companion-file validation (`companion_content`).

On the frontend, however ([`BenchmarkRegistryTable.tsx`](../../packages/episteme-studio/frontend/src/panels/evaluation/catalog/BenchmarkRegistryTable.tsx) and `BenchmarkDetailView.tsx`):
1. The registry table only exposes specialized UI metadata for `structuralist`, `retrieval`, and `extraction`—not **Suite 15 Tiers (`tier1_external`, `tier2_graph_qa`, `tier3_stnb`)** or availability status (`available`, missing companion file diagnostics).
2. [`GraphQABenchmarkReference`](../../packages/episteme-contracts/src/episteme_contracts/evaluation.py#L1099-L1129) fields (`corpus_regime`, `upper_bound_kind`, `canonical_closed_book_mask` presence/size, `canonical_mask_reader_fingerprint`) are not projected into `BenchmarkDescriptor` or shown in `BenchmarkDetailView` / `BenchmarkDataViewer`.
3. `PreFlightLinterRail` / validation UI does not support supplying optional `companion_content` (needed for paired SciFact corpus, Re-DocRED `rel_info`, Text2KGBench ontology, or AbstRCT `.txt` checks).

---

## 2. Target Scope & Deliverables

1. **Catalog Metadata Projection (`domain/evaluation.py`, `benchmark_catalog.py`):**
   - Project `GraphQABenchmarkReference` metadata (`corpus_regime`, `upper_bound_kind`, `has_canonical_closed_book_mask`, `canonical_mask_reader_fingerprint`, item count) into `BenchmarkDescriptor` when `dataset_type == "graph_qa"` (pure read plane, zero `episteme_eval` import).
2. **Tiered Catalog Table & Detail Specialization (`BenchmarkRegistryTable.tsx`, `BenchmarkDetailView.tsx`, `BenchmarkDataViewer.tsx`):**
   - Add tier filter pills (`All`, `Tier 1 · External`, `Tier 2 · Graph-QA`, `Tier 3 · STNB`) and availability badges (`Available` vs. `Missing Resource`).
   - Display `GraphQABenchmarkReference` badges (`corpus_regime`, `upper_bound_kind`, `ClosedBook` mask fingerprint) and Tier 1 dataset-specific preview formatting (Arg-Microtexts EDU/ADU & `und`/`add`, AbstRCT discontinuous spans, SciFact verdict + rationale sentences, Re-DocRED clusters, Text2KGBench ontology checks).
3. **Companion-Aware Validation UI (`PreFlightLinterRail.tsx`):**
   - Allow attaching optional `companion_content` when validating paired benchmark files via `POST /api/evaluation/benchmarks/validate`.

---

## 3. Acceptance Criteria

- [ ] `BenchmarkRegistryTable` filters cleanly by Suite 15 tier and accurately indicates local file/companion availability.
- [ ] `BenchmarkDetailView` and `BenchmarkDataViewer` surface `GraphQABenchmarkReference` memorization-regime and upper-bound metadata plus Tier 1/2/3 record previews.
- [ ] `PreFlightLinterRail` supports companion-aware validation for SciFact, Re-DocRED, Text2KGBench, and AbstRCT without `[worker]`.
- [ ] Backend catalog/isolation tests and frontend `npm test && npm run build` pass.
