# Utopia-Referenzanalyse (1/4): Design-Philosophie, wissenschaftliche Eignung & Gesamtanalyse

> **Typ:** Architektur- & Design-Referenzdokument (keine direkte Code-Änderung an `episteme-studio`)  
> **Referenzsystem:** `utopia` (`/Users/max.oehmichen/PycharmProjects/utopia`)  
> **Zielgruppe:** UI/UX-Design, Frontend-Architektur, Wissensgraph-Engineering

Diese Dokumentenreihe dokumentiert und analysiert das Design, die Architektur und die Interaktionssprache des Wissensgraph-Systems **Utopia** so detailliert, dass es **1:1 rekonstruiert** und gezielt als Referenz für den späteren Redesign-Zyklus von `episteme-studio` herangezogen werden kann.

## Übersicht der Referenzdokumente

1. **[Teil 1: Design-Philosophie, wissenschaftliche Eignung & Gesamtanalyse](REF-utopia-01-design-philosophie-und-gesamtanalyse.md)** *(dieses Dokument)*
2. **[Teil 2: Design-System 1:1-Spezifikation (Schriften, Skalen, Farben, Surfaces)](REF-utopia-02-design-system-1zu1-spezifikation.md)**
3. **[Teil 3: Komponenten-Schalen, Motion-Grammatik, Layout & CI-Style-Guard](REF-utopia-03-komponenten-motion-und-guard.md)**
4. **[Teil 4: Canvas, WebGL-Shader, Sigma.js-State-Machine & Datenvisualisierung](REF-utopia-04-canvas-webgl-und-datenvisualisierung.md)**

---

## 1. Allgemeine Design-Philosophie

Utopias Oberfläche folgt einer extrem disziplinierten, redaktionellen Ästhetik im Geist von **Vercel / Linear / instrumenteller Laborsoftware**, explizit formuliert in `web/DESIGN.md` („*The interface, in six rules*“). Die Philosophie lässt sich in fünf tragende Leitprinzipien zerlegen:

### 1.1 „Chrome ist achromatisch — Farbe gehört ausschließlich den Daten“
* **Prinzip:** Navigationsleisten, Ränder, Buttons, Karten, Hintergründe, Modals und Fokusringe besitzen **keinen Farbton (Hue = 0)**. Selbst die Text-Selektion (`::selection`) ersetzt das Browser-Blau durch neutrales Grauschleier-Weiß/Schwarz (`rgba(var(--u-ink-rgb), 0.22)`), und Chrome-Autofill wird per `inset`-Box-Shadow zurück auf `--u-ground` gedrückt.
* **Auswirkung:** Auf der Leinwand und in Tabellen konkurriert kein Markenblau, kein Deko-Gradient und keine bunte Card mit den fachlichen Signalen. Jede Farbe auf dem Bildschirm trägt sofort epistemische Information:
  * **Entitäts-Typen** (`ENTITY_PALETTE` in `palette.ts`, 16 pastellige Data-Farben)
  * **Semantische Zustände:** `ok` (Grün), `warn` (Bernstein), `danger` (Rosé/Karminrot), `contest` (Signal-Orange für Widersprüche/blockierte Ableitungen), `violet` (Regeln/Info)
  * **Einzige bewusste Chrome-Ausnahme:** `--u-unread` (`#4d8dff` Dark / `#2563eb` Light) für den Punkt ungelesener Benachrichtigungen – bewusst gewählt, weil `ok`/`warn`/`danger` ein Werturteil implizieren, „ungelesen“ aber rein zeitlich ist.

### 1.2 Strenge Reduktion auf definierte Skalen („Keine beliebigen Zwischenwerte“)
* **Fünf Schriftgrößen** (`fine`, `small`, `body`, `title`, `display`), **sechs Spacing-Stufen** (`1, 2, 3, 4, 6, 8` = `4..32 px`, alles `>= 12` nur für Layout-Clearance), **vier Rollen-Radien** (`cell`, `control`, `overlay`, `panel`), **zwei Texthelligkeiten** (`ink` für Inhalt, `ink-2` für Aussagen über den Inhalt — eine dritte Graustufe wurde explizit abgeschafft, weil Position und Schriftgröße bereits Hierarchie stiften), **zwei Transitions-Dauern** (`120 ms` rein, `260 ms` raus).
* **Erzwungene Einhaltung:** Die Regeln sind nicht nur dokumentiert, sondern als **harter CI-Blocker (`scripts/style-guard.mjs`)** in `pnpm build` integriert.

### 1.3 „A panel is a slot for content“ (Anti-Box-Inflation)
* **Keine Karten-Wüste:** Eine Liste von Einträgen ist **ein** Panel mit Zeilen (`Row` / `Table`), niemals eine Batterie von sieben identischen Einzel-Karten. Wenn jede Zeile eine eigene umrandete Karte wäre, müsste die Karte gleichzeitig Container und klickbares Element sein — der Slot bekäme einen Hover-Effekt, der nur der Zeile gehört.
* **Keine unnötigen Rahmen:** Formularfelder, Fließtext oder der einzige Hauptinhalt einer Seite erhalten **kein** umgebendes Panel; die Seite selbst ist bereits ihr Container.
* **Eindeutige Rahmen-Semantik:** Ein Panel verdient seinen Rahmen nur in zwei Fällen:
  1. als **homogener Slot** für gleichartige Datensätze (Tabelle/Liste), oder
  2. als **Wirkungsbereich einer Aktion** (`SettingsCard`: der Rahmen definiert exakt, welche Felder der zugehörige *Save*-Button absendet).
* **Lese- vs. Bearbeitungs-Trennung auf dem Canvas:** Schwebende Dock-Panels (`glass-strong`) sind reine **Lese- und Inspektionsflächen**. Bearbeitungen (Erstellen, Editieren, Löschen, Verbinden) öffnen stets ein eigenes `FormDialog`, um halb editierte Felder von der kanonischen Faktenansicht zu trennen.

### 1.4 Glas als funktionale Opazitäts-Steuerung (nicht als Dekoration)
* Utopia unterscheidet zwischen **peripherem Glas** (`.glass` mit `blur(14px)`) und **gelesenem Canvas-Chrome** (`.glass-strong` mit `blur(20px)`, `0.86` Opazität).
* **Zwei entscheidende Erkenntnisse aus Utopias Kommentaren (`styles.css`):**
  1. **Entsättigung (`saturate(0.3)`):** Bunte Graph-Knoten hinter einer halbtransparenten Fläche färben neutrales Glas blau/violett ein. Durch `saturate(0.3)` bleibt das Chrome farblos neutral, während Konturen als räumlicher Kontext durchscheinen.
  2. **Zustandswechsel beim Lesen:** „*Milchglas ist für Dinge im Augenwinkel*“ — sobald der Mauszeiger auf ein Dock-Panel, die Top-Bar oder den Temporal-Scrubber fährt (`:hover` oder aktiver Betrieb `.u-solid`), wird die Fläche in `120 ms` nahezu deckend (`0.94–0.97`), weil die darunterliegenden Graph-Kanten sonst beim Lesen stören. Umgekehrt erhalten **Modale Bestätigungsdialoge (`.u-modal-panel`)** und **Popovers (`.u-pop`)** von vornherein fast deckende Hintergründe (`0.97–0.98`), damit bei irreversiblen Entscheidungen kein Hintergrundtext durchscheint.

### 1.5 Symmetrische Dark- & Paper-Light-Logik
* Standard-Theme ist **Dark** (`#0a0a0a`), ergänzt durch ein für 8-Stunden-Tagesarbeit optimiertes **Paper-Light** (`#fafafa`).
* Statt Dark-Werte naiv zu invertieren, gilt die Regel: **Erhabenes ist heller** (`--u-raise`: im Dark-Mode `+2.5 %` Weiß; im Light-Mode reines `#ffffff` auf `#fafafa`-Grund), **Vertieftes/Gedrücktes ist auf der Tinten-Seite** (`--u-surface-*`, `--u-well`). Chrom-Rahmen (Topbar, Nav) teilen stets die Grundfarbe (`#0a0a0a` bzw. `#fafafa`), nur echte Floating-Panels/Cards werden im Light-Mode reinweiß.

---

## 2. Eignung für Wissenschaftler & Forschende

Aus Sicht wissenschaftlicher Wissensarbeit (Literaturauswertung, Hypothesenprüfung, Theorie- und Ontologie-Konstruktion) adressiert Utopia die zentralen Schwachstellen klassischer Graph-UIs:

### 2.1 Vollständige epistemische Provenienz ohne Kontextverlust
* **Inline-Zitationen mit Lazy-Preview (`CiteChip` / `PreviewCard` in `ui/citation.tsx` & `Chat.tsx`):** Klick auf `[n]` öffnet zunächst ein schwebendes Popover mit dem exakt hervorgehobenen Originalzitat (`QuotedText` mit `.u-mark`), Dokumenttitel und Abschnitt — erst ein bewusster Klick oben rechts führt in den Volltext-Viewer (`/doc/...`). Forschende verlieren nicht ihre Position in der Argumentation, können aber jede Behauptung sofort am Primärbeleg verifizieren.
* **Side-by-Side Chunk-Viewer (`DocViewer.tsx`):** Verknüpfte Chunks und extrahierte Fakten lassen sich im Dokumentkontext anspringen; der Ziel-Chunk markiert sich via `.u-flash` (kurzer heller Impuls, der langsam in `700 ms` auf den Haltewert abklingt).

### 2.2 Bitemporale Modellierung (`World Time` vs. `Record Time`)
* Wissenschaftliche Korpora ändern sich doppelt: reale Sachverhalte gelten nur in Zeitintervallen (`valid_from` / `valid_to`), während das Wissen des Systems über sie zu bestimmten Zeitpunkten erfasst, korrigiert oder widerrufen wird (`recorded_at`).
* **Temporal Scrubber (`Graph.tsx`):** Eine kompakte, schwebende Zeit-Insel filtert den gesamten Graphen interaktiv entlang der Weltzeit — inklusive visuellem Histogramm (vergangen / aktiv / zukünftig) und Play-Modus.
* **Bitemporale Historie (`EntityHistory.tsx`):** Stellt chronologisch dar, *wann etwas in der Welt galt* vs. *wann das System davon erfuhr bzw. es überschrieb* (inkl. strikter Trennung von ISO-Kalenderdaten ohne Zeitzonenverschiebung und lokalen Zeitstempeln via `localDate`/`localDateTime`).

### 2.3 Explizite Trennung von Behauptung, Ableitung und Konflikt
* **Visuelle Hierarchie auf dem Graph:**
  * **Behauptete/extrahierte Kanten:** neutrales Grau (`EDGE`), ruhiger Grundton.
  * **Abgeleitete Kanten (`derived`):** warmes Gold (`EDGE_DERIVED`), treten zeitverzögert nach dem initialen Graph-Aufbau ein (`DERIVE_SETTLE_MS`), atmen sanft (gedrosselt auf `30 fps`, abgeschaltet ab `> DERIVED_ANIMATE_MAX`) und führen im Detail-Panel vollständige **Proof-Trees** (`ProofStep`) mit.
  * **Umstrittene/blockierte Kanten (`contested` / `blocked`):** Signal-Orange (`EDGE_CONTEST`) und **unabhängig vom Farbsehen** ein vorangestelltes `⚠ ` im Label, plus eigene Gruppe „Blocked derivations“ in `contest`-Farbe.
* **Inverse-Relation-Faltung (`layOutParallelEdges`):** Da `A works_at B` und das abgeleitete `B employs A` dieselbe Aussage in zwei Richtungen darstellen, faltet Utopia die inverse Ableitung in die Ursprungskante (`alsoLabels` beim Hover) statt zwei redundante Bögen zu zeichnen — das verhindert visuelle Aufblähung bei gleichzeitigem Erhalt der vollständigen Logik.

### 2.4 Entscheidungszentrierte Human-in-the-Loop-Kuration (`Review.tsx` & `ReviewOverview.tsx`)
* **Einheitliche Entscheidungs-Geometrie (`CARD_ACTIONS`):** `Review.tsx` strukturiert 12 spezialisierte Queues (`pending`, `duplicates`, `conflicts`, `unconfirmed`, `lowconf`, `mappings`, `violations`, `defects`, `alignment`, `errata`, `merges`, `agent`) plus die Startübersicht `ReviewOverview.tsx` (Wartezeiten, 14-Tage-Durchsatz, Auto-vs.-Human-Bilanz, KB-Gesundheit). Unabhängig vom Queue-Typ stehen Begründung und Agenten-Vorschlag **über** der Evidenz, und die Aktionsbuttons sitzen immer **linksbündig am unteren Rand** (`flex-wrap`), wobei die destruktive Aktion („Reject“) stets **ganz rechts** steht. Ein Wissenschaftler, der 50 Prüffälle am Stück bearbeitet, bewegt die Maus vertikal entlang derselben Achse und löst nichts versehentlich aus.

### 2.5 TBox- vs. ABox-Trennung & skalierende Ontologie-Projektion
* **Modale Klarheit:** Instanzgraph (`/graph`, ABox) und Ontologie-Schemagraph (`/ontology`, TBox) nutzen exakt dieselbe Rendering-Maschine (`graphCanvas.ts` + `graphVisuals.ts`), trennen aber Kanten-Semantik (`subClassOf` als feine gerichtete Pfeile, `relation` als dickere Bögen mit `BUNDLE_ABOVE = 3`-Bündelung ab 4 parallelen Relationen, `disjoint` als ungerichtete `danger`-Linien, `rule` in `violet`).
* **Anti-Hairball-Scoping (`schemaScope`):** Bei großen Ontologien (z. B. `schema.org` mit > 900 Klassen) rendert die Standardansicht nicht blind alle Knoten (ab `FULL_VIEW_MAX_CLASSES = 60`), sondern die top genutzten Klassen (`SCHEMA_BUDGETS`: 30/60/120/240) plus ihre vollständige Vererbungskette nach oben, während ungescopte Relationen explizit als `unscoped` ausgewiesen werden.

---

## 3. UI/UX-, Motion- & Engineering-Analyse

### 3.1 Kognitive Ergonomie der Motion-Grammatik
* **Asymmetrische Zeitkurven statt Einheits-Easing:**
  * *Eintritt / Einrasten:* `180 ms` mit `cubic-bezier(0.16, 1, 0.3, 1)` (schneller Antritt, weiches Abbremsen — „kommt an und bleibt liegen“).
  * *Austritt / Wegklappen:* `150 ms` mit `cubic-bezier(0.4, 0, 1, 1)` (beschleunigt weg — „räumt Platz ohne zu kleben“).
  * *Hover vs. Leave:* CSS-Regel setzt `--u-base` (`260 ms`) auf den Basiszustand (verhindert Flackern beim versehentlichen Überstreifen) und überschreibt auf `:hover` mit `--u-fast` (`120 ms`, fühlt sich sofort reaktiv an).
* **Synchronisierte Kanal-Animationen:** Beim Einklappen von Seitenleisten-Sektionen (`.u-rail-fold`) animiert Utopia `flex-grow` (statt `height`, da `flex-1`-Container keine statische Höhe haben), `opacity` und `transform: translateY(-6px)` exakt über dieselbe Kurve und Dauer und deaktiviert `pointer-events`, damit unsichtbare Listen nicht versehentlich klickbar bleiben.
* **Blur-Opacity-Synchronisation (Chromium-Fix):** Da Chromium `backdrop-filter: blur(...)` unabhängig von der animierten `opacity` voll berechnet, blitzen dunkle Glaspanels auf hellem Hintergrund beim Einblenden kurz weiß auf. Utopia löst dies systematisch, indem jeder Panel-Keyframe im `0%`-/`100%`-Transparentzustand explizit `backdrop-filter: blur(0px) saturate(1)` setzt (gleiche Filter-Funktionsliste wie im Endzustand, damit CSS interpolieren kann!).
* **Bedeutungstragende Mikro-Animationen:**
  * `.u-thinking`: Ein Lichtband wandert **von links nach rechts** (in Schreibrichtung) über den Text selbst (`background-clip: text`) statt eines generischen Spinners neben dem Text.
  * `.u-sweep`: Nach Abschluss eines Temporal-Scrubber-Durchlaufs fährt einmalig ein Lichtschimmer von links nach rechts über die Zeitleiste, um das „Ende erreicht -> zurück auf Gesamtzeitraum“ visuell zu bestätigen.
  * **Skelett-Treue:** `SkeletonRows` und `SkeletonTableRows` nutzen exakt dieselben `Row`- bzw. `Tr`/`Td`/`.u-skel-line`-Wrapper wie echte Daten, damit beim Nachladen **kein einziges Pixel** springt. `Spinner` ist strikt für Flächen mit unbekannter Geometrie reserviert (z. B. leerer Kraftgraph).

### 3.2 Canvas-Interaktionsmodell
* **Bidirektionales Panel-Canvas-Pinning:** Hover über ein Prädikat im rechten Panel hebt exakt diese Kante auf der Leinwand hervor; Hover über das Ziel-Objekt aktiviert den Canvas-Hover-Zustand des Knotens; Klick auf eine Fakt-Zeile pinnt die Kante und fährt die Kamera auf `ratio: Math.min(0.6, Math.max(0.12, span * 1.3))`, sodass beide Enden inklusive Kantenlabel sichtbar werden.
* **Labels als ruhige Schilder statt greller Status-Badges:** Knotenlabels im Canvas (`drawNodeLabel`) sind abgerundete Mini-Schilder (`11px`, `4px` Radius). Im Ruhezustand dunkel/neutral ohne Schatten; beim Hover leicht aufgehellt mit `shadowBlur: 12`; bei Selektion **invertiert** (heller Grund, dunkle Schrift, Schriftgewicht `500 -> 600`), während die Knoten-Geometrie selbst nur um `×1.02` wächst, um die Nachbarschaft nicht zu verdecken.

---

## 4. Backend-to-UI-Invarianten & Architektur-Aspekte

### 4.1 Byte-identische deterministische Farbzuordnung (Rust ↔ TypeScript)
* Utopia erzwingt die Invariante, dass ein Entitätstyp unabhängig davon, ob er vom Backend beim Import/Resolution oder im Frontend bei Neuanlage angelegt wird, **exakt dieselbe Farbe** erhält.
* Sowohl `crates/utopia-store/src/palette.rs` als auch `web/src/palette.ts` implementieren identisches **64-Bit-FNV-1a + Avalanche-Mixing** (in JS zwingend über `BigInt`, da JS-Bitoperationen 32-bittig abschneiden würden) über die identischen 16 Hex-Werte von `ENTITY_PALETTE`.

### 4.2 Explizite Governance-, SSE- & Caching-Architektur
* **Workspace-Kollaps im Chrome:** Obwohl Multi-Tenancy/Workspaces technisch im Backend-Routing existieren, verbirgt die UI das Konzept konsequent unter einer flachen Knowledge-Base-Umschaltung (`KbSwitcher` ohne Breadcrumb-Slash direkt neben dem Wordmark; URL-Container `/kb/$kbId/*` statt `?kb=`), weil Forschende in *Wissensbasen* denken, nicht in *Mandanten*.
* **Reasoner-Integration als First-Class-Contract:** Abgeleitete Fakten (`derived`), regelbasierte Kanten (`rule`), blockierte Ableitungen (`BlockedDerivation`), Konflikt-Status (`contested`) und Beweisschritte (`ProofStep`) sind keine nachträglichen UI-Heuristiken, sondern direkte API-Verträge aus `utopia-reason` und `utopia-store`.
* **Single-Stream-SSE-Multiplexing & Tab-Visibility-Release (`eventStream.ts`, `useKbEvents.ts`, `useAlertEvents.ts`, `events_routes.rs`):**
  * **HTTP/1.1-Verbindungsbudget:** Da Browser pro Origin meist maximal 6 gleichzeitige HTTP/1.1-Verbindungen zulassen, öffnet eine geöffnete Knowledge Base genau **einen** SSE-Kanal (`/api/v1/kbs/{id}/events`), über den auch globale Alarme als payload-freie `event: alert`-Signale geschleust werden (`useAlertEvents` läuft nur auf KB-losen Seiten wie `/account` oder `/admin`). So bleibt bei parallelen Tabs und aktivem Chat-Streaming Platz für `POST .../stop`.
  * **Visibility-Release (`HIDDEN_RELEASE_MS = 30_000`):** Versteckte Browser-Tabs schließen den `EventSource` nach 30 s und triggern bei Rückkehr (`visibilitychange`) über `onRecover` ein gezieltes Catch-up-Invalidate; ebenso beendet der Server eine verzögerte Broadcast-Subscription bei `RecvError::Lagged`, damit `EventSource` sauber neu verbindet.
  * **Koaleszierende Invalidierung:** `createInvalidationCoalesce` in `useKbEvents.ts` bündelt Event-Bursts (z. B. beim Batch-Ingest) über `SETTLE_MS = 300 ms` und drosselt teure Graph-Overview-Refetches auf `OVERVIEW_SETTLE_MS = 3000 ms`.
* **3-stufige TanStack-Query-`staleTime`-Policy (`queryDefaults.ts`):**
  1. `SESSION_KEYS` (`["me"]`, `["health"]`, `["workspaces"]`, `["kbs"]`, `["oidc-status"]`, `["google-drive-status"]`, `["ontology-packs"]`, `["scenario-packs"]`) $\to$ `Infinity` (ändern sich nur durch explizite Mutationen).
  2. `STREAM_KEYS` (`["sources"]`, `["documents"]`, `["alerts-unread"]`, `["alerts"]`, `["kb-readiness"]`, `["review-counts"]`, `["review-summary"]`, `["review"]`, `["ontology"]`) $\to$ `30_000 ms` (Live-Updates kommen primär über SSE-Invalidierung).
  3. Alle übrigen Queries $\to$ `DEFAULT_STALE_MS = 15_000 ms` (`retry: false`, `refetchOnWindowFocus: false` in `main.tsx`).

### 4.3 API-, Fehler- & Asset-Serving-Verträge (`api.ts`, `crates/utopia-server/src/api/mod.rs`)
* **Sprachunabhängige Fehlercodes (`refusalMessage` in `api.ts`):** Der Server liefert immer englische Fehlermeldungen plus einen stabilen maschinenlesbaren `code` (z. B. `no_chat_model`, `unknown_queue`). Der Client übersetzt einheitlich über `S.err[code]` — **gemeinsam** für REST-Responses und SSE-Chat-Fehler.
* **Strikte API-vs.-SPA-Trennung (`mod.rs`):**
  * Unbekannte Pfade unter `/api/v1/*` und `/api/*` erhalten explizit JSON-`404` (`ApiErr(AppError::NotFound)`), niemals den SPA-History-Fallback `index.html` (verhindert `Unexpected token '<'` in Clients und MCP-Integrationen).
  * `/assets/*` (Hash-Dateien) hat **keinen** SPA-Fallback und setzt `Cache-Control: public, max-age=31536000, immutable` ausschließlich bei `res.status().is_success()` (404 bekommt `no-cache`, verhindert Upgrade-White-Screens nach Deployments, #616); `index.html` liefert immer `no-cache`.
  * `client_ctx::capture` (Task-Local-Middleware) speichert Request-Herkunft für durchgängige Audit-Attribution.

### 4.4 Architektur-Lehren & Übertragbarkeit auf `episteme-studio`
* **Hohe Passgenauigkeit für Episteme:**
  * Utopias Trennung von achromatischem Chrome und semantisch/daten-codiertem Canvas lässt sich direkt auf Epistemes L1-L3-Schichten (L1 Provenienz-Spans, L2 Entity-Relation-Graph, L3 Defeasible-Argument-Hypergraph / D-QBAF-Evaluation) übertragen.
  * Das **Component-Shell-Muster (`ui/index.tsx` über `shadcn/ui`)** verhindert Lock-in an UI-Presets und hält Seiten-Code sauber.
  * Ein automatischer AST/Regex-Guard analog zu `style-guard.mjs` passt exakt zur Kultur der bestehenden Episteme-Architekturtests (`tests/architecture/`).
  * Das `CiteChip` + `PreviewCard` + `DocViewer` (`.u-flash`)-Muster ist unmittelbar geeignet für Epistemes L1-Span-Provenienz-Navigation.
* **Notwendige Anpassungen für Episteme:**
  * Episteme ist **Run- & Pipeline-orientiert** (8 Phasen, Checkpoints, Fingerprints, Conformal Cascades, `episteme-eval`-Alignments), während Utopia primär eine **laufend kuratierte Knowledge Base** darstellt.
  * Episteme verbietet statische Schema-Snapshots im Frontend (`test_schema_single_source_of_truth.py`): Alle Schema-Enums (`ScopeType`, `EpistemicStatus`, `IntensionalMode`, `StructuralRelationType`) und `SchemaConfig` müssen zur Laufzeit aus `episteme-contracts` bezogen werden, während Utopias `palette.ts`-Dual-Sync ein hilfreiches Gegenbeispiel für deterministische Client-Server-Konventionen liefert.

---

## 5. Vollständiger Tech-Stack (Frontend, Graph-Engine & Backend)

Utopia ist als schlanker, self-contained Full-Stack aufgebaut: Ein **React-19-/TypeScript-/WebGL-Frontend** kommuniziert via REST & Server-Sent Events (SSE) direkt mit einem **9-Crate-Rust-Backend** (`axum` + PostgreSQL/`pgvector` + eingebettetes `tantivy`).

### 5.1 Frontend & UI-Stack (`web/`)

| Schicht | Technologie / Bibliothek | Zweck & Besonderheiten |
|---|---|---|
| **Runtime & Build** | React `19.3`, TypeScript `5.7` (`strict`), Vite `6.4`, `pnpm 10.2` | SPA mit Dev-Proxy `/api -> 127.0.0.1:1516`; Produktion statisch ausgeliefert über `UTOPIA_WEB_DIST` |
| **Styling & Design System** | Tailwind CSS `4.0` (`@tailwindcss/vite`, `@tailwindcss/typography`), `tw-animate-css` | CSS-First via `@theme` / `@utility` in `styles.css`; keine `tailwind.config.js` |
| **UI-Komponenten** | `shadcn/ui` (**Radix base / Nova preset**), `radix-ui` `1.6.7`, `cmdk` `1.1`, `class-variance-authority`, `lucide-react` `1.34` | Unveränderter Supply-Layer in `src/components/ui/`, gekapselt hinter eigener semantischer Schale (`src/ui/*`) |
| **Routing & Data Fetching** | `@tanstack/react-router` `1.95`, `@tanstack/react-query` `5.62` | Typsicheres Routing, Query-Caching; Live-Invalidierung über SSE statt Polling |
| **Streaming & Chat** | `eventsource-parser` `3.1`, `react-markdown` `10.1`, `remark-gfm`, `rehype-highlight`, `remend` `1.3` | SSE-Parsing für KB-/Alert-/Chat-Streams; `remend` repariert unvollständiges Markdown während des Token-Streamings |
| **Schriften** | `@fontsource-variable/geist` + Google Fonts (`Geist`, `Inter`, `Manrope`, Fallback `Noto Sans SC`) | Variable UI-Font + geometrische Marken-Wordmark |
| **Qualitätssicherung** | `vitest 5.0` (`environment: "node"`), `scripts/style-guard.mjs` | Reine Logik-Tests ohne DOM; CI-Guard erzwingt alle UI-Regeln vor `tsc` & `vite build` |

### 5.2 Graph-Darstellung, Layout & 2D/WebGL-Rendering

| Baustein | Technologie | Konkreter Einsatz in Utopia |
|---|---|---|
| **Graph-Datenstruktur** | `graphology` `0.26` (`{ multi: true }`) | Client-seitiges Multi-Graph-Modell für `/graph` (ABox) und `/ontology` (TBox); unterstützt parallele Kanten und Selbstschleifen |
| **Graph-Rendering (GPU)** | **`Sigma.js v3` (`sigma ^3.0.3`)** | WebGL-Renderer für tausende Knoten/Kanten bei 60 fps inkl. WebGL-Picking-Puffer für Kanten-Hit-Testing (`enableEdgeEvents: true`) |
| **Kanten- & Knoten-Programme** | `@sigma/edge-curve 3.1`, `@sigma/node-border 3.0`, `@sigma/node-square 3.0`, **`NodeSquareShellProgram` (Custom GLSL)** | Geradlinige Kanten (`EdgeRectangleProgram`/`EdgeLineProgram`), Pfeile (`EdgeArrowProgram`/`EdgeCurvedArrowProgram`), Kurven (`EdgeCurveProgram`), 4-Schichten-Kreis (`createNodeBorderProgram`) + eigener Chebyshev-GLSL-Shader für 4-Schichten-Quadrate; `withTopLayer` für Batch-Z-Ordering |
| **Graph-Layouts** | `graphology-layout` (`circular`, `circlepack`), **`graphology-layout-forceatlas2`** (`0.10.1`, inkl. **`FA2Layout` Web-Worker**) | Initiales `circular` + synchrones `forceAtlas2` (60 Iterationen) + `2.5s` Live-Web-Worker mit `outputReducer` für verzögerungsfreies Knoten-Dragging |
| **2D-Canvas-Overlays** | Natives HTML5 `<canvas>` (0 Abhängigkeiten) | 1. **Karten-Schilder & Weltgitter** (`drawNodeLabel`, `drawHoverCard`, `drawWorldGrid` synchronisiert über `sigma.graphToViewport`)<br>2. **`LoginScene`** (eigener 3D-Perspektiv-Megastruktur-Renderer mit `Float32Array` & Helligkeits-Buckets) |

**Warum Sigma.js v3 + Graphology statt D3-SVG / React Flow / Cytoscape?**
* **SVG-Renderer (D3, React Flow)** brechen oberhalb weniger hundert Kanten im DOM ein und machen Glas-Überlagerungen (`backdrop-filter` über hunderten SVG-Knoten) extrem teuer.
* **Sigma.js v3** rendert Knoten und Kanten über **WebGL-Instancing/Batches**, erlaubt eigene GLSL-Fragment-Shader (`NodeSquareShellProgram`) für die 4-Schichten-Knotenanatomie und delegiert nur die selektiven Label-Schilder und das Weltgitter an leichte 2D-Canvas-Layer.

### 5.3 Backend, Storage, Search & Reasoning (`crates/*`)

| Schicht | Technologie / Crate | Rolle im System |
|---|---|---|
| **Web-Server & API** | Rust (Edition 2021), `axum 0.8` (Multipart), `tokio 1`, `tower-http 0.6`, `async-stream` | HTTP-API, Static-Asset-Serving (`web-dist`), SSE-Streams (`/events`), JWT/Cookie-Auth |
| **Primär-Datenbank & Vektoren** | **PostgreSQL 16 + `pgvector`** (`sqlx 0.8`, `pgvector 0.4`) | Relationale Graph-/Fakten-/Ledger-Tabellen + Vektor-Embeddings; `sqlx` mit `mysql` + `bigdecimal` zusätzlich nur für externe Ask-Data-Mappings (MySQL/TiDB/OceanBase/Doris/StarRocks) |
| **Volltext-Suche** | **`tantivy 0.26` + `tantivy-jieba 0.20`** | Eingebetteter BM25-Volltextindex auf Dateisystem (`./data/index`) inkl. CJK-Segmentierung (kein externer Elasticsearch-/OpenSearch-Dienst nötig) |
| **Reasoning & Ontologie** | `utopia-reason` (eigenes Rust-Crate mit `uuid`, `chrono`, `serde_json`), `oxttl`/`oxrdfxml`/`oxrdf`/`oxrdfio` (Oxigraph-Parser) | Bewusst **kein** schwerer OWL-Reasoner (`horned-owl`): Oxigraph wird ausschließlich zum RDF/Turtle/RDF-XML-Parsing genutzt; Inferenz, Konflikte und Proof-Trees laufen deterministisch im eigenen schlanken Reasoner |
| **Ingestion & Chunking** | `text-splitter 0.32` + `tiktoken-rs 0.12` (`cl100k`), `pdf-extract`, `calamine` (Excel), `dom_smoothie`/`dom_query`/`htmd`, `pulldown-cmark`, `feed-rs`, `csv`, `quick-xml`, `zip`, `chardetng`/`encoding_rs` | Token-budgetiertes Chunking nach UAX #29, PDF-/Office-/HTML-/RSS-/XML-Extraktion |
| **Sicherheit & Krypto** | `argon2 0.5`, `aes-gcm 0.10` (AES-256-GCM), `jsonwebtoken 10`, `subtle` | Passwort-Hashing, At-Rest-Verschlüsselung von LLM-/Datenbank-Credentials, JWT, Constant-Time-Key-Checks |
| **Workspace-Crates (`crates/*`)** | 9 Crates: `utopia-core`, `utopia-store`, `utopia-ingest`, `utopia-extract`, `utopia-llm`, `utopia-reason`, `utopia-search`, `utopia-server`, `utopia-cli` | Klare Modul-Trennung zwischen Domänenmodellen, PG/Ledger-Store, Ingestion, LLM-Extraktion, Reasoner, Tantivy-Suche, Axum-API und CLI |
| **Deployment** | Docker Compose (`pgvector/pgvector:pg16` + App-Container) | Ein Datenbank-Container + ein schlankes Rust-Binary mit lokalem `./data` (Uploads + Tantivy-Index) |

---

## 6. Referenzierte Schlüsseldateien (`@utopia`)

| Bereich | Schlüsseldatei(en) | Inhalt / Bedeutung |
|---|---|---|
| **Design-Manifest & Guard** | `web/DESIGN.md`, `web/scripts/style-guard.mjs` | „Six rules“-Spezifikation und Build-Time-CI-Blocker (`pnpm build`) |
| **CSS- & Theme-Basis** | `web/src/styles.css`, `web/src/typeset.css`, `web/src/theme.ts`, `web/src/palette.ts` | Tokens (`--u-*`), Glas-Flächen, Motion-Keyframes, deterministische 64-Bit-FNV-1a-Palette |
| **App-Einstieg & Caching** | `web/src/main.tsx`, `web/src/router.tsx`, `web/src/queryDefaults.ts`, `web/src/kb.tsx` | Query-Client + 3-Tier-`staleTime`, Typsicheres Routing, `localStorage`-KB-Resolver |
| **SSE & API-Vertrag** | `web/src/eventStream.ts`, `web/src/useKbEvents.ts`, `web/src/useAlertEvents.ts`, `web/src/api.ts` | Visibility-Release (`30 s`), Coalescing (`300 ms`/`3000 ms`), Fehlercode-Mapping, vollständige TS-API-Verträge |
| **Chrome & Shell** | `web/src/pages/Shell.tsx`, `web/src/pages/KbScope.tsx`, `web/src/pages/AccountShell.tsx`, `web/src/pages/KbSwitcher.tsx`, `web/src/pages/HeaderActions.tsx`, `web/src/pages/AlertBell.tsx` | 48px+40px Chrome, KB-Scope-Guard, getrennte Konto-/Admin-Shell |
| **Backend-API & SSE** | `crates/utopia-server/src/api/mod.rs`, `crates/utopia-server/src/api/events_routes.rs`, `crates/utopia-store/src/palette.rs` | Axum-Routing, SPA/Assets-Cache-Header, KB+Alert-SSE-Relay, Rust-seitige FNV-1a-Palette |
| **Design-Dokumentation** | `docs/design/README.md`, `docs/design/interface.md`, `docs/design/ontology.md`, `docs/design/governance.md`, `docs/design/time.md`, `docs/design/chat-and-mcp.md`, `docs/pipeline.md` | Kanonische Systemdesign-Dokumente hinter UI, Ontologie, Governance, Bitemporalität und Pipeline |
