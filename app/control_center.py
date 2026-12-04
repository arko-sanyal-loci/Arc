"""Private, read-only Arc VPS monitor. Run as a separate ASGI process.

This service reports measurements from its own host. It never claims that a
remote workstation GPU is installed on the VPS.
"""

from __future__ import annotations

import asyncio
import hmac
import os
import stat
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import psutil
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.middleware.gzip import GZipMiddleware

from core.gpu_telemetry import collect_gpu_telemetry
from core.http_compression import GzipRequestMiddleware
from core import offline_ledger


APP_DIR = Path(__file__).parent
LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def _secret() -> str:
    """Read a systemd credential file or an environment variable, never expose it."""
    path = os.environ.get("ARC_CONTROL_TOKEN_FILE")
    if path:
        credential = Path(path)
        mode = credential.stat().st_mode
        if mode & (stat.S_IRWXG | stat.S_IRWXO):
            raise RuntimeError("ARC_CONTROL_TOKEN_FILE must be private to its owner")
        return credential.read_text().strip()
    return os.environ.get("ARC_CONTROL_TOKEN", "")


def _local_url(name: str, default: str) -> str:
    value = os.environ.get(name, default).rstrip("/")
    parsed = urlsplit(value)
    if parsed.scheme != "http" or parsed.hostname not in LOOPBACK:
        raise RuntimeError(f"{name} must use a loopback HTTP endpoint")
    return value


async def validate_configuration() -> None:
    host = os.environ.get("ARC_CONTROL_HOST", "127.0.0.1")
    if host not in LOOPBACK and not _secret():
        raise RuntimeError("A control token is required for a non-loopback bind")
    _local_url("ARC_SERVICE_URL", "http://127.0.0.1:7860")
    _local_url("ARC_OLLAMA_URL", "http://127.0.0.1:11434")


@asynccontextmanager
async def lifespan(_: FastAPI):
    await validate_configuration()
    yield


app = FastAPI(title="Arc Control Center", docs_url=None, redoc_url=None,
              lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(GzipRequestMiddleware)


def _authorize(request: Request) -> None:
    token = _secret()
    if not token:
        # Loopback is the default. SSH tunnelling is the supported access path.
        if request.client is None or request.client.host not in LOOPBACK:
            raise HTTPException(403, "Control center is local only")
        return
    scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(token, supplied):
        raise HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Bearer"})


async def _probe(url: str) -> dict:
    try:
        async with httpx.AsyncClient(timeout=2.0, trust_env=False) as client:
            response = await client.get(url)
            if response.status_code != 200:
                return {"available": False, "http_status": response.status_code}
            return {"available": True, "data": response.json()}
    except (httpx.HTTPError, ValueError):
        return {"available": False}


def _host_metrics() -> dict:
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    network = psutil.net_io_counters()
    return {
        "cpu_percent": psutil.cpu_percent(interval=0.1),
        "cpu_count": psutil.cpu_count(),
        "load_1m": psutil.getloadavg()[0] if hasattr(psutil, "getloadavg") else None,
        "memory_total": memory.total,
        "memory_used": memory.used,
        "memory_percent": memory.percent,
        "disk_total": disk.total,
        "disk_used": disk.used,
        "disk_percent": disk.percent,
        "network_bytes_sent": network.bytes_sent,
        "network_bytes_recv": network.bytes_recv,
        "uptime_seconds": max(0, int(time.time() - psutil.boot_time())),
    }


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(APP_DIR / "static" / "control_center.html",
                        headers={"Cache-Control": "no-store"})


@app.get("/api/telemetry")
async def telemetry(request: Request) -> dict:
    _authorize(request)
    arc_url = _local_url("ARC_SERVICE_URL", "http://127.0.0.1:7860")
    ollama_url = _local_url("ARC_OLLAMA_URL", "http://127.0.0.1:11434")
    host, gpu, arc, ollama = await asyncio.gather(
        asyncio.to_thread(_host_metrics),
        asyncio.to_thread(collect_gpu_telemetry),
        _probe(f"{arc_url}/api/status"),
        _probe(f"{ollama_url}/api/tags"),
    )
    models = []
    if ollama["available"]:
        models = [str(item.get("name", "")) for item in ollama["data"].get("models", [])]
    provenance = await asyncio.to_thread(offline_ledger.verify_work_provenance)
    return {
        "timestamp": time.time(), "host": host, "gpu": gpu,
        "arc": {"available": arc["available"], "http_status": arc.get("http_status")},
        "ollama": {"available": ollama["available"], "models": models},
        "provenance": provenance,
        "requirements": {
            "nomic_embed_text": any(name.startswith("nomic-embed-text") for name in models),
            "chat_model": any(not name.startswith("nomic-embed-text") for name in models),
        },
    }


@app.get("/api/config")
async def config(request: Request) -> dict:
    _authorize(request)
    return {
        "access": "private", "token_source": (
            "credential_file" if os.environ.get("ARC_CONTROL_TOKEN_FILE") else
            "environment" if os.environ.get("ARC_CONTROL_TOKEN") else "ssh_tunnel"
        ),
        "provider_keys": {
            name: bool(os.environ.get(name) or os.environ.get(f"{name}_FILE"))
            for name in ("ARC_NEXOS_KEY", "ARC_XAI_KEY", "ARC_ANTHROPIC_KEY")
        },
        "secret_values_returned": False,
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=os.environ.get("ARC_CONTROL_HOST", "127.0.0.1"),
                port=int(os.environ.get("ARC_CONTROL_PORT", "7861")))
