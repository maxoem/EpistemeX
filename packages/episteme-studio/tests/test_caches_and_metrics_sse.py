"""Tests for bounded LRU caches, /api/health cache stats, and metric SSE streaming."""

from __future__ import annotations

import asyncio
import json

import pytest
from episteme_studio.app import create_app
from episteme_studio.domain.graph import GraphView, Layer, StudioNode
from episteme_studio.domain.overlays import OverlayKind
from episteme_studio.services.metric_service import MetricService
from episteme_studio.services.overlay_service import OverlayService
from episteme_studio.settings import StudioSettings
from httpx import ASGITransport, AsyncClient


def test_overlay_service_bounded_lru_eviction() -> None:
    """OverlayService evicts least-recently-used entries when exceeding max_entries."""
    service = OverlayService(max_entries=2, ttl_seconds=3600.0)
    for idx in range(3):
        graph = GraphView(
            nodes=[
                StudioNode(id=f"n-{idx}", layer=Layer.L2, type="Concept", label="N")
            ],
            edges=[],
            source="fixture",
            graph_version=f"v-{idx}",
            schema_version="v1",
        )
        service.compute_overlay(graph, OverlayKind.DEGREE)

    stats = service.cache_stats()
    assert stats["size"] == 2
    assert stats["max_entries"] == 2
    assert stats["evictions"] == 1
    assert len(service.list_overlays("v-0")) == 0
    assert len(service.list_overlays("v-2")) == 1


@pytest.mark.asyncio
async def test_health_exposes_cache_stats_and_metric_sse_streaming(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """/api/health reports cache stats and metric SSE streams lifecycle + Last-Event-ID."""
    settings = StudioSettings(
        overlay_cache_max_entries=16,
        metric_cache_max_entries=32,
    )
    app = create_app(settings)

    original_execute = MetricService.execute_metric

    async def slow_execute(self, *args, **kwargs):
        await asyncio.sleep(0.35)
        return await original_execute(self, *args, **kwargs)

    monkeypatch.setattr(MetricService, "execute_metric", slow_execute)

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        health_resp = await client.get("/api/health")
        assert health_resp.status_code == 200
        health = health_resp.json()
        assert health["caches"]["overlays"]["max_entries"] == 16
        assert health["caches"]["metrics"]["max_entries"] == 32

        # Submit slow metric -> 202 Accepted
        submit_resp = await client.post(
            "/api/metric-executions",
            json={"metric_id": "degree_global", "graph_version": "sse-v1"},
        )
        assert submit_resp.status_code == 202
        exec_id = submit_resp.json()["execution_id"]

        # Stream SSE events until completion
        raw_lines: list[str] = []
        async with client.stream(
            "GET", f"/api/metric-executions/{exec_id}/events"
        ) as sse_resp:
            assert sse_resp.status_code == 200
            async for line in sse_resp.aiter_lines():
                if line:
                    raw_lines.append(line)

        events_seen = [
            line.split(": ", 1)[1] for line in raw_lines if line.startswith("event: ")
        ]
        assert "metric.execution.started" in events_seen
        assert "metric.execution.progress" in events_seen
        assert "metric.execution.completed" in events_seen

        # Reconnect replay with Last-Event-ID skips earlier events
        replay_lines: list[str] = []
        async with client.stream(
            "GET",
            f"/api/metric-executions/{exec_id}/events",
            headers={"Last-Event-ID": "2"},
        ) as replay_resp:
            assert replay_resp.status_code == 200
            async for line in replay_resp.aiter_lines():
                if line:
                    replay_lines.append(line)

        replay_events = [
            line.split(": ", 1)[1]
            for line in replay_lines
            if line.startswith("event: ")
        ]
        assert replay_events == ["metric.execution.completed"]

        # Cancellation emits failed/cancelled event
        submit_cancel = await client.post(
            "/api/metric-executions",
            json={"metric_id": "degree_global", "graph_version": "sse-v2"},
        )
        assert submit_cancel.status_code == 202
        cancel_id = submit_cancel.json()["execution_id"]

        del_resp = await client.delete(f"/api/metric-executions/{cancel_id}")
        assert del_resp.status_code == 200
        assert del_resp.json()["status"] == "cancelled"

        cancel_lines: list[str] = []
        async with client.stream(
            "GET", f"/api/metric-executions/{cancel_id}/events"
        ) as cancel_sse:
            assert cancel_sse.status_code == 200
            async for line in cancel_sse.aiter_lines():
                if line:
                    cancel_lines.append(line)
        data_lines = [
            json.loads(line.split(": ", 1)[1])
            for line in cancel_lines
            if line.startswith("data: ")
        ]
        assert any(d.get("status") == "cancelled" for d in data_lines)
