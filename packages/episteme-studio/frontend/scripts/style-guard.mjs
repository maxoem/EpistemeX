import fs from "node:fs";
import path from "node:path";
import {fileURLToPath} from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_ROOT = path.resolve(__dirname, "..");
const SRC_ROOT = path.join(FRONTEND_ROOT, "src");
const INDEX_CSS_PATH = path.join(SRC_ROOT, "index.css");

const STRICT_MODE = process.argv.includes("--strict");

const MIGRATED_PATHS = [
  "src/ui/",
  "src/shell/StudioPreferencesDialog.tsx",
  "src/palette.ts",
  "src/theme.ts",
  "src/graph/GraphCanvasHud.tsx",
  "src/graph/CanvasScrubIsland.tsx",
  "src/panels/NodeInspectorPanel.tsx",
  "src/panels/EdgeInspectorPanel.tsx",
];

const COLOUR_EXEMPT_PATHS = [
  "src/palette.ts",
  "src/graph/",
  "src/panels/EpistemicCharts.tsx",
  "src/panels/evaluation/inspector/canvas/",
];

const TAILWIND_TEXT_UTILITIES = new Set([
  "text-left",
  "text-center",
  "text-right",
  "text-justify",
  "text-start",
  "text-end",
  "text-wrap",
  "text-nowrap",
  "text-balance",
  "text-pretty",
  "text-ellipsis",
  "text-clip",
  "text-transparent",
  "text-current",
  "text-inherit",
]);

/**
 * Parse valid `text-*` tokens dynamically from `src/index.css` (`--text-*` and `--color-app-*`).
 */
function parseCssTextTokens(cssText) {
  const valid = new Set(TAILWIND_TEXT_UTILITIES);
  for (const match of cssText.matchAll(/--text-([a-z0-9-]+)\s*:/g)) {
    valid.add(`text-${match[1]}`);
  }
  for (const match of cssText.matchAll(/--color-(app-[a-z0-9-]+)\s*:/g)) {
    valid.add(`text-${match[1]}`);
  }
  return valid;
}

function walkSourceFiles(dir) {
  const results = [];
  for (const entry of fs.readdirSync(dir, {withFileTypes: true})) {
    const fullPath = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      results.push(...walkSourceFiles(fullPath));
    } else if (/\.(ts|tsx)$/.test(entry.name) && !/\.test\.(ts|tsx)$/.test(entry.name)) {
      results.push(fullPath);
    }
  }
  return results;
}

function toRel(filePath) {
  return path.relative(FRONTEND_ROOT, filePath).split(path.sep).join("/");
}

function isMigrated(relPath) {
  return MIGRATED_PATHS.some((prefix) => relPath.startsWith(prefix));
}

function isColourExempt(relPath) {
  return COLOUR_EXEMPT_PATHS.some((prefix) => relPath.startsWith(prefix));
}

function checkFile(filePath, validTextTokens) {
  const relPath = toRel(filePath);
  const content = fs.readFileSync(filePath, "utf8");
  const lines = content.split("\n");
  const violations = [];
  const inUiShell = relPath.startsWith("src/ui/") || relPath.startsWith("src/components/ui/");
  const colourExempt = isColourExempt(relPath);

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const lineNo = i + 1;

    // 1. native-confirm: always forbidden across all source files
    if (/\bwindow\.(confirm|alert)\s*\(/.test(line) || /\b(confirm|alert)\s*\(/.test(line)) {
      // Avoid false positives on property names or comments
      if (!/^\s*(\/\/|\*)/.test(line) && !/\.(confirm|alert)\s*\(/.test(line.replace(/window\.(confirm|alert)/, ""))) {
        violations.push({rule: "native-confirm", file: relPath, line: lineNo, detail: line.trim()});
      } else if (/\bwindow\.(confirm|alert)\s*\(/.test(line)) {
        violations.push({rule: "native-confirm", file: relPath, line: lineNo, detail: line.trim()});
      }
    }

    // 2. raw-control: raw form/button elements outside src/ui/
    if (!inUiShell && /<(button|input|select|textarea)\b/.test(line)) {
      violations.push({rule: "raw-control", file: relPath, line: lineNo, detail: line.trim()});
    }

    // 3. type-scale: legacy Tailwind or arbitrary pixel text sizes
    if (/text-\[\d+(\.\d+)?px\]|\btext-(xs|sm|base|lg|xl|2xl|3xl)\b/.test(line)) {
      violations.push({rule: "type-scale", file: relPath, line: lineNo, detail: line.trim()});
    }

    // 4. unknown-text: text-<token> not defined in index.css or Tailwind alignment utilities
    for (const match of line.matchAll(/\b(text-[a-z][a-z0-9-]*)\b/g)) {
      const token = match[1];
      if (!validTextTokens.has(token) && !/^text-(xs|sm|base|lg|xl|2xl|3xl)$/.test(token)) {
        // Ignore raw-palette text-* which is caught by raw-palette
        if (!/^text-(blue|emerald|rose|amber|purple|red|green|slate|gray|zinc|neutral|indigo|cyan|teal|orange|violet|pink|yellow)-\d+$/.test(token) && token !== "text-white" && token !== "text-black") {
          violations.push({rule: "unknown-text", file: relPath, line: lineNo, detail: `${token} (${line.trim()})`});
        }
      }
    }

    if (!colourExempt) {
      // 5. raw-palette: Tailwind color scale classes
      if (/\b(bg|text|border|ring|fill|stroke)-(blue|emerald|rose|amber|purple|red|green|slate|gray|zinc|neutral|indigo|cyan|teal|orange|violet|pink|yellow)-\d+\b/.test(line)) {
        violations.push({rule: "raw-palette", file: relPath, line: lineNo, detail: line.trim()});
      }

      // 6. raw-white: raw white/black utilities
      if (/\b(bg|text|border)-(white|black)\b/.test(line)) {
        violations.push({rule: "raw-white", file: relPath, line: lineNo, detail: line.trim()});
      }

      // 7. raw-colour: hex or rgb/hsl literals
      if (!inUiShell && (/#[0-9a-fA-F]{3,8}\b/.test(line) || /\b(rgb|rgba|hsl|hsla)\s*\(/.test(line))) {
        violations.push({rule: "raw-colour", file: relPath, line: lineNo, detail: line.trim()});
      }
    }

    // 8. token-by-hand: var(--e-...) outside src/ui/
    if (!inUiShell && /var\(--e-/.test(line)) {
      violations.push({rule: "token-by-hand", file: relPath, line: lineNo, detail: line.trim()});
    }

    // 9. radius: arbitrary or non-role border radius utilities
    if (/\brounded-\[|\brounded-(md|lg|xl|2xl|3xl)\b/.test(line)) {
      violations.push({rule: "radius", file: relPath, line: lineNo, detail: line.trim()});
    }

    // 10. raw-shadow: arbitrary or oversized shadows outside src/ui/
    if (!inUiShell && /\bshadow-\[|\bshadow-(xl|2xl)\b/.test(line)) {
      violations.push({rule: "raw-shadow", file: relPath, line: lineNo, detail: line.trim()});
    }
  }

  return violations;
}

const cssText = fs.readFileSync(INDEX_CSS_PATH, "utf8");
const validTextTokens = parseCssTextTokens(cssText);
const files = walkSourceFiles(SRC_ROOT);

const hardErrors = [];
const legacyWarnings = [];

for (const file of files) {
  const relPath = toRel(file);
  const fileViolations = checkFile(file, validTextTokens);
  for (const v of fileViolations) {
    if (STRICT_MODE || v.rule === "native-confirm" || isMigrated(relPath)) {
      hardErrors.push(v);
    } else {
      legacyWarnings.push(v);
    }
  }
}

if (legacyWarnings.length > 0) {
  const byRule = {};
  for (const w of legacyWarnings) {
    byRule[w.rule] = (byRule[w.rule] || 0) + 1;
  }
  console.log(
    `[style-guard] ${legacyWarnings.length} legacy violations in unmigrated views (run with --strict to enforce all):`,
    byRule,
  );
}

if (hardErrors.length > 0) {
  console.error(`[style-guard] FAILED with ${hardErrors.length} violation(s):`);
  for (const err of hardErrors.slice(0, 40)) {
    console.error(`  ${err.file}:${err.line} [${err.rule}] ${err.detail}`);
  }
  if (hardErrors.length > 40) {
    console.error(`  ... and ${hardErrors.length - 40} more`);
  }
  process.exit(1);
}

console.log(`[style-guard] OK (${files.length} files scanned; strict=${STRICT_MODE})`);
