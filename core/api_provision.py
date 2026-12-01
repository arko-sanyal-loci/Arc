"""
core/api_provision.py — API key provisioning for Arc's local and remote providers

nexos.ai: OpenAI-compatible gateway to 200+ models at https://api.nexos.ai
  - Single endpoint for Grok, Claude, GPT-4, Llama, Mistral, etc.
  - Smart routing + auto-failover built in
  - Headers: X-Api-Key: nexos-... OR Authorization: Bearer nexos-...

xAI: Grok API (direct)
  - Endpoint: https://api.x.ai/v1
  - OpenAI-compatible interface
  - Models: grok-2, grok-2-mini, grok-3 (when available)

Role in Arc — dual-track local inference:
  - LOCAL        RTX 5060 Ti (16GB GDDR7) — Ollama CUDA — localhost:11434/v1
                 Used for: nomic-embed, ≤8B models, single-user fast path
  - LOCAL_INTEL  Arc Pro B70 (32GB GDDR6) — Intel LLM-Scaler vLLM — localhost:8000/v1
                 Used for: 9B–70B models, mobile/web concurrent traffic
  - LOCAL_SGLANG Arc Pro B70 — SGLang XPU (experimental) — localhost:7000/v1
  - NEXOS        nexos.ai (burst / heavy tasks)
  - XAI          xAI Grok (failsafe)
  - ANTHROPIC    Claude Messages API (explicit opt-in only)
  - Claude key storage: ARC_ANTHROPIC_KEY_FILE (private file) or ARC_ANTHROPIC_KEY

Routing: embed/small → LOCAL → LOCAL_INTEL → NEXOS → XAI
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
import time
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import AsyncGenerator, Optional
from urllib.parse import urlsplit

import aiohttp

from core.cache_layer import (AgentCacheScope, AgentResponseCache, PromptCacheLayer,
                              CacheTTL, LociItem, cache_layer)  # noqa: F401
from core.message_budget import budget_messages


# ── Provider definitions ───────────────────────────────────────────────────────

class Provider(Enum):
    LOCAL        = auto()   # RTX 5060 Ti — Ollama CUDA — localhost:11434
    LOCAL_INTEL  = auto()   # Arc Pro B70 — Intel LLM-Scaler vLLM — localhost:8000
    LOCAL_SGLANG = auto()   # Arc Pro B70 — SGLang XPU (experimental) — localhost:7000
    NEXOS        = auto()   # nexos.ai gateway (burst / offset compute)
    XAI          = auto()   # xAI Grok (failsafe)
    ANTHROPIC    = auto()   # Direct Claude Messages API (explicit opt-in)


PROVIDER_ENDPOINTS = {
    Provider.LOCAL:        os.environ.get(
        "LOCI_LOCAL_BASE_URL",
        os.environ.get("ARC_LOCAL_ENDPOINT", "http://localhost:11434/v1"),
    ),
    Provider.LOCAL_INTEL:  os.environ.get(
        "LOCI_LOCAL_INTEL_BASE_URL", "http://localhost:8000/v1"
    ),
    Provider.LOCAL_SGLANG: os.environ.get(
        "LOCI_LOCAL_SGLANG_BASE_URL", "http://localhost:7000/v1"
    ),
    Provider.NEXOS:  "https://api.nexos.ai/v1",
    Provider.XAI:    "https://api.x.ai/v1",
    Provider.ANTHROPIC: "https://api.anthropic.com/v1",
}

def project_memory_endpoint() -> str:
    """Only a literal loopback OpenAI-compatible listener may receive private evidence."""
    value = PROVIDER_ENDPOINTS[Provider.LOCAL]
    if any(ord(ch) <= 32 or ord(ch) == 127 or ch == "\\" for ch in value):
        raise ValueError("invalid local inference endpoint")
    url = urlsplit(value)
    if (url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1", "::1"}
            or url.username is not None or url.password is not None
            or url.path not in {"/v1", "/v1/"} or url.query or url.fragment
            or not url.port):
        raise ValueError("private memory requires a literal loopback inference endpoint")
    host = "[::1]" if url.hostname == "::1" else "127.0.0.1"
    return f"http://{host}:{url.port}/v1"


PROVIDER_MODELS = {
    Provider.LOCAL:        os.environ.get("LOCI_LOCAL_MODEL", "arc-local"),
    Provider.LOCAL_INTEL:  os.environ.get("LOCI_LOCAL_INTEL_MODEL", "arc-b70"),
    Provider.LOCAL_SGLANG: os.environ.get("LOCI_LOCAL_SGLANG_MODEL", "arc-b70-sglang"),
    Provider.NEXOS:        "meta-llama/llama-3.3-70b-instruct",  # default; overridable
    Provider.XAI:          "grok-2",
    Provider.ANTHROPIC:    os.environ.get("ARC_ANTHROPIC_MODEL", "claude-sonnet-4-5-20250929"),
}

ANTHROPIC_VERSION = "2023-06-01"


def _anthropic_key_from_env() -> Optional[str]:
    """Prefer a private key file, avoiding a secret in the process environment."""
    key_file = os.environ.get("ARC_ANTHROPIC_KEY_FILE")
    if key_file:
        path = Path(key_file).expanduser()
        try:
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
            with os.fdopen(os.open(path, flags), encoding="utf-8") as handle:
                mode = os.fstat(handle.fileno()).st_mode
                if not stat.S_ISREG(mode):
                    raise ValueError("ARC_ANTHROPIC_KEY_FILE must name a regular file")
                if os.name == "posix" and mode & 0o077:
                    raise ValueError("ARC_ANTHROPIC_KEY_FILE must be private (chmod 600)")
                key = handle.read().strip()
        except OSError as exc:
            raise ValueError("ARC_ANTHROPIC_KEY_FILE cannot be read securely") from exc
        if not key:
            raise ValueError("ARC_ANTHROPIC_KEY_FILE is empty")
        return key
    return os.environ.get("ARC_ANTHROPIC_KEY") or None


def _anthropic_payload(messages: list[dict], tools: list[dict], req: "CompletionRequest", model: str, *, stream: bool) -> dict:
    """Convert Arc's OpenAI-shaped tool transcript to native Messages API."""
    system: list[dict] = []
    conversation: list[dict] = []
    for message in messages:
        role = message["role"]
        content = message["content"]
        if role == "system":
            blocks = content if isinstance(content, list) else [{"type": "text", "text": content}]
            system.extend(blocks)
        elif role == "assistant" and message.get("tool_calls"):
            blocks = (list(content) if isinstance(content, list) else
                      ([{"type": "text", "text": content}] if content else []))
            for call in message["tool_calls"]:
                function = call["function"]
                arguments = function["arguments"]
                blocks.append({
                    "type": "tool_use", "id": call["id"], "name": function["name"],
                    "input": json.loads(arguments) if isinstance(arguments, str) else arguments,
                })
            conversation.append({"role": "assistant", "content": blocks})
        elif role == "tool":
            if not message.get("tool_call_id"):
                raise ValueError("Anthropic tool result is missing tool_call_id")
            result = {"type": "tool_result", "tool_use_id": message["tool_call_id"],
                      "content": content or ""}
            if conversation and conversation[-1]["role"] == "user" and isinstance(conversation[-1]["content"], list) and all(
                block.get("type") == "tool_result" for block in conversation[-1]["content"]
            ):
                conversation[-1]["content"].append(result)
            else:
                conversation.append({"role": "user", "content": [result]})
        elif role in ("user", "assistant"):
            conversation.append({"role": role, "content": content or ""})
        else:
            raise ValueError(f"Unsupported Anthropic message role: {role}")
    payload = {
        "model": model,
        "messages": conversation,
        "max_tokens": min(req.max_tokens, int(os.environ.get("ARC_OUTPUT_TOKEN_CAP", "4096"))),
        "temperature": req.temperature,
        "stream": stream,
    }
    if system:
        payload["system"] = system
    if tools:
        native_tools = []
        for tool in tools:
            function = tool.get("function", tool)
            native = {
                "name": function["name"],
                "description": function.get("description", ""),
                "input_schema": function.get("parameters", function.get("input_schema", {"type": "object"})),
            }
            if "cache_control" in tool:
                native["cache_control"] = tool["cache_control"]
            native_tools.append(native)
        payload["tools"] = native_tools
    return payload

# Routing table: model size → preferred provider
# Small (embed, ≤8B) → LOCAL; large (9B–70B) → LOCAL_INTEL; fallback chain: NEXOS → XAI
def provider_for_model(model_name: str) -> Provider:
    """
    Heuristic: pick LOCAL_INTEL for large models, LOCAL for small.
    arc-runtime callers can override by passing provider= explicitly.
    """
    lower = model_name.lower()
    large_tokens = ("70b", "72b", "65b", "34b", "32b", "30b", "13b", "14b")
    if any(t in lower for t in large_tokens):
        return Provider.LOCAL_INTEL
    return Provider.LOCAL

HEALTH_PATH = "/dev/shm/arc_api_health.json"


@dataclass
class APIKeys:
    nexos:         Optional[str] = None
    xai:           Optional[str] = None
    local:         Optional[str] = None   # optional; most local servers don't need a key
    local_intel:   Optional[str] = None   # Intel vLLM — usually "local" or empty
    local_sglang:  Optional[str] = None   # SGLang XPU — usually "local" or empty
    anthropic:     Optional[str] = None

    @staticmethod
    def _env_secret(name: str, legacy: str | None = None) -> Optional[str]:
        """Accept systemd credential files without putting keys in config or argv."""
        filename = os.environ.get(f"{name}_FILE")
        if filename:
            path = Path(filename)
            if path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
                raise ValueError(f"{name}_FILE must be private to its owner")
            return path.read_text().strip() or None
        return os.environ.get(name) or (os.environ.get(legacy) if legacy else None)

    @classmethod
    def from_env(cls) -> "APIKeys":
        # Primary names match arc_config.yaml / .env.example (ARC_*_KEY).
        # Legacy aliases (without ARC_ prefix) are accepted as fallback.
        return cls(
            nexos=cls._env_secret("ARC_NEXOS_KEY", "NEXOS_API_KEY"),
            xai=cls._env_secret("ARC_XAI_KEY", "XAI_API_KEY"),
            local=cls._env_secret("ARC_LOCAL_API_KEY") or "ollama",
            local_intel=cls._env_secret("LOCI_LOCAL_INTEL_API_KEY") or "local",
            local_sglang=cls._env_secret("LOCI_LOCAL_SGLANG_API_KEY") or "local",
            anthropic=_anthropic_key_from_env(),
        )

    @classmethod
    def from_config(cls, config_path: str = "config/arc_config.yaml") -> "APIKeys":
        """Load legacy YAML keys, with private credential files/env taking priority."""
        try:
            import yaml  # type: ignore
            cfg = yaml.safe_load(Path(config_path).read_text()) or {}
            keys = cfg.get("api_keys", {}) or {}
            def legacy(name: str, default: str | None = None) -> str | None:
                value = keys.get(name, default)
                # Sample YAML contains literal ${NAME} placeholders, not keys.
                if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
                    return None
                return value
            return cls(
                nexos=cls._env_secret("ARC_NEXOS_KEY", "NEXOS_API_KEY") or legacy("nexos"),
                xai=cls._env_secret("ARC_XAI_KEY", "XAI_API_KEY") or legacy("xai"),
                local=cls._env_secret("ARC_LOCAL_API_KEY") or legacy("local", "ollama"),
                local_intel=cls._env_secret("LOCI_LOCAL_INTEL_API_KEY") or legacy("local_intel", "local"),
                local_sglang=cls._env_secret("LOCI_LOCAL_SGLANG_API_KEY") or legacy("local_sglang", "local"),
                # Claude credentials are deliberately never read from YAML.
                anthropic=_anthropic_key_from_env(),
            )
        except Exception:
            return cls.from_env()

    def for_provider(self, p: Provider) -> Optional[str]:
        return {
            Provider.NEXOS:        self.nexos,
            Provider.XAI:          self.xai,
            Provider.LOCAL:        self.local,
            Provider.LOCAL_INTEL:  self.local_intel,
            Provider.LOCAL_SGLANG: self.local_sglang,
            Provider.ANTHROPIC:    self.anthropic,
        }.get(p)


# ── Health check ───────────────────────────────────────────────────────────────

@dataclass
class ProviderHealth:
    provider:       Provider
    reachable:      bool  = False
    latency_ms:     float = 0.0
    last_checked:   float = field(default_factory=time.time)
    error:          str   = ""


async def _ping_provider(
    session: aiohttp.ClientSession,
    provider: Provider,
    keys: APIKeys,
    timeout: float = 4.0,
) -> ProviderHealth:
    endpoint = PROVIDER_ENDPOINTS[provider]
    key      = keys.for_provider(provider)
    headers  = {}
    if provider == Provider.ANTHROPIC and not key:
        return ProviderHealth(provider=provider, error="not configured")
    if provider == Provider.ANTHROPIC:
        headers["x-api-key"] = key
        headers["anthropic-version"] = ANTHROPIC_VERSION
    elif key:
        headers["Authorization"] = f"Bearer {key}"
    if provider == Provider.NEXOS and key:
        headers["X-Api-Key"] = key

    t0 = time.monotonic()
    try:
        async with session.get(
            f"{endpoint}/models",
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as resp:
            latency = (time.monotonic() - t0) * 1000
            ok = resp.status == 200 if provider == Provider.ANTHROPIC else resp.status in (200, 401)
            return ProviderHealth(
                provider=provider,
                reachable=ok,
                latency_ms=latency,
                last_checked=time.time(),
                error="" if ok else f"HTTP {resp.status}",
            )
    except Exception as exc:
        return ProviderHealth(
            provider=provider,
            reachable=False,
            latency_ms=(time.monotonic() - t0) * 1000,
            last_checked=time.time(),
            error=str(exc),
        )


async def health_check_all(keys: APIKeys) -> dict[Provider, ProviderHealth]:
    async with aiohttp.ClientSession() as session:
        results = await asyncio.gather(
            _ping_provider(session, Provider.LOCAL,        keys),
            _ping_provider(session, Provider.LOCAL_INTEL,  keys),
            _ping_provider(session, Provider.LOCAL_SGLANG, keys),
            _ping_provider(session, Provider.NEXOS,        keys),
            _ping_provider(session, Provider.XAI,          keys),
            _ping_provider(session, Provider.ANTHROPIC,    keys),
        )
    health = {r.provider: r for r in results}
    # Publish to shm
    try:
        Path(HEALTH_PATH).write_text(json.dumps({
            p.name: {
                "reachable":    h.reachable,
                "latency_ms":   round(h.latency_ms, 1),
                "last_checked": h.last_checked,
                "error":        h.error,
            }
            for p, h in health.items()
        }))
    except OSError:
        pass
    return health


# ── Chat completion client ─────────────────────────────────────────────────────

@dataclass
class ChatMessage:
    role:    str
    content: str | None
    tool_calls: list[dict] | None = None
    tool_call_id: str | None = None


def _message_payload(message: ChatMessage) -> dict:
    """Preserve assistant tool calls and their matching tool results on replay."""
    payload = {"role": message.role, "content": message.content}
    if message.tool_calls is not None:
        payload["tool_calls"] = message.tool_calls
    if message.tool_call_id is not None:
        payload["tool_call_id"] = message.tool_call_id
    return payload


@dataclass
class CompletionRequest:
    messages:         list[ChatMessage]
    model:            Optional[str]        = None
    max_tokens:       int                  = 1024
    temperature:      float                = 0.7
    stream:           bool                 = False
    provider:         Provider             = Provider.LOCAL
    metadata:         dict                 = field(default_factory=dict)
    # Prompt caching support (Anthropic / nexos Claude routes only)
    tools:            list                 = field(default_factory=list)
    retrieved_items:  list                 = field(default_factory=list)
    enable_caching:   bool                 = True
    # Internal trusted agent callers only. HTTP chat does not set this.
    agent_cache_scope: Optional[AgentCacheScope] = None
    private_project_memory: bool = False


@dataclass
class CompletionResponse:
    content:      str
    provider:     Provider
    model:        str
    tokens_used:  int
    latency_ms:   float
    error:        Optional[str]  = None
    tool_calls:   list[dict]      = field(default_factory=list)
    cache_hit:    bool           = False


class APIProvisioner:
    """
    Arc API provisioner.

    Routing priority:
      1. Local (sovereignty / always first if model is loaded)
      2. nexos.ai (compute offset — heavier tasks or when local is saturated)
      3. xAI Grok (failsafe — when nexos unreachable)
      Direct Claude requires an explicit ANTHROPIC request.

    Usage:
        prov = APIProvisioner.from_config()
        await prov.start()
        response = await prov.complete(CompletionRequest(messages=[...]))
        await prov.stop()
    """

    def __init__(self, keys: APIKeys, *, agent_cache_dir: Optional[str] = None) -> None:
        self._keys      = keys
        self._health:   dict[Provider, ProviderHealth] = {}
        self._session:  Optional[aiohttp.ClientSession] = None
        self._running   = False
        self._agent_cache = AgentResponseCache(disk_dir=agent_cache_dir)

    @classmethod
    def from_env(cls) -> "APIProvisioner":
        return cls(APIKeys.from_env(), agent_cache_dir=os.environ.get("ARC_AGENT_RESPONSE_CACHE_DIR"))

    @classmethod
    def from_config(cls, path: str = "config/arc_config.yaml") -> "APIProvisioner":
        return cls(APIKeys.from_config(path),
                   agent_cache_dir=os.environ.get("ARC_AGENT_RESPONSE_CACHE_DIR"))

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def start(self) -> None:
        self._session = aiohttp.ClientSession()
        self._running = True
        self._health  = await health_check_all(self._keys)

    async def stop(self) -> None:
        self._running = False
        self._agent_cache.clear()
        if self._session:
            await self._session.close()

    # ── Routing ───────────────────────────────────────────────────────────────

    def _pick_provider(self, requested: Provider) -> Provider:
        """
        Follow the priority chain, falling back on health.

        Chains:
          LOCAL        → LOCAL only (sovereignty; no API fallback for embed/small)
          LOCAL_INTEL  → LOCAL_INTEL → NEXOS → XAI
          LOCAL_SGLANG → LOCAL_SGLANG → LOCAL_INTEL → NEXOS → XAI
          NEXOS        → NEXOS → XAI
          XAI          → XAI only
          ANTHROPIC    → ANTHROPIC only (never an implicit cloud fallback)
        """
        chains: dict[Provider, list[Provider]] = {
            Provider.LOCAL:        [Provider.LOCAL],
            Provider.LOCAL_INTEL:  [Provider.LOCAL_INTEL, Provider.NEXOS, Provider.XAI],
            Provider.LOCAL_SGLANG: [Provider.LOCAL_SGLANG, Provider.LOCAL_INTEL, Provider.NEXOS, Provider.XAI],
            Provider.NEXOS:        [Provider.NEXOS, Provider.XAI],
            Provider.XAI:          [Provider.XAI],
            Provider.ANTHROPIC:    [Provider.ANTHROPIC],
        }
        for p in chains.get(requested, [requested]):
            h = self._health.get(p)
            if h and h.reachable:
                return p
        # Last resort: return requested even if unhealthy
        return requested

    # ── Completion ────────────────────────────────────────────────────────────

    async def complete(self, req: CompletionRequest) -> CompletionResponse:
        if req.private_project_memory:
            try:
                if (req.provider is not Provider.LOCAL or req.model is not None or req.stream
                        or req.tools or req.enable_caching or req.agent_cache_scope is not None
                        or (self._session is not None and self._session.trust_env)):
                    raise ValueError("unapproved private memory inference route")
                endpoint = project_memory_endpoint()
            except ValueError:
                return CompletionResponse("", Provider.LOCAL, "", 0, 0.0,
                                          "Private memory inference unavailable")
            provider = Provider.LOCAL  # never call the provider fallback selector
        else:
            provider = self._pick_provider(req.provider)
            endpoint = PROVIDER_ENDPOINTS[provider]
        model    = req.model or PROVIDER_MODELS[provider]
        key      = self._keys.for_provider(provider)

        if provider == Provider.ANTHROPIC and not key:
            return CompletionResponse("", provider, model, 0, 0.0, "Anthropic key is not configured")

        headers = {"Content-Type": "application/json"}
        if provider == Provider.ANTHROPIC:
            headers.update({"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION})
        elif key:
            headers["Authorization"] = f"Bearer {key}"
        if provider == Provider.NEXOS and key:
            headers["X-Api-Key"] = key

        # Refresh local spatial/hardware orientation on every inference, including
        # requests that reach this provisioner outside the dashboard UI.
        from core.orientation import orient_messages
        oriented = orient_messages(req.messages, req.metadata.get("interaction_profile"),
                                   separate_orientation=True)
        raw_msgs: list[dict] = [_message_payload(m) for m in oriented]
        # Tool calls and results form a linked transcript; never rewrite their
        # IDs or drop one side of the pair while compressing older chat turns.
        if all(isinstance(m["content"], str) and not m.get("tool_calls")
               and m["role"] != "tool" for m in raw_msgs):
            context = budget_messages(raw_msgs, int(os.environ.get("ARC_CONTEXT_BUDGET_TOKENS", "4096")))
            if context.budget_exceeded_by_protected_text:
                return CompletionResponse(content="", provider=provider, model=model, tokens_used=0,
                                          latency_ms=0, error="System text and latest user message exceed the context budget")
            raw_msgs = context.messages
        raw_tools = req.tools or []

        # Apply prompt caching breakpoints for Claude-family models
        cache = PromptCacheLayer(
            enabled     = req.enable_caching and provider != Provider.XAI,
            default_ttl = CacheTTL.EPHEMERAL,
        )
        cached_msgs, cached_tools = cache.annotate(
            messages        = raw_msgs,
            tools           = raw_tools,
            retrieved_items = req.retrieved_items,
            model           = model,
        )
        # Merge extended-TTL beta headers if needed
        headers.update(cache.all_extra_headers())

        payload: dict = {
            "model":       model,
            "messages":    cached_msgs,
            "max_tokens":  min(req.max_tokens, int(os.environ.get("ARC_OUTPUT_TOKEN_CAP", "4096"))),
            "temperature": req.temperature,
            "stream":      False,
        }
        if cached_tools:
            payload["tools"] = cached_tools

        if provider == Provider.ANTHROPIC:
            try:
                payload = _anthropic_payload(cached_msgs, cached_tools or [], req, model, stream=False)
            except ValueError as exc:
                return CompletionResponse("", provider, model, 0, 0.0, str(exc))

        path = "/messages" if provider == Provider.ANTHROPIC else "/chat/completions"

        if self._session is None:
            raise RuntimeError("APIProvisioner.start() must be called before complete()")

        # Only deterministic, side-effect-free internal agent requests opt in.
        # Hash the exact provider payload, including the fresh orientation,
        # so a changed context cannot reuse an old answer.
        cache_key: Optional[str] = None
        if (req.enable_caching and req.agent_cache_scope is not None and req.temperature == 0 and
                not req.tools and not req.retrieved_items and not req.stream):
            try:
                cache_key = self._agent_cache.fingerprint(
                    req.agent_cache_scope, provider.name, payload, key)
            except (TypeError, ValueError):
                pass
            if cache_key is not None:
                hit = self._agent_cache.get(cache_key)
                if hit is not None:
                    return CompletionResponse(content=hit, provider=provider, model=model,
                                              tokens_used=0, latency_ms=0.0, cache_hit=True)

        t0 = time.monotonic()
        try:
            async with self._session.post(
                f"{endpoint}{path}",
                headers=headers,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=120),
                **({"allow_redirects": False} if req.private_project_memory else {}),
            ) as resp:
                latency = (time.monotonic() - t0) * 1000
                data = await resp.json()
                if resp.status != 200:
                    if req.private_project_memory:
                        return CompletionResponse("", provider, model, 0, latency,
                                                  "Private memory inference unavailable")
                    detail = (data.get("error", {}).get("type", "unknown")
                              if provider == Provider.ANTHROPIC else str(data))
                    return CompletionResponse(
                        content="",
                        provider=provider,
                        model=model,
                        tokens_used=0,
                        latency_ms=latency,
                        error=f"HTTP {resp.status}: {detail}",
                    )
                if provider == Provider.ANTHROPIC:
                    content = "".join(
                        block.get("text", "") for block in data.get("content", [])
                        if block.get("type") == "text"
                    )
                    tool_calls = [
                        {"id": block.get("id"), "type": "function", "function": {
                            "name": block.get("name"),
                            "arguments": json.dumps(block.get("input", {})),
                        }}
                        for block in data.get("content", []) if block.get("type") == "tool_use"
                    ]
                    usage = data.get("usage", {})
                    tokens_used = usage.get("input_tokens", 0) + usage.get("output_tokens", 0)
                else:
                    message = data["choices"][0]["message"]
                    content = message.get("content") or ""
                    tool_calls = message.get("tool_calls") or []
                    tokens_used = data.get("usage", {}).get("total_tokens", 0)
                if cache_key is not None and isinstance(content, str) and not tool_calls:
                    self._agent_cache.put(cache_key, content)
                return CompletionResponse(
                    content=content,
                    provider=provider,
                    model=model,
                    tokens_used=tokens_used,
                    latency_ms=latency,
                    tool_calls=tool_calls,
                )
        except Exception as exc:
            latency = (time.monotonic() - t0) * 1000
            return CompletionResponse(
                content="",
                provider=provider,
                model=model,
                tokens_used=0,
                latency_ms=latency,
                error=("Private memory inference unavailable"
                       if req.private_project_memory else str(exc)),
            )

    async def stream(
        self,
        req: CompletionRequest,
    ) -> AsyncGenerator[str, None]:
        """Streaming completion — yields content chunks."""
        if req.private_project_memory:
            raise ValueError("private project memory is not supported on streaming transport")
        provider = self._pick_provider(req.provider)
        endpoint = PROVIDER_ENDPOINTS[provider]
        model    = req.model or PROVIDER_MODELS[provider]
        key      = self._keys.for_provider(provider)

        if provider == Provider.ANTHROPIC and not key:
            raise RuntimeError("Anthropic key is not configured")
        if provider == Provider.ANTHROPIC and req.tools:
            raise RuntimeError("Streaming Anthropic tool calls require the non-streaming tool loop")

        headers = {"Content-Type": "application/json"}
        if provider == Provider.ANTHROPIC:
            headers.update({"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION})
        elif key:
            headers["Authorization"] = f"Bearer {key}"
        if provider == Provider.NEXOS and key:
            headers["X-Api-Key"] = key

        from core.orientation import orient_messages
        oriented = orient_messages(req.messages, req.metadata.get("interaction_profile"),
                                   separate_orientation=True)
        raw_msgs2: list[dict] = [_message_payload(m) for m in oriented]
        if all(isinstance(m["content"], str) and not m.get("tool_calls")
               and m["role"] != "tool" for m in raw_msgs2):
            context2 = budget_messages(raw_msgs2, int(os.environ.get("ARC_CONTEXT_BUDGET_TOKENS", "4096")))
            if context2.budget_exceeded_by_protected_text:
                raise ValueError("System text and latest user message exceed the context budget")
            raw_msgs2 = context2.messages
        raw_tools2 = req.tools or []

        cache2 = PromptCacheLayer(
            enabled     = req.enable_caching and provider != Provider.XAI,
            default_ttl = CacheTTL.EPHEMERAL,
        )
        cached_msgs2, cached_tools2 = cache2.annotate(
            messages        = raw_msgs2,
            tools           = raw_tools2,
            retrieved_items = req.retrieved_items,
            model           = model,
        )
        headers.update(cache2.all_extra_headers())

        payload: dict = {
            "model":       model,
            "messages":    cached_msgs2,
            "max_tokens":  min(req.max_tokens, int(os.environ.get("ARC_OUTPUT_TOKEN_CAP", "4096"))),
            "temperature": req.temperature,
            "stream":      True,
        }
        if cached_tools2:
            payload["tools"] = cached_tools2

        if provider == Provider.ANTHROPIC:
            payload = _anthropic_payload(cached_msgs2, cached_tools2 or [], req, model, stream=True)
        path = "/messages" if provider == Provider.ANTHROPIC else "/chat/completions"

        if self._session is None:
            raise RuntimeError("APIProvisioner.start() must be called before stream()")
        async with self._session.post(
            f"{endpoint}{path}",
            headers=headers,
            json=payload,
            timeout=aiohttp.ClientTimeout(total=300),
        ) as resp:
            if provider == Provider.ANTHROPIC and resp.status != 200:
                raise RuntimeError(f"Anthropic HTTP {resp.status}")
            async for line in resp.content:
                line = line.decode("utf-8").strip()
                if not line.startswith("data: "):
                    continue
                data_str = line[6:]
                if data_str == "[DONE]":
                    return
                try:
                    chunk = json.loads(data_str)
                    if provider == Provider.ANTHROPIC:
                        if chunk.get("type") == "error":
                            raise RuntimeError(f"Anthropic stream error: {chunk.get('error', {}).get('type', 'unknown')}")
                        if chunk.get("type") == "content_block_start" and chunk.get("content_block", {}).get("type") == "tool_use":
                            raise RuntimeError("Anthropic stream returned a tool call; use the non-streaming tool loop")
                        delta_block = chunk.get("delta", {})
                        delta = delta_block.get("text", "") if chunk.get("type") == "content_block_delta" and delta_block.get("type") == "text_delta" else ""
                    else:
                        delta = chunk["choices"][0]["delta"].get("content", "")
                    if delta:
                        yield delta
                except (json.JSONDecodeError, KeyError):
                    continue

    # ── Health refresh ────────────────────────────────────────────────────────

    async def refresh_health(self) -> dict[Provider, ProviderHealth]:
        self._health = await health_check_all(self._keys)
        return self._health

    @property
    def health(self) -> dict[Provider, ProviderHealth]:
        return self._health


# ── Standalone test ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys

    async def main():
        prov = APIProvisioner.from_env()
        await prov.start()

        print("[api_provision] health check:")
        for p, h in prov.health.items():
            print(f"  {p.name:8s}  reachable={h.reachable}  latency={h.latency_ms:.0f}ms  {h.error}")

        await prov.stop()

    asyncio.run(main())
