"""
core/agent_workflow.py — bounded, policy-gated agent loop for Arc.

Connects the existing ToolDispatcher to APIProvisioner.complete():
model -> tool_calls -> policy check -> dispatch -> tool results -> model.

Safety defaults (nothing here is enabled silently):
  * Tools: only READ tools are exposed/executed unless the caller names more
    in ``allowed_tools``. WRITE tools need to be named. DESTRUCTIVE/outbound
    tools additionally need the env switch ARC_AGENT_ALLOW_DESTRUCTIVE=1.
    Unknown or unexposed tools are denied.
  * Inference: only local providers are used. NEXOS/XAI (outbound) require
    ``allow_outbound=True`` AND ARC_ALLOW_OUTBOUND=1; without both, provider
    fallback chains are pinned to local providers.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from dataclasses import dataclass, field
from typing import Any, Optional

from core.api_provision import ChatMessage, CompletionRequest, Provider
from core.ethics_gate import EthicsGate
from core.tool_dispatcher import ToolDispatcher
from core.agent_routing_policy import RequestBudget, RoutingPlan

ETHICAL_CORE_VERSION = "ethics_gate/1"


def ethical_core_signature() -> str:
    """Provenance stamp of the ethical core: SHA-256 of its version and source."""
    src = os.path.join(os.path.dirname(__file__), "ethics_gate.py")
    with open(src, "rb") as fh:
        return hashlib.sha256(ETHICAL_CORE_VERSION.encode() + b"\x00" + fh.read()).hexdigest()

OUTBOUND_PROVIDERS = frozenset({Provider.NEXOS, Provider.XAI})
LOCAL_PROVIDERS = frozenset(set(Provider) - OUTBOUND_PROVIDERS)

READ, WRITE, DESTRUCTIVE = "read", "write", "destructive"
TOOL_TIERS = {
    "scratch_read": READ,
    "calendar_read": READ,
    "scratch_write": WRITE,
    "calendar_write": WRITE,
    "scratch_clear": DESTRUCTIVE,
    "arc_browser_fetch": DESTRUCTIVE,  # outbound network
    "vps_exec": DESTRUCTIVE,           # remote SSH command
    "lora_plan": READ,
    "fs_search": WRITE,                # reads local files: must be named (data may reach outbound models)
    "fs_read": WRITE,
    "fs_write": WRITE,
}

MAX_STEPS_CAP = 8
MAX_ATTEMPTS_CAP = 12
MAX_OUTPUT_RESERVATION = 8192
MAX_TOOL_CALLS = 16


def _env_on(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes")


@dataclass
class WorkflowResult:
    content: str
    provider: str
    model: str
    steps: int
    stopped: str  # "final" | "max_steps" | "error"
    tool_log: list[dict] = field(default_factory=list)
    error: Optional[str] = None
    ethics_log: list[dict] = field(default_factory=list)
    signature: str = ""
    weight_steps_used: list[str] = field(default_factory=list)
    attempts: int = 0
    requested_output_tokens: int = 0
    reported_total_tokens: Optional[int] = None


class AgentWorkflow:
    def __init__(self, provisioner: Any, dispatcher: ToolDispatcher) -> None:
        self._prov = provisioner
        self._dispatcher = dispatcher
        self._gate = EthicsGate(author_id="arc", default_role_tag="agent_step")

    def tool_decision(self, name: str, allowed_tools: set[str]) -> tuple[bool, str]:
        tier = TOOL_TIERS.get(name)
        if tier is None:
            return False, "unknown tool denied"
        if tier == READ:
            return True, "read-only"
        if name not in allowed_tools:
            return False, f"{tier} tool not in allowed_tools"
        if tier == DESTRUCTIVE and not _env_on("ARC_AGENT_ALLOW_DESTRUCTIVE"):
            return False, "destructive tools disabled (ARC_AGENT_ALLOW_DESTRUCTIVE not set)"
        return True, "allowed"

    def exposed_schemas(self, allowed_tools: set[str]) -> list[dict]:
        out = []
        for schema in self._dispatcher.schemas():
            name = schema.get("function", schema).get("name", "")
            if self.tool_decision(name, allowed_tools)[0]:
                out.append(schema)
        return out

    async def run(
        self,
        messages: list[ChatMessage],
        *,
        provider: Provider = Provider.LOCAL,
        model: Optional[str] = None,
        allowed_tools: Optional[list[str]] = None,
        allow_outbound: bool = False,
        weight_steps: Optional[list[str]] = None,
        max_steps: int = 4,
        max_tokens: int = 1024,
        temperature: float = 0.7,
        metadata: Optional[dict] = None,
        route_plan: Optional[RoutingPlan] = None,
        authorized_tools: Optional[set[str]] = None,
    ) -> WorkflowResult:
        # route_plan is constructed by the trusted scheduler, never from raw model output.
        if route_plan is not None:
            if provider != Provider.LOCAL or allow_outbound or (model is not None and model != route_plan.model):
                raise PermissionError("graded routing requires the pinned local model")
            model = route_plan.model
            weight_steps = []  # never silently downgrade a graded task
            max_steps = min(max_steps, route_plan.max_steps)
            max_tokens = route_plan.per_attempt_tokens
        if provider in OUTBOUND_PROVIDERS and not (allow_outbound and _env_on("ARC_ALLOW_OUTBOUND")):
            raise PermissionError(
                "outbound provider requires allow_outbound=true and ARC_ALLOW_OUTBOUND=1"
            )
        providers = (
            None if allow_outbound and _env_on("ARC_ALLOW_OUTBOUND") else set(LOCAL_PROVIDERS)
        )
        if route_plan is not None:
            providers = {Provider.LOCAL}
        signature = ethical_core_signature()
        ethics_log: list[dict] = []

        # Ethical core runs first: DENY blocks the run, REVIEW strips tool access.
        user_text = "\n".join(m.content for m in messages if m.role == "user")
        report = self._gate.evaluate_input(user_text, action_description="agent run")
        ethics_log.append({"stage": "input", "signature": signature, **report.log_entry})
        if report.recommendation == "DENY":
            return WorkflowResult("", provider.name, model or "", 0, "blocked", [],
                                  "blocked by ethical core", ethics_log, signature)
        allowed = set(allowed_tools or [])
        tools = [] if report.recommendation != "ALLOW" else self.exposed_schemas(allowed)
        if authorized_tools is not None:
            tools = [schema for schema in tools
                     if schema.get("function", schema).get("name") in authorized_tools]
        exposed_names = {schema.get("function", schema).get("name") for schema in tools}
        if report.recommendation != "ALLOW":
            allowed = set()
        ladder = [model] + list(dict.fromkeys(m for m in (weight_steps or []) if m != model))[:MAX_ATTEMPTS_CAP - 1]
        rung, used = 0, [model or ""]
        steps_cap = max(1, min(int(max_steps), MAX_STEPS_CAP))
        convo = list(messages)
        log: list[dict] = []
        last = None
        budget = RequestBudget(
            total_output_tokens=min(MAX_OUTPUT_RESERVATION, route_plan.total_output_tokens) if route_plan else MAX_OUTPUT_RESERVATION,
            max_attempts=min(MAX_ATTEMPTS_CAP, route_plan.max_attempts) if route_plan else MAX_ATTEMPTS_CAP,
            deadline_seconds=min(180.0, route_plan.deadline_seconds) if route_plan else 180.0,
        )
        tool_cap = min(MAX_TOOL_CALLS, route_plan.max_tool_calls) if route_plan else MAX_TOOL_CALLS
        max_tokens = max(1, min(int(max_tokens), 4096))
        tool_count = 0
        reported_tokens = 0
        usage_complete = True

        def finish(content: str, step: int, stopped: str, error: Optional[str] = None) -> WorkflowResult:
            return WorkflowResult(content, last.provider.name if last else provider.name,
                                  last.model if last else model or "", step, stopped, log,
                                  error, ethics_log, signature, used, budget.attempts,
                                  budget.reserved_tokens,
                                  reported_tokens if usage_complete and budget.attempts else None)

        for step in range(1, steps_cap + 1):
            meta = dict(metadata or {})
            if providers is not None:
                meta["allowed_providers"] = providers
            while True:
                # Every attempt, including failures, consumes the reservation.
                grant = budget.reserve(max(1, max_tokens >> rung))
                if not grant:
                    return finish("", step - 1, "budget_exhausted", "inference budget exhausted")
                try:
                    last = await asyncio.wait_for(self._prov.complete(CompletionRequest(
                        messages=convo, model=ladder[rung], max_tokens=grant,
                        temperature=temperature, provider=provider, tools=tools, metadata=meta,
                    )), timeout=budget.remaining_seconds())
                except asyncio.TimeoutError:
                    usage_complete = False
                    return finish("", step, "timeout", "inference deadline exceeded")
                if type(last.tokens_used) is int and last.tokens_used > 0:
                    reported_tokens += last.tokens_used
                else:
                    usage_complete = False
                if route_plan is not None and (last.provider != Provider.LOCAL or last.model != route_plan.model):
                    return finish("", step, "error", "graded route identity mismatch")
                if not last.error or rung + 1 >= len(ladder):
                    break
                rung += 1
                used.append(ladder[rung])
            if last.error:
                return finish("", step, "error", last.error)
            if not last.tool_calls:
                return finish(last.content, step, "final")
            if not isinstance(last.tool_calls, list) or any(
                not isinstance(tc, dict) or not isinstance(tc.get("function"), dict)
                or not isinstance(tc["function"].get("name"), str) for tc in last.tool_calls
            ):
                return finish("", step, "error", "malformed tool calls")
            if step == steps_cap:
                return finish(last.content, step, "max_steps")
            if tool_count + len(last.tool_calls) > tool_cap:
                return finish("", step, "budget_exhausted", "tool-call budget exhausted")
            tool_count += len(last.tool_calls)

            convo.append(ChatMessage(role="assistant", content=last.content, tool_calls=last.tool_calls))
            for tc in last.tool_calls:
                fn = tc.get("function", {})
                name = fn.get("name", "")
                if budget.remaining_seconds() <= 0:
                    return finish("", step, "timeout", "workflow deadline reached before tool execution")
                ok, reason = self.tool_decision(name, allowed)
                if name not in exposed_names:
                    ok, reason = False, "tool not authorized for this run"
                if ok:
                    verdict = self._gate.evaluate_input(
                        fn.get("arguments", "") if isinstance(fn.get("arguments", ""), str)
                        else json.dumps(fn.get("arguments", {})),
                        action_description="tool:" + name)
                    ethics_log.append({"stage": "tool", "tool": name, **verdict.log_entry})
                    if verdict.recommendation != "ALLOW":
                        ok, reason = False, "blocked by ethical core: " + verdict.recommendation
                if ok:
                    try:
                        result = self._dispatcher.dispatch_all([tc])[0][1]
                    except (ValueError, TypeError, IndexError):
                        ok, reason = False, "malformed tool arguments"
                        result = json.dumps({"error": reason})
                else:
                    result = json.dumps({"error": "tool call denied: " + reason})
                log.append({"step": step, "tool": name, "executed": ok, "reason": reason})
                convo.append(ChatMessage(role="tool", content=result, tool_call_id=tc.get("id", "")))

        return finish(last.content if last else "", steps_cap, "max_steps")
