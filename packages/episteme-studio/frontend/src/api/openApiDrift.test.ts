import test from "node:test";
import assert from "node:assert/strict";
// @ts-expect-error Node .mjs script without .d.ts declaration
import { checkDrift } from "../../scripts/sync-openapi.mjs";

test("checkDrift returns drifted=false for identical OpenAPI definitions", () => {
  const sample = "export interface paths {\n  '/api/health': {};\n}\n";
  assert.deepEqual(checkDrift(sample, sample), {
    drifted: false,
    firstDiffLine: null,
  });
});

test("checkDrift detects schema drift and reports the first differing line", () => {
  const existing = "export interface paths {\n  '/api/health': {};\n}\n";
  const updated = "export interface paths {\n  '/api/health': {};\n  '/api/search': {};\n}\n";
  assert.deepEqual(checkDrift(existing, updated), {
    drifted: true,
    firstDiffLine: 3,
  });
});
