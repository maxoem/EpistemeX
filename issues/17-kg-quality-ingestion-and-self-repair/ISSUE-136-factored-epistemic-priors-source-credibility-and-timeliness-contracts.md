# [ISSUE-136] Factored Epistemic Priors (Modality vs. Credibility), Calibrated Confidence & Temporal Contracts

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-136` |
| **Domain / Category** | `17-KG Quality, Ingestion & Self-Repair` — Epistemic Calibration, Credibility & Timeliness |
| **Target Package(s)** | `packages/episteme-contracts/` (`domain.py`), `packages/episteme-pipeline/` (`decision/modal_resolver.py`, `phases/phase1_foundation/`, `projection/theorynet_projector.py`), `packages/epistemetrics/` |
| **Priority** | **High** (Prevents Rhetorical Dogmatism from Overriding Source Credibility & Adds KG Timeliness) |
| **Status** | `Open` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Governing Suite** | [Suite 17 Index](index.md) |

---

## 1. Codebase & Literature Findings

Inspection of Episteme's domain contracts and modal strength resolution against Wu et al. (2026 §2.3, §5.1.3, §5.2.4) and Xue & Zou (2023 §2.2.2, §7.1.3) revealed three architectural gaps:

1. **Conflation of Authorial Modality with Multi-Document Source Credibility (`modal_resolver.py`):**
   - In [`HybridModalResolver`](../../packages/episteme-pipeline/src/episteme_pipeline/decision/modal_resolver.py#L137-L163), `TheoryAtom.modal_prior` ($\tau_0(a)$, which `epistemetrics` D-QBAF uses as the node's base prior) is computed strictly from Schurz syntactic scope and linguistic assertiveness (`ScopeType.ESSENTIELLER_ALLSATZ` $\to 0.90\text{–}1.00$, `ScopeType.STATISTISCHER_ALLSATZ` $\to 0.75$).
   - While modeling authorial modal commitment $M(\phi_a)$ is valid for reconstructing a *single* philosophical treatise, in multi-document fusion (`Stage 7: cross_doc_fusion`) it equates **rhetorical dogmatism with epistemic warrant**: a dogmatic non-peer-reviewed source asserting *"X unconditionally causes Y"* scores $\tau_0 \approx 0.95$, outranking a hedged *Lancet* randomized controlled trial reporting *"Data statistically suggest no association"* ($\tau_0 \approx 0.75$).
   - Wu et al. (§5.2.4) explicitly identify *multi-source credibility assessment* incorporating source authority, temporal decay, and contextual relevance as an essential prerequisite for principled argumentation-based conflict arbitration.
2. **Heterogeneous, Uncalibrated `L2Triple.confidence`:**
   - [`L2Triple.confidence`](../../packages/episteme-contracts/src/episteme_contracts/domain.py#L203-L205) explicitly documents: `"Heterogeneous metric: could be LLM probability, reranker tau, or hardcoded 1.0"`. Mixing raw uncalibrated scales corrupts downstream weighting, thresholding, and calibration evaluation.
3. **Missing `Timeliness` / Publication Epoch Metadata (Xue & Zou, 2023):**
   - [`L1Document`](../../packages/episteme-contracts/src/episteme_contracts/domain.py#L109-L118) only stores wall-clock `ingested_at`, lacking bibliographic publication epoch or edition metadata, and `TheoryAtom` carries no optional temporal validity bounds—limiting diachronic ordering and temporal conflict resolution (`TGFD` in Xue & Zou, 2023 §5.4).

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Timeliness & Temporal Scope Contracts (`episteme_contracts/domain.py` & Stage 1)
- Add minimal, zero-bloat temporal fields to pure contracts:
  - `L1Document.published_year: int | None = None` and optional `edition_or_version: str | None = None`, parsed deterministically in Stage 1 from BibTeX, TeX `\date`, or document frontmatter.
  - `TheoryAtom.temporal_bounds: tuple[int | None, int | None] | None = None` (`(valid_from_year, valid_until_year)`), populated when a proposition explicitly bounds a historical/empirical era (complementing `intensional_mode="historical"`).

### 2.2 Factored Epistemic Priors (Separating Modality, Extraction Confidence & Source Credibility)
- Preserve `authorial_modality` ($M(\phi_a)$ from `HybridModalResolver`) for intra-text structuralist reconstruction.
- Introduce explicit separation of:
  1. **Calibrated Extraction Confidence ($P_{\text{ext}}$):** Standardized probability that the NLP/reranker/System-1 pipeline accurately extracted the span/triple/atom from text (normalizing `L2Triple` and `TheoryAtom` confidence scales).
  2. **Source / Evidential Credibility Prior ($C(\text{doc}, a)$):** Configurable document/study-level credibility and temporal freshness factor (e.g., venue/peer-review tier, empirical study design, `published_year` recency weight).
- Define an explicit, `Fingerprintable` composition policy for multi-document D-QBAF base priors $\tau_0(a)$ in `TheoryNetProjector` so single-author structuralist runs and multi-document conflict arbitration runs weight claims transparently without conflating rhetorical certainty with empirical authority.

---

## 3. References

- Wu, J., Zhao, Y., Liao, Z., & Liu, M. (2026). A Survey on Knowledge Graph-Augmented Large Language Model Reasoning: Theoretical Challenges, Technical Pathways, and Evolutionary Logic. *Knowledge and Information Systems*, 68:261 (§2.3, §5.2.4).
- Xue, B., & Zou, L. (2023). Knowledge Graph Quality Management: A Comprehensive Survey. *IEEE Transactions on Knowledge and Data Engineering*, 35(5), 4969–4988 (§2.2.2, §5.4 `TGFD`, §7.1.3).

---

## 4. Acceptance Criteria

- [ ] `L1Document` exposes `published_year` / `edition_or_version` extracted deterministically from BibTeX/TeX/frontmatter in Stage 1, and `TheoryAtom` supports optional `temporal_bounds`.
- [ ] `authorial_modality`, `calibrated_extraction_confidence`, and `source_credibility` are tracked independently without mutating single-text Schurzian `StructuralistModalResolver` semantics.
- [ ] Multi-document D-QBAF conflict arbitration tests verify that a hedged high-credibility empirical source outranks an unhedged low-credibility dogmatic source under default multi-doc priors.
- [ ] `L2Triple` distinguishes calibrated extraction confidence / reranker scores cleanly rather than mixing hardcoded `1.0`s with raw LLM scores.
