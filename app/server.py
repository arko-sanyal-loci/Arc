"""
app/server.py — Arc interaction server

FastAPI + WebSocket backend:
  GET  /                     → serves index.html
  GET  /api/status           → engine status (heartbeat, GPU, API health)
  POST /api/chat             → single-turn completion (JSON)
  POST /api/agent/chat       → authenticated loopback agent completion (JSON)
  WS   /ws/chat              → streaming chat (WebSocket)
  GET  /api/memory/search    → disabled pending scoped memory
  POST /api/memory/ingest    → disabled pending scoped memory
  GET  /api/health           → provider health (xAI + nexos + local)
  POST /mcp                  → MCP protocol endpoint (tool calls)

MCP compatibility:
  Implements a subset of the Model Context Protocol server spec.
  Tools exposed: arc_chat, arc_status
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError

# Arc core
sys.path.insert(0, str(Path(__file__).parent.parent))
from core.heartbeat      import HeartbeatEngine, LANE_RTX, LANE_ARC, LANE_CPU
from core.engine_sync    import EngineSync
from core.gpu_offload    import GPUOffloadManager, query_vram, LANE_RTX as _LANE_RTX, LANE_ARC as _LANE_ARC
from core.api_provision  import APIProvisioner, CompletionRequest, ChatMessage, Provider, project_memory_endpoint
from core.agent_auth     import AgentAuthenticationError, authenticate_agent
from core.cache_layer    import AgentCacheScope
from core.tiered_memory  import TieredMemoryManager, plan_migrations
from core.gpu_telemetry  import collect_gpu_telemetry
from core.orientation    import collect_orientation
from core.profiles       import get_profile, public_profiles
from core import offline_ledger, project_memory
from core.browser_project_memory import BrowserProjectReview, COOKIE, SESSION_SECONDS
from core.http_compression import GzipRequestMiddleware
from core.scratchpad import RequestScratchPad, request_scratchpad
from core.tool_loop import complete_with_tools, chat_tool_schemas
from core.private_media_guard import PrivateMediaGuardMiddleware
from core.staged_project_runtime import StagedProjectRuntime
from core.inference_runtime import RuntimeAdapterError
from app.private_media_routes import router as private_media_router


# ── Global state (initialised in lifespan) ────────────────────────────────────

heartbeat:    HeartbeatEngine | None      = None
engine_sync:  EngineSync | None           = None
gpu_manager:  GPUOffloadManager | None    = None
tier_manager: TieredMemoryManager | None  = None
provisioner:  APIProvisioner | None       = None
_hb_task:     asyncio.Task | None         = None


# ── Lifespan (replaces deprecated on_event) ───────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):  # noqa: ANN001
    global heartbeat, engine_sync, gpu_manager, tier_manager, provisioner, _hb_task

    # Heartbeat
    heartbeat = HeartbeatEngine()
    heartbeat.register_worker("rtx-worker-0", LANE_RTX)
    heartbeat.register_worker("arc-worker-0", LANE_ARC)
    heartbeat.register_worker("cpu-worker-0", LANE_CPU)

    # Engine sync (every 50 ticks)
    engine_sync = EngineSync()
    engine_sync.ensure_db()
    heartbeat.on_sync(engine_sync.sync_tick)

    # GPU offload manager
    gpu_manager = GPUOffloadManager()

    # Tiered memory manager — wired to run a migration plan on every sync tick
    tier_manager = TieredMemoryManager()

    async def _tier_sync(tick_id: int) -> None:
        """Run SLP heat-driven tier migration plan on every heartbeat sync cycle."""
        if tier_manager is not None:
            migration = plan_migrations(tier_manager)
            if migration.promotions or migration.demotions:
                # Log summary; actual DMA transfer driven by gpu_offload.py
                total = len(migration.promotions) + len(migration.demotions)
                print(
                    f"[tier_sync] tick={tick_id}"
                    f"  promote={len(migration.promotions)}"
                    f"  demote={len(migration.demotions)}"
                    f"  skipped={len(migration.skipped)}"
                    f"  total={total}"
                )

    heartbeat.on_sync(_tier_sync)

    # API provisioner
    provisioner = APIProvisioner.from_config()
    await provisioner.start()

    # Start heartbeat in background
    _hb_task = asyncio.create_task(heartbeat.run())

    yield  # ── server is running ──────────────────────────────────────────────

    # Shutdown
    if heartbeat:
        heartbeat.stop()
    if _hb_task:
        _hb_task.cancel()
        try:
            await asyncio.wait_for(_hb_task, timeout=2.0)
        except (asyncio.CancelledError, asyncio.TimeoutError):
            pass
    if provisioner:
        await provisioner.stop()
    if engine_sync:
        engine_sync.close()


# ── App setup ─────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Arc",
    description="Arc — Loci-powered local AI with dynamic GPU offloading",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in os.environ.get(
        "ARC_CORS_ORIGINS",
        "http://localhost:7860,http://127.0.0.1:7860",
    ).split(",") if origin.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(GzipRequestMiddleware)
app.add_middleware(PrivateMediaGuardMiddleware)
app.include_router(private_media_router)

STATIC_DIR = Path(__file__).parent / "static"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def root():
    index = STATIC_DIR / "index.html"
    if index.exists():
        return HTMLResponse(index.read_text())
    return HTMLResponse("<h1>Arc</h1><p>Static files not found.</p>")


@app.get("/private-media/record")
async def private_recording_page(request: Request):
    """Serve the visible, user-started capture UI only from loopback."""
    if not request.client or request.client.host not in {"127.0.0.1", "::1", "localhost"}:
        return JSONResponse({"error": "recording UI is local only"}, status_code=403)
    return HTMLResponse((STATIC_DIR / "private_record.html").read_text(), headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; script-src 'self'; connect-src 'self'; form-action 'none'",
    })


@app.get("/api/status")
async def status():
    state = engine_sync.state if engine_sync else {}
    rtx   = query_vram(_LANE_RTX)
    arc   = query_vram(_LANE_ARC)

    # Read shm status files
    hb_status = {}
    try:
        hb_status = json.loads(Path("/dev/shm/arc_status.json").read_text())
    except (OSError, json.JSONDecodeError):
        pass

    # Tier stats (read shm snapshot — zero-copy)
    tier_snapshot: dict = {}
    try:
        tier_snapshot = json.loads(Path("/dev/shm/arc_tier_state.json").read_text())
    except (OSError, json.JSONDecodeError):
        pass

    return {
        "timestamp":       time.time(),
        "heartbeat":       hb_status,
        "engine": {
            "tick_id":         getattr(state, "tick_id", 0),
            "node_count":      getattr(state, "loci_node_count", 0),
            "ledger_rows":     getattr(state, "loci_ledger_rows", 0),
            "drift_detected":  getattr(state, "drift_detected", False),
        },
        "gpu": {
            "rtx": {
                "total_mb": rtx.total_mb,
                "used_mb":  rtx.used_mb,
                "free_mb":  rtx.free_mb,
                "util_pct": round(rtx.utilisation * 100, 1),
            },
            "arc": {
                "total_mb": arc.total_mb,
                "used_mb":  arc.used_mb,
                "free_mb":  arc.free_mb,
                "util_pct": round(arc.utilisation * 100, 1),
            },
        },
        "memory_tiers": tier_snapshot.get("tiers", {}),
    }


@app.get("/api/health")
async def health():
    if not provisioner:
        return {"error": "provisioner not started"}
    h = await provisioner.refresh_health()
    return {
        p.name: {
            "reachable":  ph.reachable,
            "latency_ms": round(ph.latency_ms, 1),
            "error":      ph.error,
        }
        for p, ph in h.items()
    }


@app.get("/api/gpu-telemetry")
async def gpu_telemetry():
    """Live, read-only GPU metrics for the Arc dashboard overlay."""
    return collect_gpu_telemetry()


@app.get("/api/orientation")
async def orientation():
    """Fresh, read-only local network and hardware snapshot for Arc's console."""
    return collect_orientation()


@app.get("/api/profiles")
async def profiles():
    """Conversation-derived interaction profiles and linked project references."""
    return {"identity_note": "Profiles are reference labels, not authenticated identities or authorship claims.",
            "profiles": public_profiles()}


@app.get("/api/ledger")
async def ledger(request: Request):
    """Read the append-only local cache from the local command center."""
    if not _local_writer(request):
        return JSONResponse({"error": "ledger reads are limited to loopback"}, status_code=403)
    return {"cache": offline_ledger.cache_status(),
            "work": offline_ledger.recent_work(50),
            "provenance": offline_ledger.verify_work_provenance(),
            "liabilities": offline_ledger.current_liabilities(100)}


def _local_writer(request: Request) -> bool:
    """Restrict ledger writes to loopback clients; this ledger has no login layer."""
    return bool(request.client and request.client.host in {"127.0.0.1", "::1", "localhost"})


class WorkRecordRequest(BaseModel):
    title: str
    detail: str = ""
    project: str = "Arc"
    evidence_uri: str = ""


@app.post("/api/work")
async def work_record(req: WorkRecordRequest, request: Request):
    if not _local_writer(request):
        return JSONResponse({"error": "ledger writes are limited to loopback"}, status_code=403)
    if not req.title.strip() or len(req.title) > 200 or len(req.detail) > 2000:
        return JSONResponse({"error": "title/detail length is invalid"}, status_code=400)
    return offline_ledger.record_work(actor="Arko", event_type="manual_note",
        title=req.title.strip(), detail=req.detail.strip(), project=req.project[:100],
        evidence_uri=req.evidence_uri[:1000])


class LiabilityRecordRequest(BaseModel):
    liability_ref: str
    creditor: str
    debtor: str
    description: str
    state: str = "proposed"
    amount_minor: int | None = None
    currency: str = ""
    evidence_uri: str = ""
    evidence_sha256: str = ""
    source_note: str = ""


@app.post("/api/liabilities")
async def liability_record(req: LiabilityRecordRequest, request: Request):
    if not _local_writer(request):
        return JSONResponse({"error": "ledger writes are limited to loopback"}, status_code=403)
    if not (req.evidence_uri or req.evidence_sha256 or req.source_note.strip()):
        return JSONResponse({"error": "provide an evidence URI, SHA-256, or source note"}, status_code=400)
    try:
        return offline_ledger.record_liability(**(req.model_dump() if hasattr(req, "model_dump") else req.dict()))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@app.get("/api/chat/capabilities")
async def chat_capabilities():
    """Discovery metadata, not evidence of model, tool success, or GPU readiness."""
    return {
        "transport": "rest",
        "text_draft_opt_in": True,
        "dispatcher_initialized": provisioner is not None,
        "tools": [{"name": schema["function"]["name"]} for schema in chat_tool_schemas()],
        "gpu_attribution": "unverified",
    }


# ── Chat (REST) ───────────────────────────────────────────────────────────────

from core.chat_artifact import TextDraft


class ChatRequest(BaseModel):
    messages:    list[dict]           # [{role, content}]
    model:       str | None = None
    provider:    str = "LOCAL"
    max_tokens:  int = 1024
    temperature: float = 0.7
    profile_id: str | None = None
    allow_text_draft: bool = False


class AgentMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1, max_length=32_768)


class ProjectFactRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    key: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class AgentChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent_id: str
    project_id: str
    locus_id: str
    task_id: str
    messages: list[AgentMessage] = Field(min_length=1, max_length=64)
    model: str | None = None
    provider: str = "LOCAL"
    max_tokens: int = Field(default=1024, ge=1, le=8192)
    memory_enabled: StrictBool | None = None
    memory_facts: list[ProjectFactRef] = Field(default_factory=list, max_length=3)


@app.post("/api/agent/chat")
async def agent_chat(req: AgentChatRequest, request: Request):
    """Use a server-verified agent identity to opt into scoped response reuse."""
    if not _local_writer(request):
        return JSONResponse({"error": "agent chat is limited to loopback"}, status_code=403)
    if not provisioner:
        return JSONResponse({"error": "provisioner not ready"}, status_code=503)
    provider_name = req.provider.upper()
    if provider_name not in Provider.__members__:
        return JSONResponse({"error": "unknown provider"}, status_code=400)
    try:
        authenticate_agent(authorization=request.headers.get("authorization"),
                           agent_id=req.agent_id, project_id=req.project_id,
                           locus_id=req.locus_id, provider=provider_name,
                           require_unique_token=req.memory_enabled is True)
        scope = AgentCacheScope(req.project_id, req.agent_id, req.locus_id, req.task_id)
    except AgentAuthenticationError:
        return JSONResponse({"error": "agent credentials or scope rejected"}, status_code=403)
    except ValueError:
        return JSONResponse({"error": "invalid agent cache scope"}, status_code=400)
    private = req.memory_enabled is True
    refs = [(f.entity_id, f.key) for f in req.memory_facts]
    if (refs and not private) or (private and (
            not refs or len(refs) != len(set(refs)) or req.messages[-1].role != "user")):
        return JSONResponse({"error": "invalid project memory selection"}, status_code=400)
    messages = [ChatMessage(role=item.role, content=item.content) for item in req.messages]
    if private:
        if provider_name != "LOCAL" or req.model is not None:
            return JSONResponse({"error": "project memory requires the configured local model"}, status_code=403)
        return await _private_project_reply(messages, scope, refs, req.max_tokens)
    # Explicit OFF disables the legacy response cache. Omitted preserves it.
    legacy_cache = req.memory_enabled is None
    response = await provisioner.complete(CompletionRequest(
        messages=messages, model=req.model, provider=Provider[provider_name],
        max_tokens=req.max_tokens, temperature=0, stream=False, tools=[], retrieved_items=[],
        agent_cache_scope=scope if legacy_cache else None, enable_caching=legacy_cache,
    ))
    if response.error:
        return JSONResponse({"error": response.error}, status_code=502)
    result = _agent_response(response)
    if req.memory_enabled is False:
        result["project_memory"] = {"enabled": False, "sources": []}
    return result


def _agent_response(response):
    return {"content": response.content, "provider": response.provider.name,
            "model": response.model, "tokens_used": response.tokens_used,
            "latency_ms": round(response.latency_ms, 1), "cache_hit": response.cache_hit}


async def _private_project_reply(messages, scope, refs, max_tokens, still_allowed=None):
    """Shared after independent authorization; no credential is forwarded."""
    staged = getattr(app.state, "staged_project_runtime", None)
    if staged is not None and not isinstance(staged, StagedProjectRuntime):
        return JSONResponse({"error": "project memory inference unavailable"}, status_code=503)
    if staged is None and not provisioner:
        return JSONResponse({"error": "project memory inference unavailable"}, status_code=503)
    if still_allowed is not None and not still_allowed():
        return JSONResponse({"error": "review authorization expired"}, status_code=403)
    try:
        if staged is None:
            project_memory_endpoint()  # reject hosted/invalid destination before SQL
    except ValueError:
        return JSONResponse({"error": "project memory inference unavailable"}, status_code=503)
    try:
        items = await asyncio.to_thread(project_memory.recall, scope, refs)
    except project_memory.ProjectMemoryUnavailable:
        return JSONResponse({"error": "project memory unavailable"}, status_code=503)
    if still_allowed is not None and not still_allowed():
        return JSONResponse({"error": "review authorization expired"}, status_code=403)
    if items:
        messages = [*messages[:-1], ChatMessage(
            role="user", content=messages[-1].content + "\n\n" + project_memory.evidence_message(items))]
    inference = CompletionRequest(
        messages=messages, max_tokens=max_tokens, provider=Provider.LOCAL, temperature=0,
        stream=False, tools=[], retrieved_items=[], enable_caching=False,
        private_project_memory=True,
    )
    try:
        if staged is not None:
            response = await staged.complete(inference)
        else:
            response = await provisioner.complete(inference)
    except RuntimeAdapterError:
        # No provider retry, even for missing readiness or timeout.
        return JSONResponse({"error": "project memory inference unavailable"}, status_code=503)
    if response.error:
        return JSONResponse({"error": "project memory inference unavailable"}, status_code=502)
    result = _agent_response(response)
    result["project_memory"] = {
        "enabled": True, "sources": [{k: v for k, v in item.items() if k != "value"} for item in items],
    }
    return result


class ReviewUnlock(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=43, max_length=43)


class ReviewPrompt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=4000)


_NOSTORE = {"Cache-Control": "no-store"}


def _browser_review(request: Request):
    review = getattr(request.app.state, "project_memory_review", None)
    if isinstance(review, BrowserProjectReview) and review.accepts(request):
        return review
    return None


async def _bounded_review_json(request: Request, limit: int):
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > limit:
            raise ValueError("review request too large")
        raw.extend(chunk)
    try:
        return json.loads(raw)
    except (UnicodeError, RecursionError):
        raise ValueError("invalid review request") from None


def _review_json(body, status=200):
    return JSONResponse(body, status_code=status, headers=_NOSTORE)


@app.post("/api/project-review/status")
async def project_review_status(request: Request):
    review = _browser_review(request)
    if review is None:
        return _review_json({"enabled": False}, 404)
    return _review_json({"enabled": True, "active": review.active(request.cookies.get(COOKIE))})


@app.post("/api/project-review/unlock")
async def project_review_unlock(request: Request):
    review = _browser_review(request)
    if review is None:
        return _review_json({"error": "review unlock rejected"}, 403)
    try:
        req = ReviewUnlock.model_validate(await _bounded_review_json(request, 200))
    except (ValidationError, ValueError):
        return _review_json({"error": "invalid review request"}, 400)
    token = review.unlock(req.code)
    if token is None:
        return _review_json({"error": "review unlock rejected"}, 403)
    result = _review_json({"active": True})
    result.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, path="/", secure=True,
                      httponly=True, samesite="strict")
    return result


@app.post("/api/project-review/lock")
async def project_review_lock(request: Request):
    review = _browser_review(request)
    if review is None:
        return _review_json({"error": "review unavailable"}, 404)
    review.revoke(request.cookies.get(COOKIE))
    result = _review_json({"active": False})
    result.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    return result


@app.post("/api/project-review/chat")
async def project_review_chat(request: Request):
    review = _browser_review(request)
    if review is None or not review.active(request.cookies.get(COOKIE)):
        return _review_json({"error": "review authorization required"}, 403)
    try:
        req = ReviewPrompt.model_validate(await _bounded_review_json(request, 25000))
    except (ValidationError, ValueError):
        return _review_json({"error": "invalid review request"}, 400)
    def still_allowed():
        return review.active(request.cookies.get(COOKIE))

    result = await _private_project_reply(
        [ChatMessage(role="user", content=req.message)], review.scope, review.refs, 1024, still_allowed)
    # Even if authorization is revoked in flight, withhold the result.
    if not review.active(request.cookies.get(COOKIE)):
        return _review_json({"error": "review authorization expired"}, 403)
    if isinstance(result, JSONResponse):
        result.headers["Cache-Control"] = "no-store"
        return result
    return _review_json(result)


def _chat_messages_with_scratchpad(messages: list[dict], pad: RequestScratchPad) -> list[ChatMessage]:
    """Copy client messages and prepend this request's ephemeral kernel, if any."""
    result = [ChatMessage(role=m["role"], content=m["content"]) for m in messages]
    context = pad.to_context_block()
    if context:
        result.insert(0, ChatMessage(role="system", content=context))
    return result


@app.post("/api/chat")
async def chat(req: ChatRequest):
    if not provisioner:
        return JSONResponse({"error": "provisioner not ready"}, status_code=503)

    provider = Provider[req.provider.upper()] if req.provider.upper() in Provider.__members__ \
               else Provider.LOCAL

    profile = get_profile(req.profile_id)
    if req.profile_id and profile is None:
        return JSONResponse({"error": "unknown interaction profile"}, status_code=400)

    draft = TextDraft() if req.allow_text_draft else None
    with request_scratchpad() as pad:
        completion_req = CompletionRequest(
            messages=_chat_messages_with_scratchpad(req.messages, pad),
            model=req.model,
            max_tokens=req.max_tokens,
            temperature=req.temperature,
            provider=provider,
            metadata={"interaction_profile": profile},
        )
        resp = await complete_with_tools(provisioner, completion_req, pad, draft=draft)

    if resp.error:
        return JSONResponse({"error": resp.error}, status_code=502)

    # Cache useful work provenance offline without retaining prompt or response text.
    content_hash = hashlib.sha256("\n".join(m.get("content", "") for m in req.messages).encode()).hexdigest()
    offline_ledger.record_work(actor="Arc", event_type="inference", title="Inference request completed",
        detail="Prompt/response content omitted; request fingerprint retained.", project="Arc inference",
        metadata={"provider": resp.provider.name, "model": resp.model,
                  "latency_ms": round(resp.latency_ms, 1), "tokens_used": resp.tokens_used,
                  "request_sha256": content_hash, "profile_id": req.profile_id})

    return {
        "text_draft":  draft.response() if draft is not None else None,
        "content":     resp.content,
        "provider":    resp.provider.name,
        "model":       resp.model,
        "tokens_used": resp.tokens_used,
        "latency_ms":  round(resp.latency_ms, 1),
    }


# ── Chat (WebSocket streaming) ────────────────────────────────────────────────

@app.websocket("/ws/chat")
async def ws_chat(ws: WebSocket):
    await ws.accept()
    try:
        while True:
            raw = await ws.receive_text()
            data = json.loads(raw)

            provider_name = data.get("provider", "LOCAL").upper()
            provider = Provider[provider_name] if provider_name in Provider.__members__ \
                       else Provider.LOCAL

            profile_id = data.get("profile_id")
            profile = get_profile(profile_id)
            if profile_id and profile is None:
                await ws.send_json({"type": "error", "error": "unknown interaction profile"})
                continue

            if not provisioner:
                await ws.send_json({"error": "provisioner not ready"})
                continue

            with request_scratchpad() as pad:
                req = CompletionRequest(
                    messages=_chat_messages_with_scratchpad(data.get("messages", []), pad),
                    model=data.get("model"),
                    max_tokens=data.get("max_tokens", 1024),
                    temperature=data.get("temperature", 0.7),
                    provider=provider,
                    stream=True,
                    metadata={"interaction_profile": profile},
                )

                started_at = time.perf_counter()
                request_sha256 = hashlib.sha256("\n".join(
                    str(m.get("content", "")) for m in data.get("messages", [])
                ).encode()).hexdigest()
                await ws.send_json({"type": "start"})
                async for chunk in provisioner.stream(req):
                    await ws.send_json({"type": "chunk", "content": chunk})
            offline_ledger.record_work(actor="Arc", event_type="inference", title="Streaming inference completed",
                detail="Prompt/response content omitted; request fingerprint retained.", project="Arc inference",
                metadata={"provider": provider.name, "model": req.model,
                          "latency_ms": round((time.perf_counter() - started_at) * 1000, 1),
                          "request_sha256": request_sha256, "profile_id": profile_id,
                          "streaming": True})
            await ws.send_json({"type": "done"})

    except WebSocketDisconnect:
        pass
    except Exception as exc:
        try:
            await ws.send_json({"type": "error", "error": str(exc)})
        except Exception:
            pass


# ── Memory routes ─────────────────────────────────────────────────────────────

_LEGACY_MEMORY_DISABLED = "Unscoped memory is disabled pending scoped access."


@app.get("/api/memory/search")
@app.post("/api/memory/ingest")
async def unscoped_memory_disabled():
    """Contain the legacy routes without opening or modifying any memory store."""
    return JSONResponse({"error": _LEGACY_MEMORY_DISABLED}, status_code=403)


# ── MCP endpoint ──────────────────────────────────────────────────────────────

MCP_TOOLS = [
    {
        "name":        "arc_chat",
        "description": "Send a message to Arc and get a response",
        "inputSchema": {
            "type": "object",
            "properties": {
                "message":  {"type": "string"},
                "provider": {"type": "string", "enum": ["LOCAL", "NEXOS", "XAI", "ANTHROPIC"]},
                "profile_id": {"type": "string", "description": "Optional self-selected interaction profile"},
            },
            "required": ["message"],
        },
    },
    {
        "name":        "arc_status",
        "description": "Get Arc engine status (heartbeat, GPU, memory)",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


@app.post("/mcp")
async def mcp_endpoint(request: Request):
    body   = await request.json()
    method = body.get("method", "")

    if method == "tools/list":
        return {"tools": MCP_TOOLS}

    if method == "tools/call":
        tool  = body.get("params", {}).get("name", "")
        args  = body.get("params", {}).get("arguments", {})

        if tool == "arc_status":
            s = await status()
            return {"content": [{"type": "text", "text": json.dumps(s)}]}

        if tool in {"arc_memory_search", "arc_ingest"}:
            return {"isError": True, "content": [
                {"type": "text", "text": _LEGACY_MEMORY_DISABLED},
            ]}

        if tool == "arc_chat":
            chat_req = ChatRequest(
                messages=[{"role": "user", "content": args.get("message", "")}],
                provider=args.get("provider", "LOCAL"),
                profile_id=args.get("profile_id"),
            )
            r = await chat(chat_req)
            return {"content": [{"type": "text", "text": json.dumps(r)}]}

    return JSONResponse({"error": f"unknown MCP method: {method}"}, status_code=400)


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host=os.environ.get("ARC_BIND_HOST", "127.0.0.1"),
                port=int(os.environ.get("ARC_PORT", "7860")), reload=False, log_level="info")
