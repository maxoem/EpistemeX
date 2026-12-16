"""Lifespan context manager for application setup and teardown."""

from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.util import find_spec
from pathlib import Path
from typing import TYPE_CHECKING, Any

from episteme_contracts.schema_revisions import SchemaRevision
from fastapi import FastAPI

from episteme_studio.adapters.artifact_reader import ArtifactReader
from episteme_studio.adapters.engine_storage import FileEngineSettingsStorage
from episteme_studio.adapters.evaluation.benchmark_catalog import BenchmarkCatalogReader
from episteme_studio.adapters.evaluation.curation_bridge import EvaluationCurationBridge
from episteme_studio.adapters.evaluation.report_reader import EvaluationReportReader
from episteme_studio.adapters.neo4j_reader import Neo4jReader
from episteme_studio.adapters.ontology_registry import FileOntologyRegistry
from episteme_studio.adapters.review_reader import ReviewQueueReader
from episteme_studio.api.deps import read_app_state
from episteme_studio.runtime.broker import EventBroker
from episteme_studio.runtime.executor import PipelineExecutor
from episteme_studio.runtime.registry import RunRegistry
from episteme_studio.services.config_service import ConfigService
from episteme_studio.services.engine_settings_service import EngineSettingsService
from episteme_studio.services.evaluation_service import EvaluationService
from episteme_studio.services.graph_service import GraphService
from episteme_studio.services.metric_service import MetricService
from episteme_studio.services.overlay_service import OverlayService
from episteme_studio.services.review_service import ReviewService
from episteme_studio.services.run_service import RunService

if TYPE_CHECKING:
    from episteme_studio.settings import StudioSettings


def package_available(module_name: str) -> bool:
    """Check whether a top-level integration can be discovered without loading it."""
    try:
        return find_spec(module_name) is not None
    except (ImportError, ValueError):
        return False


def _build_demo_engine_storage_and_registry(
    state: Any,
) -> tuple[FileEngineSettingsStorage, FileOntologyRegistry]:
    """Create an isolated temp demo workspace seeded with Festinger ontology fixtures."""
    from episteme_studio.domain.engine import EngineSettings
    from episteme_studio.fixtures import get_fixture_ontology_dir

    demo_workspace = Path(tempfile.mkdtemp(prefix="episteme-studio-demo-"))
    state._demo_temp_dir = demo_workspace
    ontology_dir = demo_workspace / "ontology"
    fixture_ontology_dir = get_fixture_ontology_dir()
    if fixture_ontology_dir.is_dir():
        shutil.copytree(fixture_ontology_dir, ontology_dir, dirs_exist_ok=True)
    else:
        ontology_dir.mkdir(parents=True, exist_ok=True)

    settings_path = demo_workspace / ".pipeline_engine_settings.json"
    head_file = ontology_dir / "heads" / "default.json"
    if head_file.is_file():
        head_doc = json.loads(head_file.read_text(encoding="utf-8"))
        head_id = head_doc.get("head_revision_id")
        if isinstance(head_id, str) and head_id:
            rev_file = ontology_dir / "revisions" / f"{head_id}.json"
            if rev_file.is_file():
                rev = SchemaRevision.model_validate_json(
                    rev_file.read_text(encoding="utf-8")
                )
                seeded = EngineSettings(
                    schema_config=rev.schema_config.model_dump(mode="json"),
                    schema_revision_id=rev.revision_id,
                    predicate_aliases={
                        k: v.model_dump(mode="json")
                        for k, v in rev.schema_config.predicate_aliases.items()
                    },
                )
                settings_path.write_text(
                    seeded.model_dump_json(indent=2), encoding="utf-8"
                )

    return FileEngineSettingsStorage(settings_path), FileOntologyRegistry(ontology_dir)


def compose_services(app: FastAPI, settings: StudioSettings) -> None:
    """Bind the application catalog, services, and optional worker adapters.

    Parameters
    ----------
    app : FastAPI
        Application whose dependency providers consume the composed ports.
    settings : StudioSettings
        Runtime configuration for this Studio instance.
    """
    state = app.state
    state.settings = settings
    state.broker = EventBroker()
    state.registry = RunRegistry()
    state.neo4j_driver = None
    state.neo4j_available = False
    state._demo_temp_dir = None
    reader = ArtifactReader(
        runs_dir=settings.runs_dir,
        artifacts_dir=settings.artifacts_dir,
        langfuse_host=settings.langfuse_host,
        extra_runs_dirs=settings.extra_runs_dirs,
        extra_artifacts_dirs=settings.extra_artifacts_dirs,
    )
    state.catalog_reader = reader

    pipeline_config = None
    resolve_engine = None
    if package_available("episteme_pipeline"):
        from episteme_studio.adapters.pipeline_config_worker import (
            LivePipelineConfigAdapter,
            resolve_live_decision_engine,
        )

        pipeline_config = LivePipelineConfigAdapter()
        resolve_engine = resolve_live_decision_engine
    state.executor = (
        PipelineExecutor(state.registry, state.broker)
        if pipeline_config is not None
        else None
    )
    state.config_service = ConfigService(adapter=pipeline_config, reader=reader)
    state.run_service = RunService(
        reader=reader,
        registry=state.registry,
        executor=state.executor,
        config_service=state.config_service,
        settings=settings,
    )
    state.graph_service = GraphService(
        reader=reader,
        projection=reader,
        default_budget=settings.node_budget,
        query_timeout_seconds=settings.query_timeout_seconds,
    )
    state.overlay_service = OverlayService(
        max_entries=settings.overlay_cache_max_entries,
        ttl_seconds=settings.overlay_cache_ttl_seconds,
    )
    state.metric_service = MetricService(
        max_executions=settings.metric_cache_max_entries,
        ttl_seconds=settings.metric_cache_ttl_seconds,
    )
    if settings.demo_mode:
        engine_storage, ontology_registry = _build_demo_engine_storage_and_registry(
            state
        )
    else:
        engine_storage = FileEngineSettingsStorage(
            settings.runs_dir.parent / ".pipeline_engine_settings.json"
            if settings.runs_dir
            else None
        )
        ontology_registry = FileOntologyRegistry(
            settings.runs_dir.parent / ".episteme" / "ontology"
            if settings.runs_dir
            else None
        )
    state.engine_settings_service = EngineSettingsService(
        storage=engine_storage,
        ontology_registry=ontology_registry,
        reader=reader,
        settings=settings,
        decision_resolver=resolve_engine,
    )
    extra_reports_dirs = list(settings.extra_reports_dirs)
    if settings.demo_mode:
        from episteme_studio.fixtures import get_fixture_reports_dir

        fixture_reports_dir = get_fixture_reports_dir()
        if (
            fixture_reports_dir.is_dir()
            and fixture_reports_dir not in extra_reports_dirs
        ):
            extra_reports_dirs.append(fixture_reports_dir)
    evaluation_reader = EvaluationReportReader(
        reports_dir=settings.reports_dir,
        extra_reports_dirs=extra_reports_dirs,
        catalog=reader,
    )
    benchmarks = BenchmarkCatalogReader()
    ledger = EvaluationCurationBridge(settings.reports_dir)
    evaluation_worker = None
    if package_available("episteme_eval"):
        from episteme_studio.adapters.evaluation.job_worker import EvaluationWorker

        evaluation_worker = EvaluationWorker(
            reports=evaluation_reader,
            benchmarks=benchmarks,
            ledger=ledger,
            eval_data_dir=benchmarks.eval_data_dir,
            settings=settings,
            can_run_stage_ablation=pipeline_config is not None,
        )
    state.evaluation_service = EvaluationService(
        reports=evaluation_reader,
        benchmarks=benchmarks,
        ledger=ledger,
        reader=reader,
        reports_dir=settings.reports_dir,
        settings=settings,
        worker=evaluation_worker,
    )
    curation_root = settings.reports_dir or settings.runs_dir or settings.artifacts_dir
    state.review_service = ReviewService(
        port=ReviewQueueReader(
            catalog=reader,
            reports=evaluation_reader,
            storage_root=curation_root,
        )
    )


def bind_neo4j_reader(app: FastAPI, database: str | None) -> None:
    """Refresh graph and metric ports after a Neo4j connection changes."""
    driver = app.state.neo4j_driver
    reader = Neo4jReader(driver, database=database) if driver is not None else None
    app.state.graph_service.set_neo4j_reader(reader)
    app.state.metric_service.set_neo4j_reader(reader)


def create_lifespan(settings: StudioSettings):
    """Factory creating a FastAPI lifespan context manager with configured settings.

    Parameters
    ----------
    settings : StudioSettings
        The runtime settings for the studio instance.

    Returns
    -------
    Callable
        An async context manager suitable for FastAPI(lifespan=...).
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Attach optional runtime resources and shut them down on exit."""
        # Neo4j AsyncDriver management (M6)
        driver = read_app_state(app.state, lambda s: s.neo4j_driver)
        if driver is None and settings.neo4j_url:
            try:
                import asyncio

                from neo4j import AsyncGraphDatabase

                auth = (
                    (settings.neo4j_user, settings.neo4j_password)
                    if settings.neo4j_user
                    else None
                )
                driver = AsyncGraphDatabase.driver(settings.neo4j_url, auth=auth)
                app.state.neo4j_driver = driver
                try:
                    async with asyncio.timeout(2.0):
                        await driver.verify_connectivity()
                    app.state.neo4j_available = True
                except Exception:  # noqa: BLE001 baseline
                    app.state.neo4j_available = False
            except Exception:  # noqa: BLE001 baseline
                app.state.neo4j_driver = None
                app.state.neo4j_available = False
        elif driver is not None:
            if read_app_state(app.state, lambda s: s.neo4j_available) is None:
                try:
                    import asyncio

                    async with asyncio.timeout(2.0):
                        await driver.verify_connectivity()
                    app.state.neo4j_available = True
                except Exception:  # noqa: BLE001 baseline
                    app.state.neo4j_available = False
        else:
            app.state.neo4j_driver = None
            app.state.neo4j_available = False

        bind_neo4j_reader(app, settings.neo4j_database)

        # Optional Demo Seeding for Neo4j
        if settings.demo_mode and read_app_state(
            app.state, lambda s: s.neo4j_available, False
        ):
            neo4j_driver = read_app_state(app.state, lambda s: s.neo4j_driver)
            if neo4j_driver:
                try:
                    await _seed_demo_neo4j(neo4j_driver, settings.neo4j_database)
                except Exception as err:  # noqa: BLE001 baseline
                    import sys

                    sys.stderr.write(
                        f"Warning: Failed to seed demo datasets into Neo4j: {err}\n"
                    )

        try:
            yield
        finally:
            # Teardown: close Neo4j driver if managed
            neo4j_driver = read_app_state(app.state, lambda s: s.neo4j_driver)
            if neo4j_driver is not None:
                try:
                    await neo4j_driver.close()
                except Exception:  # noqa: BLE001, S110 baseline
                    pass

            # Teardown: cancel or terminate any running subprocesses
            registry = read_app_state(app.state, lambda s: s.registry)
            if registry:
                for handle in registry.list_all():
                    if handle.process and handle.process.is_alive():
                        handle.process.terminate()
                        try:
                            handle.process.join(timeout=1.0)
                        except Exception:  # noqa: BLE001, S110 baseline
                            pass
                        if handle.process.is_alive():
                            handle.process.kill()

            # Teardown: close SQLite catalog index connection
            catalog_reader = read_app_state(app.state, lambda s: s.catalog_reader)
            if catalog_reader is not None:
                catalog_reader.close()

            # Teardown: clean up isolated demo ontology workspace
            demo_dir = read_app_state(app.state, lambda s: s._demo_temp_dir)
            if demo_dir is not None:
                shutil.rmtree(demo_dir, ignore_errors=True)

    return lifespan


async def _seed_demo_neo4j(driver: Any, database: str | None = None) -> None:
    """Idempotently seed packaged demo datasets into Neo4j when running in demo mode.

    Parameters
    ----------
    driver : Any
        Active Neo4j AsyncDriver.
    database : str or None, optional
        Target Neo4j database name.
    """
    from episteme_studio.fixtures import get_fixture_cypher_dir

    cypher_dir = get_fixture_cypher_dir()
    if not cypher_dir.is_dir():
        return

    async with driver.session(database=database) as session:
        # Check if demo nodes already exist
        result = await session.run(
            "MATCH (n) WHERE n.id IN ['TN_NEWTON_V1', 'T_FREUD'] RETURN count(n) AS cnt"
        )
        record = await result.single()
        if record and record["cnt"] > 0:
            return

        for cypher_file in sorted(cypher_dir.glob("*.cypher")):
            content = cypher_file.read_text(encoding="utf-8")
            clean_lines = []
            for line in content.splitlines():
                stripped = line.strip()
                if stripped.startswith("//") or not stripped:
                    continue
                clean_lines.append(line)
            full_script = "\n".join(clean_lines)
            statements = [
                stmt.strip() for stmt in full_script.split(";") if stmt.strip()
            ]

            for stmt in statements:
                await session.run(stmt)

        # Apply dual marker labels for layer projection:
        # Layer 3: TheoryAtom
        await session.run(
            """
            MATCH (n)
            WHERE n:BasicAxiom OR n:DerivedEmpiricalLaw OR n:Evidence OR n:Claim OR n:Premise OR n:EmpiricalSentence
            SET n:TheoryAtom
            """
        )
        # Layer 2: Entity
        await session.run(
            """
            MATCH (n)
            WHERE n:PrimitiveTerm OR n:EmpiricalIndicator OR n:TheoreticalConstruct OR n:TheoryNet OR n:TheoryCore OR n:EmpiricalApplication OR n:Theory
            SET n:Entity
            """
        )
