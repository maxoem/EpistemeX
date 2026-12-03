# [ISSUE-142] Unified STM / Episodic / LTM Memory Audit & Knowledge Agent Integration Evaluation

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-142` |
| **Domain / Category** | `19-Knowledge Agents & Cognitive Memory` — Short-Term, Episodic & Long-Term Memory Unification |
| **Target Package(s)** | `packages/episteme-contracts/`, `packages/episteme-pipeline/` (`phases/phase2_entity_discovery/working_memory.py`, `phases/phase4_argument_mining/`) |
| **Priority** | **High** (Prevents Dead-End Linear Memory Abstractions Before Agent Implementation) |
| **Status** | `Research` *(Audit Findings & Integration Requirements Only — Solution Not Yet Defined)* |
| **Roadmap Horizon** | Horizon 2 |
| **Related ADR** | [`ADR-0009: SOTA Dual-Memory Architecture`](../../docs/adr/0009-sota-dual-memory-episodic-working-memory.md) |
| **Governing Suite** | [Suite 19 Index](index.md) |

---

## 1. Codebase Audit Findings (`ADR-0009` & `working_memory.py`)

Comparing Episteme's implemented dual-memory system ([`ADR-0009`](../../docs/adr/0009-sota-dual-memory-episodic-working-memory.md), [`working_memory.py`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase2_entity_discovery/working_memory.py)) against Wu et al. (2026 §2.1, §3.5, `AriGraph`) surfaced four structural limitations:

1. **STM Is Wired Only in Stage 2 (`entity_discovery`), Absent in Stage 6 (`argument_mining`):**
   - `WorkingMemorySchema` explicitly tracks `current_argument_branch`, yet [`EpisodicWorkingMemoryManager`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase2_entity_discovery/working_memory.py#L405) is wired only into Stage 2 entity discovery. Stage 6 (`phase4_argument_mining`) processes chunks without carrying `current_argument_branch` or active inferential state across sequential paragraphs.
2. **Cross-Chapter Amnesia on Episodic Eviction (`self.state.reset()`):**
   - When [`EpisodicEvictionHandler`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase2_entity_discovery/working_memory.py#L335-L403) detects a structural header or semantic boundary, [`process_step()`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase2_entity_discovery/working_memory.py#L489-L490) wipes `active_entities`, `unresolved_references`, and `current_argument_branch` from RAM—leaving at most a transient 1–2 sentence `transitional_summary` and persisting **zero episodic node/record to LTM**. When a later chapter refers back to an earlier argument episode (e.g., *"returning to the objection from Section 2"*), both STM and LTM have lost the episodic trajectory.
3. **Strictly One-Way (`STM -> LTM`) Flow with Zero `LTM -> STM` Read-Back Hydration:**
   - Stage 2 writes extracted entities/triples out to LTM, but when an entity or theory from Chapter 1 reappears in Chapter 8, working memory does **not** hydrate that entity's already-extracted LTM claims, conceptions, or open contradictions back into the active focus context.
4. **Assumption of Strictly Linear Tape Reading:**
   - `ADR-0009` assumes sequential chunk progression (`Chunk[i-1] -> Chunk[i]`), which does not accommodate non-linear graph/document traversal.

---

## 2. Evaluation: Integration With Knowledge Agents (`ISSUE-141`)

Evaluating STM/Episodic/LTM memory *now* alongside Knowledge Agents ([`ISSUE-141`](ISSUE-141-knowledge-agents-requirements-use-cases-and-navigation-maneuvers.md)) yields a critical architectural simplification:

- **Linear Ingestion Is a Special Case of Agent Navigation:** Sequential Stage 2/Stage 6 reading is structurally just a deterministic linear walk (`Chunk 1 -> Chunk 2 -> ...`) through the same cognitive memory lifecycle that a Knowledge Agent uses during non-linear exploration (`Abstract -> Table -> Critique -> Counter-Paper -> TheoryNet Root`).
- **Avoiding Duplicate / Throwaway Memory Systems:** Designing a single shared three-tier memory capability prevents building separate ad-hoc memory logic for Stage 2, Stage 6, Post-Forward Refinement, and Knowledge Agents.

### Shared Requirements Across Pipeline Stages & Knowledge Agents
1. **Bounded Working Memory (Focus Buffer):** Holds active entities, active hypotheses/argument branches, unresolved references/questions, and current traversal/reading goal within strict token limits.
2. **Persistent Episodic Trajectory Memory:** Instead of discarding flushed episode context into oblivion at section headers (or between agent reasoning steps), retain auditable episodic records linked bidirectionally to source `L1Chunk`s and extracted `L2`/`L3` graph elements.
3. **Bidirectional `LTM <-> STM` Hydration:** Support both committing newly discovered facts/episodes into LTM and pulling relevant LTM conceptions, claims, and prior episodes back into Working Memory when triggered by entity re-occurrence or agent focus shifts (integrating with Suite 18 [`ISSUE-140`](../18-graph-information-extraction-and-querying/ISSUE-140-modular-graph-information-extraction-and-query-requirements.md)).

---

## 3. Open Design Notice (Solution Not Yet Defined)

> [!NOTE]
> **Intentionally Unspecified:** We have **not** yet designed the concrete unified memory schemas, eviction/consolidation rules, bidirectional hydration policy, or runtime interfaces. These will be designed jointly with [`ISSUE-141`](ISSUE-141-knowledge-agents-requirements-use-cases-and-navigation-maneuvers.md) and the dedicated [`ISSUE-143`](ISSUE-143-neuro-symbolic-memory-indexing-hipporag-and-arigraph-investigation.md) evaluation of HippoRAG / AriGraph.
