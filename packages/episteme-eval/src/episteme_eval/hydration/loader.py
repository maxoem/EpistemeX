"""Port-injected ``RunSnapshotLoader`` and external prediction hydrator.

Follows Hexagonal Dependency Inversion strictly: ``RunSnapshotLoader`` accepts
:class:`RunManifestReader` and :class:`ArtifactReader` protocols in ``__init__``
with zero concrete disk store defaults and zero ``episteme-pipeline`` imports.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from episteme_contracts.artifact_payloads import ReadOnlyArtifactEnvelope
from episteme_contracts.artifact_projection import (
    ArtifactStateProjector,
    ProjectedEpistemicState,
)
from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.evaluation import (
    ConformalDecisionRecord,
    CostLatencyProfile,
    ProvenanceBinding,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.protocols.evaluation import ArtifactReader, RunManifestReader
from episteme_contracts.protocols.models import EmbeddingModel
from episteme_contracts.protocols.query import GraphReader
from episteme_contracts.runs import (
    ExecutionResult,
    RunManifest,
    RunStatus,
)
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig

from episteme_eval.hydration.graph_reader import InMemoryEmbeddingGraphReader
from episteme_eval.hydration.readers import SnapshotHydrationError
from episteme_eval.hydration.snapshot import RunSnapshot
from episteme_eval.hydration.views import (
    SnapshotArgumentGraphView,
    SnapshotCascadeView,
    SnapshotGroundingView,
    SnapshotKnowledgeGraphView,
    SnapshotRetrievalView,
    SnapshotTemporalTrajectoryView,
    SnapshotTheoryNetView,
)

GraphReaderFactory = Callable[
    [ProjectedEpistemicState, EmbeddingModel | None], GraphReader
]


def _extract_phase_latencies(manifest: RunManifest) -> dict[str, float]:
    """Compute per-phase wall-clock durations from ``RunManifest.phase_records``."""
    latencies: dict[str, float] = {}
    for rec in manifest.phase_records:
        if rec.started_at is not None and rec.completed_at is not None:
            elapsed = max(0.0, (rec.completed_at - rec.started_at).total_seconds())
            key = rec.phase_key or rec.phase_name
            latencies[key] = latencies.get(key, 0.0) + elapsed
    return latencies


def _resolve_fast_exit_rate(
    manifest: RunManifest,
    conformal_records: Sequence[ConformalDecisionRecord],
) -> float | None:
    """Resolve System-1 fast-exit rate from manifest decision metrics or records."""
    if manifest.decision_metrics:
        raw_rate = manifest.decision_metrics.get("fast_exit_rate")
        if isinstance(raw_rate, (int, float)):
            return float(raw_rate)
    if conformal_records:
        fast_exits = sum(1 for rec in conformal_records if rec.fast_exit)
        return float(fast_exits) / float(len(conformal_records))
    return None


def _build_cost_profile(
    manifest: RunManifest,
    conformal_records: Sequence[ConformalDecisionRecord],
) -> tuple[CostLatencyProfile, bool]:
    """Build ``CostLatencyProfile`` and authoritative flag from ``RunManifest``."""
    phase_latencies = _extract_phase_latencies(manifest)
    if manifest.started_at is not None and manifest.completed_at is not None:
        wall_clock = max(
            0.0, (manifest.completed_at - manifest.started_at).total_seconds()
        )
    else:
        wall_clock = sum(phase_latencies.values())
    fast_exit_rate = _resolve_fast_exit_rate(manifest, conformal_records)

    if manifest.usage_summary is not None:
        profile = CostLatencyProfile.from_usage_summary(
            manifest.usage_summary,
            wall_clock_seconds=wall_clock,
            system1_fast_exit_rate=fast_exit_rate,
        )
        if not profile.stage_latencies_seconds and phase_latencies:
            profile = profile.model_copy(
                update={
                    "stage_latencies_seconds": phase_latencies,
                    "wall_clock_seconds": (
                        wall_clock
                        if wall_clock > 0.0
                        else sum(phase_latencies.values())
                    ),
                }
            )
        return profile, True

    return (
        CostLatencyProfile(
            wall_clock_seconds=wall_clock,
            stage_latencies_seconds=phase_latencies,
            system1_fast_exit_rate=fast_exit_rate,
        ),
        False,
    )


def _snapshot_from_projected_state(
    *,
    run_id: str,
    manifest: RunManifest | None,
    state: ProjectedEpistemicState,
    schema: SchemaConfig,
    provenance: ProvenanceBinding,
    cost_profile: CostLatencyProfile,
    conformal_records: Sequence[ConformalDecisionRecord],
    decision_metrics: Mapping[str, Any] | None = None,
    artifact_counts_by_kind: dict[str, int],
    loaded_artifact_ids: tuple[str, ...],
    embedding_model: EmbeddingModel | None = None,
    graph_reader_factory: GraphReaderFactory | None = None,
) -> RunSnapshot:
    """Assemble an immutable :class:`RunSnapshot` and its seven SRP role views."""
    grounding_view = SnapshotGroundingView.from_projected_state(state)
    kg_view = SnapshotKnowledgeGraphView.from_projected_state(state)
    arg_view = SnapshotArgumentGraphView.from_projected_state(state, schema=schema)
    theory_view = SnapshotTheoryNetView.from_projected_state(state, schema=schema)
    resolved_decision_metrics = (
        decision_metrics
        if decision_metrics is not None
        else (manifest.decision_metrics if manifest else None)
    )
    cascade_view = SnapshotCascadeView(
        conformal_records=conformal_records,
        decision_metrics=resolved_decision_metrics,
    )

    if graph_reader_factory is not None:
        reader = graph_reader_factory(state, embedding_model)
    else:
        atoms = state.canonical_theory_atoms or state.theory_atoms
        relations = state.canonical_theory_relations or state.theory_relations
        reader = InMemoryEmbeddingGraphReader(
            documents=state.documents,
            chunks=state.chunks,
            entities=state.entities,
            triples=[*state.local_triples, *state.global_triples],
            theory_atoms=atoms,
            theory_relations=relations,
            entity_envelopes=state.entity_envelopes_by_id,
            entity_mentions=state.entity_mentions_by_id,
            embedding_model=embedding_model,
        )

    retrieval_view = SnapshotRetrievalView(
        graph_reader=reader,
        cost_profile=cost_profile,
    )
    temporal_view = SnapshotTemporalTrajectoryView(
        epoch_snapshots=(theory_view,),
        cost_profile=cost_profile,
    )

    return RunSnapshot(
        run_id=run_id,
        manifest=manifest,
        provenance=provenance,
        cost_profile=cost_profile,
        schema=schema,
        grounding=grounding_view,
        knowledge_graph=kg_view,
        argument_graph=arg_view,
        theory_net=theory_view,
        cascade=cascade_view,
        retrieval=retrieval_view,
        temporal_trajectory=temporal_view,
        artifact_counts_by_kind=artifact_counts_by_kind,
        loaded_artifact_ids=loaded_artifact_ids,
    )


def _normalize_external_payload(
    source: str | Path | Mapping[str, Any],
) -> tuple[dict[str, Any], str]:
    """Load and normalize an external JSON or JSON-LD prediction payload."""
    if isinstance(source, (str, Path)):
        path = Path(source)
        if not path.exists():
            raise SnapshotHydrationError(
                f"External prediction file not found: '{path}'"
            )
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SnapshotHydrationError(
                f"Failed to parse external prediction '{path}': {exc}"
            ) from exc
        if not isinstance(data, dict):
            raise SnapshotHydrationError(
                f"Expected JSON object in '{path}', got {type(data).__name__}"
            )
        default_run_id = f"external::{path.stem}"
        return data, default_run_id

    data = dict(source)
    return data, f"external::{stable_fingerprint(data)[:12]}"


def _parse_jsonld_graph(
    graph_items: Sequence[Mapping[str, Any]],
) -> tuple[
    list[L2Entity],
    list[L2Triple],
    list[TheoryAtom],
    list[TheoryRelation],
]:
    """Hydrate entities, triples, theory atoms, and relations from JSON-LD ``@graph``."""
    entities: list[L2Entity] = []
    triples: list[L2Triple] = []
    atoms: list[TheoryAtom] = []
    relations: list[TheoryRelation] = []

    for idx, item in enumerate(graph_items):
        raw_types = item.get("@type") or item.get("type") or []
        type_list = (
            [str(raw_types)]
            if isinstance(raw_types, str)
            else [str(t) for t in raw_types]
        )
        lower_types = {t.lower() for t in type_list}

        is_relation = (
            "relation" in lower_types
            or "triple" in lower_types
            or "theoryrelation" in lower_types
            or (
                ("source" in item or "subject" in item or "source_id" in item)
                and ("target" in item or "object" in item or "target_id" in item)
            )
        )
        if is_relation:
            src = str(
                item.get("source_id")
                or item.get("source")
                or item.get("subject_id")
                or item.get("subject")
                or ""
            )
            tgt = str(
                item.get("target_id")
                or item.get("target")
                or item.get("object_id")
                or item.get("object")
                or ""
            )
            rel_label = str(
                item.get("relation_type")
                or item.get("predicate")
                or item.get("relation")
                or "RELATED_TO"
            )
            conf = float(item.get("confidence", 1.0))
            if (
                "theoryrelation" in lower_types
                or "argument" in " ".join(lower_types)
                or "relation_type" in item
                or "premise_ids" in item
            ):
                premises_raw = item.get("premise_ids") or ()
                premises = tuple(str(p) for p in premises_raw)
                relations.append(
                    TheoryRelation(
                        id=(str(item["@id"]) if "@id" in item else item.get("id")),
                        source_id=src,
                        target_id=tgt,
                        premise_ids=premises,
                        undercuts_relation_id=item.get("undercuts_relation_id"),
                        relation_type=rel_label,
                        confidence=conf,
                        scope=("global" if item.get("scope") == "global" else "local"),
                    )
                )
            elif src and tgt:
                triples.append(
                    L2Triple(
                        subject_id=src,
                        predicate=rel_label,
                        object_id=tgt,
                        confidence=conf,
                        scope=("local" if item.get("scope") == "local" else "global"),
                        source_chunk_id=item.get("source_chunk_id"),
                    )
                )
            continue

        node_id = str(item.get("@id") or item.get("id") or f"ext-node-{idx}")
        label = str(
            item.get("component_type")
            or item.get("label")
            or (type_list[0] if type_list else "Concept")
        )
        name = str(item.get("name") or item.get("rdfs:label") or node_id)
        text = str(item.get("text") or item.get("formalAxiom") or name)

        if (
            "theoryatom" in lower_types
            or "component_type" in item
            or "text" in item
            or "formalAxiom" in item
            or "intensional_mode" in item
        ):
            atoms.append(
                TheoryAtom(
                    id=node_id,
                    text=text,
                    component_type=label,
                    source_chunk_id=str(item.get("source_chunk_id") or ""),
                    confidence=(
                        float(item["confidence"])
                        if item.get("confidence") is not None
                        else None
                    ),
                    intensional_mode=item.get("intensional_mode", "asserted"),
                    attributed_to=item.get("attributed_to"),
                    epistemic_status=item.get("epistemic_status"),
                    scope_type=item.get("scope_type"),
                    entity_ids=[str(eid) for eid in (item.get("entity_ids") or ())],
                )
            )
        else:
            entities.append(
                L2Entity(
                    id=node_id,
                    label=label,
                    name=name,
                    description=item.get("description"),
                    textual_envelope=item.get("textual_envelope"),
                    confidence=(
                        float(item["confidence"])
                        if item.get("confidence") is not None
                        else None
                    ),
                )
            )

    return entities, triples, atoms, relations


def load_external_prediction(
    source: str | Path | Mapping[str, Any],
    *,
    schema: SchemaConfig | None = None,
    run_id: str | None = None,
    embedding_model: EmbeddingModel | None = None,
    provenance_hashes: Mapping[str, str] | None = None,
    evaluation_regime: Literal[
        "oracle_span", "full_document_haystack", "reference_free"
    ] = "full_document_haystack",
    completeness_regime: Literal["exhaustive_cwa", "core_only_owa"] = "exhaustive_cwa",
) -> RunSnapshot:
    """Hydrate a standalone external JSON or JSON-LD prediction into a :class:`RunSnapshot`.

    Does not require ``RunManifestReader``, ``ArtifactReader``, or
    ``episteme-pipeline``. Sets ``provenance.authoritative = False`` unless
    explicit ``provenance_hashes`` containing both ``input_fingerprint`` and
    ``config_fingerprint`` are provided.

    Parameters
    ----------
    source : str or Path or Mapping of str to Any
        Filesystem path to a JSON/JSON-LD file or an already-parsed mapping.
    schema : SchemaConfig or None, optional
        Schema governing L2/L3 semantics; defaults to ``DEFAULT_SCHEMA``.
    run_id : str or None, optional
        Explicit run identifier override.
    embedding_model : EmbeddingModel or None, optional
        Optional embedding model bound to ``RetrievalView.graph_reader()``.
    provenance_hashes : Mapping of str to str or None, optional
        Optional external manifest hashes (``input_fingerprint``, ``config_fingerprint``,
        ``code_version``).
    evaluation_regime : {"oracle_span", "full_document_haystack", "reference_free"}, default "full_document_haystack"
        Evaluation input regime tag.
    completeness_regime : {"exhaustive_cwa", "core_only_owa"}, default "exhaustive_cwa"
        Completeness assumption tag.

    Returns
    -------
    RunSnapshot
        Immutable hydrated snapshot exposing all seven SRP role views.
    """
    active_schema = schema or DEFAULT_SCHEMA
    data, default_run_id = _normalize_external_payload(source)
    resolved_run_id = str(run_id or data.get("run_id") or default_run_id)

    documents = [
        L1Document.model_validate(item) for item in (data.get("documents") or ())
    ]
    chunks = [L1Chunk.model_validate(item) for item in (data.get("chunks") or ())]
    entities = [L2Entity.model_validate(item) for item in (data.get("entities") or ())]

    raw_triples = data.get("triples") or ()
    local_triples: list[L2Triple] = [
        L2Triple.model_validate(item) for item in (data.get("local_triples") or ())
    ]
    global_triples: list[L2Triple] = [
        L2Triple.model_validate(item) for item in (data.get("global_triples") or ())
    ]
    for item in raw_triples:
        triple = L2Triple.model_validate(item)
        if triple.scope == "local":
            local_triples.append(triple)
        else:
            global_triples.append(triple)

    atoms = [
        TheoryAtom.model_validate(item)
        for item in (data.get("atoms") or data.get("theory_atoms") or ())
    ]
    relations = [
        TheoryRelation.model_validate(item)
        for item in (data.get("relations") or data.get("theory_relations") or ())
    ]

    if isinstance(data.get("@graph"), list):
        ld_entities, ld_triples, ld_atoms, ld_relations = _parse_jsonld_graph(
            data["@graph"]
        )
        entities.extend(ld_entities)
        for triple in ld_triples:
            if triple.scope == "local":
                local_triples.append(triple)
            else:
                global_triples.append(triple)
        atoms.extend(ld_atoms)
        relations.extend(ld_relations)

    state = ProjectedEpistemicState(
        documents=documents,
        chunks=chunks,
        entities=entities,
        local_triples=local_triples,
        global_triples=global_triples,
        theory_atoms=atoms,
        theory_relations=relations,
        canonical_theory_atoms=atoms,
        canonical_theory_relations=relations,
    )

    hashes = dict(provenance_hashes or {})
    has_manifest_hashes = bool(
        hashes.get("input_fingerprint") and hashes.get("config_fingerprint")
    )
    provenance = ProvenanceBinding(
        run_id=resolved_run_id,
        code_version=hashes.get("code_version"),
        schema_version=active_schema.version,
        input_fingerprint=hashes.get("input_fingerprint"),
        config_fingerprint=hashes.get("config_fingerprint"),
        evaluation_regime=evaluation_regime,
        completeness_regime=completeness_regime,
        authoritative=has_manifest_hashes,
    )
    ext_conformal_records = [
        ConformalDecisionRecord.model_validate(item)
        for item in (
            data.get("conformal_records") or data.get("conformal_decisions") or ()
        )
    ]
    raw_decision_metrics = data.get("decision_metrics")
    ext_decision_metrics = (
        dict(raw_decision_metrics)
        if isinstance(raw_decision_metrics, Mapping)
        else None
    )

    return _snapshot_from_projected_state(
        run_id=resolved_run_id,
        manifest=None,
        state=state,
        schema=active_schema,
        provenance=provenance,
        cost_profile=CostLatencyProfile(),
        conformal_records=ext_conformal_records,
        decision_metrics=ext_decision_metrics,
        artifact_counts_by_kind={},
        loaded_artifact_ids=(),
        embedding_model=embedding_model,
    )


class RunSnapshotLoader:
    """Port-injected loader hydrating immutable :class:`RunSnapshot` instances.

    Follows Hexagonal Dependency Inversion strictly: callers inject
    :class:`RunManifestReader` and :class:`ArtifactReader` ports (e.g.,
    ``InMemoryRunManifestStore`` + ``InMemoryArtifactStore`` in unit tests, or
    :class:`JsonRunManifestReader` + :class:`JsonArtifactReader` created at the
    outer composition root).

    Parameters
    ----------
    manifest_reader : RunManifestReader
        Read-only run manifest port.
    artifact_reader : ArtifactReader
        Read-only artifact envelope and conformal decision port.
    embedding_model : EmbeddingModel or None, optional
        Optional embedding model bound to :class:`InMemoryEmbeddingGraphReader`.
    schema : SchemaConfig or None, optional
        Default schema governing L2/L3 projection; defaults to ``DEFAULT_SCHEMA``.
    graph_reader_factory : Callable or None, optional
        Optional custom factory constructing a :class:`GraphReader` from projected
        state (e.g., when ``[neo4j]`` or ``[pipeline]`` adapters are injected).
    """

    def __init__(
        self,
        *,
        manifest_reader: RunManifestReader,
        artifact_reader: ArtifactReader,
        embedding_model: EmbeddingModel | None = None,
        schema: SchemaConfig | None = None,
        graph_reader_factory: GraphReaderFactory | None = None,
    ) -> None:
        """Initialize the port-injected snapshot loader."""
        self.manifest_reader = manifest_reader
        self.artifact_reader = artifact_reader
        self.embedding_model = embedding_model
        self.schema = schema or DEFAULT_SCHEMA
        self.graph_reader_factory = graph_reader_factory

    @staticmethod
    def _safe_timestamp(dt: datetime | None) -> float:
        """Convert an optional datetime to a sortable UTC epoch timestamp."""
        if dt is None:
            return 0.0
        try:
            return float(dt.timestamp())
        except (OSError, OverflowError, ValueError):
            return 0.0

    def _build_parent_chain(self, manifest: RunManifest) -> list[RunManifest]:
        """Walk ``manifest.parent_run_id`` nearest-first with cycle protection."""
        chain: list[RunManifest] = [manifest]
        visited: set[str] = {manifest.run_id}
        curr_parent = manifest.parent_run_id
        while curr_parent and curr_parent not in visited:
            visited.add(curr_parent)
            parent_manifest = self.manifest_reader.read_manifest(curr_parent)
            if parent_manifest is None:
                break
            chain.append(parent_manifest)
            curr_parent = parent_manifest.parent_run_id
        return chain

    @staticmethod
    def _collect_expected_artifact_ids(
        manifest: RunManifest,
        execution_result: ExecutionResult | None,
    ) -> list[str]:
        """Collect unique artifact IDs declared by completed manifest phases and report."""
        seen: set[str] = set()
        expected: list[str] = []
        for rec in manifest.phase_records:
            if rec.status != RunStatus.COMPLETED:
                continue
            for aid in (*rec.output_artifact_ids, *rec.artifact_ids):
                if aid and aid not in seen:
                    seen.add(aid)
                    expected.append(aid)
        if execution_result is not None:
            for entry in execution_result.report.artifact_entries:
                if entry.artifact_id and entry.artifact_id not in seen:
                    seen.add(entry.artifact_id)
                    expected.append(entry.artifact_id)
        return expected

    @staticmethod
    def _verify_loaded_counts(
        *,
        run_id: str,
        manifest: RunManifest,
        envelopes: Sequence[ReadOnlyArtifactEnvelope],
        expected_ids: Sequence[str],
        execution_result: ExecutionResult | None,
    ) -> dict[str, int]:
        """Assert loaded artifact counts match manifest and report expectations."""
        loaded_by_id = {env.artifact_id: env for env in envelopes}
        missing_ids = [aid for aid in expected_ids if aid not in loaded_by_id]
        if missing_ids:
            sample = ", ".join(missing_ids[:5])
            raise SnapshotHydrationError(
                f"Run '{run_id}' is missing {len(missing_ids)} expected artifact(s) "
                f"(sample: {sample}). Silent empty-graph evaluation is forbidden."
            )

        counts = Counter(env.kind.value for env in envelopes)
        if execution_result is not None:
            expected_counts = execution_result.report.artifact_counts_by_kind
            if expected_counts:
                total_expected = sum(expected_counts.values())
                if total_expected > 0 and not envelopes:
                    raise SnapshotHydrationError(
                        f"Run '{run_id}' reported {total_expected} artifacts in "
                        "ExecutionResult.report, but ArtifactReader returned 0."
                    )
                if execution_result.report.artifact_entries:
                    entry_ids = {
                        entry.artifact_id
                        for entry in execution_result.report.artifact_entries
                    }
                    checked_counts = Counter(
                        env.kind.value
                        for env in envelopes
                        if env.artifact_id in entry_ids
                    )
                else:
                    checked_counts = counts
                for kind_name, expected_n in expected_counts.items():
                    actual_n = checked_counts.get(kind_name, 0)
                    if actual_n != expected_n:
                        raise SnapshotHydrationError(
                            f"Run '{run_id}' artifact count mismatch for kind "
                            f"'{kind_name}': report={expected_n}, loaded={actual_n}."
                        )

        completed_phases = [
            rec for rec in manifest.phase_records if rec.status == RunStatus.COMPLETED
        ]
        if completed_phases and expected_ids and not envelopes:
            raise SnapshotHydrationError(
                f"Run '{run_id}' has completed phase artifacts declared in manifest, "
                "but loaded 0 envelopes."
            )
        return dict(sorted(counts.items()))

    async def load_snapshot(
        self,
        run_id: str,
        *,
        execution_result: ExecutionResult | None = None,
        schema: SchemaConfig | None = None,
        evaluation_regime: Literal[
            "oracle_span", "full_document_haystack", "reference_free"
        ] = "full_document_haystack",
        completeness_regime: Literal[
            "exhaustive_cwa", "core_only_owa"
        ] = "exhaustive_cwa",
    ) -> RunSnapshot:
        """Hydrate an immutable :class:`RunSnapshot` for ``run_id``.

        Parameters
        ----------
        run_id : str
            Target pipeline run identifier.
        execution_result : ExecutionResult or None, optional
            Optional live execution result whose ``report.artifact_counts_by_kind``
            and ``artifact_entries`` are cross-checked against loaded artifacts.
        schema : SchemaConfig or None, optional
            Optional schema override; defaults to ``self.schema``.
        evaluation_regime : {"oracle_span", "full_document_haystack", "reference_free"}, default "full_document_haystack"
            Evaluation input regime tag recorded in ``ProvenanceBinding``.
        completeness_regime : {"exhaustive_cwa", "core_only_owa"}, default "exhaustive_cwa"
            Completeness assumption tag recorded in ``ProvenanceBinding``.

        Returns
        -------
        RunSnapshot
            Immutable run snapshot exposing all seven SRP role views.

        Raises
        ------
        SnapshotHydrationError
            If the manifest is missing or loaded artifact counts fail verification.
        """
        active_schema = schema or self.schema
        manifest = self.manifest_reader.read_manifest(run_id)
        if (
            manifest is None
            and execution_result is not None
            and execution_result.manifest.run_id == run_id
        ):
            manifest = execution_result.manifest
        if manifest is None:
            raise SnapshotHydrationError(
                f"RunManifest for run_id='{run_id}' not found in manifest_reader."
            )

        envelopes = list(await self.artifact_reader.list_run_artifacts(run_id))
        by_id: dict[str, ReadOnlyArtifactEnvelope] = {
            env.artifact_id: env for env in envelopes
        }

        parent_chain = self._build_parent_chain(manifest)
        run_depth: dict[str, int] = {
            m.run_id: depth for depth, m in enumerate(parent_chain)
        }
        phase_order: dict[str, int] = {}
        for m in parent_chain:
            for rec in m.phase_records:
                phase_order.setdefault(rec.phase_name, rec.phase_ordinal)

        expected_ids = self._collect_expected_artifact_ids(manifest, execution_result)
        missing_ids = [aid for aid in expected_ids if aid not in by_id]
        if missing_ids:
            for ancestor in parent_chain[1:]:
                if not missing_ids:
                    break
                ancestor_envs = await self.artifact_reader.list_run_artifacts(
                    ancestor.run_id
                )
                ancestor_by_id = {env.artifact_id: env for env in ancestor_envs}
                still_missing: list[str] = []
                for aid in missing_ids:
                    fetched = ancestor_by_id.get(aid)
                    if fetched is not None:
                        by_id[aid] = fetched
                        envelopes.append(fetched)
                    else:
                        still_missing.append(aid)
                missing_ids = still_missing

        for aid in missing_ids:
            if aid not in by_id:
                fetched = await self.artifact_reader.get_artifact(aid)
                if fetched is not None:
                    by_id[aid] = fetched
                    envelopes.append(fetched)

        counts_by_kind = self._verify_loaded_counts(
            run_id=run_id,
            manifest=manifest,
            envelopes=envelopes,
            expected_ids=expected_ids,
            execution_result=execution_result,
        )

        # Sort oldest-to-newest so ReadOnlyArtifactCollection's last-writer-wins
        # preserves the newest child-run, refinement_pass, and phase_ordinal artifact.
        ordered_envelopes = sorted(
            envelopes,
            key=lambda env: (
                -run_depth.get(env.run_id, 10**6),
                env.provenance.refinement_pass,
                phase_order.get(env.phase_name, 10**9),
                self._safe_timestamp(env.created_at),
                env.artifact_id,
            ),
        )

        projected = ArtifactStateProjector.project_full_state(
            ordered_envelopes,
            schema=active_schema,
        )
        conformal_records = list(
            await self.artifact_reader.list_conformal_decisions(run_id)
        )
        cost_profile, usage_authoritative = _build_cost_profile(
            manifest, conformal_records
        )

        provenance = ProvenanceBinding(
            run_id=run_id,
            code_version=manifest.pipeline_version,
            schema_version=manifest.schema_version or active_schema.version,
            input_fingerprint=manifest.input_fingerprint,
            config_fingerprint=manifest.config_fingerprint,
            method_fingerprints=dict(manifest.method_fingerprints),
            prompts_fingerprints=dict(manifest.prompts_fingerprints),
            post_forward_lineage_fingerprints=dict(
                manifest.post_forward_lineage_fingerprints
            ),
            curation_ledger_fingerprint=manifest.curation_ledger_fingerprint,
            evaluation_regime=evaluation_regime,
            completeness_regime=completeness_regime,
            authoritative=usage_authoritative,
        )

        return _snapshot_from_projected_state(
            run_id=run_id,
            manifest=manifest,
            state=projected,
            schema=active_schema,
            provenance=provenance,
            cost_profile=cost_profile,
            conformal_records=conformal_records,
            artifact_counts_by_kind=counts_by_kind,
            loaded_artifact_ids=tuple(sorted(by_id)),
            embedding_model=self.embedding_model,
            graph_reader_factory=self.graph_reader_factory,
        )

    def load_from_external_prediction(
        self,
        source: str | Path | Mapping[str, Any],
        *,
        schema: SchemaConfig | None = None,
        run_id: str | None = None,
        provenance_hashes: Mapping[str, str] | None = None,
        evaluation_regime: Literal[
            "oracle_span", "full_document_haystack", "reference_free"
        ] = "full_document_haystack",
        completeness_regime: Literal[
            "exhaustive_cwa", "core_only_owa"
        ] = "exhaustive_cwa",
    ) -> RunSnapshot:
        """Delegate external JSON/JSON-LD prediction hydration using loader defaults."""
        return load_external_prediction(
            source,
            schema=schema or self.schema,
            run_id=run_id,
            embedding_model=self.embedding_model,
            provenance_hashes=provenance_hashes,
            evaluation_regime=evaluation_regime,
            completeness_regime=completeness_regime,
        )


__all__ = [
    "GraphReaderFactory",
    "RunSnapshotLoader",
    "load_external_prediction",
]
