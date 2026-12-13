# ISSUE-159: Contextual Epistemic Progression Scrubber (Stages, Refinement/QBAF & Diff)

- **Status:** `Proposed`
- **Priority:** `Medium`
- **Target:** `packages/episteme-studio/frontend/src/graph/CanvasScrubIsland.tsx`, `graph/GraphCanvas.tsx`, `store/runsStore.ts`, `store/diffStore.ts`
- **Coordinates with:** `ISSUE-158` (Full-Bleed Graph Canvas & HUD Ergonomics)

---

## Problem Statement

Utopia's floating bottom timeline scrubber (`Dy / Mo / Yr`, histogram bars, Play/Pause, `All time` / `Now`) is highly effective for exploring how a graph evolves—but copying a **calendar timescale** into Episteme would be a domain mismatch:

1. `episteme-contracts` has no bitemporal validity intervals (`valid_from` / `valid_to`) or publication-year axis on nodes/edges. Adding a date axis without real temporal data would create decorative chrome or force a premature schema detour.
2. Meanwhile, Episteme *does* have genuine, high-value sequential axes—**pipeline stage build-up (`P1 → P8`)**, **closed-loop hermeneutic refinement / QBAF solver convergence (`Iter 0 → Iter N`)**, and **A/B run diffs (`Run A ↔ Run B`)**—that are currently either trapped in a cramped permanent left rail or under-exposed via `CanvasScrubIsland.tsx`.
3. Static graph imports (e.g., `psychology_paradigms.cypher` where every phase reports `0ms`) should not display a dead scrubber bar.

---

## Proposed Solution

### 1. Repurpose `CanvasScrubIsland.tsx` for Episteme's Native Progression Axes
Evolve `CanvasScrubIsland.tsx` into a **multi-mode, floating bottom-center scrubber** modeled on Utopia's compact glass bar grammar, supporting three real modes:

- **Mode A — Pipeline Stage Progression (`P1 → P8`):**
  - Scrub through stage snapshots (`L1·P1` ingestion → `L2·P2..P5` entities & consolidation → `L3·P6..P7` argument mining → `L4·P8` TheoryNet).
  - Render compact histogram bars encoding node/edge delta per stage, Play/Pause playback, active stage label, and a `Live` / `Full` reset button.
  - Allows retiring the permanent left phase-progression rail on the Graph route (`ISSUE-158`).
- **Mode B — Refinement & QBAF Convergence (`Iter 0 → Iter N`):**
  - When a run includes closed-loop hermeneutic refinement iterations or QBAF solver trajectories, allow switching the scrubber axis to iteration index so researchers can watch modal strengths converge and claims flip between `Accepted` / `Rejected` / `Undecided`.
- **Mode C — A/B Run Diff (`Run A ↔ Run B`):**
  - Retain and polish the existing `useDiffStore` scrub mode (`A only` / `Diff` / `B only` or overlay scrub) in the same docked island rather than stacking a separate bottom dock.

### 2. Strict Contextual Visibility (No Dead Chrome)
- Auto-hide `CanvasScrubIsland` whenever the active run has `<= 1` distinct progression snapshot **and** `!isDiffActive` (e.g., static Cypher imports).
- Only render the mode switcher pill (`Stages | Refinement | Diff`) when more than one axis is populated for the active run.

### 3. Explicit Non-Goal (Deferred): Literature-Era / Publication-Year Timeline
- **Do not** implement a calendar date scrubber (`Dy / Mo / Yr`) until `episteme-contracts` defines canonical bibliographic `publication_year` metadata on L1 documents/chunks and propagates it through L2/L3 provenance.
- Once that contract exists, a future **Literature Era** mode (`1950 → 2025` paradigm evolution) can plug cleanly into the same `CanvasScrubIsland` axis abstraction without UI redesign.

---

## Acceptance Criteria

- [ ] `CanvasScrubIsland` supports scrubbing across `P1 → P8` stage snapshots with per-stage node/edge growth bars, Play/Pause, and `Full` reset, updating the Sigma canvas deterministically.
- [ ] When closed-loop refinement or QBAF iteration snapshots are present on a run, the scrubber exposes an `Iterations` axis showing epistemic status / strength transitions on the canvas.
- [ ] A/B diff scrubbing operates inside the same bottom island without stacking a second bottom dock.
- [ ] On static runs with `<= 1` snapshot and no active diff (e.g., `psychology_paradigms.cypher`), the scrubber is completely hidden.
- [ ] No fake or hardcoded calendar dates exist anywhere in `CanvasScrubIsland`.
