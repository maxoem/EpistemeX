# 19 — Knowledge Agents & Unified Cognitive Memory

This directory tracks Episteme's research and architectural requirements for **Knowledge Agents**, **Unified STM / Episodic / LTM Memory**, and **Neuro-Symbolic Memory Indexing (`HippoRAG` / `AriGraph`)**.

> [!IMPORTANT]
> **Design Scope Policy (Findings, Requirements & Use Cases Only):** We have **not** yet defined concrete agent control loops, memory data structures/APIs, or HippoRAG/AriGraph architectural integrations. Per project direction, these issues strictly document our literature and codebase findings, target use cases, and cross-component integration requirements so solutions can be designed coherently without prematurely locking in implementation details.

---

## 1. Suite Registry

| Issue ID | Title | Target Package(s) | Roadmap Horizon | Priority | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| [**ISSUE-141**](ISSUE-141-knowledge-agents-requirements-use-cases-and-navigation-maneuvers.md) | Knowledge Agents: Literature Findings, Target Use Cases, World-Model Coupling & Navigation Maneuvers *(Solution Open)* | `episteme-contracts`, `episteme-pipeline`, `episteme-worldmodel`, `epistemetrics` | Horizon 2 & 3 | High | `Research` |
| [**ISSUE-142**](ISSUE-142-unified-stm-episodic-ltm-memory-and-agent-integration.md) | Unified STM / Episodic / LTM Memory Audit & Knowledge Agent Integration Evaluation *(Solution Open)* | `episteme-contracts`, `episteme-pipeline` | Horizon 2 | High | `Research` |
| [**ISSUE-143**](ISSUE-143-neuro-symbolic-memory-indexing-hipporag-and-arigraph-investigation.md) | Neuro-Symbolic Memory Indexing Investigation: HippoRAG, HippoRAG 2 & AriGraph *(Deferred Analysis)* | `episteme-pipeline`, `episteme-eval` | Horizon 2 & 3 | Medium | `Research` |

---

## 2. Why Memory & Agents Are Grouped Together

Audit of Episteme's current working memory ([`ADR-0009`](../../docs/adr/0009-sota-dual-memory-episodic-working-memory.md) / [`working_memory.py`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase2_entity_discovery/working_memory.py)) showed that sequential ingestion is structurally a special case (a linear walk) of a Knowledge Agent's non-linear navigation over documents and subgraphs. Evaluating memory integration *jointly* with Knowledge Agent requirements prevents building one-off linear ingestion memory that must later be rewritten when agents are introduced.
