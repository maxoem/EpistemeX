"""API endpoints for engine settings, schema customization, and open-vocabulary predicate resolution."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import ValidationError

from episteme_studio.api.deps import get_engine_settings_service, get_settings
from episteme_studio.api.errors import StudioProblemException
from episteme_studio.domain.engine import (
    DecisionEngineStatusResponse,
    DecisionTestRequest,
    DecisionTestResponse,
    EngineSettings,
    EngineSettingsPatch,
    OntologyRestoreRequest,
    OntologyRevisionDetail,
    OntologyRevisionSummary,
    OntologyValidateRequest,
    OntologyValidateResponse,
    OntologyViolationsResponse,
    PredicateMapping,
    UnmappedPredicateInfo,
)
from episteme_studio.services.engine_settings_service import EngineSettingsService
from episteme_studio.settings import StudioSettings

router = APIRouter(prefix="/api/engine", tags=["engine"])


@router.get("/settings", response_model=EngineSettings)
async def get_engine_settings(
    service: EngineSettingsService = Depends(get_engine_settings_service),
) -> EngineSettings:
    """Retrieve the active engine settings, including ontology schema, aliases, and model defaults.

    Returns
    -------
    EngineSettings
        Active engine settings.
    """
    return await service.get_settings()


@router.put("/settings", response_model=EngineSettings)
async def update_engine_settings(
    patch: EngineSettingsPatch,
    service: EngineSettingsService = Depends(get_engine_settings_service),
    settings: StudioSettings = Depends(get_settings),
) -> EngineSettings:
    """Update and persist engine settings (schema modifications, aliases, model defaults).

    Parameters
    ----------
    patch : EngineSettingsPatch
        Partial configuration update.
    service : EngineSettingsService
        Injected engine settings service.
    settings : StudioSettings
        Injected application settings.

    Returns
    -------
    EngineSettings
        Persisted engine settings.

    Raises
    ------
    StudioProblemException
        If the instance is operating in read-only mode.
    """
    if settings.read_only:
        raise StudioProblemException(
            type="read-only-mode",
            title="Read-Only Mode",
            status=403,
            detail="Updating engine settings is disabled on this read-only instance.",
            instance="/api/engine/settings",
        )
    return await service.update_settings(patch)


@router.post("/settings/reset", response_model=EngineSettings)
async def reset_engine_settings(
    service: EngineSettingsService = Depends(get_engine_settings_service),
    settings: StudioSettings = Depends(get_settings),
) -> EngineSettings:
    """Reset engine settings back to pipeline factory defaults.

    Parameters
    ----------
    service : EngineSettingsService
        Injected engine settings service.
    settings : StudioSettings
        Injected application settings.

    Returns
    -------
    EngineSettings
        Clean factory engine settings.

    Raises
    ------
    StudioProblemException
        If the instance is operating in read-only mode.
    """
    if settings.read_only:
        raise StudioProblemException(
            type="read-only-mode",
            title="Read-Only Mode",
            status=403,
            detail="Resetting engine settings is disabled on this read-only instance.",
            instance="/api/engine/settings/reset",
        )
    return await service.reset_settings()


@router.get("/schema")
async def get_engine_schema(
    service: EngineSettingsService = Depends(get_engine_settings_service),
) -> dict[str, Any]:
    """Retrieve the serialized ontology dictionary for the active engine schema.

    Returns
    -------
    dict of str to Any
        Active ontology specification with definitions, polarities, partitions, and aliases.
    """
    mapper = await service.get_schema_mapper()
    return mapper.to_dict()


@router.get("/unmapped-predicates", response_model=list[UnmappedPredicateInfo])
async def get_unmapped_predicates(
    service: EngineSettingsService = Depends(get_engine_settings_service),
) -> list[UnmappedPredicateInfo]:
    """Retrieve unmapped predicates observed in historical runs.

    Returns
    -------
    list of UnmappedPredicateInfo
        Aggregated unmapped predicates and frequencies.
    """
    return await service.discover_unmapped_predicates()


@router.post("/map-predicate", response_model=EngineSettings)
async def map_unmapped_predicate(
    mapping: PredicateMapping,
    service: EngineSettingsService = Depends(get_engine_settings_service),
    settings: StudioSettings = Depends(get_settings),
) -> EngineSettings:
    """Assign an open-vocabulary predicate to a dialectical polarity or canonical relation.

    Parameters
    ----------
    mapping : PredicateMapping
        Predicate mapping rule.

    Returns
    -------
    EngineSettings
        Updated engine settings reflecting the new mapping.
    """
    if settings.read_only:
        raise StudioProblemException(
            type="read-only-mode",
            title="Read-Only Mode",
            status=403,
            detail="Mapping predicates is disabled on this read-only instance.",
            instance="/api/engine/map-predicate",
        )
    return await service.map_predicate(mapping)


@router.get("/decision/status", response_model=DecisionEngineStatusResponse)
async def get_decision_engine_status(
    service: EngineSettingsService = Depends(get_engine_settings_service),
) -> DecisionEngineStatusResponse:
    """Retrieve hardware capabilities, MLX status, and checkpoint cache state for the Decision Engine.

    Returns
    -------
    DecisionEngineStatusResponse
        Status and discovery report.
    """
    return await service.get_decision_status()


@router.post("/decision/test", response_model=DecisionTestResponse)
async def test_decision_engine(
    request: DecisionTestRequest,
    service: EngineSettingsService = Depends(get_engine_settings_service),
) -> DecisionTestResponse:
    """Execute an isolated sandboxed test of a System 1 decision primitive.

    Parameters
    ----------
    request : DecisionTestRequest
        Sandbox test payload.

    Returns
    -------
    DecisionTestResponse
        Decision evaluation result.
    """
    return await service.test_decision(request)


@router.get("/ontology/revisions", response_model=list[OntologyRevisionSummary])
async def list_ontology_revisions(
    schema_name: str = Query(default="default"),
    item_type: str | None = Query(default=None),
    item_id: str | None = Query(default=None),
    service: EngineSettingsService = Depends(get_engine_settings_service),
) -> list[OntologyRevisionSummary]:
    """List chronological ontology revisions and computed per-item diffs.

    Parameters
    ----------
    schema_name : str, default 'default'
        Named ontology stream identifier.
    item_type : str or None, optional
        Optional item category filter (e.g. ``'node'``, ``'relation'``, ``'alias'``).
    item_id : str or None, optional
        Optional ontology item identifier filter.

    Returns
    -------
    list of OntologyRevisionSummary
        Chronological revision entries matching the optional item filters.
    """
    try:
        return await service.list_ontology_revisions(
            schema_name=schema_name,
            item_type=item_type,
            item_id=item_id,
        )
    except ValueError as exc:
        raise StudioProblemException(
            type="invalid-schema-name",
            title="Invalid Ontology Schema Name",
            status=400,
            detail=str(exc),
            instance="/api/engine/ontology/revisions",
        ) from exc


@router.get("/ontology/revisions/{revision_id}", response_model=OntologyRevisionDetail)
async def get_ontology_revision(
    revision_id: str,
    service: EngineSettingsService = Depends(get_engine_settings_service),
) -> OntologyRevisionDetail:
    """Retrieve an immutable ``SchemaRevision`` snapshot and its associated run count.

    Parameters
    ----------
    revision_id : str
        Content-addressed revision identifier.

    Returns
    -------
    OntologyRevisionDetail
        Full immutable revision snapshot and run usage count.

    Raises
    ------
    StudioProblemException
        If ``revision_id`` does not exist.
    """
    detail = await service.get_ontology_revision(revision_id)
    if detail is None:
        raise StudioProblemException(
            type="ontology-revision-not-found",
            title="Ontology Revision Not Found",
            status=404,
            detail=f"Ontology revision '{revision_id}' was not found.",
            instance=f"/api/engine/ontology/revisions/{revision_id}",
        )
    return detail


@router.post(
    "/ontology/revisions/{revision_id}/restore",
    response_model=OntologyRevisionDetail,
)
async def restore_ontology_revision(
    revision_id: str,
    request: OntologyRestoreRequest | None = None,
    service: EngineSettingsService = Depends(get_engine_settings_service),
    settings: StudioSettings = Depends(get_settings),
) -> OntologyRevisionDetail:
    """Create a new head revision restoring ``revision_id`` without overwriting history.

    Parameters
    ----------
    revision_id : str
        Historical revision identifier to restore.
    request : OntologyRestoreRequest or None, optional
        Optional stream name and commit message override.

    Returns
    -------
    OntologyRevisionDetail
        Newly created head revision snapshot.

    Raises
    ------
    StudioProblemException
        If the instance is in read-only mode (403) or the revision is not found (404).
    """
    if settings.read_only:
        raise StudioProblemException(
            type="read-only-mode",
            title="Read-Only Mode",
            status=403,
            detail="Restoring ontology revisions is disabled on this read-only instance.",
            instance=f"/api/engine/ontology/revisions/{revision_id}/restore",
        )
    payload = request or OntologyRestoreRequest()
    try:
        return await service.restore_ontology_revision(
            revision_id,
            schema_name=payload.schema_name,
            message=payload.message,
        )
    except ValueError as exc:
        raise StudioProblemException(
            type="invalid-ontology-identifier",
            title="Invalid Ontology Identifier",
            status=400,
            detail=str(exc),
            instance=f"/api/engine/ontology/revisions/{revision_id}/restore",
        ) from exc
    except KeyError as exc:
        raise StudioProblemException(
            type="ontology-revision-not-found",
            title="Ontology Revision Not Found",
            status=404,
            detail=f"Ontology revision '{revision_id}' was not found.",
            instance=f"/api/engine/ontology/revisions/{revision_id}/restore",
        ) from exc


@router.post("/ontology/validate", response_model=OntologyValidateResponse)
async def validate_ontology(
    request: OntologyValidateRequest | None = None,
    service: EngineSettingsService = Depends(get_engine_settings_service),
) -> OntologyValidateResponse:
    """Validate a draft or active ``SchemaConfig`` using pure TBox checks.

    Parameters
    ----------
    request : OntologyValidateRequest or None, optional
        Optional draft schema payload; validates active schema when omitted.
    service : EngineSettingsService
        Injected engine settings service.

    Returns
    -------
    OntologyValidateResponse
        TBox diagnostics, severity counts, and deterministic schema fingerprint.

    Raises
    ------
    StudioProblemException
        If the submitted ``schema_config`` fails Pydantic structural validation.
    """
    payload = request or OntologyValidateRequest()
    try:
        return await service.validate_ontology(payload.schema_config)
    except ValidationError as exc:
        raise StudioProblemException(
            type="invalid-ontology-schema",
            title="Invalid Ontology Schema",
            status=422,
            detail=str(exc),
            instance="/api/engine/ontology/validate",
        ) from exc


@router.get("/ontology/violations", response_model=OntologyViolationsResponse)
async def get_ontology_violations(
    run_id: str | None = Query(default=None),
    schema_fingerprint: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=200),
    service: EngineSettingsService = Depends(get_engine_settings_service),
) -> OntologyViolationsResponse:
    """Aggregate persisted ``ValidationViolationDetected`` counts from run artifacts.

    Parameters
    ----------
    run_id : str or None, optional
        Optional run identifier filter.
    schema_fingerprint : str or None, optional
        Optional schema fingerprint filter.
    limit : int, default 25
        Maximum number of recent runs to inspect when ``run_id`` is omitted.
    service : EngineSettingsService
        Injected engine settings service.

    Returns
    -------
    OntologyViolationsResponse
        Aggregated violation counts by rule and severity plus recent samples.
    """
    return await service.get_ontology_violations(
        run_id=run_id,
        schema_fingerprint=schema_fingerprint,
        limit=limit,
    )
