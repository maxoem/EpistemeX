<div align="center">

# Episteme

**Modular neuro-symbolic pipeline compiling unstructured scientific and technical text into span-grounded knowledge graphs, defeasible argument hypergraphs, and formally verifiable theory networks.**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.13+](https://img.shields.io/badge/Python-3.13+-blue.svg)](https://www.python.org/downloads/release/python-3130/)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)
[![Documentation](https://img.shields.io/badge/Docs-Zensical-purple.svg)](docs/index.md)
[![Code Style: Ruff](https://img.shields.io/badge/code%20style-ruff-000000.svg)](https://github.com/astral-sh/ruff)

[Why Stratified Argument Hypergraphs?](#why-stratified-argument-hypergraphs) •
[Architecture](#architecture-overview) •
[Packages](#monorepo-packages) •
[Quickstart](#quickstart) •
[Workbench UI](#episteme-studio) •
[Evaluation](#graph-evaluation-epistemetrics) •
[Citation](#citation--license)

</div>

---

## What is Episteme?

**Episteme** is a contract-first Python (`>=3.13`) **Language-to-Argument-Graph Engine**. It turns raw PDF/Markdown literature and technical specifications into a three-layer stratified property graph backed by content-addressed DAG caching, conformal System-1/System-2 LLM gating, and pluggable post-forward verification/recovery stages.

### Why Stratified Argument Hypergraphs?

Standard RAG indexes and flat Knowledge Graphs collapse claims into isolated factual triples (`(Subject, Predicate, Object)`). Scientific, legal, policy, and technical reasoning depends on **conditional scope, conflicting evidence, provenance spans, and inferential support/attack chains**:

| Engineering Capability | Flat RAG / Triple KG | Episteme Stratified Theory-Graph Engine |
| :--- | :--- | :--- |
| **Provenance** | Coarse chunk or document IDs | Exact character-offset spans & ToC holon trees (`L1Document` / `L1Chunk`) |
| **Entity Disambiguation** | Flat string/vector merging | Context- and sense-stratified entity conceptions (`EntityConception`, polysemy splitting) |
| **Dialectical Semantics** | Undifferentiated factual triples | Directed support/attack/undercut hyperedges (`TheoryRelation`) + continuous `D-QBAF` equilibrium |
| **Conditional & Modal Scope** | Unscoped assertions | Explicit `asserted`, `attributed`, `suppositional`, and `historical` scoping (`IntensionalMode`) |
| **LLM Cost & Reliability** | Uncalibrated LLM calls | Conformal System-1/System-2 cascades (`ConformalCalibrator`) + constrained decoding |
| **Incremental Re-execution** | Full re-indexing on change | Content-addressed artifact DAG (`ManifestTracker`) with parent-chain hydration |

### Systems ↔ Epistemology Rosetta Stone

Episteme separates **Tier-1 Systems Infrastructure** (runtime, contracts, orchestration) from **Tier-2 Formal Epistemology & Graph Math** (Layer-3 semantics and evaluation metrics):

| Systems / NLP Concept (Runtime & Front Door) | Formal Epistemology Concept (Layer-3 & `epistemetrics`) |
| :--- | :--- |
| **Content-Addressed Artifact DAG & Lineage Caching** | Immutable run provenance & structural lineage (`ManifestTracker`) |
| **Calibrated System-1 / System-2 LLM Cascade** | Neuro-symbolic perception gating (`DecisionEngine`, conformal prediction sets) |
| **Context-Scoped Entity & Sense Disambiguation** | `EntityConception` stratification & `POLYSEMY_COLLISION` splitting |
| **Perspective & Conditional Scope Isolation** | Intensional scoping (`ScopeType`, `IntensionalMode`) |
| **Argument Hypergraph & Continuous Equilibrium Solver** | Sneed/Balzer `TheoryNet` & `D-QBAF` gradual semantics ($\tau^*$) |
| **Closed-Loop Post-Forward Recovery (`PostForwardStage`)** | Top-down Hermeneutic Refinement ($L_4/L_3 \to L_2/L_1$) |

---

## Architecture Overview

Episteme executes an **8-stage forward DAG** (`1, 2, 3, 3b, 4, 4b, 5, 6`) followed by pluggable **`PostForwardStage`** plugins (`Theoretical Enrichment`, `Closed-Loop Refinement`, and opt-in formal/world-model verifiers) over a decoupled 5-service runtime:

```mermaid
flowchart TD
    subgraph Contracts ["packages/episteme-contracts (Pure Pydantic v2 + Protocols)"]
        C["L1–L3 Domain Models · SchemaConfig · stable_fingerprint · Narrow Protocols"]
    end

    subgraph Runtime ["packages/episteme-pipeline (5-Service DAG Runtime)"]
        Builder["PipelineBuilder & Typed Port Bundles"]
        Fwd["PhaseExecutor: 8-Stage Forward DAG<br/>(1 Ingestion → 2 Entity → 3 Relations → 3b Consolidation →<br/>4 Maturation → 4b Argument Mining → 5 Fusion → 6 TheoryNet)"]
        Post["PostForwardRunner: Pluggable PostForwardStage Loop<br/>(Enrichment · ClosedLoopRefinementStage · Opt-In Verifiers)"]
        Services["ManifestTracker · RunHydrationService · ProjectionCoordinator"]
        Builder --> Fwd --> Post
        Fwd --> Services
        Post --> Services
    end

    subgraph Ecosystem ["Storage, Evaluation & Workbench"]
        Neo4j[("Neo4j Dual Graph<br/>& JsonArtifactStore")]
        Metrics["epistemetrics<br/>(Topology, D-QBAF & Scientific Virtue)"]
        Studio["episteme-studio<br/>(FastAPI + React/TS Workbench)"]
    end

    Runtime --> Contracts
    Runtime --> Metrics
    Services --> Neo4j
    Studio --> Contracts
    Studio --> Runtime
    Studio --> Metrics
```

---

## Monorepo Packages

| Package | Role & Dependencies | Location |
| :--- | :--- | :--- |
| **`episteme-contracts`** | Pure Pydantic v2 domain models (`L1–L3`), `SchemaConfig`, `EpistemicCurationLedger`, `FormalSignatureLedger`, `stable_fingerprint`, dataclass-safe `find_components()`, and narrow `Protocol` ports (`pydantic>=2.0` + stdlib only). | [`packages/episteme-contracts/`](packages/episteme-contracts/) |
| **`episteme-pipeline`** | 8-stage forward extraction DAG, `PipelineBuilder` port bundles, 5-service `ArtifactExecutionEngine`, `PostForwardStage` plugins, conformal `DecisionEngine` cascades, Neo4j dual-graph projector, and Langfuse observability. | [`packages/episteme-pipeline/`](packages/episteme-pipeline/) |
| **`epistemetrics`** | Standalone formal theory-graph evaluation library implementing graph topology, continuous `D-QBAF` equilibrium solvers, and Schurz/Lakatos/Thagard metrics. | [`packages/epistemetrics/`](packages/epistemetrics/) |
| **`episteme-studio`** | Run-oriented visual workbench with a FastAPI backend and React/TypeScript UI for DAG inspection, run diffs, and HITL curation. | [`packages/episteme-studio/`](packages/episteme-studio/) |
| *Opt-In Extensions* | Modular neuro-symbolic plugins (`episteme-formal` for Lean 4/SMT, `episteme-worldmodel` for neural triage/IR) attach downstream of `episteme-contracts` and `PostForwardStage` without polluting core dependencies. | [`issues/12-...`](issues/12-neuro-symbolic-world-models-and-lean/index.md) |

---

## Quickstart

### Prerequisites

* Python **3.13+**
* [`uv`](https://docs.astral.sh/uv/) package manager
* *(Optional)* Neo4j 5.x+ with APOC / Graph Data Science (GDS) for graph projection

### 1. Installation

```bash
git clone https://github.com/maxoem/episteme.git
cd episteme
uv sync
```

### 2. Configure Environment

Create a `.env` file in the project root:

```bash
OPENAI_API_KEY="your-api-key"
LLM_MODEL="openai/gpt-4o-mini"
EMBED_MODEL="openai/text-embedding-3-small"

# Optional Neo4j projection backend
NEO4J_URL="neo4j://127.0.0.1:7687"
NEO4J_USERNAME="neo4j"
NEO4J_PASSWORD="neo4jdbpass"
NEO4J_DATABASE="neo4j"
```

### 3. Build & Run with `PipelineBuilder`

```python
import asyncio
from episteme_contracts import PipelineInput
from episteme_pipeline import ModelPorts, PipelineBuilder, PipelineConfig, StoragePorts

async def main() -> None:
    config = PipelineConfig()
    pipeline = (
        PipelineBuilder(
            config=config,
            models=ModelPorts(
                llm=my_llm,
                embedding_model=my_embedder,
                relation_reranker=my_reranker,
            ),
        )
        .with_storage(StoragePorts(projection_graph=my_neo4j_store))
        .build(task="knowledge_graph")
    )
    result = await pipeline.run(
        PipelineInput(
            source_paths=["packages/episteme-pipeline/examples/text/teachers_expectancies.md"],
            metadata={"domain": "social_psychology", "language": "en"},
        )
    )
    print(f"Run {result.manifest.run_id} completed with {len(result.report.artifact_entries)} artifacts")

if __name__ == "__main__":
    asyncio.run(main())
```

---

## Episteme Studio

**Episteme Studio** provides a FastAPI + React/TypeScript workbench for inspecting artifact DAG lineage, comparing run diffs, viewing schema overlays, and managing human-in-the-loop curation:

```bash
uv run episteme-studio
```

Open `http://localhost:8000` to access the workbench.

---

## Graph Evaluation (`epistemetrics`)

`epistemetrics` can be used completely independently of the extraction pipeline to analyze graph topologies and dialectical equilibria:

```python
import networkx as nx
from epistemetrics import louvain_communities, page_rank

graph = nx.DiGraph()
graph.add_edge("Hypothesis_1", "Observation_A", weight=0.9)
graph.add_edge("Hypothesis_1", "Observation_B", weight=0.8)

pr_result = page_rank(graph)
communities = louvain_communities(graph)
print(f"Epistemic Centrality: {pr_result.scores}")
```

---

## Development & Verification

```bash
# Run full workspace + architecture fitness tests
uv run pytest

# Lint all packages
uv run ruff check .

# Build Zensical documentation
uv run zensical build --strict
```

* **Architecture Decisions**: Major technical trade-offs are documented in [`docs/adr/`](docs/adr/index.md) (`ADR-0001` through `ADR-0026`).
* **Coding Standards**: Strict typing, zero `getattr` dispatch, and NumPy-style docstrings are enforced across all modules.

---

## Citation & License

This project is licensed under the [MIT License](LICENSE).

```bibtex
@article{maoem2026episteme,
  title={Episteme: A Neuro-Symbolic Engine for Scientific Theory Graph Construction and Evaluation},
  author={MAOEM},
  year={2026},
  url={https://github.com/maxoem/episteme}
}
```
