# [ISSUE-166] Topological Canvas `GROUNDED_OWA_SURPLUS`, `AttributeAgreementMatrix` & Hyperedge Inspector

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-166` |
| **Domain / Category** | `16-Episteme Studio` — GraphAlignment Canvas & Pass-3 Attribute Fidelity |
| **Target Package(s)** | `packages/episteme-studio/src/episteme_studio/` (`domain/evaluation.py`, `adapters/evaluation/graph_overlay.py`) + `packages/episteme-studio/frontend/src/panels/evaluation/inspector/canvas/` (`TopologicalCanvasView.tsx`, `CanvasEvaluationHud.tsx`, `TopologicalErrorQuad.tsx`, `topologicalCanvas.test.ts`) |
| **Priority** | **Medium** *(Completes visual parity with `GraphAlignment` Pass-1/2a/2b/3 & OWA grounding sieve)* |
| **Status** | `Open` |
| **Prerequisites** | Suite 15 (`ISSUE-128`, `ISSUE-129`), [ISSUE-133](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md) |
| **Related Issues** | [ISSUE-163](resolved/ISSUE-163-studio-node-pair-and-rubric-adjudication-ui.md) |

---

## 1. Problem Statement

[`GraphAlignment`](../../packages/episteme-contracts/src/episteme_contracts/evaluation.py#L294-L346) carries rich correspondence and attribute-fidelity telemetry produced by Suite 15's 3-pass `OptimalBipartiteAligner`:
- `NodeAlignment.grounding_status` (`"grounded" | "ungrounded" | "unchecked"`), `component_breakdown` (surface, embedding, span IoU), and `AlignmentStatus.GROUNDED_OWA_SURPLUS` (mapped by [`graph_overlay.py#L29`](../../packages/episteme-studio/src/episteme_studio/adapters/evaluation/graph_overlay.py#L29) to `grounded_owa_surplus`),
- Higher-order reified inference nodes (`reified_inference: true`) and `target_kind="edge"` undercuts projected in `graph_overlay.py`,
- `GraphAlignment.attribute_agreement` ([`AttributeAgreementMatrix`](../../packages/episteme-contracts/src/episteme_contracts/evaluation.py#L271-L292): `aligned_coverage_recall`, `overall_agreement`, `node_fields`, `edge_fields`, `residual_counts` e.g. `asserted->attributed`), and
- `GraphAlignment.directionality_inversion_rate` + `curation_ledger_fingerprint`.

Currently, [`TopologicalCanvasView.tsx`](../../packages/episteme-studio/frontend/src/panels/evaluation/inspector/canvas/TopologicalCanvasView.tsx) and [`TopologicalErrorQuad.tsx`](../../packages/episteme-studio/frontend/src/panels/evaluation/inspector/canvas/TopologicalErrorQuad.tsx):
- Lack a filter pill, summary counter, and node/edge styling for `grounded_owa_surplus` (Open-World surplus predictions verified against source text vs. ungrounded hallucinations),
- Do not project or render `attribute_agreement` (`AttributeAgreementMatrix`) or `directionality_inversion_rate`, and
- Do not display `NodeAlignment.component_breakdown`, `grounding_status`, or reified multi-premise hyperedge details in `TopologicalErrorQuad`.

---

## 2. Target Scope & Deliverables

1. **Overlay DTO Enrichment (`domain/evaluation.py`, `graph_overlay.py`):**
   - Attach optional `attribute_agreement` (`AttributeAgreementMatrix`), `directionality_inversion_rate`, `curation_ledger_fingerprint`, and `grounding_status` / `component_breakdown` metadata to `EvaluationGraphOverlay` (keeping backwards compatibility with summary-only/demo overlays).
   - Ensure `grounded_surplus` node and edge counts in `summary_counts` are preserved and documented cleanly.
2. **Canvas Filtering & Visual Distinction (`TopologicalCanvasView.tsx`, `CanvasEvaluationHud.tsx`):**
   - Add an `OWA Grounded Surplus` filter toggle and distinct visual styling (e.g., teal/cyan accent differentiating verified open-world extractions from `false_positive` hallucinations).
3. **Pass-3 Attribute & Hyperedge Inspector (`TopologicalErrorQuad.tsx`):**
   - When nothing is selected, display `attribute_agreement` (`aligned_coverage_recall`, `overall_agreement`, per-field exact agreement rates + top residual transitions like `asserted->attributed`) and `directionality_inversion_rate` alongside TP/FP/FN/Conflict/Surplus counts.
   - When a node or reified hyperedge is selected, display `grounding_status`, `component_breakdown`, `reified_inference` premise list, and `target_kind="edge"` undercut target info.

---

## 3. Acceptance Criteria

- [ ] `TopologicalCanvasView` filters and styles `grounded_owa_surplus` nodes/edges distinctly from `false_positive` hallucinations.
- [ ] `TopologicalErrorQuad` renders `AttributeAgreementMatrix` field rates/residuals, `directionality_inversion_rate`, `grounding_status`, and reified hyperedge provenance when present on `GraphAlignment`.
- [ ] Backend overlay tests and frontend `topologicalCanvas.test.ts` (`npm test && npm run build`) pass.
