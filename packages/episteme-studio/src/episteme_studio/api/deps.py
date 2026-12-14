"""FastAPI dependency providers for composed Studio services."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

from fastapi import Request

from episteme_studio.ports.read import CatalogIndexPort
from episteme_studio.runtime.broker import EventBroker
from episteme_studio.services.config_service import ConfigService
from episteme_studio.services.engine_settings_service import EngineSettingsService
from episteme_studio.services.evaluation_service import EvaluationService
from episteme_studio.services.graph_service import GraphService
from episteme_studio.services.metric_service import MetricService
from episteme_studio.services.overlay_service import OverlayService
from episteme_studio.services.review_service import ReviewService
from episteme_studio.services.run_service import RunService
from episteme_studio.settings import StudioSettings


def read_app_state(
    state: Any,
    reader: Callable[[Any], Any],
    default: Any = None,
) -> Any:
    """Safely read an explicit attribute from FastAPI ``app.state``."""
    try:
        return reader(state)
    except AttributeError:
        return default


def get_settings(request: Request) -> StudioSettings:
    """Retrieve StudioSettings stored on the FastAPI application state.

    Parameters
    ----------
    request : Request
        Incoming request.

    Returns
    -------
    StudioSettings
        The active configuration.
    """
    return cast(StudioSettings, request.app.state.settings)


def get_broker(request: Request) -> EventBroker:
    """Return the composed event broker."""
    return cast(EventBroker, request.app.state.broker)


def get_run_service(request: Request) -> RunService:
    """Return the composed run service."""
    return cast(RunService, request.app.state.run_service)


def get_graph_service(request: Request) -> GraphService:
    """Return the composed graph service."""
    return cast(GraphService, request.app.state.graph_service)


def get_overlay_service(request: Request) -> OverlayService:
    """Return the composed overlay service."""
    return cast(OverlayService, request.app.state.overlay_service)


def get_config_service(request: Request) -> ConfigService:
    """Return the composed configuration service."""
    return cast(ConfigService, request.app.state.config_service)


def get_metric_service(request: Request) -> MetricService:
    """Return the composed metric service."""
    return cast(MetricService, request.app.state.metric_service)


def get_engine_settings_service(request: Request) -> EngineSettingsService:
    """Return the composed engine settings service."""
    return cast(EngineSettingsService, request.app.state.engine_settings_service)


def get_evaluation_service(request: Request) -> EvaluationService:
    """Return the composed evaluation service."""
    return cast(EvaluationService, request.app.state.evaluation_service)


def get_catalog_reader(request: Request) -> CatalogIndexPort:
    """Return the composed catalog index port."""
    return cast(CatalogIndexPort, request.app.state.catalog_reader)


def get_review_service(request: Request) -> ReviewService:
    """Return the composed unified HITL review service."""
    return cast(ReviewService, request.app.state.review_service)
