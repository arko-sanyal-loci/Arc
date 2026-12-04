"""Security and source-truth checks for the separate VPS monitor."""

import httpx
import pytest

from app import control_center as monitor


@pytest.mark.asyncio
async def test_token_protects_telemetry_and_never_returns_secret(monkeypatch):
    monkeypatch.setenv("ARC_CONTROL_TOKEN", "only-for-test")
    transport = httpx.ASGITransport(app=monitor.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        assert (await client.get("/api/telemetry")).status_code == 401
        response = await client.get("/api/config", headers={"Authorization": "Bearer only-for-test"})
    assert response.status_code == 200
    assert response.json()["token_source"] == "environment"
    assert "only-for-test" not in response.text


@pytest.mark.asyncio
async def test_telemetry_identifies_missing_models_without_inventing_gpu(monkeypatch):
    monkeypatch.setenv("ARC_CONTROL_TOKEN", "only-for-test")
    monkeypatch.setattr(monitor, "collect_gpu_telemetry", lambda: {
        "timestamp": 1.0, "available": False, "devices": [], "bottlenecks": []
    })

    async def probe(url):
        if url.endswith("/api/tags"):
            return {"available": True, "data": {"models": [{"name": "qwen2.5:1.5b"}]}}
        return {"available": False}

    monkeypatch.setattr(monitor, "_probe", probe)
    transport = httpx.ASGITransport(app=monitor.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        response = await client.get("/api/telemetry", headers={"Authorization": "Bearer only-for-test"})
    data = response.json()
    assert data["gpu"]["available"] is False
    assert data["arc"]["available"] is False
    assert data["requirements"] == {"nomic_embed_text": False, "chat_model": True}


def test_external_endpoint_is_rejected(monkeypatch):
    monkeypatch.setenv("ARC_SERVICE_URL", "https://example.com")
    with pytest.raises(RuntimeError, match="loopback"):
        monitor._local_url("ARC_SERVICE_URL", "http://127.0.0.1:7860")
