# 17 — KG Quality Management, Ingestion Denoising, Epistemic Priors & Objective-Verifier Self-Repair

This directory captures the core ingestion, epistemic calibration, formal/structural self-repair, MDL virtue implementation, and open-world constrained decoding improvements derived from our architectural synthesis of **Xue & Zou (IEEE TKDE, 2023)** (*Knowledge Graph Quality Management: A Comprehensive Survey*), **Wu et al. (KAIS, 2026)** (*A Survey on Knowledge Graph-Augmented Large Language Model Reasoning*), and an audit of `episteme-contracts`, `epistemetrics`, and `episteme-pipeline`.

---

## 1. Suite Registry

| Issue ID | Title | Target Package(s) | Roadmap Horizon | Priority | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| [**ISSUE-135**](ISSUE-135-stage2-contextual-gloss-embedding-salience-denoising-and-polysemy-guard.md) | Stage-2 Fused Gloss+Envelope Embeddings, L2 Salience Denoising & Two-Level Polysemy Guard | `episteme-pipeline` | Horizon 1 & 2 | High | `Open` |
| [**ISSUE-136**](ISSUE-136-factored-epistemic-priors-source-credibility-and-timeliness-contracts.md) | Factored Epistemic Priors (Modality vs. Credibility), Calibrated Confidence & Temporal Contracts | `episteme-contracts`, `episteme-pipeline`, `epistemetrics` | Horizon 1 & 2 | High | `Open` |
| [**ISSUE-137**](ISSUE-137-dual-regime-objective-verifier-self-repair-and-offline-constraint-engine.md) | Dual-Regime Objective-Verifier Self-Repair, Offline Constraint Engine & Two-Phase Refutation Loop | `episteme-pipeline`, `episteme-contracts`, `docs/` | Horizon 1 & 2 | Critical | `Open` |
| [**ISSUE-138**](ISSUE-138-mdl-compression-virtue-implementation-and-anomaly-post-processing.md) | MDL Compression, Schurz Unification & Thagard Coherence Implementation + Anomaly Post-Processing | `epistemetrics`, `episteme-pipeline` | Horizon 1 & 2 | High | `Open` |
| [**ISSUE-139**](ISSUE-139-open-world-soft-graph-constrained-decoding.md) | Open-World Soft Graph-Constrained Structured Decoding (`ExistingNodeRef` + Quote-Anchored Escape) | `episteme-pipeline` | Horizon 2 | Medium | `Open` |

---

## 2. Cross-Suite Coordination

- **Suite 11 (`11-epistemetrics-formal-concept/`):** `ISSUE-138` implements the corrected mathematical formulations from [`ISSUE-081`](../11-epistemetrics-formal-concept/metatheoretical/ISSUE-081-UNIFICATION.md), [`ISSUE-089`](../11-epistemetrics-formal-concept/epistemic_coherence/ISSUE-089-CONSISTENCY.md), and [`ISSUE-090`](../11-epistemetrics-formal-concept/epistemic_coherence/ISSUE-090-ELEGANCE-AND-ECONOMY.md).
- **Suite 12 (`12-neuro-symbolic-world-models-and-lean/`):** `ISSUE-137` establishes the Dual-Regime Objective Verifier framing uniting `episteme-formal` (Lean 4 / SMT) with Episteme's offline structural/grounding graph oracle, while [`ISSUE-115`](../12-neuro-symbolic-world-models-and-lean/ISSUE-115-epistemic-node-router-and-programmatic-empirical-world-models.md) owns the SI dimensional & numeric outlier pre-check guardrail.
- **Suite 15 (`15-scientific-evaluation-and-benchmarking/`):** [`ISSUE-129`](../15-scientific-evaluation-and-benchmarking/resolved/ISSUE-129-domain-evaluators-kg-argumentation-theorynet-and-calibration.md) consumes the `epistemetrics` implementations delivered by `ISSUE-138` inside `ReferenceFreeVirtueEvaluator`.
- **Suite 18 (`18-graph-information-extraction-and-querying/`) & Suite 19 (`19-knowledge-agents-and-cognitive-memory/`):** Downstream query abstraction and Knowledge Agent / memory architectures are tracked separately in [`ISSUE-140`](../18-graph-information-extraction-and-querying/ISSUE-140-modular-graph-information-extraction-and-query-requirements.md)–[`ISSUE-143`](../19-knowledge-agents-and-cognitive-memory/ISSUE-143-neuro-symbolic-memory-indexing-hipporag-and-arigraph-investigation.md).
