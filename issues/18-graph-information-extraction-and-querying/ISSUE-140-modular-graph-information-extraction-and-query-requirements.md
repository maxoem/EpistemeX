# [ISSUE-140] Modular Graph Information Extraction & Query Subsystem (Requirements & Integration Only — Solution Open)

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-140` |
| **Domain / Category** | `18-Graph Information Extraction & Querying` — Multi-Layer Querying & Subgraph Extraction |
| **Target Package(s)** | `packages/episteme-contracts/` (`protocols/query.py`), `packages/episteme-pipeline/` (`artifacts/subgraph_reader.py`), `packages/episteme-eval/`, `packages/episteme-studio/` |
| **Priority** | **High** (Unblocks Token-Budgeted Retrieval, Evaluation & Future Knowledge Agents) |
| **Status** | `Open` *(Requirements & Integration Only — Solution Not Yet Defined)* |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Governing Suite** | [Suite 18 Index](index.md) |

---

## 1. Observed Codebase & Literature Findings

An audit of [`episteme_contracts/protocols/query.py`](../../packages/episteme-contracts/src/episteme_contracts/protocols/query.py), [`ArtifactSubgraphReader`](../../packages/episteme-pipeline/src/episteme_pipeline/artifacts/subgraph_reader.py), and Wu et al. (2026 §2.2, §3.1–3.2, §3.5) surfaced four structural problems:

1. **Split-Brain Read Interfaces (`GraphReader` vs. `TheorySubgraphQuery`):**
   - [`query.py`](../../packages/episteme-contracts/src/episteme_contracts/protocols/query.py) separates a rigid procedural `GraphReader` (`get_chunks`, `get_entities`, `get_neighborhood(node_id, depth)`, `vector_search`) from a separate 3-method `TheorySubgraphQuery` (`poset_ancestors`, `k_hop_cone`, `contrastive_anchors`). Callers cannot compose filters, layer joins, or ranking across L1, L2, and L3 uniformly.
2. **Unweighted $k$-Hop BFS Explosion (`ArtifactSubgraphReader.get_neighborhood`):**
   - [`subgraph_reader.py#L328-L387`](../../packages/episteme-pipeline/src/episteme_pipeline/artifacts/subgraph_reader.py#L328-L387) performs unweighted breadth-first traversal over `L2Triple`s. On hub entities (e.g., *Kant*, *Energy*, *Dopamine*), even `depth=2` pulls in oversized neighborhoods with no relevance ranking, confidence filtering, or token-budget truncation.
3. **Chunk-Only `vector_search` Blind Spot:**
   - [`subgraph_reader.py#L415-L428`](../../packages/episteme-pipeline/src/episteme_pipeline/artifacts/subgraph_reader.py#L415-L428) restricts `vector_search()` exclusively to `L1Chunk` embeddings (`if node_label is None or node_label.lower() == "chunk"`), silently returning `[]` for `L2Entity`, `EntityConception`, or `TheoryAtom` semantic queries.
4. **Representation & Fragility Trade-Offs (Wu et al., 2026):**
   - Naive triple flattening loses compositional structure, reified hyperedges, and intensional scoping.
   - Conversely, prompting LLMs to emit raw backend query strings (`Cypher` / `SPARQL`) against storage drivers (e.g., `ESCARGOT` in Wu et al., Table 6) leaks storage implementation details across hexagonal boundaries and exhibits syntax/schema fragility.

---

## 2. Requirements (What the Subsystem Must Achieve)

### 2.1 Functional Requirements
1. **Unified Multi-Layer Addressing:**
   - Support composable selection and traversal across **L1** (`L1Document`, `L1Chunk`, `TextAnchor`, plus future episodic segments), **L2** (`L2Entity`, `EntityConception`, `L2Triple`), and **L3/L4** (`TheoryAtom`, reified `:TheoryInference` hyperedges, `TheoryRelation`, `TheoreticalEnrichment`, and sidecar `VerificationVerdict`s).
2. **First-Class Epistemic, Structural, Conflict-Free & Provenance Filtering:**
   - Queries must be able to filter and isolate subgraphs by `perspective` (`attributed_to`), `IntensionalMode` (isolating `suppositional` / `historical` cones), edge polarity, `SchemaConfig` partitions (`Partition A` vs. `Partition B`), `calibrated_confidence`, `D-QBAF` equilibrium $\tau^*$, tenability ($TS_{\text{local}}, TS_{\text{edge}}$), and temporal bounds (`published_year`, `temporal_bounds`).
   - Support projecting conflict-free **`ExtensionPartition`** views (`grounded_ids` vs. enumerated `preferred_extensions` per [`ISSUE-144`](../20-computational-argumentation-and-dialogue/ISSUE-144-discrete-dung-extension-solvers-and-conflict-free-projections.md)) and surfacing **`DialecticalTension` / `ControversyLocus`** targets ([`ISSUE-137`](../17-kg-quality-ingestion-and-self-repair/ISSUE-137-dual-regime-objective-verifier-self-repair-and-offline-constraint-engine.md)) without merging mutually contradictory paradigms into one undifferentiated context.
3. **Budgeted Ranking, Pruning & Multi-Format Output:**
   - Support deterministic relevance/centrality/equilibrium ranking and pruning under explicit item or token budgets (`max_tokens = B_ctx`), and return structured subgraph projections usable both programmatically and for bounded prompt serialization (preserving topological structure and provenance anchors).
4. **Cross-Layer Semantic + Structural Entry:**
   - Support hybrid seeding combining semantic similarity across *all* indexed layers (chunks, entities/conceptions, and theory atoms—not chunks alone) with structural/identifier/metadata predicates.

### 2.2 Non-Functional & Architectural Invariants (`AGENTS.md` §2)
- **Zero-DB Offline Parity:** Must execute 100% offline over hydrated run artifacts (`EpistemicStateView`) with zero mandatory external database server, while remaining compatible with optional materialized backends (`[neo4j]` or embedded graph stores).
- **Contract-First & Hexagonal Isolation:** Query abstractions and result contracts live in `episteme-contracts` (stdlib + `pydantic>=2.0` only, zero `getattr`/`hasattr`).
- **Determinism & Fingerprinting:** Query plans/extractors must implement `Fingerprintable` and produce deterministic, order-invariant outputs for caching and evaluation reproducibility.

---

## 3. Integration Touchpoints

The unified query subsystem must cleanly serve all six system consumers:
1. **Stage 3 (`global_relations`):** Retrieval of bounded TAG contextual envelopes around candidate entity pairs (`max_tokens` aware, avoiding hub blow-up).
2. **Stage 7 (`cross_doc_fusion`) & Suite 12 (`EpistemicVerificationService`):** Perspective- and `intensional_mode`-isolated cone selection, poset ancestors, and contrastive anchors (`TheorySubgraphQuery`).
3. **Post-Forward Refinement (`ClosedLoopRefinementStage`):** Targeted retrieval of supporting/refuting context chunks and competing claims during premise recovery and axiom grounding.
4. **Evaluation (`episteme-eval` — Suite 15):** Powers `RetrievalView` and schema-agnostic `ContextRetriever` adapters ([`ISSUE-134`](../15-scientific-evaluation-and-benchmarking/resolved/ISSUE-134-schema-agnostic-graph-qa-and-reasoning-lift-evaluation.md)) at fixed $B_{\text{ctx}}$.
5. **Workbench (`episteme-studio` — Suite 06):** Replaces ad-hoc hybrid search wiring in [`ISSUE-014`](../06-discovery-and-querying/ISSUE-014-neuro-symbolic-hybrid-search.md).
6. **Knowledge Agents (`Suite 19`) & Dialogue Protocols (`Suite 20`):** Provides the safe, composable graph information extraction interface invoked by agent maneuvers ([`ISSUE-141`](../19-knowledge-agents-and-cognitive-memory/ISSUE-141-knowledge-agents-requirements-use-cases-and-navigation-maneuvers.md)) and conflict-free extension / tension projections ([`ISSUE-144`](../20-computational-argumentation-and-dialogue/ISSUE-144-discrete-dung-extension-solvers-and-conflict-free-projections.md)).

---

## 4. Open Design Notice (Solution Not Yet Defined)

> [!NOTE]
> **Intentionally Unspecified:** We have **not** yet designed the query language / interface abstraction or selected an execution engine. Specifically left open for a dedicated follow-up design phase:
> - Whether to design a custom declarative query abstraction/language or adopt/adapt an existing graph query library or embedded engine;
> - Concrete query grammar/schema syntax, cost model, and caching strategy;
> - How any future neuro-symbolic indexing mechanism (e.g., HippoRAG-style indexing tracked in [`ISSUE-143`](../19-knowledge-agents-and-cognitive-memory/ISSUE-143-neuro-symbolic-memory-indexing-hipporag-and-arigraph-investigation.md)) plugs into this layer.
