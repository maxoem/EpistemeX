# [ISSUE-144] Discrete Dung Extension Solvers & Conflict-Free Read Projections

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-144` |
| **Domain / Category** | `20-Computational Argumentation & Dialogue` — Discrete Semantics & Conflict-Free Subgraph Projections |
| **Target Package(s)** | `packages/episteme-contracts/`, `packages/epistemetrics/` (`src/epistemetrics/epistemic/extensions.py`), `packages/episteme-eval/`, `packages/episteme-pipeline/` |
| **Priority** | **High** (Prevents Intrinsic Contradiction Mixing in Graph-QA, Querying & Knowledge Agents) |
| **Status** | `Open` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Governing Suite** | [Suite 20 Index](index.md) |

---

## 1. Architectural & Scientific Problem Statement

Episteme must cleanly separate **three structurally distinct epistemic representations** rather than collapsing them:

1. **Descriptive / Exegetical Source Graph ($G_{\text{raw}}$):** Mirrors what the ingested documents actually assert, including unverified ambiguities and implicit tensions.
2. **Verified Dialectical Hypergraph ($G_{\text{verified}}$):** Produced by [`ISSUE-137`](../17-kg-quality-ingestion-and-self-repair/ISSUE-137-dual-regime-objective-verifier-self-repair-and-offline-constraint-engine.md) and [`ISSUE-113`](../12-neuro-symbolic-world-models-and-lean/ISSUE-113-lean4-formal-verification-oracle-and-logikey-adapter.md): retires ungrounded extraction hallucinations (`is_retired = True`) while *adding* newly detected `ATTACKS` / `UNDERCUTS` / `LOGICAL_CONTRADICTION` edges. Because it preserves genuine scientific disputes rather than erasing one side, **$G_{\text{verified}}$ is intentionally not conflict-free**.
3. **Computed Conflict-Free Extensions ($\mathcal{E}(G_{\text{verified}}) = \{S_1, S_2, \dots\}$):** Solver-computed *read views* over $G_{\text{verified}}$ (Dung, 1995), separating the minimal sceptical **grounded extension** (uncontested common ground) from alternative maximal **preferred / stable extensions** (mutually coherent rival paradigm worldviews).

### Why Existing Metrics & Opt-In Lean 4 Do Not Solve This
1. **Continuous `D-QBAF` Scalar Collapse ([`qbaf.py`](../../packages/epistemetrics/src/epistemetrics/epistemic/qbaf.py)):** Continuous equilibrium values $\tau^* \in [0, 1]^N$ cannot partition symmetric or cyclic conflicts into conflict-free sets. Under Proposition 3 ([`formal_graph_model.md#L253`](../../docs/concepts/formal_graph_model.md#L253)), balanced mutual attacks between rival axioms $a \leftrightarrow b$ cancel ($E = 0$), leaving both $a$ and $b$ at high positive priors ($\tau^*(a) = \tau^*(b) \approx 0.85$). Any scalar threshold $\tau^* \ge \theta$ therefore feeds *both* mutually contradictory claims into the same downstream prompt or agent context, triggering intrinsic hallucinations (Castagna et al., 2024, p. 1295).
2. **Unsigned Clustering (`MC-01`) & ECHO (`ISSUE-009`):** Unsigned Louvain/Leiden merges `ATTACKS` opponents into the same cluster ([Suite 11 `MC-01`](../11-epistemetrics-formal-concept/index.md#L58)), and ECHO settles to a single local energy minimum rather than enumerating rival admissible worldviews.
3. **Micro-Syntactic Lean 4 Scope ([`ISSUE-113`](../12-neuro-symbolic-world-models-and-lean/ISSUE-113-lean4-formal-verification-oracle-and-logikey-adapter.md) & [`ISSUE-115`](../12-neuro-symbolic-world-models-and-lean/ISSUE-115-epistemic-node-router-and-programmatic-empirical-world-models.md)):** `episteme-formal` is an opt-in plugin executed only on `FORMAL_CASCADE` cones; all qualitative/hermeneutic/empirical nodes routed to `DQBAF_ONLY` or `EMPIRICAL_WORLD` bypass Lean 4 entirely. Moreover, Lean 4 detects formal contradictions inside a cone ($\Gamma \vdash \neg\phi$) rather than computing macro-level Dung reinstatement across mixed informal/empirical `ATTACKS` and `UNDERCUTS` hyperedges.

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Pure Extension Partition Contract (`episteme-contracts`)
Add an immutable, `Fingerprintable`-compatible read-view contract `ExtensionPartition` in `episteme_contracts`:
- `grounded_ids: frozenset[str]` (unique sceptical consensus extension; guaranteed conflict-free).
- `preferred_extensions: tuple[frozenset[str], ...]` (maximal admissible conflict-free paradigm worldviews, capped deterministically with truncation telemetry if combinatorial).
- `stable_extensions: tuple[frozenset[str], ...]` (when existent).
- `undecided_ids: frozenset[str]` (nodes neither accepted nor defeated in the grounded extension).
- `defeat_edges: tuple[tuple[str, str], ...]` (resolved binary defeat projection used to compute the partition).

### 2.2 Weighted Defeat Projection & Condensed-SCC Solver (`packages/epistemetrics/src/epistemetrics/epistemic/extensions.py`)
Implement a zero-external-solver, leaf-isolated discrete extension engine operating on `TheoryGraph` + `QBAFSolverResult`:
1. **Weighted-to-Abstract Defeat Projection (Cayrol & Lagasquie-Schiex, 2005):**
   - Project active, admissible (`is_admissible=True`), non-suppositional `ATTACKS` and `UNDERCUTS` edges into a directed defeat relation $D \subseteq \mathcal{A}_{\text{adm}} \times \mathcal{A}_{\text{adm}}$, where $(u, v) \in D$ iff $u$ attacks $v$ (or undercuts $v$'s sole active supporting warrant) and $\tau^*(u) + \epsilon \ge \tau^*(v)$ (with configurable defeat margin $\epsilon$ and unweighted fallback mode).
2. **Exact Linear-Time Grounded Extension ($O(|V| + |E|)$):**
   - Compute Dung's characteristic function fixpoint $F(\emptyset)$ iteratively in linear time to return the unique sceptical `grounded_ids`.
3. **Tarjan SCC-Condensed Preferred & Stable Enumerator:**
   - Condense $\langle \mathcal{A}_{\text{adm}}, D \rangle$ into Strongly Connected Components (Tarjan's algorithm) via `networkx`.
   - Evaluate acyclic components deterministically in topological order and run bounded backtracking / exact enumeration only inside non-trivial attack SCCs (with explicit `max_extensions` and `max_scc_size` safety bounds).

### 2.3 Downstream Query & Retrieval Integration
- Expose `ExtensionPartition` projection options in Suite 18 [`ISSUE-140`](../18-graph-information-extraction-and-querying/ISSUE-140-modular-graph-information-extraction-and-query-requirements.md) and [`ISSUE-134`](../15-scientific-evaluation-and-benchmarking/resolved/ISSUE-134-schema-agnostic-graph-qa-and-reasoning-lift-evaluation.md) (`TheoryGraphSubgraphRetriever`) so retrieved contexts separate `[Uncontested Grounded Core]` from `[Coherent Position 1]` vs. `[Coherent Position 2]`.

---

## 3. References

- Castagna, F., Kökciyan, N., Sassoon, I., Parsons, S., & Sklar, E. (2024). Computational Argumentation-based Chatbots: a Survey. *Journal of Artificial Intelligence Research*, 80, 1271–1310 (§2.1, §4.3, §5.1).
- Cayrol, C., & Lagasquie-Schiex, M.-C. (2005). On the acceptability of arguments in bipolar argumentation frameworks. *ECSQARU*, 378–389.
- Dung, P. M. (1995). On the acceptability of arguments and its fundamental role in nonmonotonic reasoning, logic programming and n-person games. *Artificial Intelligence*, 77(2), 321–357.

---

## 4. Acceptance Criteria

- [ ] `ExtensionPartition` contract resides in `episteme-contracts` (`stdlib + pydantic>=2.0` only, zero `getattr`/`hasattr`).
- [ ] `epistemetrics/epistemic/extensions.py` passes `test_package_boundaries.py` leaf-isolation checks and matches Castagna et al. (2024, Example 1, p. 1274) textbook grounded (`{e}`), preferred (`{a, e}, {b, e}`), and stable (`{a, e}`) extensions on cyclic/symmetric test graphs.
- [ ] Reinstatement test (`c → b → a`) verifies `a ∈ grounded_ids`, while symmetric conflict (`a ↔ b`) keeps `a, b ∉ grounded_ids` and partitions them into separate `preferred_extensions`.
- [ ] `TheoryGraphSubgraphRetriever` (`ISSUE-134`) can emit conflict-free extension-partitioned context blocks without mixing mutually attacking axioms into one consensus block.
