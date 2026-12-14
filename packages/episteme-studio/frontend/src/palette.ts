/**
 * Runtime-schema entity palette with deterministic 64-bit FNV-1a fallback.
 *
 * Parity with `episteme_studio.adapters.schema_mapper.fnv1a_64` is verified
 * in `tests/test_palette_parity.py`.
 */

const FNV1A_64_OFFSET_BASIS = 0xcbf29ce484222325n;
const FNV1A_64_PRIME = 0x100000001b3n;
const FNV1A_64_MASK = 0xffffffffffffffffn;
const UTF8_ENCODER = new TextEncoder();

export const ENTITY_PALETTE: readonly string[] = [
  "#2563eb",
  "#059669",
  "#d97706",
  "#7c3aed",
  "#0891b2",
  "#dc2626",
  "#4f46e5",
  "#0d9488",
  "#ea580c",
  "#9333ea",
  "#0284c7",
  "#be123c",
];

/** Compute unsigned 64-bit FNV-1a hash over UTF-8 encoded text. */
export function fnv1a64(label: string): bigint {
  let digest = FNV1A_64_OFFSET_BASIS;
  for (const byte of UTF8_ENCODER.encode(label)) {
    digest ^= BigInt(byte);
    digest = (digest * FNV1A_64_PRIME) & FNV1A_64_MASK;
  }
  return digest;
}

/** Resolve a deterministic hex color for an L2/L3 entity type. */
export function resolveEntityColor(
  entityType: string,
  runtimeColors?: Record<string, string>,
): string {
  if (runtimeColors && entityType in runtimeColors) {
    return runtimeColors[entityType];
  }
  const index = Number(fnv1a64(entityType) % BigInt(ENTITY_PALETTE.length));
  return ENTITY_PALETTE[index];
}
