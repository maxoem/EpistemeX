# Structuralist Theory-Net Benchmark (STNB)

The **Structuralist Theory-Net Benchmark (STNB)** is an empirical, human-curated evaluation benchmark measuring the fidelity of automatically generated scientific **Theory Graphs** (Level 4 Evaluation) in **Episteme**.

> **Scope Framing:** STNB is explicitly scoped as a **Tier 3 specialized L4 Bourbaki/Theory-Net structuralist case-study benchmark** (`packages/episteme-eval/src/episteme_eval/benchmarks/structuralist.py`), complementing rather than substituting for Tier 1 external public NLP/KG benchmarks (`SciERC`, `Re-DocRED`, `Text2KGBench`, `Arg-Microtexts`, `AbstRCT`, `SciFact`) and Tier 2 end-to-end Graph-QA (`QASPER`, `MuSiQue`, post-cutoff/counterfactual corpora).

For the underlying mathematical foundations, Bourbaki structure species, and epistemology, see [Theory-Nets, Posets & Topologies](../concepts/theory_nets_and_topologies.md) and [Formal Graph Schema (TheoryNet)](../concepts/formal_graph_model.md).

---

## Benchmark Profile & Portfolio

STNB translates published formal structuralist reconstructions into JSON-LD ground-truth graphs anchored in primary German (DE) and English (EN) scientific literature, injecting **`BOURBAKI_STNB_SCHEMA`** (`TheoryElement`, `PotentialModel`, `ActualModel`, `PartialPotentialModel`, `Constraint`, `Paradigm`) so Stage 6/8 models predict Bourbaki classes directly rather than collapsing into `DEFAULT_SCHEMA`.

### Input Regimes

* **`regime="full_document_haystack"` *(Default)*:** Loads the complete unabridged primary source text, segments it into overlapping `L1Chunk` haystack windows, verifies all `Episteme:textAnchor` character spans against the full text (`full_text[charStart:charEnd] == verbatimQuote`), and tests Stage-1 chunking, distraction rejection, and cross-section linking.
* **`regime="oracle_span"`:** Constructs chunks strictly from isolated gold `verbatimQuote` spans (`evaluation_regime="oracle_span"` in `ProvenanceBinding`) to isolate Layer-3/4 structuralist abstraction from Stage-1 boundary errors.

### Corpus Breakdown Portfolio

| Theory Reconstruction | Domain | Primary Historical Source Text | Formal Monograph Reference | Lang | Status & Files |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Classical Particle Mechanics (CPM)** | Physics | Newton, *Philosophiae Naturalis Principia Mathematica* (1687) | Balzer, Moulines, & Sneed (1987, Ch. 2) | EN / LA | `Active (Pilot)` (`datasets/stnb_cpm_pilot.jsonld`, `datasets/newton_principia_1687.txt`) |
| **Theory of the Unconscious** | Psychoanalysis | Freud, *Das Unbewußte* (1915, unabridged IZP edition, 76k chars) | Balzer & Marcou (1989) | DE | `Active` (`datasets/stnb_freud_unbewusste_1915_de.jsonld`, `datasets/freud_unbewusste_1915_de.txt`) |
| **Structural Psychology** | Psychology | Wundt, *Grundriß der Psychologie* (1896, unabridged 1st ed., 783k chars) | Westmeyer (1989) | DE | `Active` (`datasets/stnb_wundt_grundriss_1896_de.jsonld`, `datasets/wundt_grundriss_1896_de.txt`) |
| **Cognitive Dissonance Theory** | Psychology | Festinger (1957); Festinger & Carlsmith (1959, DOI: `10.1037/h0041593`) | Balzer et al. (1987, Ch. 1); Westermann (2000) | EN | `Active (Pattern A)` (`datasets/stnb_festinger_carlsmith_1959.jsonld`, `datasets/stnb_cognitive_dissonance.jsonld`) |
| **Simple Equilibrium Thermodynamics (SETH)** | Physics | Carathéodory (1909); Giles (1964) | Balzer et al. (1987, Ch. 4) | EN / DE | `Planned` |

---

## Curation, Human Performance Ceiling & Stand-Off Protocol

1. **Formal Grounding (Human-Authored):** Formal Bourbaki models, specialization posets, and constraints originate strictly from peer-reviewed structuralist monographs (Balzer, Moulines, & Sneed, 1987; Balzer & Marcou, 1989; Westmeyer, 1989).
2. **Pre-Adjudication Scholar IAA (`compute_stnb_human_ceiling`):** `InterAnnotatorAgreement` (`packages/episteme-eval/src/episteme_eval/statistics/agreement.py`) computes nominal component-type **Krippendorff's $\alpha$** ($\alpha \ge 0.80$ acceptance; $0.67 \le \alpha < 0.80$ routed to committee adjudication) alongside character-continuum unitizing **$\alpha_U$** as the **Human Performance Ceiling** reported next to model scores.
3. **Stand-Off Annotation Protocol (Pattern A):** Public-domain corpora prior to 1929 (`Newton 1687`, `Freud 1915`, `Wundt 1896`) are bundled directly with SHA-256 verification. Copyrighted mid-20th-century texts (e.g., Festinger & Carlsmith 1959) distribute only JSON-LD structural envelopes and Fair Use anchors (`datasets/stnb_festinger_carlsmith_1959.jsonld`), verified locally via:
   ```bash
   rtk uv run python scripts/fetch_stnb_corpora.py --verify --corpus freud_unbewusste_1915_de
   rtk uv run python scripts/fetch_stnb_corpora.py --verify --corpus wundt_grundriss_1896_de
   ```

---

## Scoring & Usage (`episteme-eval`)

### Adapter & Sovereign Structuralist Evaluators

| Layer / Metric | Canonical Component (`packages/episteme-eval/` & `packages/epistemetrics/`) | Evaluated Property |
| :--- | :--- | :--- |
| **STNB Adapter** | `episteme_eval.benchmarks.structuralist.load_structuralist_benchmark` | Injects `BOURBAKI_STNB_SCHEMA`, defaults to `full_document_haystack`, verifies character anchors |
| **Class-Stratified Aligner** | `episteme_eval.alignment.OptimalStructuralistAligner` | 1-to-1 Kuhn-Munkres assignment across $\mathcal{M}_p, \mathcal{M}, \mathcal{M}_{pp}, GC, I_0, T$ |
| **Capability Subsumption** | `episteme_eval.evaluators.StructuralistSubsumptionEvaluator` | `component_completeness` (renamed from `mcc` to avoid collision with Gorodkin MCC), `aor`, `pfs`, `edge_fidelity`, `is_subsumed` |
| **Specialization Poset** | `episteme_eval.evaluators.SpecializationPosetEvaluator` | DAG acyclicity, root conformity, poset $F_1$ |
| **Reference-Free Virtues** | `episteme_eval.evaluators.ReferenceFreeVirtueEvaluator` | D-QBAF $\tau^*$ convergence and $Z_1$ empirical grounding (`epistemetrics`) |
| **Lakatosian Dynamics** | `epistemetrics.epistemic.dynamics` | Degeneration Index ($DI$), hard-core invariance, immunization index |

### Example Execution

```python
from episteme_eval import (
    OptimalStructuralistAligner,
    StructuralistSubsumptionEvaluator,
    load_structuralist_benchmark,
)

bundle = load_structuralist_benchmark(
    "datasets/stnb_wundt_grundriss_1896_de.jsonld",
    regime="full_document_haystack",
)
view = bundle.to_theory_net_view()
evaluator = StructuralistSubsumptionEvaluator(
    schema=bundle.schema_config,
    aligner=OptimalStructuralistAligner(schema=bundle.schema_config),
)
```

```bash
rtk uv run episteme-eval verify-stnb datasets/stnb_wundt_grundriss_1896_de.jsonld
```

---

## References

* Balzer, W., Moulines, C. U., & Sneed, J. D. (1987). *An Architectonic for Science: The Structuralist Program*. D. Reidel.
* Balzer, W., & Marcou, P. C. (1989). Freud's Conception of the Unconscious: A Structuralist Reconstruction. *Philosophy of Science*, 56(4), 585–607.
* Balzer, W., & Moulines, C. U. (Eds.). (1996). *Structuralist Theory of Science: Focal Issues, New Results*. Walter de Gruyter.
* Krippendorff, K. (2011). Computing Krippendorff's Alpha-Reliability. *Annenberg School for Communication*.
* Newton, I. (1687). *Philosophiae Naturalis Principia Mathematica*. Royal Society.
* Schurz, G. (2014). *Philosophy of Science: A Unified Approach*. Routledge.
* Westmeyer, H. (Ed.). (1989). *Psychological Theories from a Structuralist Point of View*. Springer-Verlag.
