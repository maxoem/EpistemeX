<div align="center">

# Episteme

**Modular, contract-first neuro-symbolic platform for constructing and evaluating layered Theory Graphs (`TheoryNet`) from unstructured scientific and technical literature.**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.13+](https://img.shields.io/badge/Python-3.13+-blue.svg)](https://www.python.org/downloads/release/python-3130/)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)
[![Documentation](https://img.shields.io/badge/Docs-Zensical-purple.svg)](docs/index.md)
[![Code Style: Ruff](https://img.shields.io/badge/code%20style-ruff-000000.svg)](https://github.com/astral-sh/ruff)

[Why Layered Theory Graphs?](#why-layered-theory-graphs) •
[Architecture](#architecture-overview) •
[Packages](#monorepo-packages) •
[Quickstart](#quickstart) •
[Workbench UI](#episteme-studio) •
[Evaluation](#graph-evaluation-epistemetrics) •
[Citation](#citation--license)

</div>

---

## What is Episteme?

**Episteme** is a domain-agnostic, schema-extensible Python (`>=3.13`) platform that progressively lifts unstructured German and English scientific and technical literature into a **three-layer Theory Graph (`TheoryNet`)**:

1. **Layer 1 — Span-Grounded Provenance:** Document hierarchy, section outlines, and exact character-offset chunks.
2. **Layer 2 — Disambiguated Knowledge Graph:** Schema-typed entities, context-aware sense resolution, and local/global relations.
3. **Layer 3 — Evaluable Theory Network (`TheoryNet`):** Core hypotheses, empirical observations, conditional/modal scoping, inferential and dialectical (support/attack) structure, and quantitative epistemic evaluation.

### Why Layered Theory Graphs?

Standard RAG indexes and flat Knowledge Graphs collapse scientific discourse into isolated factual triples (`(Subject, Predicate, Object)`). Evaluating real theories requires preserving **provenance spans, polysemous concepts, conditional scope, and competing support/attack chains**:

| Engineering Capability | Flat RAG / Triple KG | Episteme Theory Graph (`TheoryNet`) |
| :--- | :--- | :--- |
| **Provenance** | Coarse chunk or document IDs | Exact character-offset spans & hierarchical section trees |
| **Concept Disambiguation** | Flat string or vector merging | Context- and sense-aware entity resolution with polysemy splitting |
| **Theory & Argument Structure** | Undifferentiated factual triples | Layered hypotheses, empirical statements, and directed support/attack/undercut links |
| **Conditional & Modal Scope** | Unscoped assertions | Explicit separation of asserted, attributed, suppositional, and historical claims |
| **LLM Cost & Reliability** | Uncalibrated LLM calls | Conformal System-1/System-2 gating with constrained structured decoding |
| **Incremental Re-execution** | Full re-indexing on change | Content-addressed artifact DAG caching with parent-run hydration |

For how these engineering mechanisms map to formal philosophy of science (*Sneed/Balzer Theory-Nets*, *D-QBAF*, *Schurz/Lakatos/Thagard metrics*), see the [Systems ↔ Epistemology Rosetta Stone](docs/architecture/overview.md#systems--epistemology-rosetta-stone) and [From Knowledge Graphs to Theory Graphs](docs/concepts/kg_vs_tg.md).

---

## Architecture Overview

Episteme is built around a contract-first core (`episteme-contracts`) and lifts raw literature through three progressive graph layers into offline-first storage, quantitative evaluation, and an interactive workbench:

```mermaid
flowchart TD
    DOC["Scholarly & Technical Literature<br/>(Markdown / PDF / BibTeX)"]

    subgraph Layers ["Three-Layer Theory Graph Progression"]
        L1["Layer 1: Provenance & Structural Anchors<br/>(Section Outline Tree & Character-Offset Chunks)"]
        L2["Layer 2: Disambiguated Entity-Relation Graph<br/>(Schema-Typed Entities, Senses & Global Relations)"]
        L3["Layer 3: TheoryNet<br/>(Claims, Modal Scoping, Support/Attack & Equilibrium)"]
        L1 --> L2 --> L3
    end

    subgraph Ecosystem ["Storage, Evaluation & Workbench"]
        STORE[("Offline-First JSON Store<br/>& Optional Neo4j")]
        METRICS["epistemetrics<br/>(Topology, D-QBAF & 5-Pillar Metrics)"]
        STUDIO["episteme-studio<br/>(FastAPI + React/TS Workbench)"]
    end

    CONTRACTS["episteme-contracts<br/>(Pure Pydantic v2 Models, SchemaConfig & Protocols)"]

    DOC --> L1
    L3 --> STORE
    L3 --> METRICS
    L3 --> STUDIO
    Layers -.-> CONTRACTS
    METRICS -.->|"optional [contracts]"| CONTRACTS
    STUDIO --> CONTRACTS
```

Under the hood, the execution engine runs an **8-stage forward DAG** via the **5-service `ArtifactExecutionEngine`** with **conformal System-1/System-2 gating** and pluggable **`PostForwardStage`** plugins (`Closed-Loop Refinement`, optional `Theoretical Enrichment`, and opt-in formal/world-model extensions). See the [System Architecture Overview](docs/architecture/overview.md) and [Pipeline Architecture](docs/architecture/pipeline_architecture.md) for C4 component and runtime sequence diagrams.

---

## Monorepo Packages

| Package | Role & Dependencies | Location |
| :--- | :--- | :--- |
| **`episteme-contracts`** | Pure Pydantic v2 domain models (`L1–L3`), `SchemaConfig`, curation/signature ledgers, SHA-256 fingerprinting, and narrow `Protocol` ports (`pydantic>=2.0` + stdlib only). | [`packages/episteme-contracts/`](packages/episteme-contracts/) |
| **`episteme-pipeline`** | 8-stage forward extraction DAG, `PipelineBuilder` port bundles, 5-service `ArtifactExecutionEngine`, `PostForwardStage` plugins, conformal `DecisionEngine` cascades, offline JSON stores, optional Neo4j projector, and Langfuse telemetry. | [`packages/episteme-pipeline/`](packages/episteme-pipeline/) |
| **`epistemetrics`** | Standalone formal theory-graph evaluation library implementing graph topology, continuous `D-QBAF` equilibrium solvers, and Schurz/Lakatos/Thagard metrics. | [`packages/epistemetrics/`](packages/epistemetrics/) |
| **`episteme-studio`** | Run-oriented visual workbench with a FastAPI backend and React/TypeScript UI for graph exploration, DAG lineage inspection, run diffs, and HITL curation. | [`packages/episteme-studio/`](packages/episteme-studio/) |
| *Opt-In Extensions* | Modular neuro-symbolic plugins (`episteme-formal` for Lean 4/SMT verification, `episteme-worldmodel` for neural triage/IR) attach downstream of `episteme-contracts` and `PostForwardStage` without adding heavy dependencies to core packages. | [Architecture Overview](docs/architecture/overview.md) · [Roadmap](docs/roadmap.md) |

---

## Quickstart

Episteme runs **offline-first** using local JSON artifact and manifest stores (`.pipeline_artifacts/` and `.pipeline_runs/`) by default — no Neo4j instance is required unless you enable graph projection.

### Prerequisites

* Python **3.13+**
* [`uv`](https://docs.astral.sh/uv/) package manager
* *(Optional)* Neo4j 5.x+ with APOC / Graph Data Science (GDS) for live graph projection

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

# Optional Neo4j projection backend (not required for offline-first execution)
NEO4J_URL="neo4j://127.0.0.1:7687"
NEO4J_USERNAME="neo4j"
NEO4J_PASSWORD="neo4jdbpass"
NEO4J_DATABASE="neo4j"
```

### 3. Run the Bundled End-to-End Example

```bash
uv run python packages/episteme-pipeline/examples/pipeline_full_run.py
```

### 4. Programmatic Usage with `PipelineBuilder`

```python
import asyncio
from episteme_contracts import PipelineInput
from episteme_pipeline import ModelPorts, PipelineBuilder, PipelineConfig, StoragePorts

async def main() -> None:
    config = PipelineConfig()
    # Inject your LLM, embedding, and reranker adapters implementing ModelPorts protocols
    builder = PipelineBuilder(
        config=config,
        models=ModelPorts(
            llm=my_llm,
            embedding_model=my_embedder,
            relation_reranker=my_reranker,
        ),
    )

    # Optional: attach a Neo4j GraphWriter via StoragePorts; omit for offline-first JSON storage
    # builder = builder.with_storage(StoragePorts(projection_graph=my_neo4j_store))

    pipeline = builder.build(task="knowledge_graph")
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

**Episteme Studio** provides a FastAPI + React/TypeScript workbench for inspecting L1–L3 Theory Graphs, artifact DAG lineage, run-to-run diffs, schema overlays, and human-in-the-loop curation.

Explore pre-computed runs immediately with **zero database or API key setup**:

```bash
uv run episteme-studio serve --demo
```

Or launch against your own local runs and optional Neo4j backend:

```bash
uv run episteme-studio serve
```

Open `http://127.0.0.1:8000` to access the workbench.

---

## Graph Evaluation (`epistemetrics`)

`epistemetrics` can be used completely independently of the extraction pipeline to evaluate theory graphs across **5 quantitative pillars** (structural topology, epistemic coherence, empirical power, theory dynamics, and metatheoretical metrics) alongside continuous `D-QBAF` equilibrium solvers:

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
