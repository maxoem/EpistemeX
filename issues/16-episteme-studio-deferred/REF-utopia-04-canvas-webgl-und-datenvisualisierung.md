# Utopia-Referenzanalyse (4/4): Canvas, WebGL-Shader, Sigma.js & Datenvisualisierung

Dieses Dokument beschreibt 1:1 alle **WebGL-Shader, 2D-Canvas-Algorithmen, Farb-Mathematik, Sigma.js-Konfigurationen, Zustandstabellen, Layout-Parameter, Temporal-Scrubber-Mechaniken und die Login-Megastruktur** aus `graphVisuals.ts`, `graphCanvas.ts`, `squareShellProgram.ts`, `Graph.tsx`, `OntologySchemaGraph.tsx` und `LoginScene.tsx`.

---

## 1. Gemeinsame Sigma.js-v3-Maschine (`graphCanvas.ts`)

Beide Graph-Ansichten (`/graph` und `/ontology`) teilen sich exakt dieselben Konstruktions-Optionen (`sigmaOptions`), Node-Programs und Node-Reducer-Zustände:

### 1.1 `sigmaOptions` (exakte Parameter)
```ts
{
  zIndex: true,                         // zwingend nötig, damit zIndex (0,2,3,4,5) wirkt
  allowInvalidContainer: true,
  defaultNodeType: "shell",
  nodeProgramClasses: NODE_PROGRAMS,    // "shell" (Kreis) & "square" (Quadrat)
  edgeProgramClasses: o.edgeProgramClasses,
  defaultEdgeType: o.defaultEdgeType,
  enableEdgeEvents: true,
  renderEdgeLabels: o.renderEdgeLabels ?? false,
  minEdgeThickness: o.minEdgeThickness, // im OntologySchemaGraph explizit: 2
  labelFont: '"Geist", "Inter", "Noto Sans SC", sans-serif',
  labelSize: 11,                        // CANVAS_LABEL_SIZE
  labelColor: { color: CANVAS_TEXT },
  labelRenderedSizeThreshold: 5,        // erst ab >= 5px Bildschirmradius Label prüfen
  labelDensity: 0.8,                    // ~0.8 Labels pro 130x130px-Zelle im Überblick
  labelGridCellSize: 130,
  minCameraRatio: o.minCameraRatio,
  maxCameraRatio: o.maxCameraRatio,
  edgeLabelSize: 11,
  edgeLabelColor: { color: CANVAS_TEXT_2 },
  edgeLabelFont: '"Geist", "Inter", "Noto Sans SC", sans-serif',
  defaultDrawNodeLabel: drawNodeLabel,
  defaultDrawNodeHover: drawHoverCard,
}
```

### 1.2 Cross-Program Z-Fighting Fix (`withTopLayer` & `drawLast`)
* **Problem:** Sigma sortiert `zIndex` nur **innerhalb desselben Edge-WebGL-Programs**. Zwischen `EdgeRectangleProgram` und `EdgeCurveProgram` bestimmt die Reihenfolge der Schlüssel in `edgeProgramClasses` die Zeichenreihenfolge — hervorgehobene Kanten eines Programs werden sonst von abgedunkelten Kanten eines später registrierten Programs zerschnitten.
* **Lösung (`withTopLayer`):** Jedes Edge-Program wird zweimal registriert (`"line"`, `"curved"` und dahinter `"lineTop"`, `"curvedTop"`). Hervorgehobene Kanten setzen im `edgeReducer` `res.type = drawLast(res.type)` und werden garantiert als letzter Batch über alles andere gezeichnet.

### 1.3 Kamera-Transformation, In-Place-Sync & Drag-Physik (`graphCanvas.ts`)
* **`focusNode` (Graph- vs. Framed-Koordinaten):** Sigmas Kamera arbeitet auf `[0, 1]`-normalisierten „Framed“-Koordinaten, nicht auf Graph-Koordinaten. `focusNode` nutzt `sigma.viewportToFramedGraph(sigma.graphToViewport(nodePosition(...)))`, um beide Transformationen exakt gegeneinander aufzuheben, und animiert in `300 ms` auf `Math.min(camera.ratio, maxRatio)`.
* **`syncGraph` (In-Place-Diffing statt Sigma-Neustart):** Da Sigma fest an seine initiale `graphology`-Instanz gebunden ist, aktualisiert `syncGraph` Knoten und Kanten direkt auf dem Live-Graphen (`dropNode`, `replaceNodeAttributes`, `addNode`, `dropEdge`, `replaceEdgeAttributes`, `addEdgeWithKey`). GPU-Puffer, Kamera und Selektion bleiben erhalten (z. B. beim Nachladen einer nicht im `schemaScope` sichtbaren Klasse via `bringIntoView`).
* **`attachDrag` (Schwellwert + Bounding-Box-Freeze):** Ein Pointer-Down wird erst ab einer Mindestverschiebung zur Drag-Geste hochgestuft (verhindert Konflikte mit Klick-Selektion). Während des Ziehens friert `attachDrag` die Bounding-Box (`setCustomBBox`) ein, damit die Kamera beim Ziehen an den Rand nicht ruckartig herauszoomt; erst beim Loslassen wird die BBox wieder freigegeben. Seitenspezifische Nebeneffekte laufen über Callbacks (`/graph` weckt den `FA2Layout`-Worker, `/ontology` aktualisiert seinen Koordinaten-Cache).

---

## 2. 4-Schichten-Knotenanatomie & WebGL-Shader

Jeder Knoten besteht von außen nach innen aus exakt vier konzentrischen Schichten mit denselben Anteilen für Kreise und Quadrate:
1. **Status-Ring (`ringColor`):** `0.10` (10 %)
2. **Stahlgrau-Kontur (`borderColor`):** `0.07` (7 %)
3. **Dunkle/Helle Schale (`shellColor`):** `0.30` (30 %)
4. **Leicht getönter Kern (`color`):** Rest (`fill: true`, ~53 %)

### 2.1 Kreisknoten (`NODE_TYPE_SHELL = "shell"`)
Über `@sigma/node-border` (`createNodeBorderProgram`):
```ts
createNodeBorderProgram({
  borders: [
    { size: { value: 0.1 }, color: { attribute: "ringColor" } },
    { size: { value: 0.07 }, color: { attribute: "borderColor" } },
    { size: { value: 0.3 }, color: { attribute: "shellColor" } },
    { size: { fill: true }, color: { attribute: "color" } },
  ],
})
```

### 2.2 Quadratknoten (`NODE_TYPE_SQUARE = "square"` in `squareShellProgram.ts`)
Eigener GLSL-WebGL-Shader, geometrisch isomorph zu `@sigma/node-square` (6 Vertices / 2 Dreiecke mit Eckwinkeln `±45°`, `±135°`):
* **Flächen-Korrektur im Vertex-Shader:** Da ein Quadrat mit Halbseite `r` die Fläche `4r²` statt `πr²` besitzt und optisch schwerer wirkt als ein Kreis, skaliert der Shader die Größe um `0.9`:
  `float size = a_size * u_correctionRatio / u_sizeRatio * sqrt(8.0) * 0.9;`
  `v_radius = size / sqrt(2.0);`
* **Chebyshev-Metrik im Fragment-Shader:**
  `float dist = max(abs(v_diffVector.x), abs(v_diffVector.y));`
  Schichtradien: `r0 = v_radius`, `r1 = r0 - v_radius * 0.1`, `r2 = r1 - v_radius * 0.07`, `r3 = r2 - v_radius * 0.3`, mit `aaBorder = 2.0 * u_correctionRatio` für Anti-Aliasing zwischen allen vier Schichten (inkl. `bias = 255.0 / 254.0`).

### 2.3 Farbmisch-Rezept & Zustands-Tabelle
Basisfarben (`styles.css` -> `refreshPalette()`):
* **Dark:** `--u-node-shell: #121212`, `--u-node-core: #767676`, `--u-node-border: #909090`, `--u-node-muted: #151515`
* **Light:** `--u-node-shell: #ffffff`, `--u-node-core: #8a8a8a`, `--u-node-border: #6f6f6f`, `--u-node-muted: #ececec`

Rezept bei Erstellung eines Knotens mit Typfarbe `c`:
* `color` (Kern) = `mix(NODE_CORE_BASE, c, 0.50)` (`NODE_CORE_MIX = 0.5`)
* `shellColor` (Schale) = `mix(NODE_SHELL_BASE, c, 0.14)` (`NODE_TINT_MIX = 0.14`)
* `borderColor` (Kontur) = `mix(NODE_BORDER_BASE, c, 0.30)`
* `ringColor` (Statusring) = `rgba(0,0,0,0)`

**Zustandstabelle (`graphCanvas.ts`):**
* **`mutedNode` (bei Selektion alle Nicht-Nachbarn):**
  `size = base * 0.52` (`MUTE_SCALE`), `color = mix(MUTED_SHELL, NODE_CORE_BASE, 0.3)`, `shellColor = MUTED_SHELL`, `borderColor/ringColor = TRANSPARENT`, `label = ""`, `zIndex = 0`.
* **`softMutedNode` (bei Hover alle Nicht-Nachbarn, `HOVER_MUTE = 0.78`):**
  `size = base * (1 - (1 - 0.52) * 0.78)` (`≈ 0.6256 * base`), `color` & `shellColor` per `lerpColor(..., 0.78)` Richtung `mutedNode`, `border/ring = TRANSPARENT`, `label = ""`, `zIndex = 0` — verhindert nervöses Flackern beim Überfahren.
* **`hoveredNode`:**
  `size = Math.max(base * 1.08, 10.4)`, `ringColor = mix(typeColor, INK, 0.70)` (`RING_HOVER_MIX` — stark aufgehellt für sofortige Sichtbarkeit), `forceLabel = true`, `labelLift = true`, `hideBaseLabel = true` (`deferToHoverLayer`), `zIndex = 4`.
* **`selectedNode`:**
  `size = Math.max(base * 1.02, 9.2)`, `ringColor = mix(typeColor, INK, 0.35)` (`RING_SELECT_MIX` — bleibt dichter an der eigenen Typfarbe), `forceLabel = true`, `labelLift = true`, `labelInvert = true`, `labelBold = true`, `zIndex = 3`.
* **`neighborNode`:**
  `zIndex = 2`; auf `/graph` wird `scale = 0.76` übergeben (`Math.max(base * 0.76, 4)`), im `OntologySchemaGraph` bleibt `scale = 1`.

---

## 3. Canvas-Labels, Light-Mode-Blending & Weltgitter (`graphVisuals.ts`)

### 3.1 Label-Schilder (`drawNodeLabel` & `drawHoverCard`)
* **Doppelzeichnungs-Schutz:** Sigma zeichnet sowohl im `renderLabels`-Pass als auch im `renderHighlightedNodes`-Pass. Gehoverte Knoten setzen im Basis-Pass `hideBaseLabel = true`; `drawHoverCard` ruft `drawNodeLabel` mit `hideBaseLabel: false` auf, damit der `shadowBlur: 12` nicht doppelt gezeichnet wird.
* **Geometrie & Typografie:**
  * Font **vor** `measureText` setzen: `500 11px ...` (normal/hover) bzw. `600 11px ...` (`labelBold`, selected).
  * Padding: `padX = 8`, `padY = 3`, Höhe `h = 11 + 6 = 17px`, Eckenradius `4px` (`ctx.roundRect`).
  * Offset vom Knoten: `dx = max(data.size * 0.7, 12)`, `dy = max(data.size * 0.9, 10) + 11/2 + 3`.
  * **Viewport-Edge-Flipping:** Überragt `data.x + dx + w + padX` die Canvas-Breite `vw`, flippt das Label nach links (`data.x - dx - w`); überragt `data.y - dy - 5.5 < 0` den oberen Rand, flippt es nach unten (`data.y + dy`).
* **3 Schild-Zustände:**
  1. *Ruhe:* Füllung `--u-pill-bg` (`rgba(12,12,12,0.9)` Dark / `rgba(255,255,255,0.92)` Light), `1px` Kontur `--u-line-strong`, Text `--u-text`, kein Schatten.
  2. *Hover (`labelLift` ohne Invert):* Füllung `--u-pill-bg-hover` (`rgba(42,42,42,0.96)` Dark / `rgba(236,236,236,0.96)` Light), `1px` Kontur, `shadowBlur = 12` (`--u-shadow`, vor Stroke wieder auf `0`).
  3. *Selected (`labelInvert` + `labelLift` + `labelBold`):* Füllung `--u-pill-invert` (`#ededed` Dark / `#3f3f3f` Light — im Light-Mode bewusst nicht `#171717`, damit selektierte Labels nicht schwerer als das ganze Bild wirken!), **keine** Kontur, Textfarbe `--u-halo` (`rgba(10,10,10,0.92)` Dark / `rgba(250,250,250,0.92)` Light).

### 3.2 `flattenOnLight` & CSS-Minifier-Resilienz
* **Sigma-WebGL-Eigenheit:** Sigmas Kanten-Shader nutzt `blendFunc(ONE, ONE_MINUS_SRC_ALPHA)`, ohne RGB-Werte vorab mit Alpha zu multiplizieren. Im Light-Mode macht ein halbtransparenter Grauwert die Linien nicht dunkler, sondern **addiert Helligkeit und wäscht Kanten weiß aus**.
* **`flattenOnLight(color)`:** Im Light-Mode (`dataset.theme === "light"`) mischt `refreshPalette()` jede `rgba`/8-stellige-Hex-Kantenfarbe rechnerisch gegen `--u-ground-rgb` (`250,250,250`) zu einer opaken `rgb(...)`-Farbe vor (`round(ch * a + ground * (1 - a))`).
* **Minifier-Parsing (`hexToRgba` & `parseRgba`):** Da Lightning CSS im Produktions-Build `#ffffff` zu `#fff` und `rgba(176,120,20,0.6)` zu `#b0781499` komprimiert, parsen beide Hilfsfunktionen 3-, 4-, 6- und 8-stellige Hex-Codes sowie `rgb()`/`rgba()`.

### 3.3 Kanten-Tokens (Dark vs. Light)

| Token / Rolle | Dark (`:root`) | Light (`data-theme="light"`, vor `flattenOnLight`) |
|---|---|---|
| `EDGE` / `EDGE_INFERRED` | `rgba(163,163,163,0.2)` / `0.1` | `rgba(23,23,23,0.36)` / `0.18` |
| `EDGE_DIM` / `EDGE_FOCUS` | `#141414` / `rgba(255,255,255,0.55)` | `#e4e4e4` / `rgba(23,23,23,0.68)` |
| `EDGE_DERIVED` / `_DIM` / `_FOCUS` | `rgba(231,197,124, 0.42 / 0.14)` / `rgba(255,214,140,0.95)` | `rgba(176,120,20, 0.6 / 0.22)` / `rgba(150,100,10,0.8)` |
| `EDGE_CONTEST` / `_FOCUS` | `rgba(255,106,61, 0.55 / 1)` | `rgba(200,71,28, 0.55 / 1)` |
| `EDGE_SUBCLASS` / `_FOCUS` | `rgba(235,235,235,0.55)` / `rgba(255,255,255,0.95)` | `rgba(23,23,23,0.6)` / `0.72` |
| `EDGE_RELATION` / `_FOCUS` | `rgba(128,128,128,0.3)` / `rgba(255,255,255,0.6)` | `rgba(23,23,23,0.4)` / `0.66` |
| `EDGE_DISJOINT` / `_FOCUS` | `rgba(255,157,175, 0.45 / 0.9)` | `rgba(192,40,79, 0.45 / 0.9)` |
| `EDGE_RULE` / `_FOCUS` | `rgba(196,165,255, 0.5 / 0.95)` | `rgba(109,79,214, 0.5 / 0.95)` |
| `EDGE_SCHEMA_DIM` | `rgba(48,48,48,0.4)` | `rgba(23,23,23,0.12)` |

### 3.4 Weltkoordinaten-Gitter (`drawWorldGrid`)
* Zeichnet auf ein hinterlegtes 2D-`<canvas>`, synchronisiert mit der Sigma-Kamera über zwei Probe-Punkte `(0,0)` und `(1,0)`.
* Parameter: `GRID_BASE_WORLD = 24`, Skalenstufen in **4er-Potenzen** (`spacing *= 4` / `/= 4`), Einblendung linear von `GRID_FADE_IN_PX = 13` bis `GRID_FULL_PX = 52`, Ausblendung ab `GRID_MAX_LEVEL_PX = 480`, max. Alpha `0.055` auf `INK_RGB`.
* Linien werden mit `Math.round(coord) + 0.5` auf halbe Pixel eingerastet für gestochen scharfe `1px`-Linien.

---

## 4. Layout- & Graph-Spezifikationen (`/graph` vs. `/ontology`)

### 4.1 Instanzgraph (`Graph.tsx`)
* **Knotengröße:** `5 + Math.min(8, Math.sqrt(degree) * 1.6)` (Bereich `5..13 px`).
* **Bidirektionale URL-, Panel- & Dock-Exit-Synchronisation:**
  * URL-Parameter `?entity=&focus=&at=` synchronisieren bidirektional per `navigate({ replace: true })` (um Browser-History nicht mit Klicks zu fluten); `focus` wird weggelassen, wenn `focus === selected`, `at` weggelassen beim Default „heute“, und während `playing === true` wird das URL-Update ausgesetzt.
  * Beim Abwählen setzt `deselect` `exiting` für `170 ms` (`u-dock-out`: `150 ms`), damit das rechte Panel ausgleiten kann, bevor es aus dem DOM verschwindet.
  * `panelFocus(pointed, pinned, hovered, selected)` gibt gehoverten Fakt-Zeilen Vorrang vor angepinnten Fakten (`pinned.entity === selected`), weicht aber sofort zurück, sobald auf der Leinwand ein Knoten gehovert wird.
* **ForceAtlas2-Pipeline:** `circular.assign(g, { scale: 300 })` → `forceAtlas2.assign(g, { iterations: 60, settings })` → Live-`FA2Layout`-Worker für **`2500 ms`** mit `gravity: 0.35`, `scalingRatio: 22`, `outboundAttractionDistribution: true` *(bewusst straffe Spannung)* und `outputReducer`, der gezogene Knoten verzögerungsfrei am Cursor fixiert. Alle alternativen Layouts werden via `rescaleWorld(300)` auf denselben Koordinatenbereich skaliert.
* **Parallele Kanten (`layOutParallelEdges`):**
  1. Inverse abgeleitete Kanten werden in ihre Quellkante gefaltet (`alsoLabels`).
  2. Gruppierung nach **ungerichtetem** Paar `min(s,t) max(s,t)`; Krümmung wächst in Schritten von `EDGE_CURVATURE_STEP = 0.18`, wobei das Vorzeichen relativ zur Richtung `source -> target` umgekehrt wird, damit Hin- und Rückkante nicht auf derselben Seite biegen.
* **Temporal Scrubber (`.u-scrub-island`, `.scrubber-range`):**
  * Balken-Klassen `.u-bar` (`border-radius: 1px`), gefärbt in `SCRUB_PAST`, `SCRUB_PLAY`, `SCRUB_FUTURE`; dynamischer Balken-Gap (`2px` / `1px` / `0px` ab `> 120` Balken), damit schmale Bahnen im Tagesmodus nicht kollabieren.
  * Unsichtbarer `<input type="range" className="scrubber-range">` darüber mit `cursor: ew-resize`, eigenem `setPointerCapture`-Tracking (Schutz vor Canvas-Drag-Listenern) und `2px × 28px` Thumb (`--u-text`, `--u-scrub-head-ring`).
  * Beim Rücksprung nach Ende der Wiedergabe spielt einmalig `.u-sweep` (`720 ms`); `All time` / `Now` als `Segmented`-Sprunganker daneben.

### 4.2 Ontologie-Schemagraph (`OntologySchemaGraph.tsx`)
* **Tiefenabhängige Knotengröße:** `Math.max(6, 13 - 2 * depth)` (`NODE_SIZE_ROOT = 13`, `NODE_SIZE_STEP = 2`, `NODE_SIZE_MIN = 6`), berechnet über den gesamten TBox-Graphen (kürzester Pfad bei Mehrfachvererbung).
* **Kantengewichte & Picking:** `SUBCLASS_EDGE_SIZE = 0.9`, `DISJOINT_EDGE_SIZE = 0.8`, `RELATION_EDGE_SIZE = 2`, `RULE_EDGE_SIZE = 2`, `MIN_EDGE_THICKNESS = 2` (Vermeidet Verflachung durch Sigmas Default, sichert aber Klickbarkeit auf WebGL-Picking-Puffern).
* **Bündelung, Scoping & Single-Search-Prinzip:** > 3 gleichgerichtete Relationen zwischen demselben Klassenpaar (`BUNDLE_ABOVE = 3`) werden zu einer Bündel-Kante („N relations“) zusammengefasst. `RELATION_CURVATURE_STEP = 0.22`, Selbstschleifen `SELF_LOOP_BASE_CURVATURE = 1`. Bei > 60 Klassen greift `schemaScope` mit Budgets `[30, 60, 120, 240]`; nicht gezeichnete Relationen werden explizit als `unscoped` ausgewiesen. Bewusst gibt es **keine zweite Suchleiste im Canvas** — Selektion aus der linken Rail (`Ontology.tsx`) wird via `syncGraph` + `focusNode` (`bringIntoView`) direkt in den aktuellen Ausschnitt geholt.

---

## 5. Login-Megastruktur (`LoginScene.tsx`)

Reiner 2D-Canvas-Renderer (keine WebGL-Abhängigkeit), DPR gedeckelt auf `1.5`, komplett statischer Einzel-Frame bei `prefers-reduced-motion: reduce`:

* **Gitter:** `U = 48` × `V = 26` (`N = 1248` Vertices), vorgespeichert in `Float32Array` / `Int32Array` (keine Frame-Allokationen).
* **4 Formen (`FORMS`):**
  1. *Planet* (Kugel, `U_CLOSED = true`)
  2. *Ring-Metropole* (Torus, `R = 0.74`, `r = 0.32`, `U_CLOSED = true`)
  3. *City-Plains* (Wellen-Ebene `2.5 × 2.5`, `U_CLOSED = false`)
  4. *Wave-Monolith* (vertikale Wellenwand `2.3 × 1.5`, `U_CLOSED = false`)
* **Zeitzyklus:** Jede Form steht `HOLD_MS = 7000 ms` mit `FADE_MS = 1400 ms` Ein-/Ausblendung via `smoothstep`; Formwechsel findet unsichtbar am Nullpunkt statt (`vis <= 0.004`). Rotation: `ROT_SPEED = 0.000024 rad/ms` (~260 s/Umdrehung) mit fester X-Neigung `0.4 rad`.
* **Projektion & Wachstum:** `scale = max(w, h) * 0.62 * (0.96 + 0.04 * vis)`, Zentrum `(0.5 * w, 0.66 * h)`, Perspektive `2.6 / (2.6 - z * 0.9)`.
* **Batch-Rendering:**
  * Gitterlinien einmalig als einzelner `stroke()` in `inkAt(0.045)`.
  * Punkte nach Tiefe in `BUCKETS = 12` Helligkeits-Eimer sortiert (`inkAt(0.10 .. 0.44)`), pro Eimer als kleine Rechtecke (`r = 0.8 + pa * 1.1`) in einem `fill()`-Call gezeichnet.
  * `TWINKLES = 40` deterministische Glitzerpunkte mit spitzem `sin⁶`-Profil.
  * `PULSES = 12` wandernde Lichtsignale entlang der Gitterkanten (bevorzugt geradeaus mit `p = 0.72`), mit `TRAIL_MAX = 5` / `TRAIL_LEN = 3.2` abklingendem Schweif und leuchtendem Kern (`3.8px` Halo `0.16` + `1.5px` Kern `0.95`).
* **Theme-Kopplung:** Hört auf `onThemeChange`, ruft `refreshPalette()` auf und baut die `bucketStyle`-Farben passend für Dark (`#ffffff`) oder Light (`#171717`) neu auf.

---

## 6. Referenzierte Schlüsseldateien (`@utopia`)

| Datei | Inhalt / Verantwortung |
|---|---|
| `web/src/pages/graphCanvas.ts` | Gemeinsame Sigma.js-v3-Maschine (`sigmaOptions`, `NODE_PROGRAMS`, `withTopLayer`/`drawLast`, Zustandstabelle, `focusNode`, `syncGraph`, `attachDrag`) |
| `web/src/pages/squareShellProgram.ts` | Eigener WebGL-GLSL-Shader für 4-Schichten-Quadratknoten (Chebyshev-Metrik + `0.9` Flächenkorrektur) |
| `web/src/pages/graphVisuals.ts` | CSS-Token-Reader (`refreshPalette`, `flattenOnLight`, `drawNodeLabel`, `drawHoverCard`, `drawWorldGrid`) |
| `web/src/pages/Graph.tsx` | ABox-Instanzgraph (FA2-Worker, `layOutParallelEdges`, `alsoLabels`-Faltung, Temporal Scrubber, bidirektionales Panel-Pinning) |
| `web/src/pages/OntologySchemaGraph.tsx` | TBox-Schemagraph (`schemaScope`-Budgets, `BUNDLE_ABOVE = 3`-Relationsbündelung, Regel-/Disjoint-Kanten, `bringIntoView`) |
| `web/src/pages/LoginScene.tsx` | Eigenständiger 2D-Canvas-3D-Perspektiv-Renderer (`FORMS`, Helligkeits-Buckets, `PULSES`, `TWINKLES`) |
