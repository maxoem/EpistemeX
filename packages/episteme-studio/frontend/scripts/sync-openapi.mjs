import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_ROOT = path.resolve(__dirname, "..");
const REPO_ROOT = path.resolve(FRONTEND_ROOT, "../../..");
const OUTPUT_PATH = path.join(FRONTEND_ROOT, "src", "api", "generated.d.ts");
const OPENAPI_TS_BIN = path.join(
  FRONTEND_ROOT,
  "node_modules",
  ".bin",
  process.platform === "win32" ? "openapi-typescript.cmd" : "openapi-typescript",
);

/**
 * Compare existing generated.d.ts content against newly generated OpenAPI types.
 */
export function checkDrift(existingContent, generatedContent) {
  const normExisting = existingContent.replace(/\r\n/g, "\n").trimEnd();
  const normGenerated = generatedContent.replace(/\r\n/g, "\n").trimEnd();
  if (normExisting === normGenerated) {
    return { drifted: false, firstDiffLine: null };
  }
  const existingLines = normExisting.split("\n");
  const generatedLines = normGenerated.split("\n");
  const maxLines = Math.max(existingLines.length, generatedLines.length);
  for (let i = 0; i < maxLines; i += 1) {
    if (existingLines[i] !== generatedLines[i]) {
      return { drifted: true, firstDiffLine: i + 1 };
    }
  }
  return { drifted: true, firstDiffLine: null };
}

/**
 * Generate OpenAPI TypeScript definitions offline using FastAPI's create_app().openapi().
 */
export function generateOpenApiTypesOffline() {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "episteme-openapi-"));
  const schemaJsonPath = path.join(tmpDir, "openapi.json");
  const generatedDtsPath = path.join(tmpDir, "generated.d.ts");

  try {
    const pyScript = [
      "import json, pathlib, sys",
      "from episteme_studio.app import create_app",
      "schema = create_app().openapi()",
      "pathlib.Path(sys.argv[1]).write_text(json.dumps(schema, sort_keys=True, indent=2), encoding='utf-8')",
    ].join("\n");

    execFileSync("uv", ["run", "python", "-c", pyScript, schemaJsonPath], {
      cwd: REPO_ROOT,
      env: {
        ...process.env,
        MPLCONFIGDIR: tmpDir,
      },
      stdio: ["ignore", "pipe", "pipe"],
    });

    execFileSync(OPENAPI_TS_BIN, [schemaJsonPath, "-o", generatedDtsPath], {
      cwd: FRONTEND_ROOT,
      stdio: ["ignore", "pipe", "pipe"],
    });

    return fs.readFileSync(generatedDtsPath, "utf8");
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
}

function main() {
  const checkOnly = process.argv.includes("--check");
  const generated = generateOpenApiTypesOffline();

  if (checkOnly) {
    if (!fs.existsSync(OUTPUT_PATH)) {
      console.error(`[openapi-drift] Missing ${path.relative(FRONTEND_ROOT, OUTPUT_PATH)}. Run: npm run generate-api`);
      process.exit(1);
    }
    const existing = fs.readFileSync(OUTPUT_PATH, "utf8");
    const result = checkDrift(existing, generated);
    if (result.drifted) {
      console.error(
        `[openapi-drift] Schema drift detected at line ${result.firstDiffLine ?? "unknown"} in src/api/generated.d.ts. Run: npm run generate-api`,
      );
      process.exit(1);
    }
    console.log("[openapi-drift] OK: src/api/generated.d.ts matches create_app().openapi()");
    return;
  }

  fs.mkdirSync(path.dirname(OUTPUT_PATH), { recursive: true });
  fs.writeFileSync(OUTPUT_PATH, generated, "utf8");
  console.log(`[openapi-sync] Wrote ${path.relative(FRONTEND_ROOT, OUTPUT_PATH)}`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main();
}
