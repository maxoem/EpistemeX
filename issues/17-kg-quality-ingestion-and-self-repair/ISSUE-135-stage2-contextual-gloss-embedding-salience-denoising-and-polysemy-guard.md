# [ISSUE-135] Stage-2 Fused Gloss+Envelope Embeddings, L2 Salience Denoising & Two-Level Polysemy Guard

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-135` |
| **Domain / Category** | `17-KG Quality, Ingestion & Self-Repair` — Layer 2 Discovery, Linking & Consolidation |
| **Target Package(s)** | `packages/episteme-pipeline/` (`phases/phase2_entity_discovery/`, `phases/phase3_global_relations/`, `phases/phase3b_consolidation/`, `phases/phase4_entity_maturation/`) |
| **Priority** | **High** (Eliminates Co-Occurrence Embedding Collapse, Stage-3 Noise Explosion & Premature Sense Collisions) |
| **Status** | `Open` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Governing Suite** | [Suite 17 Index](index.md) |

---

## 1. Codebase & Literature Findings

An audit of Episteme's Stage 2–5 entity pipeline against Xue & Zou (2023 §4.2.2) and Wu et al. (2026 §4.3, §5.1.5) uncovered three compounding quality gaps:

1. **Stages 2–4 Embed Raw 512-Character Windows, Not LLM-Synthesized Glosses:**
   - In [`ner_extractor.py`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase2_entity_discovery/ner_extractor.py#L258-L276), Stage 2 extracts only `name`, `label`, and `mention_quote`, then delegates to [`DefaultMentionContextInjector`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase2_entity_discovery/mention_context_injector.py#L110-L131) to slice a raw 512-character chunk window around the quote (`... [ENT] name [\ENT] ...`).
   - Because [`EnvelopeBiEncoder`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase2_entity_discovery/sota_entity_linker.py#L66-L72) raises `RuntimeError` without a fine-tuned checkpoint, production runs feed that raw 512-character `textual_envelope` directly into standard bi-encoders during Stage 2 linking, Stage 3 [`DenseRetrievalGlobalRelationExtractor`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase3_global_relations/dense_retrieval_extractor.py#L410-L421), and Stage 4 `entity_consolidation`.
   - **Failure Mode:** Co-occurring entities in the same sentence (e.g., *"Kant refutes Hume's bundle theory"*) inherit ~95% identical context windows, causing standard bi-encoders to assign nearly identical vectors to distinct entities and incidental mentions. Meanwhile, LLM-synthesized entity descriptions do not occur until Stage 5 ([`Phase4EntityMaturationRunner`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase4_entity_maturation/__init__.py#L454))—*after* global pairing and consolidation are complete.
2. **Missing L2 Salience Denoising Gate Before Stage 3:**
   - Stage 2 defaults `ner_confidence_threshold = 0.0` and `local_relation_confidence_threshold = 0.0` ([workflow docs](../../docs/workflow/2_entity_discovery/index.md#L95-L96)), admitting passing boilerplate mentions (*"Section 2"*, *"Figure 3"*, tangential historical names) into L2 as full nodes.
   - Xue & Zou (2023 §4.2.2, citing Pujara et al., 2017) demonstrate that embedding-based methods are highly sensitive to noisy input graphs; unfiltered Stage-2 mentions pollute Stage 3's $O(N^2)$ candidate pairing and Stage 4's 1-hop relation Jaccard checks.
3. **Blind Stage-2 Name+Label Collisions vs. the `N=2` Eager-Split Trap:**
   - [`ner_extractor.py#L254`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase2_entity_discovery/ner_extractor.py#L254) assigns `stable_id = _stable_entity_id(ext.label, ext.name)`, blindly merging identical strings with divergent theoretical meanings (e.g., Newtonian invariant *Mass* vs. relativistic *Mass*) into one chimeric node prior to Stages 3 and 4.
   - Conversely, splitting into new entity IDs whenever two raw context embeddings have low cosine similarity at $N=2$ would misclassify *univocal cross-domain application* or *disagreement about the same concept* as polysemy, shattering core concepts into isolated fragments.
4. **Identical `0.0` Threshold & Un-Trimmed Boundary Noise in Stage 6 (`phase4_argument_mining`):**
   - [`docs/workflow/4_argument_mining/index.md#L89-L90`](../../docs/workflow/4_argument_mining/index.md#L89-L90) shows `Phase4Config` defaults `adu_confidence_threshold = 0.0` and `acc_confidence_threshold = 0.0`, mirroring Stage 2's noise admission bug into Layer 3.
   - Castagna et al. (2024, Example 2, p. 1275; Cabrio & Villata, 2018) emphasize strict two-step ADU extraction: detecting argument components *and* recognizing exact textual boundaries by excluding irrelevant filler/discourse words before relation prediction.

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Hybrid Fused `local_gloss + textual_envelope` Embedding (Zero Extra LLM Calls)
- Extend [`ExtractedEntity`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase2_entity_discovery/models.py#L17-L27) in Stage 2's existing structured extraction schema with:
  - `local_gloss: str`: a concise, strictly chunk-grounded functional description of what the entity means or does in this specific passage (avoiding free-form pretraining boilerplate).
  - `is_salient: bool`: structural salience classification distinguishing core domain/theoretical entities from incidental or referential boilerplate.
- Construct the fused embedding input `"[{label}] {name}: {local_gloss} | Context: {textual_envelope}"` and use it consistently across Stage 2 `DenseEntityLinker`, Stage 3 `DenseRetrievalGlobalRelationExtractor`, and Stage 4 `entity_consolidation`, while preserving both `local_gloss` and `textual_envelope` for Stage 5 `Phase4EntityMaturationRunner`.

### 2.2 Pre-Stage-3 L2 Salience & Structural Denoising Gate
- Add a configurable salience/denoising filter between Stage 2 and Stage 3 that demotes or excludes non-salient (`is_salient=False`), low-confidence, or structurally unanchored mentions from Stage 3 global candidate pairing and Stage 4 consolidation, while preserving provenance in L1/L2 artifacts.

### 2.3 Two-Level Polysemy Guard (Online Calibrated Fork + Offline Spherical Stratification)
- Keep a shared canonical Referential Topic (`L2Entity`) as the default anchor.
- When a newly extracted Stage-2 mention's fused `local_gloss + textual_envelope` diverges strongly from an existing entity's stored context, invoke the calibrated System 1 `DecisionEngine` (`SAME_SENSE_DIFFERENT_ASPECT` vs. `INCOMPATIBLE_POLYSEMOUS_SENSE`).
  - **Singleton conformal confirmation `{INCOMPATIBLE_POLYSEMOUS_SENSE}`:** Fork a sense-scoped child immediately (`entity_id::sense_k`) linked to the shared Referential Topic so Stages 3–4 do not cross-contaminate incompatible senses.
  - **Ambiguous (`|C(X)| > 1`) or `SAME_SENSE_DIFFERENT_ASPECT`:** Keep attached to the shared topic and defer resolution to Stage 5's full-distribution [`ConceptionClusterer`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase4_entity_maturation/__init__.py#L100) (spherical k-means + silhouette scoring) and Stage 8's [`PolysemyCollisionSubDetector`](../../docs/workflow/post_processing/hermeneutic_refinement.md#L96-L116).

### 2.4 Stage-6 (`phase4_argument_mining`) Threshold & ADU Boundary-Trimming Parity
- Add calibrated `adu_confidence_threshold` / `acc_confidence_threshold` denoising parity in `Phase4Config` (preventing zero-threshold boilerplate admission into Layer 3).
- Enforce explicit two-step ADU boundary trimming (separating component identification from exact span delimitation, stripping extraneous discourse connectives/fillers; Cabrio & Villata, 2018; Castagna et al., 2024, Example 2) before `TheoryAtom` persistence and `ARC` pairing.

---

## 3. References

- Cabrio, E., & Villata, S. (2018). Five Years of Argument Mining: A Data-Driven Analysis. *IJCAI*, 5427–5433.
- Castagna, F., Kökciyan, N., Sassoon, I., Parsons, S., & Sklar, E. (2024). Computational Argumentation-based Chatbots: a Survey. *JAIR*, 80, 1271–1310 (Example 2, p. 1275).
- Pujara, J., Augustine, E., & Getoor, L. (2017). Sparsity and Noise: Where Knowledge Graph Embeddings Fall Short. *EMNLP*, 1751–1756.
- Wu, J., Zhao, Y., Liao, Z., & Liu, M. (2026). A Survey on Knowledge Graph-Augmented Large Language Model Reasoning: Theoretical Challenges, Technical Pathways, and Evolutionary Logic. *Knowledge and Information Systems*, 68:261.
- Xue, B., & Zou, L. (2023). Knowledge Graph Quality Management: A Comprehensive Survey. *IEEE Transactions on Knowledge and Data Engineering*, 35(5), 4969–4988.

---

## 4. Acceptance Criteria

- [ ] `ExtractedEntity` includes `local_gloss` and `is_salient` in Stage 2's existing LLM call without adding extra LLM round-trips per chunk.
- [ ] Co-occurring entities sharing the same chunk window (e.g., `"Kant"` vs. `"Hume"`) yield measurably lower pairwise cosine similarity under fused `local_gloss + textual_envelope` embeddings than under raw 512-char `textual_envelope` windows alone.
- [ ] Non-salient/denoised mentions are excluded from Stage 3 global candidate pairing while preserving full Stage-2 provenance.
- [ ] Stage-2 online polysemy guard forks `entity_id::sense_k` *only* on singleton conformal `INCOMPATIBLE_POLYSEMOUS_SENSE` decisions and does not fragment univocal cross-domain concepts at $N=2$.
- [ ] Stage 6 (`phase4_argument_mining`) enforces calibrated `adu`/`acc` confidence denoising and two-step ADU boundary trimming excluding extraneous filler clauses prior to `TheoryAtom` creation.
