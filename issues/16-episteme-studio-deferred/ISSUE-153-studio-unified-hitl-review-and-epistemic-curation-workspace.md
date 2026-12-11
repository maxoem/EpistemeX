# [ISSUE-153] `episteme-studio` Unified HITL `/review` Workspace, Triage Queues & `StagingDrawer` (`EpistemicCurationLedger`)

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-153` |
| **Domain / Category** | `16-Episteme Studio (Deferred)` — Unified HITL Review, Contradiction Triage & Curation Staging |
| **Target Package(s)** | `packages/episteme-studio/` (`ports/`, `adapters/`, `services/`, `api/review.py`, `frontend/src/panels/review/`, `frontend/src/panels/StagingDrawer.tsx`), `packages/episteme-contracts/` (minor curation queue DTOs if needed) |
| **Priority** | **High** (Closes the fragmented HITL gap across `ISSUE-012`, `ISSUE-016`, `ISSUE-133`, `ISSUE-137`, and `ISSUE-146`) |
| **Status** | `Deferred` *(Gated on `ISSUE-152`, `ISSUE-151`, `ISSUE-150`, and `ISSUE-148`)* |
| **Roadmap Horizon** | Post-Suite 15 & Studio Redesign |
| **Prerequisites** | [ISSUE-152](ISSUE-152-studio-hexagonal-contract-driven-architecture-and-dynamic-introspection.md), [ISSUE-151](ISSUE-151-studio-backend-indexed-read-plane-l1-doc-viewer-search-and-overlays.md), [ISSUE-150](ISSUE-150-studio-frontend-routing-react-query-sse-invalidation-and-react19.md), [ISSUE-148](ISSUE-148-studio-design-system-ui-shell-motion-and-style-guard.md) |
| **Related Issues** | [ISSUE-133](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md), [ISSUE-012](../05-hitl-and-orchestration/ISSUE-012-hitl-inline-curation-and-staging-editor.md), [ISSUE-016](../06-discovery-and-querying/ISSUE-016-neutral-contradiction-management-workspace.md), [ISSUE-137](../17-kg-quality-ingestion-and-self-repair/ISSUE-137-dual-regime-objective-verifier-self-repair-and-offline-constraint-engine.md), [ISSUE-145](../20-computational-argumentation-and-dialogue/ISSUE-145-typed-argument-schemes-critical-questions-and-suppositional-modus-tollens.md), [ISSUE-146](../20-computational-argumentation-and-dialogue/ISSUE-146-argumentation-dialogue-protocols-eqr-xai-and-argument-harvesting.md), [REF-utopia-03](REF-utopia-03-komponenten-motion-und-guard.md) |

---

## 1. Architectural Problem Statement & Gap Analysis

Episteme already specifies rich domain semantics for human-in-the-loop (HITL) intervention across multiple upstream suites, yet `episteme-studio` currently fragments those workflows across isolated modals and panels with no unified triage workspace:

1. **Evaluation Adjudication vs. Run Curation Split Without a Unified `/review` Home:**
   - [`ISSUE-133`](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md) covers benchmark alignment adjudication (`/evaluation/$reportId/adjudicate`), but non-evaluation HITL items generated during pipeline runs—conformal System-2 borderline decisions (`ConformalDecisionRecord`, $|C(X)| > 1$), `b_consistency` / dialectical contradictions ([`ISSUE-016`](../06-discovery-and-querying/ISSUE-016-neutral-contradiction-management-workspace.md), [`ISSUE-137`](../17-kg-quality-ingestion-and-self-repair/ISSUE-137-dual-regime-objective-verifier-self-repair-and-offline-constraint-engine.md)), uncertain entity merge/split candidates ([`ISSUE-135`](../17-kg-quality-ingestion-and-self-repair/ISSUE-135-stage2-contextual-gloss-embedding-salience-denoising-and-polysemy-guard.md)), unmapped predicates ([`UnmappedPredicatesPanel.tsx`](../../packages/episteme-studio/frontend/src/panels/UnmappedPredicatesPanel.tsx)), and unanswered Critical Questions / Argument Harvesting prompts ([`ISSUE-145`](../20-computational-argumentation-and-dialogue/ISSUE-145-typed-argument-schemes-critical-questions-and-suppositional-modus-tollens.md), [`ISSUE-146`](../20-computational-argumentation-and-dialogue/ISSUE-146-argumentation-dialogue-protocols-eqr-xai-and-argument-harvesting.md))—have **no unified `/review` route or queue prioritization**.
2. **Ad-Hoc Inline Panels Without Non-Destructive Staging (`ISSUE-012`):**
   - [`EdgeInspectorPanel.tsx`](../../packages/episteme-studio/frontend/src/panels/EdgeInspectorPanel.tsx), [`PolarityInversionModal.tsx`](../../packages/episteme-studio/frontend/src/panels/PolarityInversionModal.tsx), and `UnmappedPredicatesPanel.tsx` are embedded inside graph sidebars rather than feeding a shared non-destructive `StagingDrawer` (`ISSUE-012`) that compiles deterministically into `episteme_contracts.curation.EpistemicCurationLedger`.
3. **Comparison to Utopia's `Review` UX (`REF-utopia-03`):**
   - Utopia unifies human curation under a single `/review` workspace (`ReviewOverview.tsx` triage counters + multi-queue `Review.tsx` sharing `CARD_ACTIONS` geometry and inline `CiteChip` evidence previews). Episteme's underlying epistemic criteria are far richer (D-QBAF volatility, $\langle B, D, U \rangle$ contextualism, $T_0$ foundational roots, conformal ambiguity), so Studio should pair **Utopia's unified triage ergonomics** with **Episteme's epistemic prioritization and non-destructive ledger contracts**.

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Pure Read-Plane Review Port & Staging Service (`ISSUE-152` + `ISSUE-151`)

Add `ReviewQueuePort` (read-plane, zero `episteme_pipeline` / `episteme_eval` imports) alongside `CurationLedgerPort` (`ISSUE-133` / `ISSUE-152`) backed by `.studio_index.sqlite` (`ISSUE-151`) and persisted `episteme_contracts` artifacts:

1. **Six Episteme-Native Review Queues (Read-Only Projection):**
   - `conformal_borderline` — System-1/System-2 uncertain extractions and classifications (`ConformalDecisionRecord`, $|C(X)| > 1$).
   - `dialectical_conflict` — `ATTACKS` / `UNDERCUTS` / `DialecticalTension` / $B$-consistency cycles (`ISSUE-016`, `ISSUE-137`), projecting neutral 3-state $\langle B, D, U \rangle$ values from `D-QBAF` + `ExtensionPartition` (`ISSUE-144`) without forced resolution.
   - `entity_resolution` — Uncertain L2 merge/split pairs and cross-gloss polysemy collisions (`ISSUE-135`).
   - `unmapped_predicates` — High-frequency unmapped predicates (`polarity=null`) with corpus frequency and representative L1 evidence spans.
   - `argument_harvesting` — Unanswered `initiative_shifting` Critical Questions and persisted `CommitmentStore` challenges (`ISSUE-145`, `ISSUE-146`), when present in run artifacts/sidecars.
   - `eval_adjudication` — Summary bridge linking directly to `ISSUE-133`'s `/evaluation/$reportId/adjudicate` queue when evaluation reports exist for the run.
2. **Epistemic Impact Priority Scoring:**
   - Rank queue items deterministically in the read plane by structural/epistemic leverage: $T_0$ foundational axiom roots, node centrality, `controversy_volatility`, and conformal ambiguity set size $|C(X)|$.
3. **Endpoints (`api/review.py`):**
   - `GET /api/runs/{run_id}/review/summary` $\to$ per-queue open/staged/resolved counts, top impact bottlenecks, and coverage/agreement telemetry.
   - `GET /api/runs/{run_id}/review/items?queue=...&status=...&cursor=...` $\to$ typed `ReviewQueueItem` list with L1 `TextAnchor`s, $\langle B, D, U \rangle$ projections, and candidate actions.
   - `POST /api/runs/{run_id}/review/stage` $\to$ appends/updates non-destructive staged operations (`merge`, `split`, `invert_polarity`, `retire_spurious`, `map_predicate`, `conformal_resolve`, `harvest_warrant`, `mark_paradigm_tension`) in run-scoped curation state without mutating immutable phase artifacts.
   - `POST /api/runs/{run_id}/review/export-ledger` $\to$ validates and exports a deterministic SHA-256 `EpistemicCurationLedger` JSON artifact (`episteme_contracts.curation`) consumable by `PipelineInput.curation_ledger_path` (and optionally triggers `[worker]` re-evaluation/replay when `[worker]` is installed, returning RFC 9457 `501` if absent).

### 2.2 Unified Frontend `/review` Workspace (`ISSUE-150` + `ISSUE-148`)

Add `/runs/$runId/review` (plus `/review` redirecting/scoping to the active run) using `src/ui/*` (`ISSUE-148`) and TanStack Query + SSE invalidation (`ISSUE-150`):

1. **`ReviewOverview` Header (Adapted from Utopia `ReviewOverview.tsx`):**
   - Single-row triage metrics (open items across queues, high-impact $T_0$ / volatile disputes, staged ledger delta count, and reviewer agreement / Krippendorff's $\alpha$ when multi-reviewer records exist).
2. **Queue Switcher & `CARD_ACTIONS` Decision Cards:**
   - Filterable queue tabs (`All`, `Borderline`, `Conflicts ⟨B,D,U⟩`, `Entity Merge/Split`, `Predicates`, `Critical Questions`, `Eval Links`).
   - Uniform `CARD_ACTIONS` layout (`ISSUE-148`): epistemic signals & rationale above inline `CiteChip` → `PreviewCard` → `DocViewer` (`.u-flash`) L1 evidence, left-aligned constructive actions (including **1-click inline curation** and `Preserve Paradigm Tension` for legitimate scientific disagreements), destructive `Reject`/`Retire` rightmost, plus keyboard triage shortcuts (`A` accept, `R` reject, `S` skip) with undo toast.
   - Clicking any item optionally pins/highlights the affected subgraph on the WebGL canvas (`ISSUE-149`) via URL search params.
3. **Persistent Non-Destructive `StagingDrawer` (`ISSUE-012`):**
   - Inspects all pending `RelationOverride`, `must_link_entities`, `cannot_link_entities`, predicate-alias, and harvested-argument deltas before committing/exporting `EpistemicCurationLedger` JSON.

---

## 3. Acceptance Criteria

- [ ] `GET /api/runs/{run_id}/review/summary` and `.../review/items` execute 100% in the pure Read Plane (`episteme_pipeline` and `episteme_eval` blocked via `sys.meta_path`), projecting from persisted `episteme_contracts` artifacts and `.studio_index.sqlite`.
- [ ] Staging curation actions never mutates immutable L1–L3 run artifacts; exporting produces a valid, deterministically fingerprinted `EpistemicCurationLedger` (`episteme_contracts.curation`).
- [ ] Dialectical conflicts display $\langle B, D, U \rangle$ projections and allow neutral paradigm preservation (`Preserve Tension`) without forced auto-merging (`ISSUE-016`).
- [ ] `/runs/$runId/review` renders `ReviewOverview`, queue filters, `CARD_ACTIONS` cards with inline `CiteChip` L1 evidence jumps to `/runs/$runId/docs/$docId#chunk-...`, keyboard shortcuts, and `StagingDrawer`, passing `style-guard.mjs` and `npm test`.

---

## 4. Verification & Testing

- **Backend Read-Plane & Ledger Tests (`packages/episteme-studio/tests/`):**
  - `test_review_queues_readonly.py`: Verify all 6 queue projections under `sys.meta_path` isolation, priority sorting, and non-destructive `StagingDrawer` $\to$ `EpistemicCurationLedger` SHA-256 export.
- **Frontend Tests & Build:** `cd packages/episteme-studio/frontend && npm test && npm run build` (including unit tests for queue filters, `StagingDrawer` reducer/diff projection, and `CARD_ACTIONS` keyboard triage).
- **Architecture Suite:** `rtk uv run pytest tests/architecture` (`test_package_boundaries.py` and `test_no_getattr_dispatch.py` green).
