# Utopia-Referenzanalyse (3/4): Komponenten-Schalen, Motion-Grammatik, Shell, Seiten & CI-Style-Guard

Dieses Dokument spezifiziert 1:1 alle **CSS-Animationen/Transitions**, die **UI-Komponenten-Architektur (`web/src/ui/*`)**, die **Shell-, Routing- & vollständige Seiten-Architektur (inkl. `Ontology`-Tab, `Library`, `Review`, `Chat`, `DocViewer`, `Mappings`, `Admin`/`Account`)** sowie die **CI-Durchsetzung (`scripts/style-guard.mjs`)**. *(WebGL-/Sigma-Details von `Graph.tsx` und `OntologySchemaGraph.tsx` stehen in [Teil 4](REF-utopia-04-canvas-webgl-und-datenvisualisierung.md).)*

---

## 1. Motion- & Animations-Spezifikation (1:1)

### 1.1 Zeitkonstanten & Grundregel
* **`--u-fast: 120ms`** (`@utility duration-fast`) — für *Eintritt/Hover/Focus* (sofortige Rückmeldung).
* **`--u-base: 260ms`** (`@utility duration-base`) — für *Austritt/Hover-Leave* (sanftes Abklingen ohne Flackern).
* **Easing-Familien:**
  * *Decelerate / Einrasten (Enter):* `cubic-bezier(0.16, 1, 0.3, 1)`
  * *Accelerate / Auswerfen (Exit):* `cubic-bezier(0.4, 0, 1, 1)`
* **Chromium-Blur-Invariant:** Bei jedem Glas-Element, dessen `opacity` von/nach `0` animiert, enthält der transparente Endpunkt `backdrop-filter: blur(0px) saturate(1); -webkit-backdrop-filter: blur(0px) saturate(1);` (exakt dieselbe Filter-Signatur wie im Ruhe-CSS), damit Blur und Hintergrund-Abdunklung synchron hoch-/runterfahren.

### 1.2 Vollständige Keyframe- & Transitions-Tabelle

| Klasse / Keyframe | Dauer & Kurve | Bewegung / Effekt | `prefers-reduced-motion: reduce` |
|---|---|---|---|
| `.u-modal-scrim` (`u-modal-scrim-kf`) | `0.14s ease-out both` | `opacity: 0 -> 1`, `blur(0px) saturate(1) -> blur(4px) saturate(1)` | *(bleibt als reines Fade)* |
| `.u-modal-in` (`u-modal-panel-kf`) | `0.18s cubic-bezier(0.16, 1, 0.3, 1) both` | `opacity: 0 -> 1`, `scale(0.97) translateY(8px) -> scale(1) translateY(0)`, `blur(0px) -> element` | Schaltet auf `u-modal-scrim-kf` (`0.14s` Fade) um |
| `.u-pop-in` (`u-pop-in-kf`) | `0.16s cubic-bezier(0.16, 1, 0.3, 1) both` | `transform-origin: top right` (`.u-pop-in-tl`: `top left`); `scale(0.96) translateY(-4px) -> 1 / 0`, `blur(0px)` | `animation: none` |
| `.u-pop-up` (`u-pop-up-kf`) | `0.16s cubic-bezier(0.16, 1, 0.3, 1) both` | `transform-origin: bottom left`; `scale(0.96) translateY(4px) -> 1 / 0`, `blur(0px)` | `animation: none` |
| `.u-dock-in` (`u-dock-in-kf`) | `0.18s cubic-bezier(0.16, 1, 0.3, 1) both` | `translateX(14px) -> 0`, `opacity: 0 -> 1`, `blur(0px)` *(nur beim Öffnen, nicht beim Entity-Wechsel)* | `animation: none` |
| `.u-dock-out` (`u-dock-out-kf`) | `0.15s cubic-bezier(0.4, 0, 1, 1) both` | `translateX(0 -> 14px)`, `opacity: 1 -> 0`, `blur(0px)` am Ende + `pointer-events: none` | `animation: none` |
| `.u-sweep` (`u-sweep-kf`) | `720ms cubic-bezier(0.4, 0, 0.2, 1) both` | Lichtband `linear-gradient(90deg, transparent, rgba(var(--u-ink-rgb), 0.18), transparent)` läuft `translateX(-100% -> 100%)` (`opacity` 0 → 1 bei 18% → 0) | `animation: none` |
| `.u-flash` (`u-flash-kf`) | `0.9s cubic-bezier(0.16, 1, 0.3, 1) both` | `0%`: `border ink 0.9`, `bg ink 0.14`, `box-shadow 0 0 0 3px 0.3, 0 0 36px 0.16` → `100%`: `0.55 / 0.07 / 2px 0.16 / 18px 0.06` | `animation: none` + statische Halte-Werte |
| `.u-chunk` / `.u-fade-slow` | `700ms` | Sanftes Ausklingen von `border-color`, `background-color`, `box-shadow` bzw. `opacity` nach Entfernen von `.u-flash` | — |
| `.u-rise` (`u-rise-kf`) | `0.7s cubic-bezier(0.16, 1, 0.3, 1) both` | `opacity: 0 -> 1`, `translateY(14px -> 0)` (Login-Card) | `animation: none` |
| `.u-toast-in` (`u-rise-kf`) | `0.25s ease both` | Wie `u-rise-kf`, aber `250ms` | `animation: none` |
| `.u-depart` (`u-depart-kf`) | `0.55s cubic-bezier(0.5, 0, 0.9, 0.4) forwards` | `opacity -> 0`, `translateY(-14px)` (Login-Abgang) | `animation: none` |
| `.u-scene-depart` | `transform 0.7s cubic-bezier(0.5,0,0.9,0.5), opacity 0.7s ease-in` | `transform: scale(1.16); opacity: 0;` („durch das Bauwerk hindurch ins System“) | `transition: none` |
| `.u-arrive` (`u-arrive-kf`) | `0.45s ease both` | `opacity: 0 -> 1` (App-Shell nach Login) | `animation: none` |
| `.u-letter` (`u-letter-kf`) | `0.5s ease both` | `opacity: 0 -> 1`, gestaffelt per `animationDelay: 80 + i * 45 ms` | `animation: none` |
| `.u-mark-arrow` | `0.18s ease` | `opacity: 0 -> 1`, `translate(-3px, 3px) -> none` auf `a:hover > .u-mark-arrow` | `transition: none` |
| `.u-rail-fold` / `.is-folded` | Enter `0.18s (0.16,1,0.3,1)` / Exit `0.15s (0.4,0,1,1)` | Synchron auf `flex-grow` (`1->0`), `opacity` (`1->0`), `transform` (`0 -> translateY(-6px)`) + `pointer-events: none` | `transition: none` auf beiden Selektoren |
| `.u-thinking` (`u-thinking-kf`) | `1.8s linear infinite` | `background-size: 250% 100%`, `background-clip: text`, `color: transparent`, Band `0.4 -> 0.95 -> 0.4` läuft `background-position: -100% -> 100%` | `background-image: none; color: var(--u-ink-2);` |
| `.u-skel::after` (`u-skel-kf`) | `1.4s ease-in-out infinite` | `rgba(var(--u-ink-rgb), 0.05)` Schimmer auf `--u-surface-2`, `translateX(-100% -> 100%)` | `animation: none` |
| `.u-dots > span` (`u-dots-kf`) | `1.1s ease-in-out infinite` | 3× `3px` Kreise in `--u-text-2`, Delays `0s / 0.18s / 0.36s`, `opacity: 0.3 -> 1 -> 0.3` | `animation: none; opacity: 0.65;` |
| `.u-tower-label` | `max-width/margin-left 220ms ease, opacity 160ms ease` | `max-width: 0 -> 9rem`, `margin-left: 0 -> 0.5rem`, `opacity: 0 -> 1` auf `.u-tower:hover` & `:focus-within` | `transition: none` |
| `.u-scrub-island` | `background-color var(--u-base) ease, width 300ms ease` | Dual-Transition (bei `:hover` / `.u-solid`: `var(--u-fast), 300ms`) | — |
| `.u-progress-fill` | `width 500ms ease` | Balkenbreite | — |

---

## 2. UI-Komponenten-Architektur (`web/src/ui/`)

### 2.1 Zweischichtige Schalen-Architektur
* **Supply Layer (`web/src/components/ui/*`):** Unverändert durch `shadcn add` (Radix base / Nova preset) generierte Komponenten; vom CI-Guard (`VENDOR`) ausgenommen.
* **Domain Shell (`web/src/ui/index.tsx`, `dialog.tsx`, `table.tsx`, `tooltip.tsx`, `field.tsx`, `citation.tsx`):** Einzige Import-Schnittstelle für alle Seiten. Seiten importieren **nie** direkt aus `components/ui/*` (bis auf seltene primitive Radix-Popovers wie in `Graph.tsx`), sondern nutzen semantische Namen:

| Utopia-Komponente | Mapping / Mechanik | Besondere Regeln & Maße |
|---|---|---|
| `Button` | Wraps shadcn `<ShadButton>`: `primary -> default`, `secondary -> outline`, `ghost -> ghost`, `danger -> destructive` | `sm` (`h-7 px-2.5 text-small`), `md` (`h-8 px-3 text-body`); `busy` deaktiviert + `Spinner` |
| `IconButton` | Quadratischer Button für reine Icons | `sm` (`h-7 w-7`), `md` (`h-8 w-8`); `rounded-control`; Varianten `ghost` / `secondary` / `danger` |
| `Input` / `Textarea` | `FIELD_SHELL` (`rounded-control border border-line-strong bg-surface text-ink`) | `Input` unterstützt `icon`-Slot, `solid`-Variante über dem Canvas und `bare`-Modus |
| `Dropdown` | Trigger wie `FIELD_SHELL`, Overlay `shadcn DropdownMenu` | Nur für **kleine, begrenzte Enums**; optionaler `icon`, `menuLabel`, `footer` |
| `SearchSelect` | Trigger + `shadcn Popover` + `cmdk Command` | Für **unbegrenzte Listen** (Ontologie-Klassen, Mitglieder); durchsucht `label + hint` |
| `MultiSearchSelect` | Eigenes `Popover`-Panel (`.u-menu-glass .u-pop-in-tl`) | Ausgewählte Chips stehen **über** dem Input (`bg-surface-2`, `✕`); Auswahl schließt Dropdown **nicht**; Backspace im leeren Feld löscht letztes Tag |
| `Status` | **`6px` (`h-1.5 w-1.5`) runder Punkt** in Semantikfarbe + Klartext in `text-ink-2` | Optional `pulse` (`animate-pulse`) für laufende Agenten-Prozesse |
| `Chip` / `chipLike` | `badgeVariants({ variant: "outline" })` + `rounded-cell border-transparent` | Hintergrund `{tone}/12`, Text `{tone}`; **nur für Nicht-Status-Labels** (Zähler, „derived“, KB-Name) |
| `Row` / `rowClass` | Klickbare Zeile; Dichten: `nav` (`h-8`, `px-3 py-1.5 text-body font-medium`), `list` (`px-2 py-1 text-body`), `menu` (`px-3 py-2 text-small rounded-none`) | `sub` setzt `pl-[34px]`; `indent` addiert `8 + indent * 14 px`; aktiv = `.u-nav-active` |
| `ExpandCard` | `.u-card-row` (`rounded-panel`, Hover `surface`, offen `surface-2`) | Links `ChevronRight` (`12px`, `.u-turn rotate-90`), Inhalt eingerückt auf `pl-7` (`8 + 12 + 8`) |
| `ToolTower` / `ToolButton` / `ToolDivider` | `.u-tower .glass-strong rounded-panel u-lift-strong` | Ganze Gruppe klappt bei Hover/`focus-within` gemeinsam ihre `.u-tower-label` auf (`margin-left: 0.5rem`, nicht `gap`, damit zugeklappt exakt quadratisch `31×31px` bleibt) |
| `Pill` | `.u-pill` (`h-8`, `px-2.5`, `rounded-control`, `text-fine`, `blur(14px) saturate(0.3)`) | `.is-static` entfernt Hover-Feedback für reine Info-Pills (`+774 classes`); `.is-dim` setzt `opacity: 0.35` + `line-through` (konsistent zur Popup-Liste) |
| `Table` / `THead` / `Tr` / `Th` / `Td` | `Th`: `text-fine uppercase tracking-wider text-ink-2`; `Td`: `py-2` (`8 + 22 + 8 = 38px` Zeilenhöhe) | `Tr` besitzt `interactive` (`hover:bg-surface-2 cursor-pointer`) & `active` (`u-nav-active`) |
| `Dialog` / `DangerConfirm` / `FormDialog` | `RadixDialog` auf `.u-modal-scrim` + `.u-modal-panel .u-modal-in` | Breiten: `sm` (`w-96`), `md` (`w-[32rem]`), `lg` (`w-[44rem]`); Footer: destruktive Aktionen **links**, Cancel/Save **rechts** |
| `Field` | `mb-4`, Label `text-small font-medium text-ink-2 mb-1`, Hint/Error `mt-1 text-fine` | Auto-ID-Kopplung via `useId()` & `cloneElement` |
| `Tooltip` | `RadixTooltip` (`delayDuration={300}`, `skipDelayDuration={200}`) | `.u-pop .u-pop-in rounded-cell px-2 py-1 text-fine text-ink-2 u-lift` |
| `CiteChip` / `CiteRow` / `PreviewCard` / `QuotedText` | `RadixPopover` (`side="top"`, `sideOffset={6}`) + `PreviewCard` (`w-80 max-w-[min(24rem,90vw)]`) | `[n]` zeigt erst Inline-Beleg (`QuotedText` mit `.u-mark`), bevor ein Klick oben rechts wegnavigiert |
| `SettingsCard` / `Panel` / `ChoiceCard` | Struktur-Container (`rounded-panel`) | `SettingsCard` kapselt Titel, Hint, Status-Note und Save-Action exakt um zusammengehörige Felder |
| `PageHeader` / `PageTitle` / `EmptyState` | Seitenkopf (`mb-6`, `text-display`, rechts `items-baseline`) & Leerzustand | Zentrale Seiten-Typografie ohne Ad-hoc-Margins |
| `RailItem` / `ConvMark` / `MenuSelect` | Rail-Zeile (`Row density="nav"` + optionaler Zähler-Chip/Statuspunkt), 3-Zustands-Konversationspunkt (`rest`/`live`/`unread`), Inline-Select in Menüs | `MenuSelect` nutzt `position="popper"` + `[--radix-popper-anchor-width:auto]` für bündige Wert-Popovers |
| `GroupLabel` / `Disclosure` / `RadioGroup` / `Checkbox` | Sektionslabel (`tone: "default" \| "contest"`), natives `<details>`-Collapse, Radix-`RadioGroup`/`Checkbox` | `Checkbox` empfängt `(checked: boolean)` statt DOM-Event |
| `ColorPicker` / `Pager` / `pageSlice` | 16er-Palettenauswahl + clientseitige Seiten-Navigation | `pageSlice` klemmt `safe`-Seite automatisch bei schrumpfenden Listen |
| `Wordmark` / `SectionMark` / `localDate` / `localDateTime` | Marken-Schriftzug mit `.u-letter`-Staffelung (`80 + i * 45 ms`), lokale Zeitformatierer | Trennt echte Zeitstempel (`localDateTime`) von zeitzonenfreien ISO-Kalenderdaten |
| `Skeleton` / `SkeletonRows` / `SkeletonTableRows` / `CanvasLoading` | Nutzen echte `Row` bzw. `Tr`/`Td` + `.u-skel-line` | Verhindern jeglichen Layout-Shift zwischen Ladezustand und Inhalt |
| Konstanten | `RAIL_CLS`, `CARD_ACTIONS`, `REVEAL`, `HOVER_ROW`, `ROW_HOVER`, `POINT_WORD`, `ROW_TRAILING`, `ROW_VALUE` | `RAIL_CLS = "w-64 shrink-0 glass-strong border-y-0 border-l-0"`; zentralisieren Hover, Reveal-Icons & Wort-Links |

---

## 3. Routing, App-Shell, Ontology-Tab & vollständige Seiten-Architektur

### 3.1 Routing & KB-Scope-Architektur (`router.tsx`, `KbScope.tsx`, `kb.tsx`)
Utopia trennt über `@tanstack/react-router` strikt zwischen **öffentlichen**, **KB-gebundenen** und **Konto-/Admin-Routen**:

* **Öffentliche Routen:** `/login`, `/privacy`, `/terms`, `/docs` $\to$ `/docs/$slug` (eingebaute Offline-Doku, vor dem Login lesbar).
* **KB-Container-Routen (`/kb/$kbId/*` unter `Shell.tsx` & `KbScope.tsx`):**
  * **Warum Pfad statt `?kb=`:** Eine Knowledge Base ist ein Container, kein Filter. Pfad-Routing verhindert stilles Zurückfallen auf eine falsche KB beim Tab-Wechsel (`KbRedirect` leitet Alt-Pfade wie `/graph`, `/ontology` über `localStorage` erst nach Laden der KB-Liste weiter).
  * **Explizite Zugriffs-Landingpage (`KbNoAccess`):** Bei `404`/`403` auf `/kb/$kbId` zeigt Utopia eine klare Fehlerseite statt eines leeren Graphen (wichtig bei geteilten Links).
  * **URL-Search-Policy (`validateSearch`):** Nur „*was* betrachtest du“ landet in der URL (`/graph?entity&focus&at`, `/review?queue&item`, `/search?q`, `/library?src`, `/doc/$docId?chunk&quote`, `/admin?tab`, `/account/kbs?create`), niemals „*wie* liest du“ (Diagramm vs. Tabelle, Seitennummern, Schema-Budget).
* **Konto- & Admin-Routen (`AccountShell.tsx`):** `/account`, `/account/kbs`, `/account/tokens`, `/admin` (`/settings` leitet auf `/admin` um).

### 3.2 App-Chrome & Shell-Komponenten (`Shell.tsx`, `AccountShell.tsx`, `KbSwitcher.tsx`, `HeaderActions.tsx`, `AlertBell.tsx`, `UserMenu.tsx`)
* **App-Shell (`Shell.tsx`):**
  * Vollbild-Container `h-screen flex flex-col overflow-hidden u-arrive`.
  * **Topbar (`h-12`, `.glass-strong`, `z-40`, `px-2 gap-6`):** `Wordmark` (`pl-3`, `20px` Achse) $\to$ `KbSwitcher` (Kapsel ohne Breadcrumb-Slash) $\to$ `HeaderActions` rechts (`Docs`-Link, GitHub+Version-Badge, `AlertBell`, `UserMenu`).
  * **Tab-Leiste (`nav`, `.glass-strong`, `gap-1 px-2 py-1`):** Exakt 8 Haupt-Tabs (*Graph, Search, Ask, Library, Review, Ontology, Mappings, Settings*) mit `1.8`-Stroke-Icons und optionalem Review-Badge (`review-counts`).
  * **SSE-Steuerung:** Mountet `useKbEvents(kb?.id)` (multiplexed KB + Alert-Stream) und schaltet `useAlertEvents(!kb)` nur zu, solange keine KB aktiv ist.
* **`KbSwitcher.tsx`:** 3-teiliges Popover (Suchfeld oben, scrollbare KB-Liste mit aktivem Haken in der Mitte, unten fest gepinnter „New Knowledge Base“-Button $\to$ `/account/kbs?create=true`).
* **`AlertBell.tsx`:** Globales Popover (keine eigene Seite, damit Fehler ohne Kontextwechsel sichtbar bleiben) mit gruppierten Ingestion-/System-Fehlern und **pro-User-Lesestatus** (`alerts/unread`, `alerts/read-group`, `alerts/read-all`).
* **`AccountShell.tsx`:** Teilt `HeaderActions` (mit „Back to App“-Link), ersetzt aber KB-Switcher und App-Tabs durch eine feste linke Navigation (`RAIL_CLS`) für Konto (`/account`, `/account/kbs`, `/account/tokens`) und Administration (`/admin?tab=models|deployment|members|datasources|sso`).

### 3.3 Ontology-Tab (`Ontology.tsx`, `ontologyTables.tsx`, `ontologyDialogs.tsx`, `RulesPanel.tsx`, `OntologyRegressionsPanel.tsx`)
Der Ontologie-Tab kombiniert einen **Master-Detail-Explorer** (Klassen & Relationen/Attribute) mit **6 spezialisierten Vollseiten-Workflows**:

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ Topbar + 8 Tabs (Ontology aktiv)                                             │
├──────────────────┬───────────────────────────────────────────────────────────┤
│ Linke Rail (w-64)│  A) Explorer-Modus (sel = class | relation | schema | null)│
│                  │     Top-Switch: [Diagram] <-> [Table] (localStorage)      │
│ [Filter...]      │     - Diagram: OntologySchemaGraph (Sigma.js v3 TBox)     │
│ [Classes|Props]  │     - Table:   OntologyTables (3× 50-Zeilen-Tabellen)     │
│  ├─ Entity A     │     + Rechts (bei class/relation): DockedPanel (w-96)     │
│  │  └─ Sub B     │       Read-only; Edits via Class-/Property-/Attr-/Connect-│
│  └─ Rel x        │       Dialog (FormDialog)                                 │
│  (Pager: dynam.) │                                                           │
├──────────────────┤  B) Vollseiten-Workflows (ersetzen Canvas + Dock):        │
│ Unten gepinnt:   │     - misses      (Proposals, Competency Qs, Adoption)    │
│ · Unmatched [n]  │     - regressions (Aligner-Regressionstabelle + Belege)   │
│ · Regressions    │     - uniqueness  (Functional/InvFunctional-Kandidaten)   │
│ · Uniqueness     │     - rules       (Strukturierter Regel-Editor & Matches) │
│ · Rules          │     - refine      (Type-Resolution Preview/Apply/Undo)    │
│ · Refine         │     - import      (OWL/RDF Preview-Plan -> Apply & Log)   │
│ · Import         │                                                           │
└──────────────────┴───────────────────────────────────────────────────────────┘
```

* **Dynamische Rail-Paginierung & Suche (`Ontology.tsx`):** `ResizeObserver` / `useLayoutEffect` berechnet aus der Containerhöhe mit `RAIL_ROW_H = 34` und `RAIL_RESERVED = 80` exakt die Anzahl sichtbarer Zeilen; im Filter-Modus werden Klassen und Properties gleichzeitig gemischt angezeigt.
* **Dual-View (`diagram` vs. `table`):**
  * **Diagramm (`OntologySchemaGraph.tsx`):** TBox-Graph aus Klassen, `subClassOf`-Pfeilen, `disjoint`-Linien, gebündelten Relationen und `violet`-Regelkanten (Details in Teil 4).
  * **Tabellen (`ontologyTables.tsx`):** Drei getrennte 50-Zeilen-Tabellen (*Classes*, *Relations*, *Attributes*), da Querschnitt-Audits (z. B. Klassen ohne Instanzen oder Attribute ohne `domain`) im Graph kaum prüfbar sind. `treeParent()` fällt bei importierten Ontologien ohne `primary_parent` automatisch auf `parents[0]` zurück; Spaltensortierung oder Textfilter flacht den Vererbungsbaum kontrolliert ab. Maschinen-`key`s stehen bewusst erst im `DockedPanel`.
* **Geteilter Read-Only-`DockedPanel` (`Ontology.tsx` + `ontologyDialogs.tsx`):**
  * Klick in Rail, Schema-Graph oder Tabelle setzt denselben `sel`-State.
  * Bei `class`: 4 Tabs (`definition`, `relations`, `attributes`, `instances` mit Server-Paginierung à 12 Zeilen und Direkt-Link in `/graph?entity=...`), deren DOM via `hidden` beim Tab-Wechsel erhalten bleibt (Paginierung bleibt bestehen).
  * Schreibzugriffe öffnen modale `FormDialog`s (`ClassDialog`, `PropertyDialog`, `AttributeDialog`, `ConnectDialog`) — direkt nach Erstellen wird das neue Element im `DockedPanel` selektiert.
* **Die 6 Vollseiten-Workflows:**
  1. **`misses` (Vorschläge & Competency Questions):** Listet `entity_types`, `relation_types`, `attribute_types` und `map_to`-Vorschläge (inkl. Agent-Kontext `serves`, `closest`, `examples`) sowie `CompetencyQuestion`-Abdeckung (`QuestionReport`) mit direktem Adopt/Reject.
  2. **`regressions` (`OntologyRegressionsPanel.tsx`):** Zeigt gespeicherte Phrase-Alignment-Vergleichsfälle (`expected` vs. `actual`, `human_bound`-Konflikte, aufklappbare Evidenz); Aktualisieren liest nur gespeicherte Ergebnisse ohne LLM-Aufruf.
  3. **`uniqueness`:** Zeigt `UniquenessCandidate`s (offene Mehrfachwerte an eigentlich eindeutigen Prädikaten), schätzt `would_close` vs. `would_review` und startet `reconcile`.
  4. **`rules` (`RulesPanel.tsx`):** Satzartiger, strukturierter Regel-Editor (Subjektklasse, optionale Join-Relation `y`, ODER-verknüpfte UND-Bedingungsgruppen `gt|gte|lt|lte|between|in|not_in|present`, Zieltyp `typing|attribute|relation`, read-only-Fallback für komplexe `computed`-Ausdrücke), Regel-Ausführung, `matches`-Inspektion, `RuleVersion`-Historie und `focusId`-Highlight beim Klick auf eine Regelkante im Schema-Graph.
  5. **`refine`:** Mehrstufige Typ-Verfeinerung (*Type Resolution*): Preview (zeigt auch das erzeugte Such-`profile` pro Entität für Transparenz), Apply mit getrennter Ausgabe (`retyped`, `for_review` inkl. `crosses_axis`-Warnung, `left_alone` mit Begründung) sowie Batch-Approve/Undo.
  6. **`import`:** Strikter 2-Phasen-OWL/RDF-Import (`imports/preview` $\to$ `ImportPlan` mit `create`/`update`/`key_taken`-Warnungen $\to$ `imports` Apply) plus Import-Historie mit `ImportDetail`-Modal (inkl. `unprojected`-IRIs und Skip-Gründen).

### 3.4 Übersicht aller weiteren Kernseiten

| Seite / Datei | Layout-Typ | Kernfunktionen & Interaktionen |
|---|---|---|
| **`Graph.tsx`** | 3-Zonen-Canvas (Links Filter-Rail, Mitte Sigma-Canvas, Rechts `DockedPanel`) | URL-Sync (`entity`, `focus`, `at`), Nachbarschafts-/Übersichts-Budgets, Layout-Picker + `FA2Layout`-Worker, bidirektionales Hover-/Click-Pinning zwischen Faktliste und Canvas, `EntityHistory.tsx` (Record- vs. World-Time), `ProofStep`-Beweisbaum, Temporal Scrubber |
| **`Library.tsx` & `SourcesRail.tsx`** | Master-Detail (Source-Rail + Dokument-Tabelle) | Quellenarten (Upload, URL/RSS inkl. `RssFullContentSummary`, GitHub/GitLab/Jira, Google Drive OAuth, API-Push), Dokument-Lebenszyklus (Tombstone-`deleted_at` $\to$ `restore`/`purge`), `ExtractionDrop`-Gründe, Batch-`retry-failed` |
| **`Review.tsx`, `ReviewOverview.tsx`, `PendingFacts.tsx`** | Rail (12 Queues + Overview) + einheitliche Entscheidungs-Karten | Queues: `pending` (Agent-Memory-Nods mit Originalzitat), `duplicates` (Typ-Filter `any`/`same`/`conflict` + Agent-Precedents/Tool-Trace), `conflicts`, `unconfirmed`, `lowconf`, `mappings`, `violations`, `defects`, `alignment` (Phrase/Kind-Word/Rule), `errata`, `merges`, `agent`; einheitliches `CARD_ACTIONS`-Layout |
| **`Search.tsx`** | Zentrierte Suchseite (`?q=...`) | Hybride Tantivy-BM25 + Vektor- + Entitätssuche; Chunk-Treffer mit Highlighting und Sprung nach `/kb/$kbId/doc/$docId?chunk=...` |
| **`Chat.tsx`** | Rail (Konversationen mit `ConvMark`) + Stream-Fläche + `.u-composer` | Parent bleibt über `/chat` $\leftrightarrow$ `/chat/$id` gemountet (`liveAnswer` läuft weiter); `remend` glättet offenes Markdown; `CiteChip` $\to$ `PreviewCard` Lazy-Fetch; aufklappbare Agent-Tool-Steps; `Stop` + Stream-Reattach nach Reload |
| **`DocViewer.tsx`** | Side-by-Side (Links Dokumenttext/Markdown, Rechts Extraktionen) | Origin-Metadaten (`stated`/`ocr`/`transcribed`/`described`, Page/Timestamp-Anker), `.u-flash`-Fokus auf Ziel-Chunk, Live-Liste der extrahierten Fakten & Open-Statements |
| **`Mappings.tsx`** | Tabelle + Revisions-/Preview-Dialoge | Semantische Metrik-/Konzept-Mappings auf angebundene SQL-Datenquellen (`table_name`, `expr`, `sql`, `unit`), Live-`preview` ohne Speichern, vollständige Snapshot-Historie (`MappingRevision`) |
| **`KbSettings.tsx`** | Zentrierte `SettingsCard`-Liste | KB-Metadaten, Readiness/Rebuild-Aktionen, gemountete Datenquellen + Schema-Sync, KB-Mitglieder & Rollen |
| **`Settings.tsx` (`/admin`)** | `AccountShell` + Tabs (`models`, `members`, `datasources`, `sso`, `deployment`) | LLM/Embed/OCR/Transcribe-Konfiguration mit isoliertem Test-Feedback, Worker- & Per-Model-Concurrency, Multi-Engine-Data-Source-Builder (`EngineSpec` für Postgres/MySQL/ClickHouse/Trino/Databricks/Snowflake), OIDC/SSO & Deactivated-User-Recovery |
| **`MyKbs.tsx`, `Account.tsx`, `Tokens.tsx`** | `AccountShell` (`mx-auto max-w-4xl`) | Workspace-/KB-Verwaltung (`?create=true`), Profil & Passwort, Einmal-Anzeige von Personal Access Tokens (`Tokens.tsx`) mit fertigen Claude-Code-/Codex-MCP-Konfigurationssnippets |
| **`Docs.tsx`** | Öffentliche 3-Spalten-Doku-Seite (Sidebar + `.typeset-docs` + Scrollspy-TOC) | Statisch gebündelte GFM-Dokumente (`ingest.md`, `mcp.md`), `⌘K` / `/` Client-Volltextsuche mit `.u-mark`-Snippets, funktioniert vor Login & offline |
| **`Login.tsx` & `ServerDown.tsx`** | Zentrierte `.u-card-opaque` über `LoginScene` | Passwort- & optionaler OIDC-Login, geordnete Abgangs-Choreografie (`.u-depart` + `.u-scene-depart`) |

---

## 4. Automatisierte Stil-Erzwingung (`web/scripts/style-guard.mjs`)

Der Guard scannt alle `web/src/**/*.{ts,tsx}` (unter Aussparung von Blockkommentaren `/* … */`, Zeilenkommentaren `// …`, `<input type="file|range">`, sowie `src/components/ui/` als `VENDOR`) und bricht `pnpm build` bei Treffern ab. *(Eine frühere `style-guard.baseline.json` existiert im Repo nicht mehr, da alle Legacy-Seiten vollständig migriert sind; das Skript prüft jedoch weiter gegen verwaiste Baseline-Einträge.)*

| Regel-ID | Gilt auch für `src/ui/`? | Geprüftes Pattern & Durchsetzung |
|---|---|---|
| `type-scale` | Ja | Verbietet `text-(xs|sm|base|lg|\d*xl|[...px/rem])` |
| `unknown-text` | Ja | Dynamisch aus `styles.css` (`--text-*`, `--color-*`) + Ausrichtungs-Utilities generiert (erlaubt Modellnamen wie `text-embedding-*`); verbietet erfundene `text-*`-Klassen |
| `raw-palette` | Ja | Verbietet Tailwind-Farbskalen (`neutral|zinc|gray|slate|rose|amber|...-[0-9]+`) |
| `raw-white` | Ja | Verbietet `*-white` / `*-black` (mit oder ohne Alpha) |
| `token-by-hand` | Ja | Verbietet `[var(--u-...)]` zugunsten der registrierten Tailwind-Tokens |
| `radius` | Ja | Verbietet `rounded`, `rounded-(sm|md|lg|xl|2xl|3xl|[...])` (erlaubt sind nur `cell`, `control`, `panel`, `overlay`, `none`, `full`) |
| `spacing` | Nein | Verbietet `0.5, 1.5, 2.5, 3.5, 5, 7, 9, 10, 11` und `[...]` auf `p*/m*/gap*/space-*` (Werte `>= 12` als Layout-Clearance erlaubt) |
| `raw-control` | Nein | Verbietet `<button>`, `<textarea>`, `<select>`, `<input>` (außer `type="file"` / `type="range"`) auf Seiten |
| `state-in-page` | Nein | Verbietet `hover:`, `focus:`, `focus-visible:`, `active:`, `disabled:`, `transition*`, `duration-*` in Seiten |
| `raw-colour` | Ja *(skip `graphVisuals.ts`, `palette.ts`, `*.test.*`)* | Verbietet `#rrggbb` und `rgb(`/`rgba(` (außer `rgba(0, 0, 0, 0)`) |
| `raw-shadow` | Ja | Verbietet `shadow-(sm|md|lg|xl|2xl)` zugunsten von `.u-lift` / `.u-lift-strong` / `shadow-none` |
| `native-confirm` | Nein | Verbietet `window.confirm`, `window.alert`, `confirm(`, `alert(` |

---

## 5. Referenzierte Schlüsseldateien (`@utopia`)

| Bereich | Schlüsseldatei(en) |
|---|---|
| **UI-Komponenten-Schale** | `web/src/ui/index.tsx`, `web/src/ui/dialog.tsx`, `web/src/ui/table.tsx`, `web/src/ui/field.tsx`, `web/src/ui/tooltip.tsx`, `web/src/ui/citation.tsx` |
| **Routing & Chrome** | `web/src/router.tsx`, `web/src/pages/Shell.tsx`, `web/src/pages/KbScope.tsx`, `web/src/pages/AccountShell.tsx`, `web/src/pages/KbSwitcher.tsx`, `web/src/pages/HeaderActions.tsx`, `web/src/pages/AlertBell.tsx`, `web/src/pages/UserMenu.tsx` |
| **Ontology-Tab** | `web/src/pages/Ontology.tsx`, `web/src/pages/ontologyTables.tsx`, `web/src/pages/ontologyDialogs.tsx`, `web/src/pages/RulesPanel.tsx`, `web/src/pages/OntologyRegressionsPanel.tsx` |
| **Graph, Library & Review** | `web/src/pages/Graph.tsx`, `web/src/pages/EntityHistory.tsx`, `web/src/pages/Library.tsx`, `web/src/pages/SourcesRail.tsx`, `web/src/pages/Review.tsx`, `web/src/pages/ReviewOverview.tsx`, `web/src/pages/PendingFacts.tsx` |
| **Suche, Chat, Docs & Mappings** | `web/src/pages/Search.tsx`, `web/src/pages/Chat.tsx`, `web/src/pages/DocViewer.tsx`, `web/src/pages/Mappings.tsx`, `web/src/pages/Docs.tsx` |
| **Konto, Admin & Guard** | `web/src/pages/KbSettings.tsx`, `web/src/pages/Settings.tsx`, `web/src/pages/MyKbs.tsx`, `web/src/pages/Account.tsx`, `web/src/pages/Tokens.tsx`, `web/src/pages/Login.tsx`, `web/scripts/style-guard.mjs` |
