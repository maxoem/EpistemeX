"""Security hardening tests for Studio read-only guards, CLI settings, auth, and uploads."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from episteme_studio import __main__ as studio_cli
from episteme_studio.api.config import MAX_UPLOAD_BYTES
from episteme_studio.app import create_app
from episteme_studio.settings import StudioSettings
from httpx import ASGITransport, AsyncClient


@pytest.mark.asyncio
async def test_read_only_mode_blocks_graph_prompts_and_decision_writes() -> None:
    """Verify read_only=True rejects graph connect/disconnect, external prompts, and decision writes."""
    settings = StudioSettings(neo4j_url=None, demo_mode=True, read_only=True)
    app = create_app(settings)

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        connect_resp = await client.post(
            "/api/graph/connect",
            json={"url": "bolt://127.0.0.1:7687"},
        )
        assert connect_resp.status_code == 403
        assert connect_resp.json()["type"] == "read-only-mode"

        disconnect_resp = await client.post("/api/graph/disconnect")
        assert disconnect_resp.status_code == 403
        assert disconnect_resp.json()["type"] == "read-only-mode"

        langfuse_prompt_resp = await client.post(
            "/api/config/prompts/resolve",
            json={"provider": "langfuse", "host": "http://169.254.169.254"},
        )
        assert langfuse_prompt_resp.status_code == 403
        assert langfuse_prompt_resp.json()["type"] == "read-only-mode"

        file_prompt_resp = await client.post(
            "/api/config/prompts/resolve",
            json={"provider": "file", "prompts_dir": "/etc"},
        )
        assert file_prompt_resp.status_code == 403
        assert file_prompt_resp.json()["type"] == "read-only-mode"

        adjudicate_resp = await client.post(
            "/api/runs/run-demo-physics/decisions/dec-1/adjudicate",
            json={"selected_option": "Axiom", "notes": "test"},
        )
        assert adjudicate_resp.status_code == 403
        assert adjudicate_resp.json()["type"] == "read-only-mode"

        export_resp = await client.post(
            "/api/runs/run-demo-physics/decisions/export-active-learning"
        )
        assert export_resp.status_code == 403
        assert export_resp.json()["type"] == "read-only-mode"


def test_cli_preserves_env_vars_and_allows_explicit_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify unset CLI flags defer to EPISTEME_STUDIO_* env vars while explicit flags override."""
    captured: list[StudioSettings] = []

    def _fake_create_app(settings: StudioSettings) -> object:
        captured.append(settings)
        return object()

    def _fake_uvicorn_run(app: object, host: str, port: int, log_level: str) -> None:
        return None

    monkeypatch.setattr(studio_cli, "create_app", _fake_create_app)
    monkeypatch.setattr(studio_cli.uvicorn, "run", _fake_uvicorn_run)

    monkeypatch.setenv("EPISTEME_STUDIO_HOST", "0.0.0.0")
    monkeypatch.setenv("EPISTEME_STUDIO_PORT", "9001")
    monkeypatch.setenv("EPISTEME_STUDIO_DEMO_MODE", "true")
    monkeypatch.setenv("EPISTEME_STUDIO_READ_ONLY", "true")

    studio_cli.main(["serve"])
    assert len(captured) == 1
    env_settings = captured[0]
    assert env_settings.host == "0.0.0.0"
    assert env_settings.port == 9001
    assert env_settings.demo_mode is True
    assert env_settings.read_only is True

    monkeypatch.setenv("EPISTEME_STUDIO_READ_ONLY", "false")
    studio_cli.main(["serve", "--host", "127.0.0.1", "--port", "8080", "--read-only"])
    assert len(captured) == 2
    cli_settings = captured[1]
    assert cli_settings.host == "127.0.0.1"
    assert cli_settings.port == 8080
    assert cli_settings.demo_mode is True
    assert cli_settings.read_only is True


@pytest.mark.asyncio
async def test_bearer_token_middleware_enforces_api_auth() -> None:
    """Verify EPISTEME_STUDIO_TOKEN protects /api/* endpoints while leaving /api/health open."""
    settings = StudioSettings(
        token="test-secret",
        demo_mode=True,
        read_only=True,
        neo4j_url=None,
    )
    app = create_app(settings)

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        health_resp = await client.get("/api/health")
        assert health_resp.status_code == 200

        missing_resp = await client.get("/api/runs")
        assert missing_resp.status_code == 401
        assert missing_resp.headers.get("www-authenticate") == "Bearer"
        assert missing_resp.json()["type"] == "unauthorized"

        wrong_resp = await client.get(
            "/api/runs",
            headers={"Authorization": "Bearer wrong-secret"},
        )
        assert wrong_resp.status_code == 401
        assert wrong_resp.headers.get("www-authenticate") == "Bearer"

        ok_resp = await client.get(
            "/api/runs",
            headers={"Authorization": "Bearer test-secret"},
        )
        assert ok_resp.status_code == 200


@pytest.mark.asyncio
async def test_upload_input_rejects_oversized_payloads(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify /api/config/inputs/upload enforces the 10 MiB payload size cap."""
    monkeypatch.chdir(tmp_path)
    settings = StudioSettings(
        neo4j_url=None,
        demo_mode=True,
        read_only=False,
        runs_dir=tmp_path / "runs",
        artifacts_dir=tmp_path / "artifacts",
        reports_dir=tmp_path / "reports",
    )
    app = create_app(settings)

    oversized = b"x" * (MAX_UPLOAD_BYTES + 1)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/config/inputs/upload",
            files={"file": ("large.txt", oversized, "text/plain")},
        )
        assert resp.status_code == 413
        assert resp.json()["type"] == "payload-too-large"


def test_studio_lite_dependencies_include_igraph_and_pyyaml() -> None:
    """Verify episteme-studio declares igraph and pyyaml in base dependencies."""
    pyproject_path = Path(__file__).resolve().parents[1] / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    deps = data["project"]["dependencies"]
    dep_names = {
        dep.split(">=")[0].split("==")[0].split("[")[0].strip().lower() for dep in deps
    }
    assert "igraph" in dep_names
    assert "pyyaml" in dep_names
