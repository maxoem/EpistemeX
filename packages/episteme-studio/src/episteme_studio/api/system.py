"""System endpoints for health, capabilities, and contract discovery."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version
from importlib.util import find_spec
from typing import Any

from episteme_contracts.artifact_payloads import PAYLOAD_CLASS_BY_KIND
from episteme_contracts.curation import EpistemicCurationLedger
from episteme_contracts.evaluation import (
    ConformalDecisionRecord,
    EvaluationDomain,
    EvaluationJudgment,
    EvaluationReport,
    GraphAlignment,
    ScenarioSummary,
    VerificationVerdictSummary,
)
from episteme_contracts.protocols.evaluation import (
    ArgumentGraphView,
    CascadeView,
    GroundingView,
    KnowledgeGraphView,
    RetrievalView,
    TemporalTrajectoryView,
    TheoryNetView,
)
from episteme_contracts.runs import CANONICAL_FORWARD_STAGES, RunUsageSummary
from episteme_contracts.schema import (
    EpistemicStatus,
    IntensionalMode,
    ScopeType,
    StructuralRelationType,
)
from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from episteme_studio.api.deps import (
    get_config_service,
    get_engine_settings_service,
    get_evaluation_service,
    get_metric_service,
    get_overlay_service,
    get_settings,
)
from episteme_studio.domain.metrics import MetricDescriptor
from episteme_studio.ports.read import MetricRegistryPort, OverlayRegistryPort
from episteme_studio.services.config_service import ConfigService
from episteme_studio.services.engine_settings_service import EngineSettingsService
from episteme_studio.services.evaluation_service import EvaluationService
from episteme_studio.settings import StudioSettings

router = APIRouter(tags=["system"])


class HealthResponse(BaseModel):
    """Return the liveness status and cache telemetry of Studio."""

    status: str = "ok"
    caches: dict[str, dict[str, int | float]] = Field(default_factory=dict)


class PackageCapability(BaseModel):
    """Describe an optional runtime dependency or local backend."""

    available: bool
    version: str | None = None


class CapabilitiesResponse(BaseModel):
    """Describe active backends, installed integrations, and graph overlays."""

    artifacts: bool
    neo4j: bool
    execution: bool
    overlays: list[str]
    packages: dict[str, PackageCapability]


class StageDescriptor(BaseModel):
    """Identify a canonical forward stage."""

    ordinal: int
    key: str
    label: str


class ContractsManifest(BaseModel):
    """Expose ontology and tool contracts to the Studio workbench."""

    stages: list[StageDescriptor]
    active_schema: dict[str, Any] = Field(serialization_alias="schema")
    pipeline_config_schema: dict[str, Any] | None
    ontology: dict[str, list[str]]
    overlays: list[str]
    metrics: list[MetricDescriptor]
    evaluation: dict[str, Any]
    payload_schemas: dict[str, dict[str, Any]]
    sidecar_schemas: dict[str, dict[str, Any]]


def _package(name: str, available: bool | None = None) -> PackageCapability:
    """Read installed distribution metadata without importing the integration."""
    if available is None:
        try:
            available = find_spec(name.replace("-", "_")) is not None
        except (ImportError, ValueError):
            available = False
    try:
        installed_version = version(name)
    except PackageNotFoundError:
        installed_version = None
    return PackageCapability(available=available, version=installed_version)


@router.get("/api/health", response_model=HealthResponse)
async def get_health(request: Request) -> HealthResponse:
    """Return liveness and bounded LRU cache statistics."""
    from episteme_studio.api.deps import read_app_state

    overlay_service = read_app_state(request.app.state, lambda s: s.overlay_service)
    metric_service = read_app_state(request.app.state, lambda s: s.metric_service)
    caches: dict[str, dict[str, int | float]] = {}
    if overlay_service is not None:
        caches["overlays"] = overlay_service.cache_stats()
    if metric_service is not None:
        caches["metrics"] = metric_service.cache_stats()
    return HealthResponse(status="ok", caches=caches)


@router.get("/api/capabilities", response_model=CapabilitiesResponse)
async def get_capabilities(
    request: Request,
    settings: StudioSettings = Depends(get_settings),
    overlays: OverlayRegistryPort = Depends(get_overlay_service),
    config: ConfigService = Depends(get_config_service),
    evaluation: EvaluationService = Depends(get_evaluation_service),
) -> CapabilitiesResponse:
    """Return the runtime feature flags and versions of available packages."""
    artifacts_available = (
        settings.artifacts_dir.is_dir()
        or any(path.is_dir() for path in settings.extra_artifacts_dirs)
        or settings.demo_mode
    )
    neo4j_available = bool(request.app.state.neo4j_available)
    pipeline_available = config.adapter is not None
    return CapabilitiesResponse(
        artifacts=artifacts_available,
        neo4j=neo4j_available,
        execution=pipeline_available
        and settings.execution_enabled
        and not settings.read_only,
        overlays=overlays.list_registered_kinds(),
        packages={
            "artifacts": _package("episteme-contracts", artifacts_available),
            "neo4j": _package("neo4j"),
            "pipeline_worker": _package("episteme-pipeline", pipeline_available),
            "eval_worker": _package("episteme-eval", evaluation.worker is not None),
            "formal_plugin": _package("episteme-formal"),
            "worldmodel_plugin": _package("episteme-worldmodel"),
        },
    )


@router.get("/api/contracts/manifest", response_model=ContractsManifest)
async def get_contracts_manifest(
    engine: EngineSettingsService = Depends(get_engine_settings_service),
    config: ConfigService = Depends(get_config_service),
    overlays: OverlayRegistryPort = Depends(get_overlay_service),
    metrics: MetricRegistryPort = Depends(get_metric_service),
    evaluation: EvaluationService = Depends(get_evaluation_service),
) -> ContractsManifest:
    """Return canonical schemas and descriptors from the active registries."""
    mapper = await engine.get_schema_mapper()
    schema = mapper.to_dict()
    schema["predicate_aliases"] = mapper.predicate_aliases
    return ContractsManifest(
        stages=[
            StageDescriptor(ordinal=ordinal, key=key, label=label)
            for ordinal, key, label in CANONICAL_FORWARD_STAGES
        ],
        active_schema=schema,
        pipeline_config_schema=await run_in_threadpool(config.describe_schema),
        ontology={
            enum.__name__: [item.value for item in enum]
            for enum in (
                ScopeType,
                EpistemicStatus,
                IntensionalMode,
                StructuralRelationType,
            )
        },
        overlays=overlays.list_registered_kinds(),
        metrics=await metrics.list_descriptors(),
        evaluation={
            "domains": list(EvaluationDomain),
            "role_views": [
                view.__name__
                for view in (
                    GroundingView,
                    KnowledgeGraphView,
                    ArgumentGraphView,
                    TheoryNetView,
                    CascadeView,
                    RetrievalView,
                    TemporalTrajectoryView,
                )
            ],
            **(
                await run_in_threadpool(evaluation.worker.describe_registry)
                if evaluation.worker
                else {}
            ),
        },
        payload_schemas={
            kind.value: model.model_json_schema()
            for kind, model in PAYLOAD_CLASS_BY_KIND.items()
        },
        sidecar_schemas={
            model.__name__: model.model_json_schema()
            for model in (
                EvaluationReport,
                GraphAlignment,
                RunUsageSummary,
                ConformalDecisionRecord,
                EpistemicCurationLedger,
                EvaluationJudgment,
                VerificationVerdictSummary,
                ScenarioSummary,
            )
        },
    )


@router.get("/api/schema")
async def get_schema(
    engine_service: EngineSettingsService = Depends(get_engine_settings_service),
) -> dict[str, Any]:
    """Return the active ontology used by graph projections."""
    mapper = await engine_service.get_schema_mapper()
    return mapper.to_dict()
