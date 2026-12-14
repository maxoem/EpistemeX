"""Parity tests between Python SchemaMapper and TypeScript palette FNV-1a hashing."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from episteme_studio.adapters.schema_mapper import (
    ENTITY_PALETTE,
    SchemaMapper,
    fnv1a_64,
)

TEST_LABELS = [
    "",
    "Theory",
    "Concept",
    "EmpiricalEvidence",
    "Erkenntnistheorie",
    "Kausalitätsprinzip",
    "Überprüfung",
    "Schlussfolgerung",
    "λ-Calculus",
    "Hypothese_αβγ",
]


def test_python_ts_fnv1a_palette_parity() -> None:
    """Verify byte-identical 64-bit FNV-1a digests and palette colors across Python and TS."""
    palette_ts = Path(__file__).resolve().parents[1] / "frontend" / "src" / "palette.ts"
    script = (
        f"import {{ ENTITY_PALETTE, fnv1a64, resolveEntityColor }} from {json.dumps(palette_ts.as_uri())};\n"
        f"const labels = {json.dumps(TEST_LABELS)};\n"
        "console.log(JSON.stringify({\n"
        "  palette: ENTITY_PALETTE,\n"
        "  results: labels.map((l) => ({ label: l, hash: fnv1a64(l).toString(), color: resolveEntityColor(l) })),\n"
        "}));\n"
    )
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        check=True,
        capture_output=True,
        text=True,
    )
    ts_payload = json.loads(proc.stdout)
    assert tuple(ts_payload["palette"]) == ENTITY_PALETTE

    mapper = SchemaMapper()
    for row in ts_payload["results"]:
        label = row["label"]
        assert str(fnv1a_64(label)) == row["hash"], f"Hash mismatch for {label!r}"
        assert mapper.resolve_entity_color(label) == row["color"], (
            f"Color mismatch for {label!r}"
        )
