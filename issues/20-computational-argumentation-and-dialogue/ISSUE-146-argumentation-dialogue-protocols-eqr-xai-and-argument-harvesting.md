# [ISSUE-146] Argumentation Dialogue Protocols, EQR Process-Consistent XAI & Argument Harvesting

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-146` |
| **Domain / Category** | `20-Computational Argumentation & Dialogue` — Control-Layer State Machines, EQR Explanations & HITL Elicitation |
| **Target Package(s)** | `packages/episteme-contracts/`, `packages/episteme-pipeline/`, `packages/episteme-eval/`, `packages/episteme-studio/` *(Deferred UI wiring via [`ISSUE-133`](../16-episteme-studio-deferred/ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md))* |
| **Priority** | **Medium** (Formalizes `ISSUE-141` Agent Control Law, Process-Consistent XAI & Empirical-Backed HITL Elicitation) |
| **Status** | `Research` |
| **Roadmap Horizon** | Horizon 2 & 3 |
| **Related Issues** | [`ISSUE-141`](../19-knowledge-agents-and-cognitive-memory/ISSUE-141-knowledge-agents-requirements-use-cases-and-navigation-maneuvers.md), [`ISSUE-144`](ISSUE-144-discrete-dung-extension-solvers-and-conflict-free-projections.md), [`ISSUE-145`](ISSUE-145-typed-argument-schemes-critical-questions-and-suppositional-modus-tollens.md), [`ISSUE-012`](../05-hitl-and-orchestration/ISSUE-012-hitl-inline-curation-and-staging-editor.md), [`ISSUE-133`](../16-episteme-studio-deferred/ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md) |
| **Governing Suite** | [Suite 20 Index](index.md) |

---

## 1. Scientific & Empirical Motivation

1. **Why Knowledge Agents (`ISSUE-141`) and Dialogue Protocols Are Complementary, Not Competing:**
   - Traditional argumentation-based chatbots surveyed in Castagna et al. (2024, Table 2) operate over static, pre-built AFs and cannot autonomously navigate multi-document corpora or manage episodic/long-term memory ([`ISSUE-142`](../19-knowledge-agents-and-cognitive-memory/ISSUE-142-unified-stm-episodic-ltm-memory-and-agent-integration.md)). Conversely, unconstrained LLM ReAct Knowledge Agents suffer from opaque planning, unbounded loops without termination laws, and error compounding (Wu et al., 2026 §5.1–5.2; [`ISSUE-141`](../19-knowledge-agents-and-cognitive-memory/ISSUE-141-knowledge-agents-requirements-use-cases-and-navigation-maneuvers.md#L21-L25)).
   - Combining them solves both problems: the **Knowledge Agent** is the corpus/graph navigation vehicle, while a **Walton–Krabbe Dialogue Control Layer + `CommitmentStore`** acts as its formal internal state machine, closed locution algebra, and provable termination criterion.
2. **Process-Inconsistent LLM Explanations (Bubeck et al., 2023; Castagna et al., 2024 §5.1):**
   - Generating free-form LLM rationales produces plausible post-hoc stories that fail *process consistency* (failing to generalize or match the model's actual decision criteria on similar inputs). Tracing justified paths in an AF via **EQR (*Explanation–Question–Response*; Castagna et al., 2023, 2024)** yields process-consistent, auditable explanations grounded in `grounded` / `preferred` extensions ([`ISSUE-144`](ISSUE-144-discrete-dung-extension-solvers-and-conflict-free-projections.md)) and unanswered Critical Questions ([`ISSUE-145`](ISSUE-145-typed-argument-schemes-critical-questions-and-suppositional-modus-tollens.md)).
3. **Empirical HCI Warning for Studio HITL (`ISSUE-012` / `ISSUE-133`):**
   - Sklar & Azhar (2018) demonstrated empirically that merely letting human users interrogate a bot/graph for explanations **did not improve human–agent team performance or user satisfaction**, and Balatsoukas et al. (2020) documented unnatural rigid templates. Systems that *did* improve human outcomes modeled interlocutor **beliefs & concerns** (Hadoux et al., 2021; Chalaguine & Hunter, 2020) and used **Argument Harvesting** (Chalaguine & Hunter, 2018) to actively elicit missing arguments/counterarguments from users.

---

## 2. Target Architecture & Research Scope

### 2.1 Pure Dialectical Dialogue Contracts (`episteme-contracts`)
Define zero-I/O Pydantic v2 schemas for formal dialogue games (Walton & Krabbe, 1995; McBurney & Parsons, 2002, 2009):
- **Closed Locution Algebra (`DialecticalMove`):** Typed moves `{ASSERT(claim, anchor), QUESTION_WHY(claim), RAISE_CQ(warrant_id, cq_id), UNDERCUT(warrant_id, evidence), CONCEDE(claim), RETRACT(claim)}`.
- **Explicit `CommitmentStore`:** Tracks `open_challenges`, `defended_claims`, `retracted_claims`, and `unanswered_cqs`, providing deterministic termination when `open_challenges` empties or move/token budget is reached.
- **Control Layer Dialogue Types:** Explicit regime transitions between `Inquiry` (recovering missing premises/`ENTHYMEME_GAP`), `Verification` (attempting falsification/refutation via [`ISSUE-137`](../17-kg-quality-ingestion-and-self-repair/ISSUE-137-dual-regime-objective-verifier-self-repair-and-offline-constraint-engine.md)), `Deliberation` (arbitrating competing paradigm extensions), and `ChanceDiscovery` (cross-cluster bridging per [`ISSUE-015`](../06-discovery-and-querying/ISSUE-015-literature-based-discovery-swanson-linking.md)).

### 2.2 Dual Deployment Modes
1. **Autonomous Agent Control Law (`ISSUE-141` Integration):**
   - The Knowledge Agent executes bounded self-play `Inquiry` / `Verification` dialogues against the corpus (`ISSUE-140` query layer) and Objective Verifier (`ISSUE-137`), scoring candidate moves via Epistemic World-Model lookahead ($\Delta\tau^*$, $\Delta Z_1$, extension stability, MCTS-style value estimation; Rosenfeld & Kraus, 2016; Hadoux et al., 2021) rather than ad-hoc CoT/ToT/GoT prompting.
2. **Interactive Studio EQR & Argument Harvesting (`ISSUE-012` / `ISSUE-133` Integration):**
   - When the autonomous loop hits an unresolvable conflict or unanswered `initiative_shifting` CQ, it serializes its `CommitmentStore` into `episteme-studio` as:
     - **EQR Explanation Traces:** Walking the winning AF path, defeated counterarguments, and active assumptions with exact `TextAnchor`s.
     - **Targeted Argument Harvesting Prompts:** Asking the domain scholar the exact deciding Critical Question or missing warrant rather than exposing raw graph tables for passive inspection, compiling responses straight into `EpistemicCurationLedger`.

---

## 3. References

- Balatsoukas, P., et al. (2020). In the wild pilot usability assessment of a connected health system for stroke self management. *IEEE ICHI*, 1–3.
- Bubeck, S., et al. (2023). Sparks of artificial general intelligence: Early experiments with GPT-4. *arXiv:2303.12712*.
- Castagna, F., Garton, A., McBurney, P., Parsons, S., Sassoon, I., & Sklar, E. I. (2023). EQRbot: A chatbot delivering EQR argument-based explanations. *Frontiers in AI*, 6.
- Castagna, F., Kökciyan, N., Sassoon, I., Parsons, S., & Sklar, E. (2024). Computational Argumentation-based Chatbots: a Survey. *Journal of Artificial Intelligence Research*, 80, 1271–1310 (§2.1.4, §4.4–4.5, §5.1).
- Chalaguine, L. A., & Hunter, A. (2018). Chatbot design for argument harvesting. *COMMA*, 305, 457.
- Chalaguine, L. A., & Hunter, A. (2020). A persuasive chatbot using a crowd-sourced argument graph and concerns. *COMMA*, 326, 9.
- Hadoux, E., Hunter, A., & Polberg, S. (2021). Strategic argumentation dialogues for persuasion: Framework and experiments based on modelling the beliefs and concerns of the persuadee. *arXiv:2101.11870*.
- McBurney, P., & Parsons, S. (2002). Games that agents play: A formal framework for dialogues between autonomous agents. *JLLI*, 11(3), 315–334.
- Rosenfeld, A., & Kraus, S. (2016). Strategical argumentative agent for human persuasion. *ECAI*, 320–328.
- Sklar, E. I., & Azhar, M. Q. (2018). Explanation through argumentation. *HAI*, 277–285.
- Walton, D., & Krabbe, E. C. (1995). *Commitment in Dialogue: Basic Concepts of Interpersonal Reasoning*. SUNY Press.
- Wu, J., Zhao, Y., Liao, Z., & Liu, M. (2026). A Survey on Knowledge Graph-Augmented Large Language Model Reasoning. *Knowledge and Information Systems*, 68:261 (§5.1–5.2).

---

## 4. Acceptance Criteria (When Promoted From `Research` to Implementation)

- [ ] `DialecticalMove`, `CommitmentStore`, and Walton–Krabbe Control-Layer mode contracts are defined cleanly in `episteme-contracts` (`stdlib + pydantic>=2.0`).
- [ ] `ISSUE-141` Knowledge Agent specifications bind termination conditions directly to `CommitmentStore` closure / budget bounds with auditable move traces.
- [ ] Process-consistency diagnostic in [`ISSUE-134`](../15-scientific-evaluation-and-benchmarking/ISSUE-134-schema-agnostic-graph-qa-and-reasoning-lift-evaluation.md) verifies EQR-derived explanations generalize consistently across paraphrased/isomorphic queries.
- [ ] Deferred Studio HITL design (`ISSUE-012` / `ISSUE-133`) consumes `CommitmentStore` challenges as targeted Argument Harvesting prompts writing back to `EpistemicCurationLedger`.
