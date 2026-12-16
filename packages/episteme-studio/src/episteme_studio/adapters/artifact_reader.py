"""Artifact store reader translating on-disk runs and envelopes to domain models."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from episteme_contracts.artifact_payloads import LinkedEntityPayload

from episteme_studio.adapters.catalog_index import SqliteCatalogIndex
from episteme_studio.adapters.schema_mapper import SchemaMapper
from episteme_studio.domain.graph import (
    GraphView,
    Layer,
    StudioEdge,
    StudioNode,
    reify_inferences,
)
from episteme_studio.domain.runs import (
    ArtifactRef,
    DocumentDetail,
    DocumentSummary,
    EvidenceChunk,
    EvidenceSpan,
    EvidenceTrail,
    RunDetail,
    RunSummary,
)
from episteme_studio.domain.search import SearchHit
from episteme_studio.security import resolve_safe_child, validate_safe_identifier

logger = logging.getLogger(__name__)


class ArtifactStoreError(Exception):
    """Raised when the artifact store is inaccessible or corrupted."""


def redact_secrets(data: Any) -> Any:
    """Recursively mask secrets and credentials in configuration payloads.

    Parameters
    ----------
    data : Any
        Nested dictionary, list, or scalar value.

    Returns
    -------
    Any
        Sanitized structure with sensitive keys masked.
    """
    sensitive_substrings = ("key", "secret", "token", "password", "auth", "credential")
    if isinstance(data, dict):
        sanitized = {}
        for k, v in data.items():
            k_lower = str(k).lower()
            if any(sub in k_lower for sub in sensitive_substrings):
                sanitized[k] = "***"
            else:
                sanitized[k] = redact_secrets(v)
        return sanitized
    elif isinstance(data, list):
        return [redact_secrets(item) for item in data]
    return data


def _format_yield_summary(counts: dict[str, int], phase_name: str = "") -> str | None:
    """Format artifact kind counts into a human-readable domain yield summary.

    Parameters
    ----------
    counts : dict of str to int
        Artifact kind counts for a phase.
    phase_name : str, optional
        Name of the phase for disambiguation.

    Returns
    -------
    str or None
        Formatted summary like '27 ADUs • 87 Relations' or None if counts empty.
    """
    if not counts:
        return None

    parts: list[str] = []

    # Phase 1: Documents & Chunks
    docs = counts.get("document", 0)
    chunks = counts.get("chunk", 0)
    if docs > 0:
        parts.append(f"{docs} {'Doc' if docs == 1 else 'Docs'}")
    if chunks > 0:
        parts.append(f"{chunks} {'Chunk' if chunks == 1 else 'Chunks'}")

    # Phase 2: Entities and Local Relations
    mentions = counts.get("entity_mention", 0)
    entities = (
        counts.get("linked_entity", 0)
        or counts.get("entity", 0)
        or counts.get("mature_entity", 0)
    )
    local_rels = counts.get("local_relation", 0)
    if entities > 0:
        parts.append(f"{entities} Entities")
    elif mentions > 0:
        parts.append(f"{mentions} Mentions")
    if local_rels > 0:
        parts.append(f"{local_rels} Local Rels")

    # Phase 3: Global Relations
    global_rels = counts.get("global_relation", 0)
    if global_rels > 0:
        parts.append(f"{global_rels} Global Relations")

    # Canonicalization / Maturation
    canon = counts.get("canonicalization", 0)
    if canon > 0:
        parts.append(f"{canon} Canonicalized")

    # Phase 4: Argument Mining
    atoms = counts.get("theory_atom", 0) or counts.get("argument_component", 0)
    theory_rels = counts.get("theory_relation", 0) or counts.get("argument_relation", 0)
    if atoms > 0:
        parts.append(f"{atoms} ADUs")
    if theory_rels > 0:
        parts.append(f"{theory_rels} Relations")

    # Phase 5: Fusion decisions
    fusions = counts.get("fusion_decision", 0) or counts.get("fusion_cluster", 0)
    if fusions > 0:
        parts.append(f"{fusions} {'Cluster' if fusions == 1 else 'Clusters'}")

    # Post-processors: Theoretical Enrichment & Tenability
    theories = counts.get("theoretical_enrichment", 0)
    if theories > 0:
        parts.append(
            f"{theories} {'Theory Model' if theories == 1 else 'Theory Models'}"
        )

    if not parts:
        formatted = [
            f"{v} {k.replace('_', ' ').title()}" for k, v in counts.items() if v > 0
        ]
        return " • ".join(formatted) if formatted else None

    return " • ".join(parts)


class ArtifactReader:
    """Reads run manifests and artifact envelopes directly from filesystem storage.

    Parameters
    ----------
    runs_dir : Path or str
        Path to directory containing run manifests (*.json).
    artifacts_dir : Path or str
        Path to directory containing artifact run subdirectories.
    """

    def __init__(
        self,
        runs_dir: Path | str,
        artifacts_dir: Path | str,
        langfuse_host: str = "https://cloud.langfuse.com",
        extra_runs_dirs: Sequence[Path | str] | None = None,
        extra_artifacts_dirs: Sequence[Path | str] | None = None,
    ) -> None:
        self.runs_dir = Path(runs_dir)
        self.artifacts_dir = Path(artifacts_dir)
        self.langfuse_host = str(langfuse_host).rstrip("/")

        if extra_runs_dirs is None:
            try:
                from episteme_studio.settings import (
                    _resolve_default_runs_dir,
                    _resolve_extra_dirs,
                )

                default_runs = _resolve_default_runs_dir().resolve()
                if (
                    self.runs_dir.resolve() == default_runs
                    or self.runs_dir.name == ".pipeline_runs"
                ):
                    e_runs = _resolve_extra_dirs(".pipeline_runs")
                else:
                    e_runs = []
            except Exception:  # noqa: BLE001 baseline
                e_runs = []
        else:
            e_runs = [Path(d) for d in extra_runs_dirs]

        if extra_artifacts_dirs is None:
            try:
                from episteme_studio.settings import (
                    _resolve_default_artifacts_dir,
                    _resolve_extra_dirs,
                )

                default_arts = _resolve_default_artifacts_dir().resolve()
                if (
                    self.artifacts_dir.resolve() == default_arts
                    or self.artifacts_dir.name == ".pipeline_artifacts"
                ):
                    e_arts = _resolve_extra_dirs(".pipeline_artifacts")
                else:
                    e_arts = []
            except Exception:  # noqa: BLE001 baseline
                e_arts = []
        else:
            e_arts = [Path(d) for d in extra_artifacts_dirs]

        self.extra_runs_dirs: list[Path] = []
        for d in e_runs:
            try:
                if (
                    d.is_dir()
                    and d.resolve() != self.runs_dir.resolve()
                    and d not in self.extra_runs_dirs
                ):
                    self.extra_runs_dirs.append(d)
            except Exception:  # noqa: BLE001, S110 baseline
                pass

        self.extra_artifacts_dirs: list[Path] = []
        for d in e_arts:
            try:
                if (
                    d.is_dir()
                    and d.resolve() != self.artifacts_dir.resolve()
                    and d not in self.extra_artifacts_dirs
                ):
                    self.extra_artifacts_dirs.append(d)
            except Exception:  # noqa: BLE001, S110 baseline
                pass

        self.catalog_index = SqliteCatalogIndex(
            db_path=self.artifacts_dir / ".studio_index.sqlite",
            runs_dirs=[self.runs_dir, *self.extra_runs_dirs],
            artifacts_dirs=[self.artifacts_dir, *self.extra_artifacts_dirs],
            langfuse_host=self.langfuse_host,
        )

    def close(self) -> None:
        """Close the underlying SQLite catalog index connection."""
        self.catalog_index.close()

    def _find_manifest_path(self, run_id: str) -> Path | None:
        """Find the on-disk JSON manifest path for a given run ID across search dirs."""
        try:
            safe_run_id = validate_safe_identifier(run_id, "run_id")
        except ValueError:
            return None
        for r_dir in [self.runs_dir, *self.extra_runs_dirs]:
            try:
                path = resolve_safe_child(r_dir, f"{safe_run_id}.json")
            except ValueError:
                continue
            if path.is_file():
                return path
        return None

    def _is_run_alive(self, run_id: str) -> bool:
        """Check if an OS process is actively executing for this run_id."""
        for r_dir in [self.runs_dir, *self.extra_runs_dirs]:
            pid_file = r_dir / run_id / "process.pid"
            if not pid_file.is_file():
                alt_pid = r_dir / f"{run_id}.pid"
                if alt_pid.is_file():
                    pid_file = alt_pid
            if pid_file.is_file():
                try:
                    pid = int(pid_file.read_text(encoding="utf-8").strip())
                    os.kill(pid, 0)
                    return True
                except (OSError, ValueError):
                    pass
        return False

    def get_manifest(self, run_id: str) -> dict[str, Any] | None:
        """Read the raw JSON manifest for a run via the catalog index.

        Parameters
        ----------
        run_id : str
            Unique run identifier.

        Returns
        -------
        dict of str to Any or None
            Parsed manifest dictionary if it exists, None otherwise.
        """
        return self.catalog_index.get_manifest(run_id)

    def _get_run_artifacts_dir(self, run_id: str) -> Path:
        primary = self.artifacts_dir / run_id
        if primary.is_dir():
            return primary
        for a_dir in self.extra_artifacts_dirs:
            candidate = a_dir / run_id
            if candidate.is_dir():
                return candidate
        return primary

    def _get_lineage_run_ids(self, run_id: str) -> list[str]:
        """Traverse the ancestor lineage of run_id via parent_run_id pointers.

        Parameters
        ----------
        run_id : str
            Starting run identifier.

        Returns
        -------
        list of str
            List of run identifiers from nearest (run_id) to earliest ancestor without cycles.
        """
        lineage = [run_id]
        visited = {run_id}
        curr = run_id
        while True:
            manifest_path = self._find_manifest_path(curr)
            if not manifest_path or not manifest_path.is_file():
                break
            try:
                data = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001 baseline
                break
            parent = data.get("parent_run_id")
            if not parent or parent in visited:
                break
            visited.add(parent)
            lineage.append(parent)
            curr = parent
        return lineage

    def list_envelopes(self, run_id: str) -> list[tuple[dict[str, Any], Path]]:
        """Return run and inherited artifact envelopes with their source paths."""
        return self._collect_run_envelopes(run_id)

    def _collect_run_envelopes(self, run_id: str) -> list[tuple[dict[str, Any], Path]]:
        """Collect all artifact envelopes visible to run_id via the catalog index.

        Walks the lineage nearest-first, with earlier occurrences (closer to current run)
        taking precedence by identity_key or artifact_id.

        Parameters
        ----------
        run_id : str
            Identifier of target run.

        Returns
        -------
        list of tuple of (dict, Path)
            List of parsed envelopes and their source file paths, deduplicated.
        """
        return self.catalog_index.collect_run_envelopes(run_id)

    def _calculate_run_size_bytes(
        self, run_id: str, manifest_path: Path | None = None
    ) -> int:
        total = 0
        if manifest_path and manifest_path.is_file():
            total += manifest_path.stat().st_size
        for _, p in self._collect_run_envelopes(run_id):
            try:
                total += p.stat().st_size
            except OSError:
                pass
        return total

    def _count_artifacts_by_kind(self, run_id: str) -> dict[str, int]:
        counts: dict[str, int] = {}
        for data, p in self._collect_run_envelopes(run_id):
            kind = data.get("kind")
            if not kind:
                name = p.name
                if name.startswith("artifact::"):
                    part = name[len("artifact::") :]
                    kind = part.split("-")[0].split("::")[0].split(".")[0]
                else:
                    kind = "unknown"
            counts[kind] = counts.get(kind, 0) + 1
        return counts

    def list_runs(self) -> list[RunSummary]:
        """List all discoverable pipeline runs via the SQLite catalog index.

        Returns
        -------
        list of RunSummary
            Summaries sorted by creation time descending.
        """
        return self.catalog_index.list_runs()

    def get_run(self, run_id: str) -> RunDetail | None:
        """Load full detail for a run manifest by its identifier via the catalog index.

        Parameters
        ----------
        run_id : str
            Unique run identifier.

        Returns
        -------
        RunDetail or None
            Detail model if manifest was found and parsed, None otherwise.
        """
        detail = self.catalog_index.get_run(run_id)
        if detail is not None:
            return detail
        manifest_path = self._find_manifest_path(run_id)
        if manifest_path and manifest_path.is_file():
            try:
                json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as err:
                raise ArtifactStoreError(
                    f"Corrupted run manifest for '{run_id}': {err}"
                ) from err
        return None

    def abort_run(self, run_id: str, reason: str = "Cancelled by user") -> RunSummary:
        """Mark a run manifest on disk as aborted and record completion timestamp.

        Parameters
        ----------
        run_id : str
            Unique run identifier.
        reason : str, default "Cancelled by user"
            Reason or note explaining why the run was aborted.

        Returns
        -------
        RunSummary
            Updated run summary reflecting the aborted execution status.

        Raises
        ------
        ArtifactStoreError
            If the run manifest cannot be found or aborted on disk.
        """
        manifest_path = self._find_manifest_path(run_id)
        now_dt = datetime.now(UTC)
        now_iso = now_dt.isoformat()

        if manifest_path and manifest_path.is_file():
            try:
                data = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as err:
                raise ArtifactStoreError(
                    f"Corrupted run manifest for '{run_id}': {err}"
                ) from err

            data["status"] = "aborted"
            data["completed_at"] = now_iso
            data["cancellation_reason"] = reason

            phase_records = data.get("phase_records", [])
            for pr in phase_records:
                if isinstance(pr, dict):  # noqa: SIM102 baseline
                    if pr.get("status") in ("running", "planned"):
                        if pr.get("status") == "running":
                            pr["status"] = "aborted"
                            pr["completed_at"] = now_iso
                        elif pr.get("status") == "planned":
                            pr["status"] = "aborted"

            # Atomically write updated manifest
            tmp = manifest_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            tmp.replace(manifest_path)
        else:
            safe_run_id = validate_safe_identifier(run_id, "run_id")
            manifest_path = resolve_safe_child(self.runs_dir, f"{safe_run_id}.json")
            run_dir = resolve_safe_child(self.runs_dir, safe_run_id)
            if not run_dir.is_dir():
                for r_dir in self.extra_runs_dirs:
                    cand_run_dir = resolve_safe_child(r_dir, safe_run_id)
                    if cand_run_dir.is_dir():
                        run_dir = cand_run_dir
                        manifest_path = resolve_safe_child(r_dir, f"{safe_run_id}.json")
                        break
            if run_dir.is_dir():
                data = {
                    "run_id": safe_run_id,
                    "pipeline_version": "0.1.0",
                    "schema_version": "v1",
                    "status": "aborted",
                    "created_at": now_iso,
                    "started_at": now_iso,
                    "completed_at": now_iso,
                    "cancellation_reason": reason,
                    "phase_records": [],
                    "config_snapshot": {},
                    "input_sources": [],
                }
                manifest_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            else:
                raise ArtifactStoreError(
                    f"Run manifest for '{run_id}' not found on disk."
                )

        self.catalog_index.invalidate_run(run_id)
        updated = self.get_run(run_id)
        if not updated:
            raise ArtifactStoreError(
                f"Failed to reload aborted manifest for '{run_id}'."
            )
        return updated

    def list_artifacts(self, run_id: str, kind: str | None = None) -> list[ArtifactRef]:
        """List individual artifact envelopes for a run via the catalog index.

        Parameters
        ----------
        run_id : str
            Unique run ID.
        kind : str or None, optional
            Filter by artifact kind (e.g. 'chunk', 'entity', 'theory_atom').

        Returns
        -------
        list of ArtifactRef
            Matching artifact references.
        """
        return self.catalog_index.list_artifacts(run_id, kind=kind)

    def list_documents(self, run_id: str) -> list[DocumentSummary]:
        """List ingested L1 source documents for a run.

        Parameters
        ----------
        run_id : str
            Unique run identifier.

        Returns
        -------
        list of DocumentSummary
            Source document summaries with chunk and L2/L3 counts.
        """
        return self.catalog_index.list_documents(run_id)

    def get_document(self, run_id: str, doc_id: str) -> DocumentDetail | None:
        """Load an L1 document with ordered chunks and L2/L3 span backlinks.

        Parameters
        ----------
        run_id : str
            Unique run identifier.
        doc_id : str
            Document identifier.

        Returns
        -------
        DocumentDetail or None
            Ordered chunks and backlinks if found, else None.
        """
        return self.catalog_index.get_document(run_id, doc_id)

    def search(
        self,
        query: str,
        run_id: str | None = None,
        layers: Sequence[int] | None = None,
        limit: int = 50,
    ) -> list[SearchHit]:
        """Search indexed L1 chunks, L2 entities, L3 atoms, and run manifests.

        Parameters
        ----------
        query : str
            Search query string.
        run_id : str or None, optional
            Optional run identifier to restrict search scope.
        layers : Sequence of int or None, optional
            Optional layer filter (0=runs, 1=L1, 2=L2, 3=L3).
        limit : int, default 50
            Maximum number of hits to return.

        Returns
        -------
        list of SearchHit
            Ranked search hits.
        """
        return self.catalog_index.search(
            query=query, run_id=run_id, layers=layers, limit=limit
        )

    def get_graph(
        self,
        run_id: str,
        budget: int = 2500,
        use_run_schema: bool = False,
        ranking_strategy: Literal[
            "salience_degree", "layer_balanced", "query_slice"
        ] = "salience_degree",
    ) -> GraphView:
        """Construct normalized GraphView from artifact envelopes for a run.

        Parameters
        ----------
        run_id : str
            Identifier of run to materialize.
        budget : int, default 2500
            Maximum element budget to prevent overwhelming the client canvas.
        use_run_schema : bool, default False
            If True, uses the run's embedded schema snapshot. If False, evaluates against
            the active pipeline schema (revealing unmapped predicates per D-15).
        ranking_strategy : Literal["salience_degree", "layer_balanced", "query_slice"], default "salience_degree"
            Deterministic node selection strategy when total_nodes exceeds budget.

        Returns
        -------
        GraphView
            Materialized nodes and edges with polarity, partition, and budget metadata.
        """
        run = self.get_run(run_id)
        schema_dict = (run.graph_schema if run else {}) if use_run_schema else {}
        mapper = SchemaMapper()
        if schema_dict:
            try:
                from episteme_contracts.schema import SchemaConfig

                mapper = SchemaMapper(SchemaConfig.model_validate(schema_dict))
            except Exception:  # noqa: BLE001, S110 baseline
                pass

        nodes_by_id: dict[str, StudioNode] = {}
        edges: list[StudioEdge] = []
        enrichments: list[dict[str, Any]] = []
        unmapped_predicates: dict[str, int] = {}

        for data, p in self._collect_run_envelopes(run_id):
            kind = data.get("kind", "")
            payload = data.get("payload", {})
            art_id = data.get("artifact_id", p.stem)

            if kind == "chunk":
                chunk_id = payload.get("id") or art_id
                # CRITICAL: strip embedding per SPEC §8 point 6
                props = {k: v for k, v in payload.items() if k != "embedding"}
                nodes_by_id[chunk_id] = StudioNode(
                    id=chunk_id,
                    layer=Layer.L1,
                    type="Chunk",
                    label=chunk_id,
                    confidence=payload.get("confidence"),
                    props=props,
                )
            elif kind == "document":
                doc_id = payload.get("id") or art_id
                nodes_by_id[doc_id] = StudioNode(
                    id=doc_id,
                    layer=Layer.L1,
                    type="Document",
                    label=payload.get("title") or doc_id,
                    props=payload,
                )

            # L2: Entities
            elif kind in ("linked_entity", "entity", "mature_entity"):
                entity_id = payload.get("entity_id") or art_id
                node_type = (
                    payload.get("entity_type") or payload.get("label") or "Concept"
                )
                label = (
                    payload.get("canonical_name") or payload.get("name") or entity_id
                )
                tier = (
                    "system_1"
                    if payload.get("decision_tier") == "system_1"
                    or payload.get("is_fast_exit")
                    else (
                        "system_2"
                        if payload.get("decision_tier") == "system_2"
                        else "legacy"
                    )
                )
                conceptions_raw = payload.get("conceptions")
                conceptions_list = (
                    [c for c in conceptions_raw if isinstance(c, dict)]
                    if isinstance(conceptions_raw, list)
                    else []
                )
                nodes_by_id[entity_id] = StudioNode(
                    id=entity_id,
                    layer=Layer.L2,
                    type=node_type,
                    label=label,
                    confidence=payload.get("confidence"),
                    empirical_accuracy=payload.get("empirical_accuracy"),
                    decision_tier=tier,
                    conformal_set_size=payload.get("conformal_set_size"),
                    is_out_of_ontology=bool(payload.get("is_out_of_ontology", False)),
                    decision_id=payload.get("decision_id"),
                    is_mature=payload.get("is_mature"),
                    polysemy_variance=payload.get("polysemy_variance"),
                    conceptions=conceptions_list,
                    props={
                        **{
                            field: payload[field]
                            for field, definition in LinkedEntityPayload.model_fields.items()
                            if not definition.is_required() and field in payload
                        },
                        "description": payload.get("description"),
                        "source_chunk_ids": payload.get("source_chunk_ids", []),
                    },
                )

            # L2: Triples / Relations
            elif kind in ("global_relation", "local_relation"):
                rel_id = payload.get("relation_id") or art_id
                src = payload.get("subject_entity_id") or payload.get("source_id")
                tgt = payload.get("object_entity_id") or payload.get("target_id")
                pred = payload.get("predicate", "RELATED_TO")
                if src and tgt:
                    polarity = mapper.resolve_polarity(pred)
                    if polarity is None:
                        unmapped_predicates[pred] = unmapped_predicates.get(pred, 0) + 1
                    edge_props: dict[str, Any] = {
                        "scope": payload.get(
                            "scope", "global" if kind == "global_relation" else "local"
                        ),
                    }
                    if payload.get("source_chunk_id"):
                        edge_props["source_chunk_id"] = payload.get("source_chunk_id")
                    if payload.get("supporting_chunk_ids"):
                        edge_props["supporting_chunk_ids"] = payload.get(
                            "supporting_chunk_ids"
                        )

                    tier = (
                        "system_1"
                        if payload.get("decision_tier") == "system_1"
                        or payload.get("is_fast_exit")
                        else (
                            "system_2"
                            if payload.get("decision_tier") == "system_2"
                            else "legacy"
                        )
                    )
                    edges.append(
                        StudioEdge(
                            id=rel_id,
                            source=src,
                            target=tgt,
                            type=pred,
                            layer=Layer.L2,
                            polarity=polarity,
                            confidence=payload.get("confidence"),
                            empirical_accuracy=payload.get("empirical_accuracy"),
                            model_confidence=payload.get(
                                "model_confidence", payload.get("calibrated_confidence")
                            ),
                            stance_probability=payload.get(
                                "stance_probability", payload.get("class_probability")
                            ),
                            inferential_force=payload.get(
                                "inferential_warrant", payload.get("inferential_force")
                            ),
                            active_weight=payload.get("active_weight"),
                            is_admissible=bool(payload.get("is_admissible", True)),
                            decision_tier=tier,
                            conformal_set_size=payload.get("conformal_set_size"),
                            decision_id=payload.get("decision_id"),
                            props=edge_props,
                        )
                    )

            # L3: Theory Atoms
            elif kind in ("theory_atom", "argument_component"):
                comp_id = payload.get("component_id") or art_id
                comp_type = payload.get("component_type") or "TheoryAtom"
                text = payload.get("text", "")
                label = (text[:60] + "...") if len(text) > 60 else (text or comp_id)
                base_sc = payload.get(
                    "modal_prior",
                    payload.get("base_score", payload.get("plausibility")),
                )
                mod_str = payload.get(
                    "modal_prior", payload.get("modal_strength", base_sc)
                )
                eq_str = payload.get(
                    "equilibrium_strength", payload.get("plausibility", base_sc)
                )
                tier = (
                    "system_1"
                    if payload.get("decision_tier") == "system_1"
                    or payload.get("is_fast_exit")
                    else (
                        "system_2"
                        if payload.get("decision_tier") == "system_2"
                        else "legacy"
                    )
                )
                scope_t = payload.get("scope_type")
                epist_s = payload.get("epistemic_status")
                res_type = payload.get("modal_resolver") or payload.get("resolver_type")
                raw_m = payload.get("raw_modal_score") or payload.get(
                    "raw_engine_score"
                )
                clamped_m = payload.get("is_modal_clamped") or payload.get("clamped")
                raw_sb = payload.get("syntax_bounds")
                syntax_bounds: tuple[float, float] | None = (
                    (float(raw_sb[0]), float(raw_sb[1]))
                    if isinstance(raw_sb, (list, tuple)) and len(raw_sb) == 2
                    else None
                )
                nodes_by_id[comp_id] = StudioNode(
                    id=comp_id,
                    layer=Layer.L3,
                    type=comp_type,
                    label=label,
                    partition=mapper.resolve_partition(comp_type),
                    plausibility=eq_str,
                    confidence=payload.get("confidence"),
                    empirical_accuracy=payload.get("empirical_accuracy"),
                    modal_strength=mod_str,
                    base_score=base_sc,
                    scope_type=scope_t,
                    epistemic_status=epist_s,
                    modal_resolver=res_type,
                    raw_modal_score=raw_m,
                    is_modal_clamped=clamped_m,
                    qbaf_tau=payload.get("qbaf_tau", eq_str),
                    total_weight_of_evidence=payload.get("total_weight_of_evidence"),
                    volatility_index=payload.get(
                        "volatility_index", payload.get("controversy_volatility")
                    ),
                    decision_tier=tier,
                    conformal_set_size=payload.get("conformal_set_size"),
                    decision_id=payload.get("decision_id"),
                    intensional_mode=payload.get("intensional_mode"),
                    attributed_to=payload.get("attributed_to"),
                    syntax_bounds=syntax_bounds,
                    props={
                        **payload,
                        "text": text,
                        "source_chunk_id": payload.get("source_chunk_id")
                        or payload.get("chunk_id"),
                        "scope_type": scope_t,
                        "epistemic_status": epist_s,
                        "modal_strength": mod_str,
                        "modal_resolver": res_type,
                    },
                )

            # L3: Theory Relations
            elif kind in ("theory_relation", "argument_relation"):
                rel_id = payload.get("relation_id") or art_id
                src = payload.get("source_component_id") or payload.get("source_id")
                tgt = payload.get("target_component_id") or payload.get("target_id")
                rel_type = payload.get("relation_type", "SUPPORTS")
                if src and tgt:
                    polarity = mapper.resolve_polarity(rel_type)
                    if polarity is None:
                        unmapped_predicates[rel_type] = (
                            unmapped_predicates.get(rel_type, 0) + 1
                        )
                    tier = (
                        "system_1"
                        if payload.get("decision_tier") == "system_1"
                        or payload.get("is_fast_exit")
                        else (
                            "system_2"
                            if payload.get("decision_tier") == "system_2"
                            else "legacy"
                        )
                    )
                    inf_force = payload.get(
                        "inferential_warrant", payload.get("inferential_force", 0.75)
                    )
                    act_weight = payload.get(
                        "active_weight", payload.get("weight", inf_force)
                    )
                    edges.append(
                        StudioEdge(
                            id=rel_id,
                            source=src,
                            target=tgt,
                            type=rel_type,
                            layer=Layer.L3,
                            polarity=polarity,
                            weight=payload.get("weight", act_weight),
                            confidence=payload.get("confidence"),
                            tenability=payload.get(
                                "edge_tenability", payload.get("tenability")
                            ),
                            empirical_accuracy=payload.get(
                                "perception_empirical_acc",
                                payload.get("empirical_accuracy"),
                            ),
                            model_confidence=payload.get(
                                "model_confidence", payload.get("calibrated_confidence")
                            ),
                            stance_probability=payload.get(
                                "perception_stance_prob",
                                payload.get(
                                    "stance_probability",
                                    payload.get("class_probability"),
                                ),
                            ),
                            inferential_force=inf_force,
                            active_weight=act_weight,
                            is_admissible=bool(payload.get("is_admissible", True)),
                            qbaf_tau=payload.get("qbaf_tau"),
                            decision_tier=tier,
                            conformal_set_size=payload.get("conformal_set_size"),
                            decision_id=payload.get("decision_id"),
                            props={
                                "scope": payload.get("scope", "local"),
                                "source_chunk_id": payload.get("source_chunk_id")
                                or payload.get("chunk_id"),
                            },
                        )
                    )

            # Post-processors: Theoretical Enrichment & Tenability
            elif kind == "theoretical_enrichment":
                enrichments.append(payload)

        # Hydrate theoretical enrichment artifacts if present
        if enrichments:
            for enr in enrichments:
                cid = enr.get("cluster_id")
                chunk_id = (
                    cid[len("cluster-") :]
                    if cid and cid.startswith("cluster-")
                    else cid
                )
                theory_id = enr.get("theory_id")
                proj_params = enr.get("projected_parameters") or {}
                local_ts = enr.get("local_tenability")
                agg_ts = enr.get("aggregated_tenability")
                delta_star = enr.get("admissible_blur_delta")
                is_tenable = enr.get("is_tenable")
                anomalies = enr.get("anomalies") or []
                edge_tenabs = enr.get("edge_tenabilities") or {}

                tenability_info = {
                    "theory_id": theory_id,
                    "cluster_id": cid,
                    "local_score": local_ts,
                    "aggregated_score": agg_ts,
                    "tightest_blur": delta_star,
                    "is_tenable": is_tenable,
                    "anomalies": anomalies,
                }

                # Attach to matching nodes in that cluster/chunk
                for node in nodes_by_id.values():
                    node_chunk = node.props.get("source_chunk_id") or node.props.get(
                        "chunk_id"
                    )
                    if chunk_id and (node_chunk == chunk_id or node.id == chunk_id):
                        if node.parameters is None:
                            node.parameters = {}
                        node.parameters.update(proj_params)
                        node.tenability = tenability_info
                        node.props["parameters"] = node.parameters
                        node.props["tenability"] = tenability_info
                        node.props["theory_cluster"] = cid
                        node.props["theory_id"] = theory_id

                # Attach edge tenabilities
                for edge in edges:
                    rel_key = f"{edge.source}->{edge.type}->{edge.target}"
                    if rel_key in edge_tenabs:
                        score = edge_tenabs[rel_key]
                        edge.tenability = score
                        edge.props["tenability"] = score
                    elif edge.id in edge_tenabs:
                        score = edge_tenabs[edge.id]
                        edge.tenability = score
                        edge.props["tenability"] = score

        # Reify inference targets (D-21)
        reified_nodes, edges = reify_inferences(list(nodes_by_id.values()), edges)
        for node in reified_nodes:
            nodes_by_id[node.id] = node

        # Handle dangling endpoints (D-16)
        unresolved_count = 0
        for edge in edges:
            if edge.source not in nodes_by_id:
                nodes_by_id[edge.source] = StudioNode(
                    id=edge.source,
                    layer=edge.layer,
                    type="Unresolved",
                    label=edge.source,
                    resolved=False,
                )
                unresolved_count += 1
            if edge.target not in nodes_by_id:
                nodes_by_id[edge.target] = StudioNode(
                    id=edge.target,
                    layer=edge.layer,
                    type="Unresolved",
                    label=edge.target,
                    resolved=False,
                )
                unresolved_count += 1

        # Calculate degrees
        for edge in edges:
            if edge.source in nodes_by_id:
                nodes_by_id[edge.source].degree += 1
            if edge.target in nodes_by_id:
                nodes_by_id[edge.target].degree += 1

        # Layer counts before budgeting
        layer_counts = {
            1: sum(1 for n in nodes_by_id.values() if n.layer == Layer.L1),
            2: sum(1 for n in nodes_by_id.values() if n.layer == Layer.L2),
            3: sum(1 for n in nodes_by_id.values() if n.layer == Layer.L3),
        }

        # Apply budget
        total_nodes = len(nodes_by_id)
        total_edges = len(edges)
        effective_budget = max(1, min(budget, 10000))
        truncated = False
        dropped_count = 0

        def _salience_key(node: StudioNode) -> tuple[int, float, str]:
            salience = (
                node.qbaf_tau
                if node.qbaf_tau is not None
                else (node.plausibility if node.plausibility is not None else 0.0)
            )
            return (-node.degree, -float(salience), node.id)

        if total_nodes > effective_budget:
            truncated = True
            dropped_count = total_nodes - effective_budget
            if ranking_strategy == "layer_balanced":
                buckets: dict[int, list[StudioNode]] = {3: [], 2: [], 1: []}
                for n in nodes_by_id.values():
                    buckets.setdefault(int(n.layer), []).append(n)
                for b_list in buckets.values():
                    b_list.sort(key=_salience_key)
                active_nodes: list[StudioNode] = []
                idx = 0
                while len(active_nodes) < effective_budget:
                    progressed = False
                    for layer_key in (3, 2, 1):
                        b_list = buckets.get(layer_key, [])
                        if idx < len(b_list):
                            active_nodes.append(b_list[idx])
                            progressed = True
                            if len(active_nodes) >= effective_budget:
                                break
                    if not progressed:
                        break
                    idx += 1
            else:
                sorted_nodes = sorted(nodes_by_id.values(), key=_salience_key)
                active_nodes = sorted_nodes[:effective_budget]
            active_ids = {n.id for n in active_nodes}
            nodes = active_nodes
            edges = [
                e for e in edges if e.source in active_ids and e.target in active_ids
            ]
        else:
            nodes = sorted(nodes_by_id.values(), key=_salience_key)

        graph_version = f"{run_id}:{len(nodes)}:{len(edges)}"
        schema_version = (
            schema_dict.get("version", "v1") if isinstance(schema_dict, dict) else "v1"
        )

        return GraphView(
            nodes=nodes,
            edges=edges,
            source="artifacts",
            run_id=run_id,
            graph_version=graph_version,
            schema_version=schema_version,
            truncated=truncated,
            dropped_count=dropped_count,
            unmapped_predicates=unmapped_predicates,
            unresolved_count=unresolved_count,
            layer_counts=layer_counts,
            total_nodes=total_nodes,
            total_edges=total_edges,
            ranking_strategy=ranking_strategy,
        )

    def get_evidence(self, run_id: str, node_id: str) -> EvidenceTrail:
        """Trace provenance of a graph node back to its source text chunks.

        Parameters
        ----------
        run_id : str
            Identifier of run.
        node_id : str
            Identifier of node (L2 entity or L3 atom).

        Returns
        -------
        EvidenceTrail
            Structured provenance trail with chunks, offsets, and resolution modes (D-19).
        """
        chunks_map: dict[str, str] = {}
        all_envelopes: list[dict[str, Any]] = []

        for data, _ in self._collect_run_envelopes(run_id):
            all_envelopes.append(data)
            if data.get("kind") == "chunk":
                cid = data.get("payload", {}).get("id") or data.get("artifact_id")
                txt = data.get("payload", {}).get("text", "")
                if cid:
                    chunks_map[cid] = txt

        # Locate node envelope
        target_env = None
        for env in all_envelopes:
            payload = env.get("payload", {})
            if (
                payload.get("entity_id") == node_id
                or payload.get("component_id") == node_id
                or payload.get("id") == node_id
                or env.get("artifact_id") == node_id
            ):
                target_env = env
                break

        kind = target_env.get("kind", "") if target_env else ""
        evidence_chunks: list[EvidenceChunk] = []

        # Case 1: L2 Entity -> look for entity_mention envelopes
        if kind in ("linked_entity", "entity", "mature_entity"):
            layer = 2
            entity_name = target_env.get("payload", {}).get("canonical_name", node_id)
            mentions = [
                e
                for e in all_envelopes
                if e.get("kind") == "entity_mention"
                and (
                    e.get("payload", {}).get("surface_form") == entity_name
                    or node_id
                    in e.get("provenance", {}).get("upstream_artifact_ids", [])
                )
            ]

            # Group spans by chunk_id
            chunk_spans: dict[str, list[EvidenceSpan]] = {}
            for m in mentions:
                mpay = m.get("payload", {})
                cid = mpay.get("chunk_id") or m.get("provenance", {}).get(
                    "source_chunk_id"
                )
                if not cid:
                    continue
                start = mpay.get("start_char")
                end = mpay.get("end_char")
                text = mpay.get("surface_form") or entity_name
                chunk_text = chunks_map.get(cid, "")

                if start is not None and end is not None:
                    mode = "exact"
                else:
                    idx = chunk_text.find(text) if text else -1
                    if idx != -1:
                        start = idx
                        end = idx + len(text)
                        mode = "substring"
                    else:
                        start = 0
                        end = len(chunk_text)
                        mode = "whole_chunk"

                span = EvidenceSpan(
                    start_char=start, end_char=end, text=text, mode=mode
                )
                chunk_spans.setdefault(cid, []).append(span)

            for cid, spans in chunk_spans.items():
                evidence_chunks.append(
                    EvidenceChunk(
                        chunk_id=cid,
                        text=chunks_map.get(cid, ""),
                        spans=spans,
                    )
                )

        # Case 2: L3 Theory Atom
        elif kind in ("theory_atom", "argument_component"):
            layer = 3
            atom_text = target_env.get("payload", {}).get("text", "")
            cid = target_env.get("payload", {}).get("chunk_id") or target_env.get(
                "provenance", {}
            ).get("source_chunk_id")

            if cid and cid in chunks_map:
                chunk_text = chunks_map[cid]
                idx = chunk_text.find(atom_text) if atom_text else -1
                if idx != -1:
                    start = idx
                    end = idx + len(atom_text)
                    mode = "substring"
                else:
                    start = 0
                    end = len(chunk_text)
                    mode = "whole_chunk"

                span = EvidenceSpan(
                    start_char=start, end_char=end, text=atom_text, mode=mode
                )
                evidence_chunks.append(
                    EvidenceChunk(
                        chunk_id=cid,
                        text=chunk_text,
                        spans=[span],
                    )
                )
        else:
            layer = 1

        return EvidenceTrail(node_id=node_id, layer=layer, chunks=evidence_chunks)

    def get_run_validation_violations(self, run_id: str) -> list[dict[str, Any]]:
        """Read persisted ``ValidationViolationDetected`` records for ``run_id``.

        Inspects ``validation_violations.json`` and ``events.jsonl`` inside the
        run directory without importing ``episteme_pipeline``.

        Parameters
        ----------
        run_id : str
            Unique run identifier.

        Returns
        -------
        list of dict
            Persisted violation payloads enriched with ``run_id``.
        """
        safe_run_id = validate_safe_identifier(run_id, "run_id")
        run_dir = resolve_safe_child(self.runs_dir, safe_run_id)
        if not run_dir.is_dir():
            for r_dir in self.extra_runs_dirs:
                cand = resolve_safe_child(r_dir, safe_run_id)
                if cand.is_dir():
                    run_dir = cand
                    break
        if not run_dir.is_dir():
            return []

        records: list[dict[str, Any]] = []
        violations_path = run_dir / "validation_violations.json"
        if violations_path.is_file():
            try:
                payload = json.loads(violations_path.read_text(encoding="utf-8"))
                raw_list = (
                    payload.get("violations", []) if isinstance(payload, dict) else []
                )
                for item in raw_list:
                    if isinstance(item, dict):
                        entry = dict(item)
                        entry.setdefault("run_id", safe_run_id)
                        records.append(entry)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Failed to read validation_violations.json for %s: %s",
                    safe_run_id,
                    exc,
                )

        if records:
            return records

        events_path = run_dir / "events.jsonl"
        if events_path.is_file():
            try:
                for raw_line in events_path.read_text(encoding="utf-8").splitlines():
                    line = raw_line.strip()
                    if not line:
                        continue
                    event = json.loads(line)
                    if not isinstance(event, dict):
                        continue
                    ev_type = event.get("event_type") or event.get("_raw_type")
                    if ev_type == "ValidationViolationDetected":
                        entry = dict(event)
                        entry.setdefault("run_id", safe_run_id)
                        records.append(entry)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Failed to read events.jsonl violations for %s: %s",
                    safe_run_id,
                    exc,
                )

        return records
