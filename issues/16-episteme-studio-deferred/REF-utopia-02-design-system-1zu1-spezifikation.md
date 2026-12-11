# Utopia-Referenzanalyse (2/4): Design-System 1:1-Spezifikation

Dieses Dokument enthält alle **exakten technischen Spezifikationen, CSS-Variablen, Typografie-, Abstands-, Radien-, Farb-, Glas- und Schatten-Definitionen** aus `utopia/web/` (`index.html`, `src/styles.css`, `src/typeset.css`, `src/theme.ts`, `src/palette.ts`, `DESIGN.md`), um das Design **pixel- und tokengetreu 1:1** zu rekonstruieren.

---

## 1. Technologie-Stack & Paketbasis

Aus `utopia/web/package.json`:

| Bereich | Paket / Version | Rolle |
|---|---|---|
| Framework | `react` `^19.3.0`, `react-dom` `^19.3.0` | UI-Runtime |
| Styling | `tailwindcss` `^4.0.0`, `@tailwindcss/vite` `^4.0.0`, `@tailwindcss/typography` `^0.5.20`, `tw-animate-css` `^1.4.0` | CSS-Engine (`@theme` / `@utility`) |
| Komponenten-Basis | `shadcn` `^4.21.0` (**Radix base / Nova preset**), `radix-ui` `^1.6.7`, `class-variance-authority` `^0.7.1`, `cmdk` `^1.1.1`, `cn` `^0.2.6` | Headless Primitives & Supply-Layer (`src/components/ui/*`) |
| Icons | `lucide-react` `^1.34.0` | UI-Icons (`strokeWidth` i. d. R. `1.8` bei Nav-Tabs, Standard bei Buttons) |
| Schriften | `@fontsource-variable/geist` `^5.3.0` + Google Fonts (`Geist`, `Inter`, `Manrope`) | Variable & statische Font-Stacks |
| Graph & Layout | `sigma` `^3.0.3`, `graphology` `^0.26.0`, `graphology-layout` `^0.6.1`, `graphology-layout-forceatlas2` `^0.10.1`, `@sigma/edge-curve` `3.1.0`, `@sigma/node-border` `^3.0.0`, `@sigma/node-square` `^3.0.0` | WebGL-Graph-Rendering & Kraft-Layout |
| State / Routing / SSE | `@tanstack/react-router` `^1.95.0`, `@tanstack/react-query` `^5.62.0`, `eventsource-parser` `3.1.1` | Routing, Cache, Server-Sent Events |
| Markdown / Code | `react-markdown` `^10.1.0`, `remark-parse` `^11.0.0`, `remark-gfm` `^4.0.1`, `rehype-highlight` `^7.0.2`, `remend` `^1.3.1`, `unified` `^11.0.5` | Streaming-Markdown im Chat |

---

## 2. Schriften & Typografie-Skala

### 2.1 Font-Einbindung (`web/index.html` & `src/styles.css`)
Im `<head>` von `index.html`:
```html
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link
  rel="stylesheet"
  href="https://fonts.googleapis.com/css2?family=Geist:wght@400;500;600;700&family=Inter:wght@400;500;600;700&family=Manrope:wght@500;600;700&display=swap"
/>
```
Zudem importiert `styles.css` das lokale Paket `@import "@fontsource-variable/geist";`.

Definierte Font-Stacks in `styles.css`:
* **`--font-sans` (`@theme inline`, aktiv auf `html` / `:root`):**
  `"Geist Variable", "Geist", "Inter", "Noto Sans SC", system-ui, sans-serif`
  *(Hinweis: `@theme` am Dateianfang deklariert `"Geist", "Inter", "Noto Sans SC", system-ui, sans-serif`, wird aber am Ende von `styles.css` durch `@theme inline` mit `"Geist Variable"` an erster Stelle überschrieben; `Noto Sans SC` verhindert System-Font-Mischsatz bei CJK-Zeichen.)*
* **`--font-display`:** `"Geist", "Inter", "Noto Sans SC", system-ui, sans-serif`
* **`--font-heading` (`@theme inline`):** `var(--font-sans)`
* **`--font-brand` (`:root`):** `"Manrope", "Geist", system-ui, sans-serif` (nur für Wordmark & `SectionMark`, `font-weight: 600`, `letter-spacing: 0.01em` im `SectionMark` bzw. `-0.02em` bei `.brand-gradient`)

### 2.2 Fünf UI-Schriftgrößen (`@theme` in `src/styles.css`)
> **Wichtige Diskrepanz zu `web/DESIGN.md`:** In `DESIGN.md` stehen noch die älteren Werte `11/12/14/16/20` (bzw. im CSS-Kommentar historisch `11/12/13/15/20`). In der maßgeblichen Implementierung (`src/styles.css` Zeilen 21–30) wurden die unteren Stufen um eine Stufe angehoben, damit Fließtext bei `14 px` landet und drei Stufen nicht auf `11–13 px` zusammengequetscht werden:

| Token / Tailwind-Klasse | `font-size` | `line-height` | Einsatzbereich |
|---|---|---|---|
| `text-fine` (`--text-fine`) | `12px` | `16px` | Metadaten, Chip-Text, Tabellenheader, Control-Hinweise, Tool-Tower-Labels |
| `text-small` (`--text-small`) | `13px` | `20px` | Sekundärtext, dichte Zeilen, Captions, Formular-Labels, Status-Text, Menüeinträge |
| `text-body` (`--text-body`) | `14px` | `22px` | Standard-Fließtext, Controls (`h-8`), Nav-Tabs, Tabelleninhalt, Hauptmenüs |
| `text-title` (`--text-title`) | `16px` | `24px` | Sektions- & Dialogtitel (`PageTitle` nutzt `.u-title text-title`), Chat-Lesegröße |
| `text-display` (`--text-display`) | `24px` | `32px` | Ausschließlich Seitentitel (`PageHeader` `<h1 class="u-title text-display">`) |

### 2.3 Sonder-Typografie & Regeln
* **Marken-Wordmarks (außerhalb der 5er-Skala):**
  * `.u-wordmark-top`: `font-size: 18px; line-height: 26px; font-weight: 600;` (`var(--font-brand)`)
  * `.u-wordmark-hero`: `font-size: 3rem` (`48px`); `line-height: 1; font-weight: 600;` (Login & ServerDown)
* **Überschriften-Klasse `.u-title`:** `font-family: var(--font-display); font-weight: 600; letter-spacing: -0.01em; color: var(--u-text);`
* **Gewichte:** `font-medium` (`500`) für Controls und Titel; `font-semibold` (`600`) für `.u-title`, `.u-tab` (`500`), Primary-Button/Hervorhebungen; **`font-bold` (`700`) wird im Chrome nicht verwendet** (einzige Ausnahme im Bestand: `EmptyState`-Icon-Container).
* **Zahlen im Chrome:** Immer Geist mit `.u-num` (`font-variant-numeric: tabular-nums;`), **niemals Monospace**. `font-mono` ausschließlich für Keys, IDs, Code und URLs (`.u-placeholder-sans::placeholder` setzt Placeholder in Mono-Inputs wieder auf `var(--font-sans)`).
* **Dokumentations-Typografie (`.typeset` / `.typeset-docs`):** Basiert auf `shadcn/typeset.css`, konfiguriert durch `.typeset-docs`:
  * `--typeset-size: 15px` (mobil `1.125em`), `--typeset-leading: 1.75`, `--typeset-flow: 1.25em`, `--typeset-muted: var(--u-text-2)`, `--typeset-rule: var(--u-line)`.
* **Canvas-Sondergröße:** Graph-Knoten- & Kantenlabels auf der Leinwand verwenden `11px` (`CANVAS_LABEL_SIZE = 11`), während Tooltip-Schwebekarten UI-Größen nutzen (`CANVAS_TITLE_SIZE = 14`, `CANVAS_META_SIZE = 12`).

---

## 3. Spacing-Skala & Layout-Rhythmus

### 3.1 Sechs erlaubte Spacing-Schritte (`DESIGN.md` Regel 2)
Erlaubt für `p*`, `m*`, `gap*`, `space-*`:
* **`1`** = `4px` (`0.25rem`)
* **`2`** = `8px` (`0.5rem`) — Abstand zwischen zwei zusammengehörigen Controls, `CARD_ACTIONS`, Icon-Text-Abstand in Zeilen/Tabs
* **`3`** = `12px` (`0.75rem`) — Standard-Innenabstand in Popovers/Karten/Header-Paddings
* **`4`** = `16px` (`1rem`) — Abstand zwischen zwei Control-Gruppen, `Field`-Bottom-Margin (`mb-4`)
* **`6`** = `24px` (`1.5rem`) — Standard-Seiten-Gutter, Abstand zwischen Sektionen, `PageHeader` (`mb-6`), `Shell`-Header (`gap-6`)
* **`8`** = `32px` (`2rem`) — Großer Seiten-Gutter, `Loading` (`p-8`)

**Verboten (durch `style-guard.mjs` blockiert):** `0.5`, `1.5`, `2.5`, `3.5`, `5`, `7`, `9`, `10`, `11` sowie arbiträre Werte `[...]` auf Seitenebene.  
**Ausnahme (`>= 12`):** Werte `>= 12` (`48px+`) gelten als **Layout-Clearance** (z. B. `pb-12` unter schwebenden Eingabefeldern) und sind erlaubt.  
**Spezialfall außerhalb der Skala (in `styles.css` gekapselt):** `.u-rail-list` nutzt `gap: 2px;` (weil `4px` bei dichten Navigationslisten bereits zu luftig wirkt).

### 3.2 Vertikale Ausrichtungs-Geometrie (`Shell.tsx`)
Utopia richtet Top-Header, Tab-Leiste und linke Seitenleiste auf eine **exakte vertikale Achse bei `20 px`** aus:
* Header: `px-2` (`8px`) + Wordmark `pl-3` (`12px`) = **`20px`** Links-Kante
* Tab-Nav-Leiste: `px-2` (`8px`) + `.u-tab` `padding: 0 0.75rem` (`12px`) = **`20px`** Icon-Start
* Linke Seitenleiste: `px-2` (`8px`) + `Row density="nav"` `px-3` (`12px`) = **`20px`** Icon-Start (`+ 14px` Icon + `8px` Gap = `42px` Text-Start; sekundäre Unterpunkte mit `sub` erhalten `pl-[34px]`).
* **Höhen der Chrome-Balken:** Topbar `h-12` (`48px`), Tab-Leiste `py-1` (`4px` oben/unten) + `h-8` (`32px` `.u-tab`) = `40px` → zusammen exakt `88px`.

---

## 4. Radien-System (4 Rollen-Radien)

Alle Radien leiten sich von einer einzigen Basis-Variablen **`--radius: 0.625rem` (`10px`)** ab:

| Token / Utility-Klasse | Formel | Berechneter Wert | Rolle & erlaubte Elemente |
|---|---|---|---|
| `--radius-cell` / `rounded-cell` | `calc(var(--radius) * 0.8)` | **`8px`** (`0.5rem`) | Chips, Badges, Tabellenzellen, `<kbd>`, kleine Icon-Targets, `Row` (`nav`/`list`), `Skeleton`, Inline-`code` |
| `--radius-control` / `rounded-control` | `var(--radius)` | **`10px`** (`0.625rem`) | Buttons, Inputs, Textareas, Selects, Dropdown-Trigger, Segmented-Groups, `.u-pill`, `.u-choice`, `.u-tab` |
| `--radius-overlay` / `rounded-overlay` | `var(--radius)` | **`10px`** (`0.625rem`) | Menüs, Popovers, Toasts, schwebende Overlays |
| `--radius-panel` / `rounded-panel` | `calc(var(--radius) * 1.4)` | **`14px`** (`0.875rem`) | Karten, Listen-Container, Dialog-Panels, Code-Blöcke (`pre`), `.u-composer`, `.u-card-row`, `ToolTower`, `PreviewCard` |
| `rounded-none` | `0px` | **`0px`** | Nur `Row density="menu"` (randbündige Menüzeile) |
| `rounded-full` | `9999px` | **Kreis** | Ausschließlich echte Kreise: Avatare, `Status`-Dot (`6px`), Farbfelder, `.u-dots` (`3px`) |

**Shadcn-Kompatibilitäts-Mapping in `@theme inline`:**  
`--radius-sm` (`×0.6` = `6px`), `--radius-md` (`×0.8` = `8px`), `--radius-lg` (`×1` = `10px`), `--radius-xl` (`×1.4` = `14px`), `--radius-2xl` (`×1.8` = `18px`), `--radius-3xl` (`×2.2` = `22px`), `--radius-4xl` (`×2.6` = `26px`).  
**Konsequenz:** Da `panel` (`14px`) runder ist als `overlay` (`10px`), darf **niemals ein Panel in einem Overlay** verschachtelt werden (Regel 3 in `DESIGN.md`).

---

## 5. Vollständige Farb-Tokens (Dark & Paper-Light)

### 5.1 Projekt-eigene Tokens (`--u-*` in `:root` und `:root[data-theme="light"]`)

| CSS-Variable | Tailwind-Color (`--color-*`) | Dark (`:root`) | Light (`[data-theme="light"]`) | Bedeutung |
|---|---|---|---|---|
| `--u-ground` | `ground` | `#0a0a0a` | `#fafafa` | Seitenhintergrund (`body`) |
| `--u-ink-rgb` | — | `255, 255, 255` | `23, 23, 23` | RGB-Tripel für „Tinte“ (dynamische Alphas) |
| `--u-ground-rgb` | — | `10, 10, 10` | `250, 250, 250` | RGB-Tripel für „Grund“ |
| `--u-text` | `ink` | `#ededed` | `#171717` | Primärer Inhaltstext |
| `--u-text-2` | `ink-2` | `#a8a8a8` | `#5f5f5f` | Sekundärtext / Meta / Labels (keine 3. Stufe!) |
| `--u-accent` | `accent` | `#d4d4d4` | `#262626` | Neutraler Chrome-Akzent (z. B. `[n]`-Chips) |
| `--u-accent-deep` | — | `255, 255, 255` | `23, 23, 23` | Kontrast-Tripel |
| `--u-on-accent` | — | `#0a0a0a` | `#fafafa` | Text auf vollem Akzent-Button |
| `--u-ok` | `ok` | `#4cc38a` | `#1a7f4b` | Erfolg / Bereit |
| `--u-ok-rgb` | — | `76, 195, 138` | `26, 127, 75` | Tripel für Alpha-Tönungen |
| `--u-warn` | `warn` | `#f2b66d` | `#9a6a12` | Warnung / Markierung `.u-mark` |
| `--u-warn-rgb` | — | `242, 182, 109` | `154, 106, 18` | Tripel für `.u-meta-warn` (`0.55`) & `.u-mark` (`0.16`) |
| `--u-danger` | `danger` | `#ff9daf` | `#c0284f` | Fehlertext / Destruktive Linien / Disjoint-Kante |
| `--u-danger-rgb` | — | `255, 157, 175` | `192, 40, 79` | Tripel für Alpha-Tönungen |
| `--u-danger-solid` | `danger-solid` | `#c9353a` | `#c9353a` | Füllung destruktiver Buttons |
| `--u-danger-solid-hover` | — | `#d9464b` | *(erbt `:root`)* | Hover auf Danger-Solid |
| `--u-on-danger` | — | `#ffffff` | `#ffffff` | Text auf Danger-Solid |
| `--u-contest` | `contest` | `#ff6a3d` | `#c8471c` | Umstrittene / blockierte Ableitung |
| `--u-contest-rgb` | — | `255, 106, 61` | `200, 71, 28` | Tripel für Canvas-Kanten |
| `--u-violet` | `violet` | `#c4a5ff` | `#6d4fd6` | Info / Geschäftsregeln |
| `--u-violet-rgb` | — | `196, 165, 255` | `109, 79, 214` | Tripel für Regel-Kanten |
| `--u-derived-rgb` | — | `231, 197, 124` | `176, 120, 20` | Abgeleitete Kanten (Gold/Ocker) |
| `--u-unread` | `unread` | `#4d8dff` | `#2563eb` | Ungelesen-Punkt (einziger nicht-semantischer Hue im Chrome) |
| `--u-line` | `line` | `rgba(255, 255, 255, 0.08)` | `rgba(0, 0, 0, 0.08)` | Haarlinie |
| `--u-line-strong` | `line-strong` | `rgba(255, 255, 255, 0.14)` | `rgba(0, 0, 0, 0.14)` | Betonte Kontur (Inputs, Popovers, Modals, `.u-picked`) |
| `--u-raise` | — | `rgba(255, 255, 255, 0.025)` | `#ffffff` | Erhabene Fläche (`.glass`, `.u-composer`) |
| `--u-bubble` | — | `rgba(255, 255, 255, 0.08)` | `#ffffff` | Chat-User-Blase (`.u-bubble-user`) |
| `--u-surface` | `surface` | `rgba(255, 255, 255, 0.025)` | `rgba(0, 0, 0, 0.03)` | Ruhezustand / Vertiefter Slot / `.u-pill` |
| `--u-surface-2` | `surface-2` | `rgba(255, 255, 255, 0.045)` | `rgba(0, 0, 0, 0.03)` | Hover-Zeile / Skeleton-Grund / `Chip` neutral |
| `--u-surface-3` | `surface-3` | `rgba(255, 255, 255, 0.08)` | `rgba(0, 0, 0, 0.055)` | Aktiv / Ausgewählt in Controls & Listen |
| `--u-active` | — | `rgba(var(--u-ink-rgb), 0.09)` | `rgba(0, 0, 0, 0.055)` | Aktiver Nav-Tab (`.u-tab.is-active`) & aktive Zeile (`.u-nav-active`) |
| `--u-ring` | `ring` | `rgba(255, 255, 255, 0.6)` | `rgba(0, 0, 0, 0.5)` | Tastatur-Fokusring |
| `--u-well` | `well` | `rgba(0, 0, 0, 0.4)` | `rgba(0, 0, 0, 0.03)` | Eingelassene Fläche (`pre`-Codeblöcke, Tokens) |
| `--u-surface-strong` | — | `rgba(10, 10, 10, 0.86)` | `rgba(250, 250, 250, 0.9)` | `.glass-strong` (Header, Nav, Dock-Panels, Scrubber, ToolTower) |
| `--u-surface-strong-hover` | — | `rgba(10, 10, 10, 0.94)` | `rgba(250, 250, 250, 0.97)` | `.glass-strong:hover` & `.glass-strong.u-solid` |
| `--u-menu-surface` | — | `rgba(14, 14, 14, 0.85)` | `rgba(255, 255, 255, 0.95)` | `.u-menu-glass` (User-Menü, Notifications, Legend-Popover) |
| `--u-menu-surface-hover` | — | `rgba(14, 14, 14, 0.97)` | `rgba(255, 255, 255, 1)` | `.u-menu-glass:hover` |
| `--u-scrim` | — | `rgba(0, 0, 0, 0.8)` | `rgba(0, 0, 0, 0.35)` | `.u-modal-scrim` Backdrop |
| `--u-pop-surface` | — | `rgba(16, 16, 16, 0.98)` | `rgba(255, 255, 255, 0.98)` | `.u-pop` (Tooltips, Cite-Popovers, Select-Menus) |
| `--u-modal-surface` | — | `rgba(12, 12, 12, 0.97)` | `rgba(255, 255, 255, 0.97)` | `.u-modal-panel` (Dialogs) |
| `--u-card-surface` | — | `rgba(12, 12, 12, 0.92)` | `rgba(255, 255, 255, 0.92)` | `.u-card-opaque` (Login-Card ohne expensive Blur) |
| `--u-bar` | `bar` | `rgba(var(--u-ink-rgb), 0.55)` | `rgba(var(--u-ink-rgb), 0.55)` | Statistik-Balken (55 % Tinte in beiden Themes) |
| `--u-grid` | — | `rgba(var(--u-ink-rgb), 0.055)` | `rgba(var(--u-ink-rgb), 0.055)` | Grobes Hintergrundgitter (`104px`) |
| `--u-grid-2` | — | `rgba(var(--u-ink-rgb), 0.02)` | `rgba(var(--u-ink-rgb), 0.02)` | Feines Hintergrundgitter (`26px`) |
| `--u-page-glow` | — | `rgba(var(--u-ink-rgb), 0.045)` | `transparent` | Subtiles Top-Radial-Licht (`body::before`) |
| `--u-shadow` | — | `rgba(0, 0, 0, 0.5)` | `rgba(0, 0, 0, 0.18)` | Basis-Schattenfarbe |
| `--u-lift` | — | `0 4px 16px var(--u-shadow)` | `0 4px 16px var(--u-shadow)` | Canvas-nahe schwebende Controls (`.u-lift`) |
| `--u-lift-strong` | — | `0 12px 40px var(--u-shadow)` | `0 12px 40px var(--u-shadow)` | Overlays, ToolTower, Scrubber, Dock-Panels (`.u-lift-strong`) |
| `--u-scrub-past` / `-play` / `-future` | — | `ink 0.32` / `0.62` / `0.04` | *(identisch via `--u-ink-rgb`)* | Scrubber-Balkenfarben |
| `--u-scrub-head-ring` | — | `0 0 6px rgba(var(--u-ink-rgb), 0.5)` | `0 0 0 1.5px rgba(var(--u-ground-rgb), 0.95)` | Playhead-Kontrast (Glow im Dark, Papier-Kontur im Light) |

*(Canvas-spezifische Knoten- und Kanten-Tokens werden vollständig in Teil 4 dokumentiert.)*

### 5.2 Syntax-Highlighting-Tokens im Chat (`.u-chat-prose .hljs-*`)

| Token | Dark (`:root`) | Light (`[data-theme="light"]`) | HLJS-Klassen |
|---|---|---|---|
| `--u-code-quote` | `#7d8590` | `#6b7280` | `.hljs-comment`, `.hljs-quote` *(italic)* |
| `--u-code-meta` | `#9fa8ff` | `#4f5bd5` | `.hljs-keyword`, `.hljs-selector-tag`, `.hljs-meta` |
| `--u-code-addition` | `#63e2b7` | `#1a7f4b` | `.hljs-string`, `.hljs-regexp`, `.hljs-addition` |
| `--u-code-symbol` | `#ffd479` | `#9a6a12` | `.hljs-number`, `.hljs-literal`, `.hljs-symbol` |
| `--u-code-section` | `#7fd0ff` | `#1d6fb8` | `.hljs-title`, `.hljs-title.function_`, `.hljs-section` |
| `--u-code-class` | `#5fd4d0` | `#0f8a86` | `.hljs-type`, `.hljs-built_in`, `.hljs-class .hljs-title` |
| `--u-code-template` | `#c4a5ff` | `#6d4fd6` | `.hljs-attr`, `.hljs-attribute`, `.hljs-variable`, `.hljs-template-variable` |
| `--u-code-deletion` | `#ff8a9e` | `#c0284f` | `.hljs-deletion` |

### 5.3 shadcn/ui-Kompatibilitäts-Tokens (`oklch`)
Damit unmodified `shadcn`-Komponenten automatisch folgen, definiert `:root` (Light-Werte) und `.dark` (Dark-Werte) zusätzlich das vollständige `oklch`-Set (`--background: oklch(1 0 0)` vs. `oklch(0.145 0 0)`, `--foreground: oklch(0.145 0 0)` vs. `oklch(0.985 0 0)`, `--primary`, `--card`, `--popover`, `--border`, `--input`, `--ring`, `--destructive`, `--sidebar-*`, `--chart-1..5`).

---

## 6. Entitäts-Farbpalette & Deterministischer Hash (`palette.ts`)

Die 16 Entitäts-Typfarben (`ENTITY_PALETTE`) werden aktuell **in beiden Themes unverändert** verwendet und sind byte-identisch zu `crates/utopia-store/src/palette.rs`:

```ts
export const ENTITY_PALETTE = [
  "#7fd0ff", "#5fa8ff", "#5fd4d0", "#63e2b7",
  "#4cc38a", "#a8d878", "#ffd479", "#f2b66d",
  "#ff9d76", "#ff8a9e", "#ff9daf", "#e797d8",
  "#c4a5ff", "#9fa8ff", "#8ea5bd", "#b3b9c4",
];
```

**Exakte Hash-Funktion (`colorForKey(key)` — 64-Bit-FNV-1a + Avalanche-Mix über `BigInt`):**
1. Initialisiere `h = 0xcbf29ce484222325n`, Maske `M = (1n << 64n) - 1n`.
2. Iteriere über UTF-8-Bytes (`new TextEncoder().encode(key)`):
   * `h = (h ^ BigInt(b)) & M`
   * `h = (h * 0x100000001b3n) & M`
3. Avalanche-Finalisierung:
   * `h = (h ^ (h >> 33n)) & M`
   * `h = (h * 0xff51afd7ed558ccdn) & M`
   * `h = (h ^ (h >> 33n)) & M`
4. Rückgabe: `ENTITY_PALETTE[Number(h % 16n)]`.

---

## 7. Surfaces, Glas, Hintergrund-Beleuchtung & Theme-Bootstrap

### 7.1 Raumtiefe & Hintergrund (`styles.css`)
```css
body::before {
  content: "";
  position: fixed;
  inset: 0;
  z-index: -1;
  background:
    radial-gradient(1000px 600px at 50% -20%, var(--u-page-glow), transparent 60%),
    var(--u-ground);
}
```
Im Dark-Mode erzeugt `--u-page-glow: rgba(255, 255, 255, 0.045)` ein subtiles Deckenlicht; im Light-Mode ist es `transparent`, um den Hauptbereich gegenüber der linken Spalte nicht abzudunkeln.

### 7.2 Alle Surface-Klassen (exakte Deklarationen)
* **`.glass`:** `background: var(--u-raise); backdrop-filter: blur(14px) saturate(0.3); border: 1px solid var(--u-line);`
* **`.glass-strong`:** `background: var(--u-surface-strong); backdrop-filter: blur(20px) saturate(0.3); border: 1px solid var(--u-line); transition: background-color var(--u-base) ease;`  
  Hover / `.u-solid`: `background: var(--u-surface-strong-hover); transition-duration: var(--u-fast);`
* **`.u-menu-glass`:** `background: var(--u-menu-surface); backdrop-filter: blur(24px) saturate(0.3); border: 1px solid var(--u-line-strong); transition: background-color var(--u-base) ease;`  
  Hover: `background: var(--u-menu-surface-hover); transition-duration: var(--u-fast);`
* **`.u-pop`:** `background: var(--u-pop-surface); backdrop-filter: blur(8px) saturate(1); border: 1px solid var(--u-line-strong);`
* **`.u-modal-panel`:** `background: var(--u-modal-surface); backdrop-filter: blur(24px) saturate(1); border: 1px solid var(--u-line-strong);`
* **`.u-modal-scrim`:** `background: var(--u-scrim); backdrop-filter: blur(4px) saturate(1);`
* **`.u-card-opaque`:** `background: var(--u-card-surface); border: 1px solid var(--u-line);` *(kein `backdrop-filter`, schont GPU über animierter LoginScene)*
* **`.u-composer`:** `border-radius: var(--radius-panel); border: 1px solid rgba(var(--u-ink-rgb), 0.12); background: var(--u-raise); backdrop-filter: blur(12px);` (`:focus-within` -> `border-color: var(--u-line-strong)`)
* **`.u-chat-fade`:** `mask-image: linear-gradient(to bottom, #000 calc(100% - 2.5rem), transparent);` *(lässt Chat-Nachrichten über dem Composer weich auslaufen ohne Hintergrundfarbe zu kennen; gepaart mit `pb-12`)*
* **`.u-grid-bg`:** CSS-Blaupausenraster mit `104px × 104px` (`--u-grid`) und `26px × 26px` (`--u-grid-2`).
* **Globale Scrollbars:** `7px` breit/hoch, Track `transparent`, Thumb `var(--u-line-strong)` mit `border-radius: 4px`, Hover `rgba(var(--u-ink-rgb), 0.26)`; Firefox via `@supports not selector(::-webkit-scrollbar)` mit `scrollbar-width: thin; scrollbar-color: var(--u-line-strong) transparent;`.

### 7.3 FOUC-freier Theme-Bootstrap (`index.html` & `theme.ts`)
* Speicherort: `localStorage.getItem("utopia.theme")` mit Werten `"dark" | "light" | "system"` (Default: `"dark"`).
* Ein Inline-`<script>` im `<head>` von `index.html` (vor jedem Stylesheet) löst `"system"` sofort via `matchMedia("(prefers-color-scheme: light)")` auf `"light"` oder `"dark"` auf und setzt **sowohl** `document.documentElement.dataset.theme = resolved` (für `--u-*` und Canvas) **als auch** `document.documentElement.classList.toggle("dark", resolved === "dark")` (für `shadcn`/Tailwind `@custom-variant dark`).
* `theme.ts` registriert `onThemeChange`-Listener (z. B. um `refreshPalette()` + `sigma.refresh()` oder `LoginScene` neu zu triggern).

---

## 8. Referenzierte Schlüsseldateien (`@utopia`)

| Datei | Inhalt / Zweck |
|---|---|
| `web/DESIGN.md` | Kanonisches Regelwerk („The interface, in six rules“) |
| `web/index.html` | Google-Fonts-Links + synchrones Theme-Bootstrap-Inline-Script (FOUC-frei) |
| `web/src/styles.css` | `@theme` / `@theme inline`-Skalen, `:root` / `[data-theme="light"]`-Tokens, Glas-, Scrubber- & Motion-Klassen |
| `web/src/typeset.css` | `.typeset` / `.typeset-docs` (eingebaute Dokumentations-Typografie) |
| `web/src/theme.ts` | `initTheme()`, `setTheme()`, `onThemeChange()` |
| `web/src/palette.ts` | `ENTITY_PALETTE` (16 Data-Farben) + `colorForKey()` (64-Bit-FNV-1a + Avalanche via `BigInt`) |
| `crates/utopia-store/src/palette.rs` | Rust-Gegenstück zur byte-identischen Entitätstyp-Farbgebung |
| `web/package.json` | Exakte Paket- und Versionsliste (`React 19`, `Tailwind 4`, `shadcn/ui`, `Sigma.js v3`, `TanStack`) |
