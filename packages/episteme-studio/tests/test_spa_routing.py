"""Tests for SPA index.html fallback vs. /api/* JSON 404 routing."""

from __future__ import annotations

from pathlib import Path

from episteme_studio.app import create_app
from episteme_studio.settings import StudioSettings
from fastapi.testclient import TestClient


def test_spa_routes_serve_index_html_and_unknown_api_returns_json_404(
    tmp_path: Path,
) -> None:
    """Non-API SPA deep-links serve index.html while /api/* returns JSON 404."""
    static_dir = tmp_path / "static"
    assets_dir = static_dir / "assets"
    assets_dir.mkdir(parents=True)
    (static_dir / "index.html").write_text(
        "<!DOCTYPE html><html><body><div id='root'>SPA_OK</div></body></html>",
        encoding="utf-8",
    )
    (static_dir / "robots.txt").write_text("User-agent: *\n", encoding="utf-8")

    app = create_app(StudioSettings(static_dir=static_dir))
    client = TestClient(app)

    for spa_path in (
        "/",
        "/runs",
        "/runs/run_123",
        "/runs/run_123/graph",
        "/runs/run_123/docs",
        "/runs/run_123/docs/doc_1",
        "/ontology",
        "/search",
        "/cypher",
        "/evaluation",
        "/evaluation/rep_1",
        "/evaluation/rep_1/adjudicate",
        "/execution",
        "/engine",
    ):
        resp = client.get(spa_path)
        assert resp.status_code == 200, f"Expected 200 for {spa_path}"
        assert "text/html" in resp.headers["content-type"]
        assert "SPA_OK" in resp.text

    # Existing static file in static_dir is served directly
    robots_resp = client.get("/robots.txt")
    assert robots_resp.status_code == 200
    assert "User-agent: *" in robots_resp.text

    # Unknown /api/* paths return JSON 404 (never index.html)
    for api_path in ("/api", "/api/nonexistent", "/api/runs/does-not-exist/unknown"):
        api_resp = client.get(api_path)
        assert api_resp.status_code == 404, f"Expected 404 for {api_path}"
        assert "json" in api_resp.headers["content-type"]
        assert api_resp.json()["status"] == 404
        assert api_resp.json()["type"] == "not-found"
