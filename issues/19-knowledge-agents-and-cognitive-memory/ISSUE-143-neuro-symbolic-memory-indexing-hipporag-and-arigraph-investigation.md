# [ISSUE-143] Neuro-Symbolic Memory Indexing Investigation: HippoRAG, HippoRAG 2 & AriGraph

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-143` |
| **Domain / Category** | `19-Knowledge Agents & Cognitive Memory` — Neuro-Symbolic Graph Memory & Indexing Research |
| **Target Package(s)** | `packages/episteme-pipeline/`, `packages/episteme-eval/` |
| **Priority** | **Medium** *(Dedicated Analysis Intentionally Deferred to Next Architecture Session)* |
| **Status** | `Research` *(Placeholder & Literature Findings Only — No Design Decision or Solution Defined)* |
| **Roadmap Horizon** | Horizon 2 & 3 |
| **Related Issues** | [`ISSUE-140`](../18-graph-information-extraction-and-querying/ISSUE-140-modular-graph-information-extraction-and-query-requirements.md), [`ISSUE-141`](ISSUE-141-knowledge-agents-requirements-use-cases-and-navigation-maneuvers.md), [`ISSUE-142`](ISSUE-142-unified-stm-episodic-ltm-memory-and-agent-integration.md), [`ISSUE-134`](../15-scientific-evaluation-and-benchmarking/resolved/ISSUE-134-schema-agnostic-graph-qa-and-reasoning-lift-evaluation.md) |
| **Governing Suite** | [Suite 19 Index](index.md) |

---

## 1. Recorded Survey Findings (Wu et al., 2026)

Wu et al. (2026 §3.2 Table 3, §3.5 Table 6, §5.2) highlight two closely related neuro-symbolic memory architectures relevant to Episteme's open questions on retrieval ([`ISSUE-140`](../18-graph-information-extraction-and-querying/ISSUE-140-modular-graph-information-extraction-and-query-requirements.md)), unified memory ([`ISSUE-142`](ISSUE-142-unified-stm-episodic-ltm-memory-and-agent-integration.md)), and Graph-QA evaluation ([`ISSUE-134`](../15-scientific-evaluation-and-benchmarking/resolved/ISSUE-134-schema-agnostic-graph-qa-and-reasoning-lift-evaluation.md)):

1. **HippoRAG & HippoRAG 2 (Gutiérrez et al., NeurIPS 2024; ICML 2025):**
   - **HippoRAG:** Uses an OpenIE KG as a sparse hippocampal index coupled with dense synonymy edges and online **Personalized PageRank (PPR)** from query seed entities to achieve training-free, single-step multi-hop passage retrieval. Noted limitation in Wu et al.: entity-centric design underperforms on simple QA and long-document tasks.
   - **HippoRAG 2:** Integrates dense + sparse representations, embeds contextual/passage modeling directly into the graph, and adds recognition-memory filtering prior to PPR—supporting non-parametric continual learning at higher framework complexity/cost.
2. **AriGraph (Anokhin et al., 2024):**
   - Constructs a KG world model explicitly integrating **semantic memory** (relational triples) with **episodic memory** (sequential observations/events linked bidirectionally to triples), supporting continual updates and traceable spatiotemporal reasoning. Noted limitation in Wu et al.: graph growth increases retrieval overhead and depends heavily on parsing quality.

---

## 2. Open Questions & Potential Touchpoints (Deferred for Dedicated Analysis)

We intentionally deferred deep technical analysis and architectural decisions on HippoRAG / HippoRAG 2 and AriGraph to a subsequent iteration. Key questions to examine when this issue is picked up:
- **Compatibility with Episteme's Tri-Layer Semantics:** Standard HippoRAG PPR propagates probability mass across unsigned/positive entity-passage co-occurrence edges; how must traversal behave in Episteme when encountering **bipolar `ATTACKS` / `UNDERCUTS` edges**, **`IntensionalMode` (`suppositional`, `attributed`) isolation**, and **`D-QBAF` equilibrium $\tau^*$**?
- **Integration with Unified Memory (`ISSUE-142`) & Querying (`ISSUE-140`):** Whether AriGraph-style episodic links resolve `ADR-0009`'s section-boundary amnesia and how hippocampal indexing would plug behind `Suite 18`'s query abstraction and `Suite 15`'s [`ISSUE-134`](../15-scientific-evaluation-and-benchmarking/resolved/ISSUE-134-schema-agnostic-graph-qa-and-reasoning-lift-evaluation.md) `ContextRetriever` benchmarking.

---

## 3. References

- Anokhin, P., et al. (2024). AriGraph: Learning Knowledge Graph World Models with Episodic Memory for LLM Agents. *arXiv:2407.04363*.
- Gutiérrez, B. J., Shu, Y., Gu, Y., Yasunaga, M., & Su, Y. (2024). HippoRAG: Neurobiologically Inspired Long-Term Memory for Large Language Models. *NeurIPS*, 59532–59569.
- Gutiérrez, B. J., et al. (2025). From RAG to Memory: Non-Parametric Continual Learning for Large Language Models (*HippoRAG 2*). *ICML*.
- Wu, J., Zhao, Y., Liao, Z., & Liu, M. (2026). A Survey on Knowledge Graph-Augmented Large Language Model Reasoning: Theoretical Challenges, Technical Pathways, and Evolutionary Logic. *Knowledge and Information Systems*, 68:261.
