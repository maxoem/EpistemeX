# 16 — `episteme-studio` Deferred Architecture & Workbench Issues

This directory consolidates `episteme-studio` architectural refactorings and UI/API redesign specifications whose implementation is **explicitly deferred** until the upstream core packages stabilize:

1. **Suite 13 (`episteme-contracts`, `episteme-pipeline`, `epistemetrics`):** `Implemented`.
2. **Suite 14 (`ISSUE-121` CI/CD Leaf Isolation):** `Open`.
3. **Suite 15 (`15-scientific-evaluation-and-benchmarking/`, `ISSUE-127`–`ISSUE-132`, `ISSUE-134`, `ISSUE-147`):** Defines pure evaluation contracts (`GraphAlignment`, `RunSnapshot`, `EvaluationResult`, 5-condition Graph-QA) in `episteme-contracts` and extracts `packages/episteme-eval/`.
4. **Upstream Research Suites (`12`, `17`, `18`, `20`):** Neuro-symbolic Lean 4 / world models (`Suite 12`), factored priors & objective-verifier self-repair (`Suite 17`), unified subgraph query contracts (`ISSUE-140`), and discrete Dung extension solvers / argument schemes (`ISSUE-144`–`146`).

Because `episteme-studio` was originally built before the 5-package monorepo split and the Suite 15 evaluation overhaul, the redesign is anchored on a **strictly hexagonal, contract-driven architecture (`ISSUE-152`)** where Studio dynamically introspects installed packages, active `SchemaConfig`, `CANONICAL_FORWARD_STAGES`, `epistemetrics` registries, and Pydantic v2 JSON Schemas rather than hardcoding upstream details.

- **Execution Plan:** [`EXECUTION-PLAN.md`](EXECUTION-PLAN.md) *(Critical path `WP-1` $\to$ `WP-2A`/`WP-2B`/`WP-3A` $\to$ `WP-3B` + `Gate-S` $\to$ `WP-4` $\to$ `WP-5`, plus Utopia transfer guardrails and verification matrix)*

---

## Specification Registry (Recommended Execution Order)

| Order | Issue ID | Category | Title & Scope | Target Package(s) | Priority | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | [**ISSUE-152**](ISSUE-152-studio-hexagonal-contract-driven-architecture-and-dynamic-introspection.md) | **Hexagonal Core & Introspection** | **Hexagonal Ports, Dynamic Capability/Contract Manifest, Pydantic JSON-Schema Config & Full Read-Plane Isolation** | `episteme-studio`, `tests/architecture/` | Critical | `Deferred` |
| **2** | [**ISSUE-133**](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md) | **Suite 15 Eval & HITL** | **Decompose `evaluation_adapter.py`, Suite 15 Workbench Views (Graph-QA, Confusion, Ablations) & `EpistemicCurationLedger`** | `episteme-studio`, `episteme-contracts`, `tests/architecture/` | High | `Deferred` |
| **3** | [**ISSUE-151**](ISSUE-151-studio-backend-indexed-read-plane-l1-doc-viewer-search-and-overlays.md) | **Indexed Read Plane & Overlays** | **SQLite WAL/FTS5 Index, L1 Document Grounding API, Unified Search, Competing Dung Worldviews & Metric SSE** | `episteme-studio` | High | `Deferred` |
| **4** | [**ISSUE-150**](ISSUE-150-studio-frontend-routing-react-query-sse-invalidation-and-react19.md) | **Routing, Cache & Dynamic Forms** | **URL Routing (`@tanstack/react-router`), TanStack Query, SSE Invalidation, Contract-Driven Forms & Wired Test Harness** *(React 19 decoupled)* | `episteme-studio/frontend` | High | `Deferred` |
| **5** | [**ISSUE-148**](ISSUE-148-studio-design-system-ui-shell-motion-and-style-guard.md) | **Design System & Provenance UX** | **Achromatic Scientific-IDE Tokens, `ui/*` Radix Shell, `CiteChip`/`DocViewer`, Rebranding & Pragmatic `style-guard.mjs`** *(No heavy glassmorphism)* | `episteme-studio/frontend`, `episteme-studio` | High | `Deferred` |
| **6** | [**ISSUE-149**](ISSUE-149-studio-webgl-sigma-graph-engine-4layer-nodes-and-tbox-abox.md) | **WebGL Graph Engine** | **Spike-Gated WebGL Engine (`G6-WebGL` vs. `Sigma.js v3`), 4-Layer Nodes, Dashed-Edge/Hull Parity, TBox/ABox, Dung Worldviews & SVG Export** | `episteme-studio/frontend` | High | `Deferred` |
| **7** | [**ISSUE-153**](ISSUE-153-studio-unified-hitl-review-and-epistemic-curation-workspace.md) | **Unified HITL `/review`** | **Unified `/review` Triage Workspace (6 Epistemic Queues, $\langle B, D, U \rangle$ Conflicts, `CARD_ACTIONS` & `StagingDrawer` $\to$ `EpistemicCurationLedger`)** | `episteme-studio`, `episteme-contracts` | High | `Deferred` |
| **8 (Gated H2/3)** | [**ISSUE-154**](ISSUE-154-studio-gated-eqr-dialectical-inquiry-and-graph-qa-view.md) | **Gated EQR Inquiry (`/ask`)** | **Gated Horizon 2/3 EQR Dialectical Inquiry & Graph-QA Workbench (`CommitmentStore` Trace, `CiteChip` Grounding & CQ Harvesting)** | `episteme-studio`, `episteme-contracts` | Medium | `Deferred` |

---

## Design & UI/UX Reference (Utopia)

The following four German-language reference documents capture the factual architecture and design tokens of **Utopia** (`/Users/max.oehmichen/PycharmProjects/utopia`). **They are reference material, not a 1:1 mandate:**
- **Adopted:** Achromatic chrome ("color belongs to data"), two-layer `components/ui/*` + `ui/*` Radix shell, `CiteChip` $\to$ `PreviewCard` $\to$ `DocViewer` (`.u-flash`), `CARD_ACTIONS` decision geometry, 4-layer concentric node anatomy, `withTopLayer`/`flattenOnLight`, URL routing + TanStack Query + SSE invalidation, and build-time style enforcement.
- **Adapted / Omitted:** Scientific-IDE density (`--radius: 0.5rem`, compact tables), 100% offline bundled fonts (no Google Fonts CDN), pragmatic `style-guard.mjs` (no `state-in-page`), **no pervasive `backdrop-filter: blur(20px)` glassmorphism**, **no `LoginScene`**, **no CRM bitemporal World-Time/Record-Time framing**, and **no rigid ban on 1-click inline curation**.

| Dokument | Inhalt |
| :--- | :--- |
| [**REF-utopia-01**](REF-utopia-01-design-philosophie-und-gesamtanalyse.md) | **Design-Philosophie, wissenschaftliche Eignung, Tech-Stack, SSE/API-Architektur & Gesamtanalyse** |
| [**REF-utopia-02**](REF-utopia-02-design-system-1zu1-spezifikation.md) | **Design-System 1:1-Spezifikation** (Schriften, Skalen, Tokens, FNV-1a-Palette, Surfaces, Theme-Bootstrap) |
| [**REF-utopia-03**](REF-utopia-03-komponenten-motion-und-guard.md) | **Komponenten-Schalen (`ui/*`), Motion-Grammatik, Shell, Seiten (inkl. Ontology-Tab) & CI-Style-Guard** |
| [**REF-utopia-04**](REF-utopia-04-canvas-webgl-und-datenvisualisierung.md) | **Canvas, WebGL-Shader, Sigma.js-State-Machine, `Graph`/`OntologySchemaGraph` & Datenvisualisierung** |

---

## Related Legacy Studio Issues (Also Subject to Studio Redesign)

The following earlier Studio-targeted issues in `issues/README.md` are likewise gated on the broader `episteme-studio` redesign and stabilized backend contracts:
- **Visualization & Structuralist UI (`01`, `02`, `04`):** `ISSUE-001`–`ISSUE-004`, `ISSUE-011`.
- **Analytics, Discovery & HITL (`03`, `05`, `06`):** `ISSUE-007`, `ISSUE-012`–`ISSUE-017`.
- **Evaluation Workbench (`09-evaluation-workbench/`):** `ISSUE-026`–`ISSUE-033` (and Suite 12 Phase-4 async SSE verification endpoints).
