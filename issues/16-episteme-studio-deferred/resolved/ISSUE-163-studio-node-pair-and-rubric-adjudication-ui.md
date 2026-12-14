# [ISSUE-163] Entity-Pair Node & Rubric Adjudication UI (`CurationLedgerPort`)

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-163` |
| **Domain / Category** | `16-Episteme Studio` — Node-Pair & Rubric HITL Adjudication |
| **Target Package(s)** | `packages/episteme-studio/src/episteme_studio/` (`ports/evaluation.py`, `adapters/evaluation/curation_bridge.py`, `api/evaluation.py`) + `packages/episteme-studio/frontend/src/` (`api/client.ts`, `api/types.ts`, `panels/evaluation/inspector/adjudication/`) |
| **Priority** | **High** *(Backend endpoints & `EpistemicCurationLedger` export are implemented, but UI only adjudicates binary edges)* |
| **Status** | `Open` |
| **Prerequisites** | [ISSUE-133](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md) |
| **Related Issues** | [ISSUE-153](ISSUE-153-studio-unified-hitl-review-and-epistemic-curation-workspace.md), [ISSUE-166](ISSUE-166-studio-canvas-owa-surplus-attribute-agreement-and-hyperedges.md) |

---

## 1. Problem Statement

[ISSUE-133](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md) implemented backend persistence, `EpistemicCurationLedger` compilation, and Krippendorff's $\alpha$ computation for three adjudication workflows:
1. Edge alignment (`GET/POST /api/evaluation/adjudications` & `POST /reports/{id}/adjudicate-and-recalculate`),
2. **Entity-pair node adjudication** (`GET/POST /api/evaluation/adjudications/nodes`: `must_link` / `cannot_link` pairs with reviewer provenance), and
3. **Rubric adjudication** (`GET/POST /api/evaluation/adjudications/rubrics`: `EvaluationRubric` / `EvaluationJudgment` with criterion/level scoring and nominal Krippendorff's $\alpha$).

However:
- [`AdjudicationDeskView.tsx`](../../packages/episteme-studio/frontend/src/panels/evaluation/inspector/adjudication/AdjudicationDeskView.tsx) and `api/client.ts` only expose binary edge alignment—there is **no UI or client wrapper** for node-pair `must_link`/`cannot_link` reviews or rubric rating.
- There is no read endpoint listing provisioned `EvaluationRubric` definitions from `adjudications/rubrics/*.json`, forcing a UI to guess rubric IDs, criteria, and rating levels.

---

## 2. Target Scope & Deliverables

1. **Read-Only Rubric Definition Listing (`episteme-studio` backend):**
   - Add `list_rubric_definitions()` to `CurationLedgerPort` / `curation_bridge.py` and `GET /api/evaluation/adjudications/rubrics/definitions` in `api/evaluation.py` (worker-free read plane, returning validated `EvaluationRubric` entries from `adjudications/rubrics/*.json`).
   - Add fresh-interpreter read-only isolation coverage in `tests/test_studio_readonly_isolation.py`.
2. **Client API & Types (`frontend/src/api/client.ts`, `types.ts`):**
   - Wire `listNodeAdjudications`, `recordNodeAdjudications`, `listRubricDefinitions`, `listRubricAdjudications`, and `recordRubricAdjudications`.
3. **Node-Pair & Rubric Modes in `AdjudicationDeskView.tsx`:**
   - Add a clean mode switcher in `AdjudicationDeskView` (`Edge Alignments` | `Entity Pairs (Must/Cannot-Link)` | `Rubric Ratings`):
     - **Entity Pairs Mode:** Inspect candidate/borderline node pairs (from `GraphAlignment.node_alignments` via overlay/queue or explicit pair entry), stage `must_link` / `cannot_link` decisions with stable idempotent `adjudication_id`, `adjudicated_by`, and `rationale`, commit batch, and display updated `curation_ledger_fingerprint` and live Krippendorff's $\alpha$.
     - **Rubric Ratings Mode:** Select a provisioned `EvaluationRubric`, `criterion`, `artifact_ref`, `reviewer_id`, and `RubricRatingLevel` (`level` + description + score), submit batch, inspect persisted `EvaluationJudgment` history, and display nominal Krippendorff's $\alpha$ (or explicit null indicator when `[worker]` is absent or reviewers do not overlap).
   - Surface `403 read-only-mode`, `409 *-conflict`, and `422 invalid-rubric-adjudication` RFC 9457 errors inline.

---

## 3. Acceptance Criteria

- [ ] `GET /api/evaluation/adjudications/rubrics/definitions` works with `[worker]` blocked and returns provisioned `EvaluationRubric` definitions.
- [ ] `AdjudicationDeskView` supports submitting, retrying idempotently, and inspecting both `must_link`/`cannot_link` node-pair reviews and `EvaluationRubric` judgments, displaying updated ledger fingerprints and Krippendorff's $\alpha$.
- [ ] Backend isolation tests, frontend `npm test`, and `npm run build` pass.
