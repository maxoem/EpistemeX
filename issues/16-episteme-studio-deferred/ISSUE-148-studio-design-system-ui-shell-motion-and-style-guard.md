# [ISSUE-148] `episteme-studio` Achromatic Scientific-IDE Design System, `ui/*` Radix Shell, Provenance UX & Pragmatic `style-guard.mjs`

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-148` |
| **Domain / Category** | `16-Episteme Studio (Deferred)` — UI/UX Architecture, Design Tokens & Governance |
| **Target Package(s)** | `packages/episteme-studio/frontend/` (`index.html`, `src/styles.css`, `src/ui/`, `src/components/ui/`, `src/palette.ts`, `src/theme.ts`, `scripts/style-guard.mjs`, `package.json`), `packages/episteme-studio/design.md`, `packages/episteme-studio/src/` (rebranding cleanup) |
| **Priority** | **High** (Visual & Component Foundation for Studio Redesign) |
| **Status** | `Deferred` *(Gated on Studio Redesign Cycle; pairs with `ISSUE-152` & `ISSUE-150`)* |
| **Roadmap Horizon** | Post-Suite 15 & Studio Redesign |
| **Prerequisites** | [ISSUE-152](ISSUE-152-studio-hexagonal-contract-driven-architecture-and-dynamic-introspection.md), [REF-utopia-01](REF-utopia-01-design-philosophie-und-gesamtanalyse.md)–[REF-utopia-03](REF-utopia-03-komponenten-motion-und-guard.md) |
| **Related Issues** | [ISSUE-133](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md), [ISSUE-149](ISSUE-149-studio-webgl-sigma-graph-engine-4layer-nodes-and-tbox-abox.md), [ISSUE-150](ISSUE-150-studio-frontend-routing-react-query-sse-invalidation-and-react19.md), [ISSUE-151](ISSUE-151-studio-backend-indexed-read-plane-l1-doc-viewer-search-and-overlays.md) |

---

## 1. Architectural Problem Statement & Gap Analysis

An audit of `packages/episteme-studio/frontend/` against both Episteme's own [`design.md`](../../packages/episteme-studio/design.md) ("Epistemic IDE") and Utopia's reference architecture ([`REF-utopia-01`](REF-utopia-01-design-philosophie-und-gesamtanalyse.md)–[`REF-utopia-03`](REF-utopia-03-komponenten-motion-und-guard.md)) identified four concrete visual-architecture deficits:

1. **Token Drift & Chromatic Chrome Competing with Epistemic Data:**
   - Although [`frontend/src/index.css`](../../packages/episteme-studio/frontend/src/index.css) defines `--color-app-*` tokens, feature views bypass them with raw hex values, Tailwind color scales, and arbitrary pixel sizes (`App.tsx#L117`, `GlobalCommandOmnibar.tsx#L50-L63`, `ConfidenceProgressionReplayer.tsx#L67-L170`, `NodeInspectorPanel.tsx#L550-L567`, `AppShell.tsx#L88-L116`).
   - Chromatic UI buttons (`bg-blue-600`) compete directly with semantic data signals (L1–L3 layers, polarity, conformal cascades, D-QBAF $\tau^*$, evaluation overlays).
2. **Absence of a Headless Supply Layer & Semantic `src/ui/*` Shell:**
   - `frontend/package.json` lacks `radix-ui` / `shadcn` primitives and `class-variance-authority`. Pages render raw `<button>`, `<input>`, `<select>`, `<textarea>`, ad-hoc drawers, and native [`window.confirm(...)`](../../packages/episteme-studio/frontend/src/panels/engine/EngineSettingsPage.tsx#L195).
   - There is no inline `CiteChip` $\to$ `PreviewCard` $\to$ `DocViewer` (`.u-flash`) provenance preview, forcing researchers to lose reading context when verifying L1 span grounding.
3. **Unreconciled Theme Bootstrap & Zero Build-Time Style Governance:**
   - [`frontend/index.html#L12`](../../packages/episteme-studio/frontend/index.html#L12) reads `glp-studio-theme` while [`themeStore.ts`](../../packages/episteme-studio/frontend/src/store/themeStore.ts) reads/writes both `glp-studio-theme-pref` and `glp-studio-theme`.
   - Unlike Python's `tests/architecture/`, `frontend/` has no build-time check preventing raw hex colors, native `confirm`/`alert`, or unencapsulated controls.
4. **Residual Legacy `GLP Studio` / `glp-studio` Branding:**
   - Legacy `GLP Studio` / `glp-studio` strings persist across `index.html`, `App.tsx`, `GlobalCommandOmnibar.tsx` (`glp-open-run-switcher`), stores, export utilities, and backend docstrings (`app.py#L1`, `config_adapter.py#L46`, etc.).

### Explicit Design Adaptation vs. Utopia Reference (What We Adopt vs. Omit)
- **Adopt:** Achromatic chrome ("color belongs exclusively to data"), two-layer `components/ui/*` + `ui/*` Radix shell, `CiteChip`/`PreviewCard`/`QuotedText` L1 provenance, `CARD_ACTIONS` decision geometry, asymmetric motion timing (`120ms`/`180ms` enter, `150ms`/`260ms` exit) with `prefers-reduced-motion`, and build-time style governance.
- **Adapt for Scientific-IDE Density:** Reconcile with [`packages/episteme-studio/design.md`](../../packages/episteme-studio/design.md) — preserve compact analytical density (tighter `--radius: 0.5rem` (`8px`) base, compact table row heights for metric/ablation matrices, and flexible `1.5`/`2.5` spacing in dense data grids).
- **Explicitly Omit (Cargo-Culting / Wrong Domain Fit):**
  - **No pervasive `backdrop-filter: blur(20px)` glassmorphism** or Chromium blur-opacity keyframe hacks — heavy compositor blur over WebGL + ECharts + CodeMirror hurts frame rates for zero analytical gain; use clean opaque or high-opacity (`0.94–0.98`, zero expensive blur) achromatic surfaces.
  - **No `LoginScene` 3D megastructure** and **no external Google Fonts CDN `<link>` tags** (offline-first per `AGENTS.md`).
  - **No rigid "floating panel never edits" rule** — keep 1-click inline actions for high-throughput research workflows (`AdjudicationDeskView`, `handleQuickMap` for unmapped predicates).

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Achromatic Scientific-IDE Token System (`styles.css`, `design.md`, `index.html`)

1. **100% Offline-First Bundled Fonts & 5-Step Typographic Scale:**
   - Bundle `@fontsource-variable/geist` + `@fontsource/jetbrains-mono` (and optional `@fontsource/manrope` for wordmark only) — zero runtime CDN requests.
   - Standardize 5 UI type tokens (`text-fine`, `text-small`, `text-body`, `text-title`, `text-display`), `.u-num` (`tabular-nums` in Geist Sans for chrome readouts), and `font-mono` exclusively for run IDs, SHA-256 fingerprints, Cypher, and code.
2. **Role-Named Radii & Achromatic Dual-Theme Tokens (`--e-*`):**
   - Derive `rounded-cell`, `rounded-control`, `rounded-overlay`, `rounded-panel` from `--radius: 0.5rem` (`8px`, IDE-calibrated rather than consumer-plush `14px` cards).
   - Dual themes: **Dark** (`#0a0a0a` ground, `#ededed` / `#a8a8a8` two-tier text) and **Paper-Light** (`#fafafa` ground, `#ffffff` raised panels, `#171717` / `#5f5f5f` text).
   - Semantic data tokens reserved strictly for epistemic signals: `ok`, `warn`, `danger`, `contest` (dialectical attacks / polarity inversions / contradictions), `violet` (TheoryNet / QBAF / formal rules), `derived-rgb` (inferred warrants), plus L1/L2/L3 layer tokens.
   - Clean opaque / high-alpha achromatic surfaces (no expensive `backdrop-filter: blur(20px)` over WebGL).
3. **FOUC-Free Theme Bootstrap (`index.html` + `src/theme.ts`):**
   - Unify storage under `episteme.theme` (`"dark" | "light" | "system"`, default `"dark"`), resolving inline in `<head>` and setting both `data-theme` and `.dark`/`.light` classes, emitting `onThemeChange` callbacks for WebGL/ECharts re-paletting.

### 2.2 Two-Layer Component Shell (`src/components/ui/*` + `src/ui/*`)

1. **Supply Layer (`src/components/ui/*`):** Install `radix-ui`, `shadcn` (Radix base), `class-variance-authority`, and `tw-animate-css` as unmodified vendor primitives.
2. **Semantic Domain Shell (`src/ui/*`):** Single typed UI boundary for all views:
   - Controls: `Button` (`primary`/`secondary`/`ghost`/`danger`, `busy`), `IconButton`, `Input`, `Textarea`, `Field` (`useId()` wiring), `Dropdown` (bounded enums), `SearchSelect` (`cmdk` + `Popover` for unbounded ontology classes/predicates), `MultiSearchSelect`.
   - Data & Navigation: `Row`, `ExpandCard`, `Table`/`THead`/`Tr`/`Th`/`Td` (supporting both standard and compact analytical density), `Status` (`6px` semantic dot + plain text, optional `pulse`), `Chip`, `Pill`, `ToolTower`/`ToolButton`, `Skeleton`/`SkeletonRows`/`SkeletonTableRows`.
   - Overlays & Provenance: `Dialog`, `FormDialog`, `DangerConfirm` (replacing all `window.confirm`), `Tooltip`, and **`CiteChip` / `PreviewCard` / `QuotedText`** (`[n]` inline L1 span preview with `.u-mark` highlight and deep-link to `/runs/$runId/docs/$docId#chunk-...` with `.u-flash`).
   - **Decision-Centric Curation Geometry (`CARD_ACTIONS`):** Rationale/metrics above L1 evidence, left-aligned action footer, destructive `Reject` always rightmost — while preserving fast 1-click inline curation.

### 2.3 Motion Grammar, Runtime-Schema Entity Palette & Rebranding

1. **Disciplined Motion:** `--e-fast: 120ms`, `--e-base: 260ms`, asymmetric enter/exit easings, `.u-thinking` text-clipped sweep for live pipeline/LLM stages, `.u-flash` + `.u-chunk` for L1 document chunk jumps, `.u-sweep` for scrubber completion, and complete `@media (prefers-reduced-motion: reduce)` fallbacks.
2. **Runtime-Schema Entity Palette (`SchemaMapper` + `src/palette.ts`):**
   - Preserve `test_schema_single_source_of_truth.py`: canonical schema colors/metadata resolve at runtime from `GET /api/contracts/manifest` (`SchemaMapper`).
   - Implement byte-identical 64-bit FNV-1a (`BigInt` in TS, Python in `SchemaMapper`) strictly as the deterministic fallback for open-vocabulary L2/L3 entity types.
3. **Complete `GLP Studio` $\to$ `Episteme Studio` Rebranding (`[NO LEGACY]`):**
   - Rename all UI titles, export headers, `localStorage` keys (`episteme.*`), custom DOM events (`episteme-open-run-switcher`), and backend docstrings/titles.

### 2.4 Pragmatic CI `style-guard.mjs`

Add `packages/episteme-studio/frontend/scripts/style-guard.mjs` integrated into `npm run build`, enforcing high-value rules without counterproductive wrapper churn:
- **Enforced:** `type-scale`, `unknown-text` (parsed dynamically from `styles.css`), `raw-palette`, `raw-white`, `token-by-hand`, `radius`, `raw-control`, `raw-colour` (exempting canvas/palette/test files), `raw-shadow`, `native-confirm`.
- **Intentionally Omitted/Relaxed:** Drop `state-in-page` (analytical views legitimately compose `hover:`/`transition` states without wrapping every sub-element in `src/ui/`), and permit compact `1.5`/`2.5` spacing in dense data tables.

---

## 3. Acceptance Criteria

- [ ] `npm run build` executes `node scripts/style-guard.mjs && tsc && vite build` with zero violations across `frontend/src/**/*.{ts,tsx}`.
- [ ] Zero `window.confirm`/`window.alert` calls, raw `<button>`/`<input>`/`<select>`/`<textarea>` elements on page views, or external Google Fonts `<link>` tags remain.
- [ ] Both Dark (`#0a0a0a`) and Paper-Light (`#fafafa`) modes boot FOUC-free via `episteme.theme`, pass WCAG AA contrast, and honor `prefers-reduced-motion: reduce`.
- [ ] Clicking any L1 citation `[n]` opens `CiteChip` $\to$ `PreviewCard` showing the exact `.u-mark` excerpt before navigating to `DocViewer` (`.u-flash`).
- [ ] Zero occurrences of legacy `GLP Studio` or `glp-studio` remain anywhere in `packages/episteme-studio/`.

---

## 4. Verification & Testing

- **Frontend Guard, Tests & Build:** `cd packages/episteme-studio/frontend && npm test && npm run build`.
- **Palette Parity Test:** Python $\leftrightarrow$ TS 64-bit FNV-1a test vectors across ASCII and UTF-8 DE/EN entity labels.
- **Architecture Suite:** `rtk uv run pytest tests/architecture` (`test_schema_single_source_of_truth.py` green).

### WP-3A §2.1 Theme Bootstrap and Shell Colors

- The inline head bootstrap and the Zustand store use `episteme.theme` for `dark`, `light`, and `system`. Missing, invalid, and inaccessible storage resolve to Dark. The head script sets `data-theme`, the resolved theme class, and `color-scheme` before the shell stylesheet and app module. Tailwind's `dark:` variant follows the resolved root class.
- Achromatic `--e-*` surface and text tokens supply the shell's existing `app-*` utilities. The run rail, navigation, command palette, and modal chrome use these tokens. G6 and ECharts still receive the resolved theme through Zustand, with their epistemic and graph data palettes preserved. [G6 theme effect](../../packages/episteme-studio/frontend/src/graph/hooks/useG6Instance.ts) · [ECharts option effects](../../packages/episteme-studio/frontend/src/panels/EpistemicCharts.tsx)
- `rtk npm run build -- --outDir /private/tmp/episteme-wp3a-theme-build` passed from `frontend/`, including `tsc` and Vite. Vite reported workerpool module externalization and chunk-size warnings. The temporary output directory preserved the local Studio static build.
- Node checks with stubbed DOM, storage, and media queries passed for eight startup cases and runtime preference changes. These covered OS changes in System, explicit preferences ignoring OS changes, persistence, and store subscribers seeing updated DOM markers. Built asset checks confirmed the bootstrap ordering and the class-based dark selector. The lowest calculated contrast across opaque shell text and surface token pairs was **5.95:1** in Dark and **5.07:1** in Paper-Light.
- Browser verification was omitted for this slice. Actual first-paint timing and absence of a theme flash, native OS theme events, live G6 and ECharts repainting, and rendered WCAG AA conformance remain unverified. The acceptance checkbox remains open.

### WP-3A §2.1 Control and Overlay Styles

- The 8 px base radius now drives the cell, control, overlay, and panel roles. Shared shell styles cover neutral button variants, keyboard focus, selection, disabled and busy controls, modal scrims, and panel surfaces. The About modal and command palette exercise the styles in the existing shell.
- The frontend typecheck and Vite build passed. The control border has at least **3.63:1** contrast in Dark and **3.55:1** in Paper-Light against ground, raised, and hover surfaces. Browser appearance and focus behavior remain unverified.

### WP-3A §2.2 Studio Preferences

- Studio Preferences uses shared `Button`, `IconButton`, `Field`, `Input`, and `Dialog` components. Radix provides the modal focus scope and dismissal. The dialog targets the command palette trigger, the environment trigger, or the previously focused element when opened by shortcut. Native radio buttons expose the theme preference to keyboard users, and labels and descriptions are associated with the settings controls.
- An isolated offline `npm ci`, the frontend typecheck, and the Vite production build passed using the tracked lockfile. Server-rendered markup checks covered the button's busy and disabled attributes, the icon button label, and unique field label and description associations. A source comparison verified the existing graph and replay settings bindings and numerical bounds.
- Browser verification was omitted. Modal focus trapping and return, Escape and outside-click dismissal, keyboard navigation, and visual layout remain unverified.

### WP-3A §2.1 Offline Fonts and Typography

- Geist Variable now supplies the shell sans and display families. JetBrains Mono remains bundled for identifiers, shortcuts, and code. Inter remains bundled for charts that explicitly reference it. The Google Fonts import was removed, and both frontend lockfiles record Geist 5.3.1.
- The header, run rail, command palette, and Studio Preferences use the role scale defined in [`src/index.css`](../../packages/episteme-studio/frontend/src/index.css). At the default root size, font size and line height are 11/14 px for `text-fine`, 12/16 px for `text-small`, 13/18 px for `text-body`, 16/24 px for `text-title`, and 24/32 px for `text-display`. The display role is available for page headings. Run counts, durations, and numeric settings use Geist with `.u-num`.
- `rtk bypass npm exec -- tsc --noEmit` and `rtk npm run build -- --outDir /private/tmp/episteme-wp3a-typography.C3PkL7` passed from `frontend/`. Vite reported workerpool module externalization and large-chunk warnings. A frozen pnpm lockfile-only check passed with `--trust-lockfile`. The offline pnpm registry metadata check could not run without a cached Geist manifest.
- The generated HTML links to the local stylesheet. The stylesheet contains all five role rules and `.u-num`, with no runtime CSS imports or Google Fonts URLs. Its font sources resolved to valid WOFF headers in 5 Geist files, 18 JetBrains Mono files, 6 inlined JetBrains Mono sources, and 56 Inter files.
- Browser verification was omitted. Live font requests, glyph and numeral rendering, and wrapping or truncation at narrow widths remain unverified.

### WP-3A §2.2 Command Palette Dialog

- The command palette uses the shared Radix `Dialog` with a compact, top-aligned layout and a keyboard-operable close button. `cmdk` still provides result search and selection. The run rail opens the run switcher from a focusable button.
- The shared dialog focuses search on open and returns focus to the active opener on close. The palette defers opening Studio Preferences, project settings, or credentials until the palette closes. The Preferences command and shortcut pass the original opener through to Preferences.
- `rtk bypass npm exec -- tsc --noEmit` and `rtk npm run build -- --outDir /private/tmp/episteme-wp3a-palette.dNkPjV/build` passed from `frontend/`. Vite reported workerpool module externalization and large-chunk warnings. Stubbed handler tests covered shortcut modes, initial and return focus, fallback when an opener disappears, Enter on toolbar buttons, and deferred Preferences handoff from both the command and the shortcut.
- Live Tab containment, Escape and outside-click dismissal, focus transfer, and layout remain unverified in a browser.
