"""
core/agent_workflow.py — bounded, policy-gated agent loop for Arc.

Connects the existing ToolDispatcher to APIProvisioner.complete():
model -> tool_calls -> policy check -> dispatch -> tool results -> model.

Safety defaults (nothing here is enabled silently):
  * Tools: only READ tools are exposed/executed unless the caller names more
    in ``allowed_tools``. WRITE tools need to be named. DESTRUCTIVE/outbound
    tools additionally need the env switch ARC_AGENT_ALLOW_DESTRUCTIVE=1.
    Unknown tools are treated as DESTRUCTIVE.
  * Inference: only local providers are used. NEXOS/XAI (outbound) require
    ``allow_outbound=True`` AND ARC_ALLOW_OUTBOUND=1; without both, provider
    fallback chains are pinned to local providers.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from typing import Any, Optional

from core.api_provision import ChatMessage, CompletionRequest, Provider
from core.ethics_gate import EthicsGate
from core.tool_dispatcher import ToolDispatcher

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


class AgentWorkflow:
    def __init__(self, provisioner: Any, dispatcher: ToolDispatcher) -> None:
        self._prov = provisioner
        self._dispatcher = dispatcher
        self._gate = EthicsGate(author_id="arc", default_role_tag="agent_step")

    def tool_decision(self, name: str, allowed_tools: set[str]) -> tuple[bool, str]:
        tier = TOOL_TIERS.get(name, DESTRUCTIVE)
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
    ) -> WorkflowResult:
        if provider in OUTBOUND_PROVIDERS and not (allow_outbound and _env_on("ARC_ALLOW_OUTBOUND")):
            raise PermissionError(
                "outbound provider requires allow_outbound=true and ARC_ALLOW_OUTBOUND=1"
            )
        providers = (
            None if allow_outbound and _env_on("ARC_ALLOW_OUTBOUND") else set(LOCAL_PROVIDERS)
        )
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
        if report.recommendation != "ALLOW":
            allowed = set()
        ladder = [model] + [m for m in (weight_steps or []) if m != model]
        rung, used = 0, [model or ""]
        steps_cap = max(1, min(int(max_steps), MAX_STEPS_CAP))
        convo = list(messages)
        log: list[dict] = []
        last = None

        for step in range(1, steps_cap + 1):
            meta = dict(metadata or {})
            if providers is not None:
                meta["allowed_providers"] = providers
            while True:
                # Step down one weight rung (lighter model, half the tokens) on failure.
                last = await self._prov.complete(CompletionRequest(
                    messages=convo, model=ladder[rung],
                    max_tokens=max(128, max_tokens >> rung),
                    temperature=temperature, provider=provider, tools=tools, metadata=meta,
                ))
                if not last.error or rung + 1 >= len(ladder):
                    break
                rung += 1
                used.append(ladder[rung])
            if last.error:
                return WorkflowResult("", last.provider.name, last.model, step, "error", log,
                                      last.error, ethics_log, signature, used)
            if not last.tool_calls:
                return WorkflowResult(last.content, last.provider.name, last.model, step, "final",
                                      log, None, ethics_log, signature, used)

            convo.append(ChatMessage(role="assistant", content=last.content, tool_calls=last.tool_calls))
            for tc in last.tool_calls:
                fn = tc.get("function", {})
                name = fn.get("name", "")
                ok, reason = self.tool_decision(name, allowed)
                if ok:
                    verdict = self._gate.evaluate_input(
                        fn.get("arguments", "") if isinstance(fn.get("arguments", ""), str)
                        else json.dumps(fn.get("arguments", {})),
                        action_description="tool:" + name)
                    ethics_log.append({"stage": "tool", "tool": name, **verdict.log_entry})
                    if verdict.recommendation != "ALLOW":
                        ok, reason = False, "blocked by ethical core: " + verdict.recommendation
                if ok:
                    result = self._dispatcher.dispatch_all([tc])[0][1]
                else:
                    result = '{"error": "tool call denied: %s"}' % reason
                log.append({"step": step, "tool": name, "executed": ok, "reason": reason})
                convo.append(ChatMessage(role="tool", content=result, tool_call_id=tc.get("id", "")))

        return WorkflowResult(last.content, last.provider.name, last.model, steps_cap, "max_steps",
                              log, None, ethics_log, signature, used)
