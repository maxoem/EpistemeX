---
template: home.html
title: Episteme — Neuro-Symbolic Language & Argument-Graph Platform
description: Modular, content-addressed NLP & hypergraph compilation engine transforming scientific and technical literature into span-grounded knowledge graphs, defeasible argument hypergraphs, and evaluable theory networks.
hide:
  - navigation
  - toc
---

# Episteme: Neuro-Symbolic Language & Graph Engineering Platform

**Episteme** is a modular, contract-first Python (`>=3.13`) platform that compiles unstructured scientific and technical text into **span-grounded knowledge graphs**, **defeasible argument hypergraphs**, and **quantitatively evaluable theory networks**.

[![License](https://img.shields.io/badge/License-MIT-blue.svg)](https://opensource.org/licenses/MIT)
[![Python 3.13](https://img.shields.io/badge/python-3.13-blue.svg)](https://www.python.org/downloads/release/python-3130/)
[![Code Style: Ruff](https://img.shields.io/badge/code%20style-ruff-000000.svg)](https://github.com/astral-sh/ruff)

---

## Core Engineering Capabilities

Unlike conventional RAG pipelines or flat `(subject, predicate, object)` knowledge graphs, Episteme builds a **three-layer stratified representation** over deterministic, content-addressed execution:

1. **Layer 1 — Span-Grounded Document Provenance:** Hierarchical section outlining (`GlobalStructuralAnchor`) and character-offset chunking.
2. **Layer 2 — Context-Disambiguated Entity-Relation Graph:** Polysemy-aware entity resolution (`EntityConception`), latent consolidation, and cross-document dense retrieval + reranking.
3. **Layer 3 — Defeasible Argument Hypergraph (`TheoryNet`):** Directed support/attack/undercut hyperedges, perspective/modal scoping (`asserted`, `attributed`, `suppositional`, `historical`), and continuous bipolar argumentation equilibrium (`D-QBAF`).

Under the hood, the runtime executes an **8-stage forward DAG** (`1, 2, 3, 3b, 4, 4b, 5, 6` with optional `Theoretical Enrichment` DAG extension) followed by pluggable **`PostForwardStage`** plugins (`ClosedLoopRefinementStage` and opt-in formal/world-model stages) backed by offline-first `ManifestTracker` SHA-256 lineage caching, JSON artifact/manifest stores, and optional batched Neo4j projection (`[neo4j]`).

---

## Documentation Pillars

The documentation is organized into **5 top-level sections** (Home plus 4 Diátaxis pillars):

<div class="grid cards" markdown>

-   :material-rocket-launch:{ .lg .middle } __Getting Started__

    ---

    Prerequisites (`Python >= 3.13`, `uv`), quickstart, `PipelineBuilder` setup, Docker deployment, tutorials, and task how-to guides.

    - [Quickstart & Setup](getting_started/quick_start.md){ data-preview }
    - [Episteme Studio Workbench](getting_started/studio.md){ data-preview }
    - [How-To Guides](how_to/run_pipeline.md){ data-preview }

-   :material-cog-sync:{ .lg .middle } __Language & Pipeline Engineering__

    ---

    The 8-stage forward extraction DAG, pluggable `PostForwardStage` recovery/enrichment, conformal System-1/System-2 gating, and Langfuse observability.

    - [Pipeline Workflow Overview](workflow/index.md){ data-preview }
    - [Stage 1–6 Execution](workflow/1_data_foundation/index.md){ data-preview }
    - [Post-Forward Stages](workflow/post_processing/index.md){ data-preview }
    - [Telemetry & Observability](observability/events.md){ data-preview }

-   :material-pillar:{ .lg .middle } __Architecture & API Reference__

    ---

    Contract-first workspace layout, 5-service `ArtifactExecutionEngine`, **26 Architecture Decision Records (ADRs)**, and per-package API specs.

    - [System Architecture Overview](architecture/overview.md){ data-preview }
    - [Artifact & Run Model](architecture/artifact_run_model.md){ data-preview }
    - [ADR Register (0001–0026)](adr/index.md){ data-preview }
    - [`episteme-contracts` Reference](reference/contracts.md){ data-preview }
    - [`episteme-pipeline` Reference](reference/pipeline.md){ data-preview }

-   :material-chart-bell-curve-cumulative:{ .lg .middle } __Epistemology, Metrics & Research__

    ---

    Formal structuralist graph theory (*Sneed/Balzer Theory-Nets*, *D-QBAF*, *Schurz/Lakatos/Thagard metrics*), evaluation benchmarks, and conceptual glossary.

    - [Conceptual Foundations](concepts/index.md){ data-preview }
    - [Knowledge Graphs vs. Theory Graphs](concepts/kg_vs_tg.md){ data-preview }
    - [Epistemetrics Suite Overview](concepts/theory/metrics/index.md){ data-preview }
    - [Empirical Metrics & Validation](research/metrics.md){ data-preview }

</div>

---

## Workspace Package Architecture

```mermaid
flowchart TD
    Contracts["packages/episteme-contracts<br/>(Pure Pydantic v2 + Fingerprintable + Protocols)"]
    Metrics["packages/epistemetrics<br/>(Graph Topology + D-QBAF Solvers + Scientific Virtue Metrics)"]
    Pipeline["packages/episteme-pipeline<br/>(5-Service DAG Runtime + 8 Forward Stages + PostForwardStage)"]
    Studio["packages/episteme-studio<br/>(FastAPI Workbench + React/TS DAG & Graph Inspector)"]

    Pipeline --> Contracts
    Pipeline --> Metrics
    Metrics -.->|"optional [contracts]"| Contracts
    Studio --> Contracts
    Studio -.->|"optional [worker]"| Pipeline
    Studio --> Metrics
```
