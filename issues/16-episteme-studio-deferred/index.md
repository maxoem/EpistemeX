# 16 — `episteme-studio` Deferred Architecture & Workbench Issues

This directory consolidates `episteme-studio` architectural refactorings and UI/API enhancements whose implementation is **explicitly deferred** until the upstream core packages stabilize:

1. **Suite 13 (`episteme-contracts`, `episteme-pipeline`, `epistemetrics`):** `Implemented`.
2. **Suite 14 (`ISSUE-121` CI/CD Leaf Isolation):** `Open`.
3. **Suite 15 (`15-scientific-evaluation-and-benchmarking/`, `ISSUE-127`–`ISSUE-132`, `ISSUE-134`):** Defines pure evaluation contracts (`GraphAlignment`, `RunSnapshot`, `EvaluationResult`) in `episteme-contracts` and extracts `packages/episteme-eval/`.
4. **Suite 12 (`12-neuro-symbolic-world-models-and-lean/`, `ISSUE-111`–`ISSUE-115`):** Adds verification verdicts, `TransitionGraphIR`, and async HITL verification workflows.

Because `episteme-studio` itself may undergo a major frontend/backend redesign, moving Studio-specific evaluation decoupling and workbench tasks here prevents premature UI/adapter churn while keeping Studio's existing tests passing via minimal mechanical import updates in [`ISSUE-127`](../15-scientific-evaluation-and-benchmarking/ISSUE-127-evaluation-contracts-typed-scopes-and-package-extraction.md).

---

## Specification Registry

| Issue ID | Category | Title & Scope | Target Package(s) | Priority | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| [**ISSUE-133**](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md) | **Read-Plane Decoupling & HITL** | **Decompose `evaluation_adapter.py`, Isolate Studio Read Plane & Wire `EpistemicCurationLedger` Adjudication** | `episteme-studio`, `episteme-contracts`, `tests/architecture/` | High | `Deferred` |

---

## Related Legacy Studio Issues (Also Subject to Studio Redesign)

The following earlier Studio-targeted issues in `issues/README.md` are likewise gated on the broader `episteme-studio` redesign and stabilized backend contracts:
- **Visualization & Structuralist UI (`01`, `02`, `04`):** `ISSUE-001`–`ISSUE-004`, `ISSUE-011`.
- **Analytics, Discovery & HITL (`03`, `05`, `06`):** `ISSUE-007`, `ISSUE-012`–`ISSUE-017`.
- **Evaluation Workbench (`09-evaluation-workbench/`):** `ISSUE-026`–`ISSUE-033` (and Suite 12 Phase-4 async SSE verification endpoints).
