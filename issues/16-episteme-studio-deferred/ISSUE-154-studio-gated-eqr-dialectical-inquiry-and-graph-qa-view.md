# [ISSUE-154] `episteme-studio` Gated EQR Dialectical Inquiry & Graph-QA Workbench (`/ask`) *(Horizon 2/3)*

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-154` |
| **Domain / Category** | `16-Episteme Studio (Deferred — Gated Horizon 2/3)` — EQR Process-Consistent Inquiry, `CommitmentStore` Trace & Graph-QA UI |
| **Target Package(s)** | `packages/episteme-studio/` (`ports/`, `adapters/`, `services/`, `api/inquiries.py`, `frontend/src/panels/inquiry/`), `packages/episteme-contracts/` (via `ISSUE-146` / `ISSUE-140`) |
| **Priority** | **Medium** *(Gated on Studio Core + Horizon 2/3 Contracts; explicitly NOT a generic RAG chatbot)* |
| **Status** | `Deferred` *(Hard-gated on Studio core `ISSUE-148`–`153` AND upstream `ISSUE-140`, `ISSUE-141`, `ISSUE-144`, `ISSUE-146`)* |
| **Roadmap Horizon** | Horizon 2 & 3 (Post-Studio Core & Upstream Agent/EQR Contracts) |
| **Prerequisites** | **Studio Core:** [ISSUE-152](ISSUE-152-studio-hexagonal-contract-driven-architecture-and-dynamic-introspection.md), [ISSUE-151](ISSUE-151-studio-backend-indexed-read-plane-l1-doc-viewer-search-and-overlays.md), [ISSUE-150](ISSUE-150-studio-frontend-routing-react-query-sse-invalidation-and-react19.md), [ISSUE-148](ISSUE-148-studio-design-system-ui-shell-motion-and-style-guard.md), [ISSUE-149](ISSUE-149-studio-webgl-sigma-graph-engine-4layer-nodes-and-tbox-abox.md), [ISSUE-153](ISSUE-153-studio-unified-hitl-review-and-epistemic-curation-workspace.md) <br> **Upstream Contracts:** [ISSUE-140](../18-graph-information-extraction-and-querying/ISSUE-140-modular-graph-information-extraction-and-query-requirements.md), [ISSUE-141](../19-knowledge-agents-and-cognitive-memory/ISSUE-141-knowledge-agents-requirements-use-cases-and-navigation-maneuvers.md), [ISSUE-144](../20-computational-argumentation-and-dialogue/ISSUE-144-discrete-dung-extension-solvers-and-conflict-free-projections.md), [ISSUE-146](../20-computational-argumentation-and-dialogue/ISSUE-146-argumentation-dialogue-protocols-eqr-xai-and-argument-harvesting.md) |
| **Related Issues** | [ISSUE-134](../15-scientific-evaluation-and-benchmarking/ISSUE-134-schema-agnostic-graph-qa-and-reasoning-lift-evaluation.md), [ISSUE-014](../06-discovery-and-querying/ISSUE-014-neuro-symbolic-hybrid-search.md), [REF-utopia-01](REF-utopia-01-design-philosophie-und-gesamtanalyse.md), [REF-utopia-03](REF-utopia-03-komponenten-motion-und-guard.md) |

---

## 1. Scientific & Architectural Problem Statement

While Utopia includes a streaming `Chat.tsx` page (`REF-utopia-03`), **Episteme must NOT copy a generic RAG/KB chatbot** into `episteme-studio`:

1. **Empirical Warning Against Unstructured Explanation Chatbots (`ISSUE-146`):**
   - As documented in [`ISSUE-146 §1`](../20-computational-argumentation-and-dialogue/ISSUE-146-argumentation-dialogue-protocols-eqr-xai-and-argument-harvesting.md#L21-L24), free-form LLM rationales suffer from *process inconsistency* (Bubeck et al., 2023; Castagna et al., 2024 §5.1), and passive explanation-chat over a knowledge graph fails to improve human–agent task performance (Sklar & Azhar, 2018).
2. **Current Missing Studio Surface for Upstream EQR, Agents & Graph-QA:**
   - Suite 15 [`ISSUE-134`](../15-scientific-evaluation-and-benchmarking/ISSUE-134-schema-agnostic-graph-qa-and-reasoning-lift-evaluation.md) defines offline Graph-QA reasoning-lift evaluation, [`ISSUE-140`](../18-graph-information-extraction-and-querying/ISSUE-140-modular-graph-information-extraction-and-query-requirements.md) defines modular multi-layer subgraph querying, and [`ISSUE-141`](../19-knowledge-agents-and-cognitive-memory/ISSUE-141-knowledge-agents-requirements-use-cases-and-navigation-maneuvers.md) + [`ISSUE-146`](../20-computational-argumentation-and-dialogue/ISSUE-146-argumentation-dialogue-protocols-eqr-xai-and-argument-harvesting.md) specify Walton–Krabbe dialogue games (`CommitmentStore`, **EQR** *Explanation–Question–Response* paths, and Argument Harvesting). Yet Suite 16 currently has **no Studio route or UI contract** for interactive dialectical inquiry.
3. **Reusable Streaming UX Mechanics from Utopia (`Chat.tsx`):**
   - Utopia's streaming Markdown (`react-markdown` + `remend`), inline `CiteChip` → `PreviewCard` → `DocViewer` verification, collapsible tool/proof traces, and stream stop/reattach (`eventsource-parser`) are directly reusable **once grounded strictly in EQR proof paths, `CommitmentStore` traces, and `ISSUE-140` subgraph projections**.

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Hexagonal Port, Read-Plane Replay & Capability Gating (`ISSUE-152`)

1. **Read-Plane vs. `[worker]` Execution Split:**
   - **`InquiryReadPort` (Pure Read Plane):** Lists and inspects persisted `CommitmentStore` / EQR inquiry sessions and replays recorded `DialecticalMove` traces and subgraph anchors from run artifacts with zero `episteme_pipeline` / `episteme_eval` imports.
   - **`InquiryExecutionPort` (Optional `[worker]` Plane, gated on `ISSUE-140` / `ISSUE-141` / `ISSUE-146`):** Executes live bounded dialogue turns (`Inquiry`, `Verification`, `Deliberation`, `ChanceDiscovery`) over a run's `TheoryNet` under a selected Dung worldview (`grounded` / `preferred` / `stable`, `ISSUE-144`). When `[worker]` or upstream inquiry contracts are unavailable, `GET /api/capabilities` reports `dialectical_inquiry: false` and live execution endpoints return RFC 9457 `501 Not Implemented`.
2. **Backend Endpoints (`api/inquiries.py`):**
   - `GET /api/runs/{run_id}/inquiries` & `GET /api/runs/{run_id}/inquiries/{session_id}` (pure read plane).
   - `POST /api/runs/{run_id}/inquiries` (start session or append bounded `DialecticalMove` / natural-language query compiled into a typed move, `[worker]`).
   - `GET /api/runs/{run_id}/inquiries/{session_id}/events` (`EventSourceResponse` with `Last-Event-ID`, streaming `inquiry.move`, `inquiry.commitment_updated`, `inquiry.token`, `inquiry.completed`, `inquiry.failed`) and `POST .../cancel`.
   - `POST /api/runs/{run_id}/inquiries/{session_id}/harvest-to-review` $\to$ promotes an unresolved `RAISE_CQ` / `ENTHYMEME_GAP` from `CommitmentStore` directly into `ISSUE-153`'s `argument_harvesting` `/review` queue.

### 2.2 Frontend EQR Inquiry Workbench (`/runs/$runId/ask`, `ISSUE-150` + `ISSUE-148` + `ISSUE-149`)

Reuses Utopia's `Chat.tsx` streaming ergonomics while enforcing process-consistent EQR structure:

1. **Dialectical Mode & Worldview Controls:**
   - Explicit selector for dialogue regime (`Inquiry`, `Verification`, `Deliberation`, `ChanceDiscovery`) and active Dung worldview (`grounded`, `preferred`, `stable`) plus retrieval condition (`L1+L2`, `L1+L2+L3 TheoryNet`), syncing highlighted subgraph slices directly onto the WebGL canvas (`ISSUE-149`).
2. **Structured EQR Response Cards (No Unstructured Post-Hoc Chat):**
   - **Claim & Justification Prose:** Streamed via `react-markdown` + `remark-gfm` + `remend` (`ISSUE-150`) with inline `CiteChip` (`[n]` → `PreviewCard` → `/runs/$runId/docs/$docId#chunk-...` with `.u-flash`).
   - **Collapsible Process-Consistent Proof & `CommitmentStore` Trace:** Shows the exact winning AF path, defeated counterarguments (`ATTACKS` / `UNDERCUTS`), typed `DialecticalMove` log (`ASSERT`, `QUESTION_WHY`, `RAISE_CQ`, `UNDERCUT`, `CONCEDE`, `RETRACT`), and live `open_challenges` / `unanswered_cqs` counters.
   - **Follow-Up Typed Moves & Harvesting Bridge:** Offers suggested typed challenges (`Ask WHY`, `Raise Critical Question`, `Inspect Counterargument`) alongside free-text inquiry, plus a 1-click **"Send Unresolved CQ to `/review`"** action linking directly to `ISSUE-153`.

---

## 3. Acceptance Criteria

- [ ] `GET /api/capabilities` gates `/runs/$runId/ask` live execution via `dialectical_inquiry`, while persisted EQR/`CommitmentStore` session inspection remains 100% operational in Read-Only mode (`sys.meta_path` blocking `episteme_pipeline` and `episteme_eval`).
- [ ] Every answer renders an auditable AF justification path and `CommitmentStore` trace alongside `CiteChip` L1 provenance anchors (never ungrounded free-form chat).
- [ ] SSE streaming uses `eventsource-parser` with `Last-Event-ID` reconnect and cooperative cancellation, with zero `setInterval` polling.
- [ ] Unresolved Critical Questions can be escalated into `ISSUE-153`'s `/review` `argument_harvesting` queue with preserved provenance.
- [ ] `style-guard.mjs`, `npm test`, and `tests/architecture` remain green.

---

## 4. Verification & Testing

- **Backend Isolation & SSE Tests:** `rtk uv run pytest tests/architecture packages/episteme-studio/tests/test_inquiries_readonly_and_sse.py`.
- **Frontend Unit & Build Checks:** `cd packages/episteme-studio/frontend && npm test && npm run build` (unit tests for `DialecticalMove` / `CommitmentStore` trace rendering, SSE coalescing, and capability degradation).
