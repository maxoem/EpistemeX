"""Tests for content-addressed ontology revisions, diff filtering, run lineage, and rollback."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from episteme_contracts.schema import (
    DEFAULT_SCHEMA,
    PredicateAliasSpec,
    SchemaConfig,
    compute_schema_fingerprint,
)
from episteme_studio.adapters.engine_storage import FileEngineSettingsStorage
from episteme_studio.adapters.ontology_registry import FileOntologyRegistry
from episteme_studio.adapters.pipeline_config_worker import LivePipelineConfigAdapter
from episteme_studio.app import create_app
from episteme_studio.domain.engine import EngineSettingsPatch, PredicateMapping
from episteme_studio.domain.runs import RunStatus, RunSummary
from episteme_studio.services.config_service import ConfigService
from episteme_studio.services.engine_settings_service import EngineSettingsService
from episteme_studio.settings import StudioSettings
from httpx import ASGITransport, AsyncClient


class _FakeRunReader:
    """Minimal read-only run catalog stub for schema lineage run counts."""

    def __init__(self, runs: list[RunSummary]) -> None:
        self._runs = runs

    def list_runs(self) -> list[RunSummary]:
        return list(self._runs)


@pytest.mark.asyncio
async def test_ontology_registry_commit_and_non_destructive_rollback(
    tmp_path: Path,
) -> None:
    """FileOntologyRegistry preserves full history across commits and rollbacks."""
    registry = FileOntologyRegistry(tmp_path / "ontology")

    rev0 = await registry.commit_revision(
        DEFAULT_SCHEMA,
        schema_name="default",
        message="Initial default schema",
        source="reset",
    )
    assert rev0.parent_revision_id is None

    s1 = SchemaConfig(node_types=[*DEFAULT_SCHEMA.node_types, "Artifact"])
    rev1 = await registry.commit_revision(
        s1,
        schema_name="default",
        message="Added Artifact node type",
        source="studio",
    )
    assert rev1.parent_revision_id == rev0.revision_id
    assert rev1.revision_id != rev0.revision_id

    # Rollback to rev0 creates a NEW head revision and preserves rev0 & rev1
    rev2 = await registry.rollback_to_revision(
        rev0.revision_id,
        schema_name="default",
        message="Rollback to initial schema",
    )
    assert rev2.revision_id not in {rev0.revision_id, rev1.revision_id}
    assert rev2.parent_revision_id == rev1.revision_id
    assert rev2.schema_config.node_types == DEFAULT_SCHEMA.node_types

    history = await registry.list_revisions("default")
    assert [r.revision_id for r in history] == [
        rev0.revision_id,
        rev1.revision_id,
        rev2.revision_id,
    ]


@pytest.mark.asyncio
async def test_studio_ontology_revision_endpoints_filtering_lineage_and_readonly(
    tmp_path: Path,
) -> None:
    """Studio API supports revision history, item filtering, run counts, and read-only restore."""
    storage = FileEngineSettingsStorage(tmp_path / ".pipeline_engine_settings.json")
    registry = FileOntologyRegistry(tmp_path / ".episteme" / "ontology")

    # Pre-compute fingerprint for a schema with WIDERSPRICHT mapped
    expected_schema = SchemaConfig(
        predicate_aliases={
            "WIDERSPRICHT": PredicateAliasSpec(
                canonical="ATTACKS",
                polarity=-1,
                definition="German attack predicate",
            )
        }
    )
    expected_fp = compute_schema_fingerprint(expected_schema)

    fake_reader = _FakeRunReader(
        [
            RunSummary(
                run_id="run-with-alias",
                status=RunStatus.COMPLETED,
                created_at=datetime.now(UTC),
                pipeline_version="0.1.0",
                schema_version="v1",
                schema_fingerprint=expected_fp,
                schema_revision_id=expected_fp[:12],
            )
        ]
    )

    service = EngineSettingsService(
        storage=storage,
        ontology_registry=registry,
        reader=fake_reader,  # type: ignore[arg-type]
    )

    # 1. Map predicate -> creates rev1
    await service.map_predicate(
        PredicateMapping(
            predicate="WIDERSPRICHT",
            polarity=-1,
            canonical="ATTACKS",
            definition="German attack predicate",
        )
    )

    # 2. Update a node definition -> creates rev2
    updated_defs = dict(DEFAULT_SCHEMA.node_definitions)
    updated_defs["Person"] = "Author or historical figure."
    await service.update_settings(
        EngineSettingsPatch(
            schema_config=SchemaConfig(
                node_definitions=updated_defs,
                predicate_aliases=expected_schema.predicate_aliases,
            ).model_dump(mode="json")
        )
    )

    app = create_app(StudioSettings(read_only=False))
    app.state.engine_settings_service = service

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Unfiltered revisions: seed + map_predicate + update_settings = 3 revisions
        all_res = await client.get("/api/engine/ontology/revisions")
        assert all_res.status_code == 200
        all_revs = all_res.json()
        assert len(all_revs) == 3

        # Unmodified item 'Concept' must return empty list
        concept_res = await client.get(
            "/api/engine/ontology/revisions",
            params={
                "schema_name": "default",
                "item_type": "node",
                "item_id": "Concept",
            },
        )
        assert concept_res.status_code == 200
        assert concept_res.json() == []

        # Filtered by Person returns only rev2
        person_res = await client.get(
            "/api/engine/ontology/revisions",
            params={"schema_name": "default", "item_type": "node", "item_id": "Person"},
        )
        assert person_res.status_code == 200
        person_revs = person_res.json()
        assert len(person_revs) == 1
        assert person_revs[0]["diffs"][0]["item_id"] == "Person"

        # Filtered by alias WIDERSPRICHT returns only rev1 with run_count == 1
        alias_res = await client.get(
            "/api/engine/ontology/revisions",
            params={
                "schema_name": "default",
                "item_type": "alias",
                "item_id": "WIDERSPRICHT",
            },
        )
        assert alias_res.status_code == 200
        alias_revs = alias_res.json()
        assert len(alias_revs) == 1
        rev1_id = alias_revs[0]["revision_id"]
        assert alias_revs[0]["run_count"] == 1

        # GET /api/engine/ontology/revisions/{revision_id}
        detail_res = await client.get(f"/api/engine/ontology/revisions/{rev1_id}")
        assert detail_res.status_code == 200
        detail = detail_res.json()
        assert detail["revision_id"] == rev1_id
        assert detail["run_count"] == 1
        assert "WIDERSPRICHT" in detail["schema_config"]["predicate_aliases"]

        # POST /api/engine/ontology/revisions/{revision_id}/restore
        restore_res = await client.post(
            f"/api/engine/ontology/revisions/{rev1_id}/restore"
        )
        assert restore_res.status_code == 200
        restored = restore_res.json()
        assert restored["revision_id"] != rev1_id
        assert (
            restored["schema_config"]["node_definitions"]["Person"]
            == DEFAULT_SCHEMA.node_definitions["Person"]
        )

        # Read-only mode blocks restore
        ro_app = create_app(StudioSettings(read_only=True))
        ro_app.state.engine_settings_service = service
        async with AsyncClient(
            transport=ASGITransport(app=ro_app), base_url="http://test"
        ) as ro_client:
            ro_res = await ro_client.post(
                f"/api/engine/ontology/revisions/{rev1_id}/restore"
            )
            assert ro_res.status_code == 403


def test_config_service_preview_invalidation_uses_schema_fingerprints() -> None:
    """ConfigService.preview_invalidation diffs actual SchemaConfig fingerprints."""
    service = ConfigService(adapter=LivePipelineConfigAdapter())
    preview = service.preview_invalidation(
        patch={"graph_schema.node_types": ["Concept", "Person"]}
    )
    assert "graph_schema" in preview.changed_fingerprints
    before_fp, after_fp = preview.changed_fingerprints["graph_schema"]
    assert before_fp is not None
    assert after_fp is not None
    assert before_fp != after_fp
    assert after_fp != "modified"
