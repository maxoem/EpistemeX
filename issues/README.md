# Issue & Feature Specification Registry

This directory contains the structured engineering backlog, feature specifications, and research issues for **Episteme**
(`episteme-contracts`, `episteme-pipeline`, `epistemetrics`, and `episteme-studio`).

The issues are decomposed from the master functional specification ([`requirements_glp_project.md`](shared/requirements_glp_project.md)) and historical visual mapping audit ([`requirements_visual_mapping.md`](shared/requirements_visual_mapping.md)), realigned with the project's strategic roadmap in [`docs/roadmap.md`](../docs/roadmap.md).

---

## Directory Organization

```
issues/
├── README.md                                    # Master index and status registry
├── shared/                                      # Historical source specifications
│   ├── requirements_glp_project.md              # Master feature specification report
│   └── requirements_visual_mapping.md           # V0.1/V0.2 triage evaluation
├── 01-visualization/                            # Canvas rendering, layouts, and projections
├── 02-structuralist-engine/                     # Model-theoretic decomposition & tenability
├── 03-epistemic-metrics/                        # Epistemetrics algorithms, virtues & QBAF solvers
├── 04-diachronic-dynamics/                      # Theory reduction, Kuhn-loss & temporal dynamics
├── 05-hitl-and-orchestration/                   # Human curation, staging & decision auditing
├── 06-discovery-and-querying/                   # Hybrid search, LBD Swanson linking & schema design
├── 08-pipeline-enhancements/                    # Macro community synthesis & chunking hygiene
├── 10-formal-conceptual-docs/                   # Formal & conceptual documentation alignment
├── 11-epistemetrics-formal-concept/             # Formal & mathematical audit of epistemetrics suite
├── 12-neuro-symbolic-world-models-and-lean/     # Contracts extraction, opt-in Lean 4 & world models
├── 14-monorepo-cicd-and-governance/             # Isolated CI/CD leaf checks, strict PR gates & plugin jobs
├── 15-scientific-evaluation-and-benchmarking/   # episteme-eval extraction, role views, optimal bipartite alignment & rigor
├── 16-episteme-studio-deferred/                 # Deferred Studio UI/read-plane decoupling & workbench redesign
└── archived/                                    # Resolved, superseded, and legacy issue suites
    ├── 07-evaluation-harness/                   # Superseded by Suite 15 (ISSUE-018–021, ISSUE-024)
    ├── 09-architecture-workflow-domain/         # Resolved runtime & architecture refactor (ISSUE-046–065, ISSUE-108–110)
    ├── 13-core-architecture-and-docs-refactoring/ # Implemented core architecture & docs overhaul (ISSUE-116–120, 122–126)
    ├── legacy-10-decision-engine-and-jev-index.md # Legacy index for removed 10-decision-engine-and-jev suite
    └── action_plan_qbaf.md                      # Historical QBAF action plan
```

---

## Master Active Issues Index

| Issue ID                                                                                               | Title                                                       | Domain / Category        | Target Package                          | Roadmap Horizon | Priority | Status        |
|:-------------------------------------------------------------------------------------------------------|:------------------------------------------------------------|:-------------------------|:----------------------------------------|:----------------|:---------|:--------------|
| [**ISSUE-001**](01-visualization/ISSUE-001-poset-and-spectral-layouts.md)                              | Topological Poset & Spectral Graph Layouts                  | 01-Visualization         | `episteme-studio`                       | Horizon 1       | Medium   | `Open`        |
| [**ISSUE-002**](01-visualization/ISSUE-002-multigraph-encoding-and-projection-cones.md)                | Multigraph Parallel Edges & Layer Projection Cones          | 01-Visualization         | `episteme-studio`                       | Horizon 1       | Low      | `Open`        |
| [**ISSUE-003**](02-structuralist-engine/ISSUE-003-structuralist-quintuple-projections.md)              | Structuralist Quintuple Projections ($M_p, GC, GL$)         | 02-Structuralist         | `episteme-studio` / `episteme-pipeline` | Horizon 1       | High     | `Open`        |
| [**ISSUE-004**](02-structuralist-engine/ISSUE-004-interactive-tenability-blur-slider.md)               | Real-Time Tenability Blur Slider ($\delta^*$)               | 02-Structuralist         | `episteme-studio`                       | Horizon 1       | Medium   | `Open`        |
| [**ISSUE-005**](02-structuralist-engine/ISSUE-005-sneedian-theoreticity-and-ramseyification.md)        | Sneedian $T$-Theoreticity & Ramsey Verification             | 02-Structuralist         | `episteme-pipeline` / `epistemetrics`   | Horizon 3       | Low      | `Research`    |
| [**ISSUE-006**](03-epistemic-metrics/ISSUE-006-novacek-hypothesis-virtues-suite.md)                    | Nováček Hypothesis Virtues Suite                            | 03-Epistemic Metrics     | `epistemetrics` / `episteme-studio`     | Horizon 1 & 2   | High     | `In Progress` |
| [**ISSUE-007**](03-epistemic-metrics/ISSUE-007-pareto-frontier-analytics-view.md)                      | Pareto Frontier Multi-Virtue Visualizer                     | 03-Epistemic Metrics     | `episteme-studio`                       | Horizon 2       | Medium   | `Open`        |
| [**ISSUE-008**](03-epistemic-metrics/ISSUE-008-extended-newman-centrality-metrics.md)                  | Extended Newman Centrality (Closeness, Katz, HITS)          | 03-Epistemic Metrics     | `epistemetrics` / `episteme-studio`     | Horizon 1       | Medium   | `Open`        |
| [**ISSUE-009**](03-epistemic-metrics/ISSUE-009-global-qbaf-solvers-and-thagardian-harmony.md)          | Global QBAF Solvers & Thagardian Harmony (ECHO)             | 03-Epistemic Metrics     | `epistemetrics` / `episteme-studio`     | Horizon 2       | High     | `Open`        |
| [**ISSUE-010**](04-diachronic-dynamics/ISSUE-010-theory-reduction-and-kuhn-loss-tracking.md)           | Theory Reduction Matrices ($\rho$) & Kuhn-Loss              | 04-Diachronic            | `episteme-pipeline` / `episteme-studio` | Horizon 3       | High     | `Research`    |
| [**ISSUE-011**](04-diachronic-dynamics/ISSUE-011-diachronic-timeline-and-terminology-drift.md)         | Diachronic Timeline Scrubber & Terminology Drift            | 04-Diachronic            | `episteme-studio`                       | Horizon 3       | Medium   | `Open`        |
| [**ISSUE-012**](05-hitl-and-orchestration/ISSUE-012-hitl-inline-curation-and-staging-editor.md)        | HITL Inline Curation & Staging Editor                       | 05-HITL & Orchestration  | `episteme-studio`                       | Horizon 1       | High     | `Open`        |
| [**ISSUE-013**](05-hitl-and-orchestration/ISSUE-013-retrieval-mips-and-rerank-decision-auditing.md)    | Retrieval MIPS & Rerank Decision Auditing                   | 05-HITL & Orchestration  | `episteme-studio` / `episteme-pipeline` | Horizon 1       | Medium   | `Open`        |
| [**ISSUE-014**](06-discovery-and-querying/ISSUE-014-neuro-symbolic-hybrid-search.md)                   | Neuro-Symbolic Hybrid Vector & Graph Search                 | 06-Discovery & Query     | `episteme-studio` / `episteme-pipeline` | Horizon 2       | High     | `Open`        |
| [**ISSUE-015**](06-discovery-and-querying/ISSUE-015-literature-based-discovery-swanson-linking.md)     | Literature-Based Discovery (Swanson $A$-$C$-$B$)            | 06-Discovery & Query     | `episteme-pipeline` / `episteme-studio` | Horizon 3       | Low      | `Research`    |
| [**ISSUE-016**](06-discovery-and-querying/ISSUE-016-neutral-contradiction-management-workspace.md)     | Neutral Contradiction Workspace ($\langle B, D, U \rangle$) | 06-Discovery & Query     | `episteme-studio` / `episteme-pipeline` | Horizon 3       | Medium   | `Research`    |
| [**ISSUE-017**](06-discovery-and-querying/ISSUE-017-visual-metamodel-and-schema-designer.md)           | Visual Metamodel & Ontology Schema Designer                 | 06-Discovery & Query     | `episteme-studio` / `episteme-pipeline` | Horizon 1 & 2   | Medium   | `Open`        |
| [**ISSUE-022**](08-pipeline-enhancements/ISSUE-022-hierarchical-leiden-community-summarization.md)     | Hierarchical Leiden Community Summarization & Synthesis     | 08-Pipeline Enhancements | `episteme-pipeline`                     | Horizon 2       | Medium   | `Open`        |
| [**ISSUE-023**](08-pipeline-enhancements/ISSUE-023-chunker-tokenization-and-provenance-hygiene.md)     | SemanticChunker Tokenization & Configurable Encodings       | 08-Pipeline Enhancements | `episteme-pipeline`                     | Horizon 1       | Low      | `Open`        |
| [**ISSUE-025**](03-epistemic-metrics/ISSUE-025-model-theoretic-plausibility-score.md)                  | Model-Theoretic Plausibility Score ($p$) on Edges           | 03-Epistemic Metrics     | `epistemetrics` / `episteme-pipeline`   | Horizon 2       | Medium   | `Open`        |
| [**ISSUE-111**](12-neuro-symbolic-world-models-and-lean/ISSUE-111-core-epistemic-commit-interceptor-and-operator-algebra.md) | Neuro-Symbolic Verification Contracts, `EpistemicVerificationService` & Sidecar Verdicts | 12-Neuro-Symbolic & Lean | `episteme-contracts` / `episteme-pipeline` / `episteme-studio` | Horizon 2       | High     | `Proposal`    |
| [**ISSUE-112**](12-neuro-symbolic-world-models-and-lean/ISSUE-112-inductive-graph-world-model-and-jepa-capabilities.md) | Type-A World Models: Supervised Inductive Triage, Exact D-QBAF Counterfactuals & JEPA Track | 12-Neuro-Symbolic & Lean | `episteme-worldmodel` / `epistemetrics` / `episteme-studio` | Horizon 2 & 3   | Medium   | `Research`    |
| [**ISSUE-113**](12-neuro-symbolic-world-models-and-lean/ISSUE-113-lean4-formal-verification-oracle-and-logikey-adapter.md) | Opt-In Lean 4 Integration: Consistency Checking, Calculation & Deductive Verification | 12-Neuro-Symbolic & Lean | `episteme-formal` / `episteme-contracts` | Horizon 2 & 3   | High     | `Research`    |
| [**ISSUE-114**](12-neuro-symbolic-world-models-and-lean/ISSUE-114-neuro-symbolic-interaction-dynamics-and-distillation.md) | Neuro-Symbolic Synergy: Cross-System Interaction Dynamics & Mode-2-to-Mode-1 Calibration | 12-Neuro-Symbolic & Lean | `episteme-formal` / `episteme-worldmodel` / `episteme-pipeline` / `epistemetrics` | Horizon 3 | Medium | `Research`    |
| [**ISSUE-115**](12-neuro-symbolic-world-models-and-lean/ISSUE-115-epistemic-node-router-and-programmatic-empirical-world-models.md) | `EpistemicNodeRouter` (2×2 Hume's Fork) & Declarative Transition Graph World Models | 12-Neuro-Symbolic & Lean | `episteme-contracts` / `episteme-pipeline` / `episteme-worldmodel` / `episteme-formal` | Horizon 2 & 3 | High | `Research`    |
| [**ISSUE-121**](14-monorepo-cicd-and-governance/ISSUE-121-monorepo-cicd-hardening-and-plugin-isolation.md) | Monorepo CI/CD Hardening, Leaf-Package Isolation & Suite 12 Plugin Jobs | 14-Monorepo CI/CD | `.github/workflows/` / `packages/*` | Horizon 1 & 2 | High | `Open` |
| [**ISSUE-127**](15-scientific-evaluation-and-benchmarking/ISSUE-127-evaluation-contracts-typed-scopes-and-package-extraction.md) | Pure Evaluation Contracts, Role Views, Store Ports & `packages/episteme-eval/` Extraction | 15-Scientific Eval | `episteme-contracts` / `episteme-eval` / `episteme-pipeline` / `tests/architecture` | Horizon 1 & 2 | Critical | `Open` |
| [**ISSUE-128**](15-scientific-evaluation-and-benchmarking/ISSUE-128-run-scope-hydration-bipartite-alignment-ledger-and-caching.md) | Port-Injected `RunSnapshotLoader`, `OptimalBipartiteAligner` (`GraphAlignment`), Caching & Observable Hooks | 15-Scientific Eval | `episteme-eval` / `episteme-contracts` / `episteme-pipeline` | Horizon 1 | Critical | `Open` |
| [**ISSUE-129**](15-scientific-evaluation-and-benchmarking/ISSUE-129-domain-evaluators-kg-argumentation-theorynet-and-calibration.md) | Scoped Domain Evaluators: Grounding, Knowledge Graphs, Argument Hypergraphs, Confusion Matrices, Theory-Nets & Calibration | 15-Scientific Eval | `episteme-eval` / `epistemetrics` | Horizon 1 & 2 | High | `Open` |
| [**ISSUE-130**](15-scientific-evaluation-and-benchmarking/ISSUE-130-neuro-symbolic-cascade-world-model-and-lean4-evaluators.md) | Neuro-Symbolic Evaluators: Conformal Cascade Coverage, Opt-In Lean 4 Verification & World Models | 15-Scientific Eval | `episteme-eval` / `episteme-contracts` / `episteme-formal` / `episteme-worldmodel` | Horizon 2 | High | `Open` |
| [**ISSUE-131**](15-scientific-evaluation-and-benchmarking/ISSUE-131-controlled-baselines-stage-ablation-and-end-to-end-robustness.md) | Controlled Same-Backbone Baselines, `run_from_stage()` Ablations & End-to-End Input Robustness | 15-Scientific Eval | `episteme-eval[pipeline]` / `episteme-pipeline` | Horizon 1 & 2 | High | `Open` |
| [**ISSUE-132**](15-scientific-evaluation-and-benchmarking/ISSUE-132-statistical-rigor-bilingual-benchmarks-and-performance-profiling.md) | Statistical Inference, Bilingual DE/EN Benchmarks, Krippendorff's $\alpha$ & Asymptotic Performance Suite | 15-Scientific Eval | `episteme-eval` / `datasets/` / `docs/research/` | Horizon 1 & 2 | High | `Open` |
| [**ISSUE-133**](16-episteme-studio-deferred/ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md) | `episteme-studio` Evaluation Read-Plane Decoupling, Adapter Decomposition & Curation Loop | 16-Studio (Deferred) | `episteme-studio` / `episteme-contracts` / `tests/architecture` | Post-Suite 15 | High | `Deferred` |
| [**ISSUE-134**](15-scientific-evaluation-and-benchmarking/ISSUE-134-schema-agnostic-graph-qa-and-reasoning-lift-evaluation.md) | Schema-Agnostic Downstream Graph-QA & Multi-Hop Reasoning Lift Evaluation | 15-Scientific Eval | `episteme-contracts` / `episteme-eval` | Horizon 1 & 2 | High | `Open` |

---

## Archived / Resolved & Superseded Suites

| Suite / Artifact | Issues Covered | Summary | Status |
|:-----------------|:---------------|:--------|:-------|
| [**07-evaluation-harness/**](archived/07-evaluation-harness/ISSUE-024-scigraph-evaluation-methodology.md) | `ISSUE-018`–`021`, `ISSUE-024` | Early `episteme-pipeline`-coupled evaluation drafts, replaced by [`15-scientific-evaluation-and-benchmarking/`](15-scientific-evaluation-and-benchmarking/index.md) | `Superseded` |
| [**09-architecture-workflow-domain/**](archived/09-architecture-workflow-domain/index.md) | `ISSUE-046`–`065`, `ISSUE-108`–`110` | Runtime, workflow, and architecture refactoring issues | `Resolved` |
| [**13-core-architecture-and-docs-refactoring/**](archived/13-core-architecture-and-docs-refactoring/index.md) | `ISSUE-116`–`120`, `ISSUE-122`–`126`, `ADR-0026` | Workspace contract extraction (`episteme-contracts`), 5-service runtime split, `PipelineBuilder`, Stage 1–8 alignment, and C4 docs overhaul | `Implemented` |
| [**legacy-10-decision-engine-and-jev-index.md**](archived/legacy-10-decision-engine-and-jev-index.md) | `ISSUE-035`–`045` | Historical index for removed `10-decision-engine-and-jev/` folder | `Archived` |
| [**action_plan_qbaf.md**](archived/action_plan_qbaf.md) | — | Historical QBAF action plan | `Archived` |
