# Pipeline Runtime Analysis

This document provides an asymptotic runtime analysis of the Episteme pipeline across all **eight canonical forward stages** (`Stage 1`–`Stage 8`), optional DAG enrichment, and bounded **post-forward closed-loop refinement**.

---

## Complexity Variables

- **$N$**: Total number of pages or raw input size.
- **$C$**: Total number of text chunks ($C \propto N$).
- **$E$**: Total number of extracted L2 entities ($E \propto C$).
- **$A$**: Total number of extracted theory atoms (argument components, $A \propto C$).
- **$R$**: Total number of extracted theory relations (argumentative edges between atoms).
- **$|\mathcal{C}|$**: Total number of empirical clusters identified for theoretical enrichment.
- **$|\mathcal{T}|$**: Total number of registered theory elements ($M_p, M_{pp}$).
- **$K$**: Static bounding constant (e.g., `top_k_linking_candidates`).
- **$K_{\text{eff}}(n)$**: Dynamic sub-linear candidate cap $\min(K_{\max}, \max(K_{\min}, \lceil \gamma\sqrt{n}\rceil))$.
- **$\boldsymbol{\mu}_e$**: Geometric centroid embedding of entity $e$ across its textual mention envelopes.
- **$T_{\text{ODE}}$**: Adaptive integration step count (`RK45`/`Radau`) for cyclic strongly connected components (SCCs) in continuous D-QBAF gradual semantics (acyclic DAG components solve in a single closed-form topological pass).
- **$R_{\max}$**: Maximum post-forward closed-loop refinement cycles (`HermeneuticRefinementConfig.max_refinement_cycles`, default `0`, bounded $0..5$).
- **$|\Delta|$**: Number of localized deficit targets processed per refinement cycle (capped by `max_deficits_per_cycle`, default `20`), touching a local subgraph of $|A_{\Delta}|$ atoms and $|R_{\Delta}|$ relations.

---

## Stage-by-Stage Asymptotic Complexity

### Complexity Summary Table

| Canonical Stage (`stage_key`) | Dominant Operation | Asymptotic Complexity | Bottleneck Resource | Bounding Parameter |
| :--- | :--- | :--- | :--- | :--- |
| **Stage 1: Span-Grounded Ingestion** (`ingestion`) | Chunking & Embedding | $O(N)$ | Embedding API | `chunk_size` |
| **Stage 2: Entity & Local Relation Discovery** (`entity_discovery`) | NER & Entity Linking | $O(C) + O(E \log E)$ | LLM Structured Output | `top_k_linking_candidates` ($K=10$) |
| **Stage 3: Global Relation Extraction** (`global_relations`) | CSLS + Adaptive $K_{\text{eff}}(E)$ + Cross-Encoder | $O(E^2) + O(E \cdot K_{\text{eff}}(E))$ | Cross-Encoder GPU / LLM | $K_{\text{eff}}(E)$ |
| **Stage 4: Latent Entity Consolidation** (`entity_consolidation`) | CSLS Similarity + Adaptive $K_{\text{eff}}(E)$ | $O(E^2) + O(E \cdot K_{\text{eff}}(E))$ | Vector Math / System 1 Verifier | `use_csls=True`, `z_score_threshold`, $K_{\text{eff}}(E)$ |
| **Stage 5: Entity & Sense Maturation** (`entity_maturation`) | Centroid Text Synthesis | $O(E)$ | LLM Structured Output | `maturation_top_k` ($5$) |
| **Stage 6: Argument Hypergraph Mining** (`argument_mining`) | ADU / ACC (Local) + ARC (Global) | $O(C) + O(A^2) + O(A \cdot K_{\text{eff}}(A))$ | System 1 Triage + LLM Fallback | $K_{\text{eff}}(A)$ (`arc_max_candidates_per_component`) |
| **Stage 7: Cross-Document Argument Fusion** (`cross_doc_fusion`) | Clique Clustering + Leiden Detection | $O(V \log V)$ | `igraph` / In-Memory Graph | Resolution parameters |
| **Stage 8: TheoryNet Equilibrium & Projection** (`theorynet_equilibrium`) | Continuous D-QBAF Equilibrium | $O(\vert A\vert + \vert R\vert)$ (DAG) / $O(T_{\text{ODE}} \cdot (\vert A_{\text{cyc}}\vert + \vert R_{\text{cyc}}\vert))$ (Cyclic) | Closed-Form DAG / Adaptive ODE Solver | `rtol`, `atol`, `max_time` |
| **Optional DAG: Theoretical Enrichment** (`theoretical_enrichment`) | Enrichment & Coupled Re-Convergence | $O(\vert\mathcal{C}\vert \cdot \vert\mathcal{T}\vert) + O(\vert A\vert + \vert R\vert)$ | LLM Structured Output + D-QBAF | Number of Theories $\mathcal{T}$ |
| **Post-Forward: Closed-Loop Refinement** (`refinement`) | Deficit Detection + Localized Recovery + Slice Re-Convergence | $O(R_{\max} \cdot (\vert A\vert + \vert R\vert)) + O(R_{\max} \cdot \vert\Delta\vert)$ | Localized LLM / Vector Search + Component Slice | `max_refinement_cycles`, `max_deficits_per_cycle` |

---

### Detailed Stage Breakdown

#### Stage 1: Span-Grounded Ingestion (`ingestion`)

- **Text Chunking**: $O(N)$ linear scan preserving section boundaries.
- **Chunk Embedding**: $O(C)$ batched embedding calls.
- **Overall Complexity**: **$O(N)$**.

#### Stage 2: Entity & Local Relation Discovery (`entity_discovery`)

- **NER Extraction**: Structured LLM prediction per chunk ($O(C)$ LLM calls).
- **Entity Linking**: Dense similarity search returning top-$K$ candidates ($O(\log E)$ or $O(E)$ depending on index) followed by $O(K)$ reranking per entity.
- **Overall Complexity**: **$O(C)$** LLM calls + **$O(E \log E)$** linking overhead.

#### Stage 3: Global Relation Extraction (`global_relations`)

- **CSLS Candidate Generation**: Computes an $E \times E$ Cross-Domain Similarity Local Scaling matrix $\text{CSLS}(\mathbf{u}, \mathbf{v}) = 2\cos(\mathbf{u}, \mathbf{v}) - r_T(\mathbf{u}) - r_T(\mathbf{v})$ in $O(E^2)$ vectorized matrix operations, penalizing hub nodes and correcting embedding anisotropy.
- **Adaptive Candidate Filtering**: Bounds per-entity candidate degree to $K_{\text{eff}}(E) = \min(K_{\max}, \max(K_{\min}, \lceil \gamma\sqrt{E}\rceil))$ and optional standardized z-score pruning (`z_score_threshold`), generating $O(E \cdot K_{\text{eff}}(E))$ candidate pairs.
- **Reranking & Decoding**: Cross-encoder / System 1 `JevRelationReranker` scores $O(E \cdot K_{\text{eff}}(E))$ pairs; pairs above `reranker_threshold` invoke structured LLM decoding.
- **Overall Complexity**: **$O(E^2)$** vectorized CSLS + **$O(E \cdot K_{\text{eff}}(E))$** reranker/LLM evaluations.

#### Stage 4: Latent Entity Consolidation (`entity_consolidation`)

- **CSLS & Z-Score Similarity Matrix**: $O(E^2)$ vectorized similarity computation (`use_csls=True`, optional `z_score_normalize`).
- **Adaptive $K_{\text{eff}}(E)$ Pruning**: Evaluates 1-hop relation Jaccard overlap and borderline System 1 verification on at most $K_{\text{eff}}(E)$ same-label partners per entity ($O(E \cdot K_{\text{eff}}(E))$), followed by clique-constrained connected components.
- **Overall Complexity**: **$O(E^2)$** vectorized similarity + **$O(E \cdot K_{\text{eff}}(E))$** structural/verifier checks.

#### Stage 5: Entity & Sense Maturation (`entity_maturation`)

- Computes geometric centroid $\boldsymbol{\mu}_e$ across mention envelopes and synthesizes canonical descriptions for mature entities (plus `EntityConception` stratification when dispersion exceeds threshold).
- **Overall Complexity**: **$O(E)$** LLM calls.

#### Stage 6: Argument Hypergraph Mining (`argument_mining`)

- **ADU Segmentation & ACC Classification**: Local to each chunk ($O(C)$ LLM / System 1 cascade calls).
- **ARC (Global Argument Relations)**: Computes $O(A^2)$ vectorized CSLS similarities (`arc_use_csls=True`), bounds per-atom partners via $K_{\text{eff}}(A)$ (`arc_use_adaptive_k=True`), and routes $O(A \cdot K_{\text{eff}}(A))$ candidate pairs through `CascadingARCClassifier` (System 1 conformal triage $\to$ System 2 LLM fallback only on ambiguous or audited pairs).
- **Overall Complexity**: **$O(C)$** local calls + **$O(A^2)$** vectorized similarity + **$O(A \cdot K_{\text{eff}}(A))$** global ARC evaluations.

#### Stage 7: Cross-Document Argument Fusion (`cross_doc_fusion`)

- Applies clique-constrained clustering over argument embeddings and Hierarchical Leiden community detection over the global entity/argument graph (`igraph`).
- **Overall Complexity**: **$O(V \log V)$** (near-linear in graph size $V$).

#### Stage 8: TheoryNet Equilibrium & Projection (`theorynet_equilibrium`)

- **Acyclic Graphs (DAGs)**: Solves equilibrium justification degrees $\tau^*(a)$ in a single exact closed-form topological pass via Kahn's algorithm in **$O(|A| + |R|)$** time.
- **Cyclic Graphs**: Integrates the continuous dynamical system $\frac{ds_i(t)}{dt} = -s_i(t) + \sigma(\text{logit}(\tilde{\tau}_0(a_i)) + E_i(s(t)))$ over cyclic SCCs using adaptive `RK45` / `Radau` ODE integration (`||ds/dt||_\infty < 10^{-5}`) in **$O(T_{\text{ODE}} \cdot (|A_{\text{cyc}}| + |R_{\text{cyc}}|))$** time.

#### Optional DAG Stage: Theoretical Enrichment (`theoretical_enrichment`)

- Projects empirical clusters $\mathcal{C}$ across registered theory elements $\mathcal{T}$ ($O(|\mathcal{C}| \cdot |\mathcal{T}|)$), evaluates $TS_{\text{local}}$ and $TS_{\text{edge}}$, and executes a coupled D-QBAF re-convergence pass in $O(|A| + |R|)$.
- **Overall Complexity**: **$O(|\mathcal{C}| \cdot |\mathcal{T}|) + O(|A| + |R|)$**.

#### Post-Forward Stage: Closed-Loop Refinement (`refinement`)

When `max_refinement_cycles > 0`, `ClosedLoopRefinementStage` avoids full-corpus $O(N)$ or $O(E^2)$ re-execution by bounding every cycle $r \in \{1, \dots, R_{\max}\}$:

- **Deficit Detection (`TheoryNetDeficitDetector`)**: Evaluates $Z_1$ grounding BFS, centrality, Louvain communities, and tenability thresholds over the L3/L4 graph in **$O(|A| + |R|)$** per cycle (with at most `max_deficits_per_cycle` dispatched).
- **Localized Recovery Handlers (`|\Delta| \le \text{max\_deficits\_per\_cycle}$)**: Each `ENTHYMEME_GAP`, `POLYSEMY_COLLISION`, or `UNGROUNDED_AXIOM` deficit restricts chunk reads, `ArtifactSubgraphReader.vector_search`, entity linking, and ARC pair checks strictly to the deficit's neighborhood, executing in **$O(|\Delta|)$** bounded work per cycle.
- **Component-Sliced Re-Convergence**: `slice_phase4_component_view` extracts only the affected connected components $(A_{\Delta}, R_{\Delta})$ for `TheoryNetProjector` re-convergence, costing $O(|A_{\Delta}| + |R_{\Delta}|)$ (or $O(T_{\text{ODE}} \cdot (|A_{\Delta,\text{cyc}}| + |R_{\Delta,\text{cyc}}|))$ on cyclic slices).
- **Overall Complexity**: **$O(R_{\max} \cdot |\Delta|)$** recovery + **$O(R_{\max} \cdot (|A| + |R|))$** detection and component re-convergence.

---

## Sub-Linear Candidate Scaling & Anisotropy Mitigation

Historically, fixed degree caps (e.g., $K=200$ in Stage 3) degenerated into all-to-all $O(E^2)$ LLM calls whenever $E < K$, while high-dimensional transformer embeddings exhibited anisotropic cones and hubness. Episteme resolves both across **Stage 3 (`global_relations`), Stage 4 (`entity_consolidation`), and Stage 6 (`argument_mining` ARC)**:

1. **CSLS (`use_csls=True`)**: Subtracts each node's mean $T$-nearest-neighbor cosine similarity $r_T(\mathbf{u})$, removing baseline anisotropy and penalizing hub vectors.
2. **Dynamic Sub-Linear Cap $K_{\text{eff}}(n)$**: Scales per-node candidate degree sub-linearly for $n \in \{E, A\}$:
   $$K_{\text{eff}}(n) = \min\big(K_{\max},\; \max(K_{\min},\; \lceil \gamma \sqrt{n} \rceil)\big)$$
   yielding $O(n^{1.5})$ candidates on small corpora while capping large corpora at $O(n \cdot K_{\max})$.
3. **Standardized Z-Score Pruning (`z_score_normalize`)**: Filters pairs against the empirical off-diagonal mean and standard deviation ($\mu + \tau_z \sigma$).

---

## Related Documentation

- **Runtime Orchestration**: [Pipeline Architecture](pipeline_architecture.md)
- **State & Overlays**: [Artifact and Run Model](artifact_run_model.md)
- **Caching & Resume**: [Invalidation and Resume](invalidation_and_resume.md)
- **Dense Alignment**: [Dense Alignment & Grounding](../concepts/dense_alignment.md)
- **Configuration Tuning**: [Configuration Reference](../reference/config.md)
