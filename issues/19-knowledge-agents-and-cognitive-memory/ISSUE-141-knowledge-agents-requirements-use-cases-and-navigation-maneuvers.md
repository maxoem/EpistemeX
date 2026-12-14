# [ISSUE-141] Knowledge Agents: Literature Findings, Target Use Cases, World-Model Coupling & Navigation Maneuvers

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-141` |
| **Domain / Category** | `19-Knowledge Agents & Cognitive Memory` — Autonomous Exploration & Graph Maneuvering |
| **Target Package(s)** | `packages/episteme-contracts/`, `packages/episteme-pipeline/`, `packages/episteme-worldmodel/`, `packages/epistemetrics/` |
| **Priority** | **High** (Defines Agent Use Cases, World-Model Coupling & Navigation Boundaries Before Implementation) |
| **Status** | `Research` *(Findings, Requirements & Use Cases Only — Solution Not Yet Defined)* |
| **Roadmap Horizon** | Horizon 2 & 3 |
| **Governing Suite** | [Suite 19 Index](index.md) |

---

## 1. Literature & Architectural Findings

Reviewing Wu et al. (2026 §3.4–3.5, §4.3, §5.1–5.2) against Episteme's current feedforward 8-stage pipeline highlighted four key findings:

1. **Knowledge Agents Dominate Scientific Discovery (Wu et al., 2026 §4.3):**
   - Unlike closed-world QA benchmarks, scientific literature mining and synthesis require exploratory multi-step hypothesis generation, non-linear traversal across heterogeneous sources, and dynamic strategy adjustment—making the **Knowledge Agent** pathway the primary architecture in scientific vertical domains.
2. **Three Unresolved Pitfalls in Current Agent Frameworks (Wu et al., 2026 §3.5, §5.1–5.2):**
   - **Opaque Black-Box LLM Planners:** Relying on unconstrained ReAct/LLM planners leaves core decision control non-transparent and untraceable.
   - **Compounding Errors & Unbounded Loops:** Multi-step agent chains accumulate decomposition errors and lack principled termination criteria (e.g., curiosity-driven search in Table 6).
   - **Missing Objective Verification & Distrust Mechanisms:** Without explicit verification and conflict arbitration, agents propagate noisy triples across long reasoning chains.
3. **Why Supervised GNN Planners Are Not a Prerequisite (`EtD`, `DualR`, `GNN-RAG`):**
   - Wu et al. (Table 5) review GNN-based path explorers, but those require large supervised QA training sets tied to fixed schemas (e.g., Freebase), making them brittle under Episteme's domain-agnostic, schema-extensible (`SchemaConfig`) scientific corpora.
4. **Uniform Forward Extraction Limits Focus:**
   - Episteme's current Stages 2, 3, and 6 process every document chunk uniformly in batch passes rather than allocating deep reading and verification effort selectively where epistemic uncertainty or theoretical centrality is highest.

---

## 2. Target Use Cases & Functional Requirements

A future Episteme Knowledge Agent / Worker should support the following use cases:
1. **Non-Linear Multi-Hop Literature Investigation:** Following cross-document conceptual lineages, critiques, and specializations across arbitrary chapter/paper boundaries rather than strictly linear chunk order.
2. **Targeted Epistemic Deficit Resolution:** Investigating high-centrality ungrounded axioms, enthymeme gaps, and suspected polysemy collisions with focused multi-chunk context retrieval.
3. **Cross-Paper Contradiction & Replication Auditing:** Seeking corroborating or refuting evidence across epochs when competing claims conflict.
4. **Exploratory Bridge & Hypothesis Discovery:** Probing structural gaps between disconnected theory clusters (cf. Swanson linking in [`ISSUE-015`](../06-discovery-and-querying/ISSUE-015-literature-based-discovery-swanson-linking.md)) under strict source-grounding and objective-verifier constraints.

### Key Architectural Requirements Identified
1. **Coupling With Two World Models for Planning:**
   - **Epistemic / Metatheoretic World Model (Primary):** The agent operates over a state consisting of the current `TheoryNet` + epistemic uncertainty map, using world-model predictions to evaluate epistemic state transitions (e.g., how retracting an axiom or adding a premise shifts D-QBAF $\tau^*$, $Z_1$ grounding, and consistency via `epistemetrics` counterfactuals and Suite 12 [`ISSUE-112`](../12-neuro-symbolic-world-models-and-lean/ISSUE-112-inductive-graph-world-model-and-jepa-capabilities.md) Type-A triage).
   - **Domain Causal / Empirical World Model (Optional Type-B, [`ISSUE-115`](../12-neuro-symbolic-world-models-and-lean/ISSUE-115-epistemic-node-router-and-programmatic-empirical-world-models.md)):** For mechanistic/empirical domains, agents can test operationalized predictions against `TransitionGraphIR` / empirical corpora.
2. **Clean Separation of Graph Navigation / Maneuver Planning from Execution:**
   - Explicitly design the agent boundary so **what/where to navigate next** (a planner/navigation interface capable of consuming deterministic `epistemetrics` signals—centrality, $Z_1$ gaps, volatility, MDL surprise, conflict-free `ExtensionPartition` views per [`ISSUE-144`](../20-computational-argumentation-and-dialogue/ISSUE-144-discrete-dung-extension-solvers-and-conflict-free-projections.md), and typed Argument Scheme / Critical Question gaps per [`ISSUE-145`](../20-computational-argumentation-and-dialogue/ISSUE-145-typed-argument-schemes-critical-questions-and-suppositional-modus-tollens.md)—and `ConformalCalibrator` ambiguity $|C(X)| > 1$, while remaining open to future learned or GNN-based maneuver policies) is cleanly decoupled from **how graph queries and edits execute** (via Suite 18 [`ISSUE-140`](../18-graph-information-extraction-and-querying/ISSUE-140-modular-graph-information-extraction-and-query-requirements.md) and Suite 17/12 Objective Verifiers).
3. **Unified Cognitive Memory Integration:**
   - Must share a unified STM / Episodic / LTM memory substrate with linear pipeline stages ([`ISSUE-142`](ISSUE-142-unified-stm-episodic-ltm-memory-and-agent-integration.md)).
4. **Reproducibility, Objective Verification & Formal Dialogue Control Law:**
   - All agent maneuvers must emit auditable provenance, integrate with `Fingerprintable` / `RunManifest` lineage where applicable, and validate state mutations against Episteme's Dual-Regime Objective Verifier ([`ISSUE-137`](../17-kg-quality-ingestion-and-self-repair/ISSUE-137-dual-regime-objective-verifier-self-repair-and-offline-constraint-engine.md)).
   - Candidate formal state-machine & termination law: Walton–Krabbe Dialogue Control Layer + `CommitmentStore` + MCTS/AF-path lookahead tracked in [`ISSUE-146`](../20-computational-argumentation-and-dialogue/ISSUE-146-argumentation-dialogue-protocols-eqr-xai-and-argument-harvesting.md) (preventing unconstrained ReAct drift while keeping internal agent implementation open here).

---

## 3. Open Design Notice (Solution Not Yet Defined)

> [!NOTE]
> **Intentionally Unspecified:** We have **not** defined how the Knowledge Agent / Worker works internally. Specifically left open for dedicated future design:
> - Agent control loop, state machine, action space, and termination criteria;
> - How navigation/maneuver scoring balances symbolic/conformal heuristics vs. LLM planning or future learned policies;
> - Concurrency, budgeting, and Studio HITL interaction protocols.
