# [ISSUE-139] Open-World Soft Graph-Constrained Structured Decoding (`ExistingNodeRef` + Quote-Anchored Escape)

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-139` |
| **Domain / Category** | `17-KG Quality, Ingestion & Self-Repair` — Constrained LLM Structured Prediction |
| **Target Package(s)** | `packages/episteme-pipeline/` (`llm/structured.py`, `phases/phase2_entity_discovery/`, `phases/phase3_global_relations/`, `refinement/`) |
| **Priority** | **Medium** (Eliminates Silent Dropped IDs While Preserving Open-World Scientific Discovery) |
| **Status** | `Open` |
| **Roadmap Horizon** | Horizon 2 |
| **Governing Suite** | [Suite 17 Index](index.md) |

---

## 1. Codebase & Literature Findings

1. **Silent Reference Drops on Unconstrained String IDs (`ner_extractor.py`):**
   - Currently, LLM-facing schemas use free-form `str` reference fields (`subject_id: str`, `object_id: str` in [`phase2_entity_discovery/models.py#L46-L48`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase2_entity_discovery/models.py#L46-L48)). When the LLM emits a typoed, truncated, or hallucinated entity ID, [`ner_extractor.py#L285-L286`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase2_entity_discovery/ner_extractor.py#L285-L286) silently discards the relation (`if subj_id is None or obj_id is None: continue`).
2. **Over-Suppression in Rigid KG-Constrained Decoding (`GCR`, Wu et al., 2026 §3.4):**
   - Wu et al. (2026 §3.4, Table 1, citing Luo et al., 2025 *Graph-Constrained Reasoning* `GCR`) warn that strictly constraining LLM decoding onto pre-built KG tries achieves zero entity hallucination **only by sacrificing generalization and failing whenever the KG is incomplete under the Open World Assumption (OWA)**. In scientific literature extraction, texts continually introduce genuinely novel concepts, lemmas, and mechanisms absent from the prior graph.

---

## 2. Target Architecture & Concrete Deliverables

Implement **Open-World Soft Graph-Constrained Decoding** inside [`llm/structured.py`](../../packages/episteme-pipeline/src/episteme_pipeline/llm/structured.py) for stages operating over known candidate neighborhoods (Stage 2/3 linking, Stage 6 argument pairing, and Post-Forward Refinement):

- **Dynamic Discriminated-Union Reference Schema & Grammar Cache Guardrail:** Given the bounded candidate neighborhood $N_k = \{e_1, \dots, e_m\}$ in context (strictly top-$K$ capped at $m \le 32$, sorted canonically, and mapped via short local slot tokens `E01`..`E32` $\to$ canonical entity IDs so dense hubs never exceed provider enum limits or thrash structured-output CFG grammar caches), compile a runtime Pydantic discriminated union (`Annotated[ExistingNodeRef | OpenWorldNewNode, Field(discriminator="ref_kind")]`) for structured JSON-schema decoding:
  1. **`ExistingNodeRef`:** Constrains `target_slot` (or bounded `target_id`) to `Literal["E01", ..., "E{m}"]`—making invalid ID typos on known graph nodes syntactically impossible at decode time while keeping the JSON schema reusable across fixed-width slot sets.
  2. **`OpenWorldNewNode`:** Explicit OWA escape branch requiring `(name: str, label: Literal[<SchemaConfig.node_types>], verbatim_quote: str)` so novel concepts can still be proposed, strictly anchored to an auditable source quote.
- **Deterministic Fallback Compatibility:** Integrate cleanly with `DirectDecodingStrategyHandler` and JSON-recovery fallbacks in `llm/structured.py` without breaking `Fingerprintable` prompt/model caching.

---

## 3. References

- Luo, L., et al. (2025). Graph-Constrained Reasoning: Faithful Reasoning on Knowledge Graphs with Large Language Models (*GCR*). *ICML*.
- Wu, J., Zhao, Y., Liao, Z., & Liu, M. (2026). A Survey on Knowledge Graph-Augmented Large Language Model Reasoning: Theoretical Challenges, Technical Pathways, and Evolutionary Logic. *Knowledge and Information Systems*, 68:261 (§3.4, Table 1).

---

## 4. Acceptance Criteria

- [ ] Structured-decoding helper builds dynamic `ExistingNodeRef | OpenWorldNewNode` discriminated-union schemas from bounded candidate ID sets without using `getattr` / `hasattr` (`test_no_getattr_dispatch.py`).
- [ ] Known entity references emitted through `ExistingNodeRef` achieve 0% invalid/typoed ID drops, while novel entities emitted via `OpenWorldNewNode` enforce `SchemaConfig` type constraints and non-empty `verbatim_quote` provenance.
- [ ] `DiskCachedStructuredLLM` deterministic cache keys incorporate the dynamic candidate-set fingerprint.
- [ ] Candidate slot mapping (`m <= 32`, canonical `E01`..`E32` slots) preserves provider structured-output grammar caching and prevents enum-limit failures on high-degree hub nodes.
