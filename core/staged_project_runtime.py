"""Opt-in, non-streaming scoped-memory bridge to a backend-attested lease."""
from dataclasses import dataclass
from math import isfinite

from core.api_provision import CompletionRequest, CompletionResponse, Provider
from core.inference_runtime import InferenceRuntimeAdapter, ModelKey, RuntimeAdapterError


@dataclass(frozen=True)
class StagedProjectRuntime:
    """Install only from trusted process configuration, never HTTP input.

    The operator binds an already loaded fixed artifact/device lease. There
    is no auto-loader, generic HTTP provider, implicit fallback or tool loop.
    """
    adapter: InferenceRuntimeAdapter
    target: ModelKey
    timeout_seconds: float = 20.0

    def __post_init__(self):
        if not isfinite(self.timeout_seconds) or not 0 < self.timeout_seconds <= 60:
            raise ValueError("invalid private runtime timeout")

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        if (request.provider is not Provider.LOCAL or request.stream or request.enable_caching
                or not request.private_project_memory or request.tools or request.model is not None):
            raise RuntimeAdapterError("invalid staged private runtime request")
        try:
            response = await self.adapter.generate(self.target, request, timeout=self.timeout_seconds)
        except RuntimeAdapterError:
            raise
        except Exception:
            # Never disclose backend exception details or initiate a retry.
            raise RuntimeAdapterError("staged private runtime failed") from None
        if (not isinstance(response, CompletionResponse) or response.provider is not Provider.LOCAL
                or response.model != self.target.name or response.tool_calls or response.cache_hit):
            raise RuntimeAdapterError("invalid staged private runtime result")
        return response
