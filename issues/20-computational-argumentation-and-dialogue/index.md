# 20 — Computational Argumentation Extensions, Typed Argument Schemes & Formal Dialogue Protocols

This directory captures Episteme's formal argumentation extensions, structured argument-scheme/critical-question modeling, *reductio*/*modus tollens* intensional chain discharge, and Walton–Krabbe / EQR dialogue control-layer specifications derived from **Castagna, Kökciyan, Sassoon, Parsons, & Sklar (2024, *JAIR* 80, 1271–1310)** (*Computational Argumentation-based Chatbots: a Survey*), **Dung (1995)**, **Walton, Reed, & Macagno (2008)**, **Walton & Gordon (2011)**, and **McBurney & Parsons (2002)**.

---

## 1. Suite Registry

| Issue ID | Title | Target Package(s) | Roadmap Horizon | Priority | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| [**ISSUE-144**](ISSUE-144-discrete-dung-extension-solvers-and-conflict-free-projections.md) | Discrete Dung Extension Solvers & Conflict-Free Read Projections | `episteme-contracts`, `epistemetrics`, `episteme-eval`, `episteme-pipeline` | Horizon 1 & 2 | High | `Open` |
| [**ISSUE-145**](ISSUE-145-typed-argument-schemes-critical-questions-and-suppositional-modus-tollens.md) | Typed Argument Schemes, Critical-Question Burden Regimes & Suppositional *Modus Tollens* | `episteme-contracts`, `episteme-pipeline`, `epistemetrics` | Horizon 2 | High | `Open` |
| [**ISSUE-146**](ISSUE-146-argumentation-dialogue-protocols-eqr-xai-and-argument-harvesting.md) | Argumentation Dialogue Protocols, EQR Process-Consistent XAI & Argument Harvesting | `episteme-contracts`, `episteme-pipeline`, `episteme-studio` *(Deferred)*, `episteme-eval` | Horizon 2 & 3 | Medium | `Research` |

---

## 2. Cross-Suite Coordination

- **Suite 11 (`11-epistemetrics-formal-concept/`):** `ISSUE-144` complements `epistemetrics` continuous `D-QBAF` equilibrium (`qbaf.py`) with discrete Dung conflict-free extension views (`grounded`, `preferred`, `stable`) and resolves the macro-level dialectical gap left by unsigned community clustering (`MC-01`).
- **Suite 12 (`12-neuro-symbolic-world-models-and-lean/`):** `ISSUE-144` clarifies why opt-in micro-level Lean 4 checking ([`ISSUE-113`](../12-neuro-symbolic-world-models-and-lean/ISSUE-113-lean4-formal-verification-oracle-and-logikey-adapter.md)) discovers formal contradictions inside `FORMAL_CASCADE` cones without computing macro-level dialectical reinstatement across informal/empirical `DQBAF_ONLY` and `EMPIRICAL_WORLD` subgraphs.
- **Suite 15 (`15-scientific-evaluation-and-benchmarking/`):** `ISSUE-144` feeds conflict-free `ExtensionPartition` projections into [`ISSUE-134`](../15-scientific-evaluation-and-benchmarking/resolved/ISSUE-134-schema-agnostic-graph-qa-and-reasoning-lift-evaluation.md) (`TheoryGraphSubgraphRetriever`), while `ISSUE-146` grounds `ISSUE-134`'s Process-Consistency Diagnostic.
- **Suite 16 (`16-episteme-studio-deferred/`):** Studio UI/HITL integration for `EQR` explanations and *Argument Harvesting* (`ISSUE-146`, [`ISSUE-012`](../05-hitl-and-orchestration/ISSUE-012-hitl-inline-curation-and-staging-editor.md)) is coordinated with [`ISSUE-133`](../16-episteme-studio-deferred/ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md).
- **Suite 17 (`17-kg-quality-ingestion-and-self-repair/`):** `ISSUE-144` separates descriptive source graphs ($G_{\text{raw}}$) and verified dialectical graphs ($G_{\text{verified}}$ via [`ISSUE-137`](../17-kg-quality-ingestion-and-self-repair/ISSUE-137-dual-regime-objective-verifier-self-repair-and-offline-constraint-engine.md)) from computed conflict-free extensions ($\mathcal{E}(G_{\text{verified}})$); `ISSUE-145` enables `suppositional` *reductio* discharge.
- **Suite 18 (`18-graph-information-extraction-and-querying/`) & Suite 19 (`19-knowledge-agents-and-cognitive-memory/`):** [`ISSUE-140`](../18-graph-information-extraction-and-querying/ISSUE-140-modular-graph-information-extraction-and-query-requirements.md) projects `ExtensionPartition` views, while `ISSUE-146` supplies the formal Walton–Krabbe Dialogue Control Layer & `CommitmentStore` state machine for [`ISSUE-141`](../19-knowledge-agents-and-cognitive-memory/ISSUE-141-knowledge-agents-requirements-use-cases-and-navigation-maneuvers.md) Knowledge Agents.
