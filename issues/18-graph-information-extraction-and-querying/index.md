# 18 — Modular Graph Information Extraction & Querying

This directory specifies the problem findings, architectural requirements, invariants, and cross-package integration boundaries for refactoring Episteme's graph querying and subgraph extraction layer into a unified, modular capability.

> [!IMPORTANT]
> **Design Scope Policy:** Per project direction, this suite documents **only observed codebase/literature findings, requirements, and integration targets**. No query language syntax, internal AST, or storage-backend product is prescribed here; evaluating existing libraries vs. formulating a bespoke query abstraction is intentionally left open for a dedicated architectural design phase.

---

## 1. Suite Registry

| Issue ID | Title | Target Package(s) | Roadmap Horizon | Priority | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| [**ISSUE-140**](ISSUE-140-modular-graph-information-extraction-and-query-requirements.md) | Modular Graph Information Extraction & Query Subsystem (Requirements & Integration Only — Solution Open) | `episteme-contracts`, `episteme-pipeline`, `episteme-eval`, `episteme-studio` | Horizon 1 & 2 | High | `Open` |

---

## 2. Cross-Suite Touchpoints

- **Suite 06 (`06-discovery-and-querying/`):** [`ISSUE-014`](../06-discovery-and-querying/ISSUE-014-neuro-symbolic-hybrid-search.md) (Studio hybrid search) depends on this subsystem as its underlying query execution layer.
- **Suite 15 (`15-scientific-evaluation-and-benchmarking/`):** `RetrievalView` and [`ISSUE-134`](../15-scientific-evaluation-and-benchmarking/resolved/ISSUE-134-schema-agnostic-graph-qa-and-reasoning-lift-evaluation.md) (`ContextRetriever` adapters) require token-budgeted, epistemically filtered subgraph extraction.
- **Suite 19 (`19-knowledge-agents-and-cognitive-memory/`):** [`ISSUE-141`](../19-knowledge-agents-and-cognitive-memory/ISSUE-141-knowledge-agents-requirements-use-cases-and-navigation-maneuvers.md)–[`ISSUE-143`](../19-knowledge-agents-and-cognitive-memory/ISSUE-143-neuro-symbolic-memory-indexing-hipporag-and-arigraph-investigation.md) rely on this query layer as the non-destructive execution surface for agent maneuvers and memory retrieval.
