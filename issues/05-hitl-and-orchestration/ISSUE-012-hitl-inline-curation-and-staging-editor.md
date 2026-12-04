# [ISSUE-012] Human-in-the-Loop (HITL) Inline Curation & Staging Editor

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-012` |
| **Component(s)** | `packages/episteme-studio` (`frontend/src/panels/`, `api/`) |
| **Roadmap Horizon** | **Horizon 1** (Platform Stabilization & Core Engine) |
| **Priority** | High |
| **Status** | Open |
| **Source Ref** | [requirements_glp_project.md §5.3](../shared/requirements_glp_project.md#L241-L253), [`ISSUE-133`](../16-episteme-studio-deferred/ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md), [`ISSUE-145`](../20-computational-argumentation-and-dialogue/ISSUE-145-typed-argument-schemes-critical-questions-and-suppositional-modus-tollens.md), [`ISSUE-146`](../20-computational-argumentation-and-dialogue/ISSUE-146-argumentation-dialogue-protocols-eqr-xai-and-argument-harvesting.md) |

---

## 1. Problem Statement & Motivation
Automated LLM graph extraction inevitably produces occasional errors: conflated concepts, incorrect relation polarities (e.g. marking an attack as support), or spurious triples. 

Currently, Episteme Studio includes [`PolarityInversionModal.tsx`](../../packages/episteme-studio/frontend/src/panels/PolarityInversionModal.tsx) for reversing dialectical polarities, but lacks a full **Human-in-the-Loop (HITL) Curation Workbench**:
1. **Interactive Curation Actions**: Merging synonym/duplicate nodes, splitting conflated concepts, pruning spurious edges, or manually injecting missing inferential bridges.
2. **Non-Destructive Staging & Commit Flow**: Edits must never destructively mutate raw machine extraction artifacts. Instead, they should stage in a provisional local diff and commit as versioned human curation layers (`EpistemicCurationLedger`, [`ISSUE-133`](../16-episteme-studio-deferred/ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md)) on top of the immutable machine run.
3. **Root-Reachability, Volatility & Argument-Harvesting Queue**: Empirical HCI studies (Sklar & Azhar, 2018; Castagna et al., 2024 §4.5) show passive explanation/graph inspection alone fails to improve human–agent performance, while Suit 11 (`SR-01` in [`ISSUE-106`](../11-epistemetrics-formal-concept/structural_topology/ISSUE-106-STRUCTURAL-REFUTABILITY.md)) proved Betweenness Centrality is identically `0.0` on DAG root axioms $T_0$. The HITL queue must prioritize foundational roots, high-volatility disputes, and unanswered `initiative_shifting` Critical Questions via active **Argument Harvesting** (Chalaguine & Hunter, 2018; [`ISSUE-146`](../20-computational-argumentation-and-dialogue/ISSUE-146-argumentation-dialogue-protocols-eqr-xai-and-argument-harvesting.md)).

---

## 2. Functional Requirements
1. **Curator Action Toolbar**:
   - Add inline editing controls to [`NodeInspectorPanel.tsx`](../../packages/episteme-studio/frontend/src/panels/NodeInspectorPanel.tsx) and [`EdgeInspectorPanel.tsx`](../../packages/episteme-studio/frontend/src/panels/EdgeInspectorPanel.tsx):
     - `Merge with Node...`: Merges two nodes while consolidating aliases and provenance chunks.
     - `Split Concept...`: Divides an entity into two distinct theoretical claims.
     - `Invert Polarity`: Toggles `SUPPORT` $\leftrightarrow$ `ATTACK`.
     - `Mark Spurious / Delete`: Soft-deletes an edge with an audit justification note.
2. **Staging & Commit Ledger**:
   - Create a `StagingDrawer.tsx` displaying pending human adjustments as a diff preview ($A \Delta B$).
   - Provide a "Commit Curation" action that writes a versioned `EpistemicCurationLedger` artifact attached to the run.
3. **Targeted HITL Review & Argument Harvesting Queue**:
   - Prioritize foundational root axioms $T_0$ (via root-reachability / PageRank rather than Betweenness Centrality, which scores `0.0` on roots per Suite 11 `SR-01`), high `controversy_volatility` nodes, tenability violations ($TS_{\text{local}} < 0.5$), numerical assertions, and unanswered `initiative_shifting` Critical Questions ([`ISSUE-145`](../20-computational-argumentation-and-dialogue/ISSUE-145-typed-argument-schemes-critical-questions-and-suppositional-modus-tollens.md)).
   - Render unresolved `CommitmentStore` challenges as interactive **EQR & Argument Harvesting** prompts ([`ISSUE-146`](../20-computational-argumentation-and-dialogue/ISSUE-146-argumentation-dialogue-protocols-eqr-xai-and-argument-harvesting.md)).

---

## 3. Acceptance Criteria
- [ ] Researchers can merge nodes and toggle edge polarities directly within the UI.
- [ ] Edits are non-destructive and tracked in a provisional curation staging ledger.
- [ ] Committing curation creates a versioned fork of the run with full provenance.
- [ ] Review queue prioritizes foundational root axioms ($T_0$), high-volatility disputes, low-tenability claims, and unanswered `initiative_shifting` CQs via Argument Harvesting prompts.

---

## 4. Key Target Files
- [`packages/episteme-studio/frontend/src/panels/NodeInspectorPanel.tsx`](../../packages/episteme-studio/frontend/src/panels/NodeInspectorPanel.tsx)
- [`packages/episteme-studio/frontend/src/panels/EdgeInspectorPanel.tsx`](../../packages/episteme-studio/frontend/src/panels/EdgeInspectorPanel.tsx)
- [`packages/episteme-studio/frontend/src/panels/PolarityInversionModal.tsx`](../../packages/episteme-studio/frontend/src/panels/PolarityInversionModal.tsx)
- [`packages/episteme-studio/src/episteme_studio/api/runs.py`](../../packages/episteme-studio/src/episteme_studio/api/runs.py)
