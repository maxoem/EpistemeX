"""Configuration snapshots and canonical Studio stage labels."""

from __future__ import annotations

from typing import Any

from episteme_contracts.runs import CANONICAL_FORWARD_STAGES

from episteme_studio.adapters.artifact_reader import redact_secrets
from episteme_studio.ports.read import CatalogIndexPort

PHASE_INDEX_TO_NAME: dict[int, str] = {
    ordinal: label for ordinal, _, label in CANONICAL_FORWARD_STAGES
}

PHASE_INDEX_TO_STAGE_KEY: dict[int, str] = {
    ordinal: stage_key for ordinal, stage_key, _ in CANONICAL_FORWARD_STAGES
}

DEFAULT_PHASE_ARTIFACT_ESTIMATES: dict[int, int] = {
    1: 5,
    2: 14,
    3: 8,
    4: 6,
    5: 4,
    6: 3,
    7: 2,
    8: 1,
}


def flatten_dict(
    d: dict[str, Any],
    prefix: str = "",
) -> dict[str, Any]:
    """Flatten a nested dictionary into dot-separated paths.

    Parameters
    ----------
    d : dict of str to Any
        Nested dictionary.
    prefix : str, default ""
        Parent key prefix.

    Returns
    -------
    dict of str to Any
        Flattened dot-path dictionary.
    """
    result: dict[str, Any] = {}
    for k, v in d.items():
        full_key = f"{prefix}.{k}" if prefix else k
        if k == "graph_schema" and isinstance(v, dict):
            # Flatten first level of graph_schema (e.g. graph_schema.node_types, graph_schema.node_definitions)
            # while keeping inner mapping dictionaries intact
            result[full_key] = v
            for schema_k, schema_v in v.items():
                result[f"{full_key}.{schema_k}"] = schema_v
        elif isinstance(v, dict):
            result.update(flatten_dict(v, prefix=full_key))
        else:
            result[full_key] = v
    return result


class ManifestSnapshotConfigAdapter:
    """Read saved pipeline configuration values and schema from run manifests."""

    def __init__(self, catalog: CatalogIndexPort | None) -> None:
        """Bind the catalog used for run selection and manifest loading."""
        self.catalog = catalog

    def _read_field(self, field: str, run_id: str | None) -> dict[str, Any] | None:
        """Return a field for a specified run or the latest run containing it."""
        if self.catalog is None:
            return None
        run_ids = (
            [run_id]
            if run_id is not None
            else [run.run_id for run in self.catalog.list_runs()]
        )
        for candidate in run_ids:
            manifest = self.catalog.get_manifest(candidate)
            value = manifest.get(field) if manifest else None
            if isinstance(value, dict) and value:
                return value
        return None

    def read_snapshot(self, run_id: str | None) -> dict[str, Any] | None:
        """Return recorded configuration values with credentials redacted."""
        snapshot = self._read_field("config_snapshot", run_id)
        return redact_secrets(snapshot) if snapshot is not None else None

    def read_schema(self, run_id: str | None) -> dict[str, Any] | None:
        """Return the recorded JSON Schema if the run captured one."""
        return self._read_field("config_schema", run_id)
