"""Bounded OpenAI tool-call replay for the safe Arc chat built-ins."""

from __future__ import annotations

import json
from dataclasses import replace

from core.chat_artifact import NAME, SCHEMA, TextDraft
from core.api_provision import ChatMessage, CompletionRequest, CompletionResponse
from core.scratchpad import RequestScratchPad
from core.tool_dispatcher import ToolCall, dispatcher

SAFE_TOOLS = frozenset({
    "scratch_write", "scratch_read", "scratch_clear",
    "arc_calculate", "arc_tool_health",
})
MAX_TOOL_ROUNDS = 3
MAX_CALLS_PER_ROUND = 4
MAX_TOTAL_CALLS = 8
MAX_ARGUMENT_BYTES = 8192


def chat_tool_schemas() -> list[dict]:
    """Report the same registered tool inventory the chat loop advertises."""
    return [schema for schema in dispatcher.schemas()
            if schema["function"]["name"] in SAFE_TOOLS]


def _arguments(name: str, raw: object) -> dict:
    if isinstance(raw, str):
        if len(raw.encode("utf-8")) > MAX_ARGUMENT_BYTES:
            raise ValueError("tool arguments are too large")
        try:
            args = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("tool arguments are not valid JSON") from exc
    else:
        args = raw
        if len(json.dumps(args).encode("utf-8")) > MAX_ARGUMENT_BYTES:
            raise ValueError("tool arguments are too large")
    if not isinstance(args, dict):
        raise ValueError("tool arguments must be an object")
    if name in {"scratch_write", "scratch_read"}:
        key = args.get("key")
        if not isinstance(key, str) or not key or len(key) > 128:
            raise ValueError("scratch key must be 1–128 characters")
    if name == "scratch_write":
        if not isinstance(args.get("value"), str) or len(args["value"]) > 4096:
            raise ValueError("scratch value must be a string of at most 4096 characters")
        if args.get("tier", "hop") not in {"hop", "kernel"}:
            raise ValueError("scratch tier must be hop or kernel")
        if not isinstance(args.get("overwrite", False), bool):
            raise ValueError("scratch overwrite must be boolean")
    return args


async def complete_with_tools(provisioner, req: CompletionRequest, pad: RequestScratchPad, draft: TextDraft | None = None) -> CompletionResponse:
    """Complete a chat with up to three tool rounds and an explicit allowlist.

    Tool state and transcript live only for this request. Unadvertised tools may
    appear in a model response, but are returned as errors and never dispatched.
    """
    # Chat is limited to request-local built-ins. A process-wide browser flag
    # does not authorize a browser action for this caller or request.
    allowed = SAFE_TOOLS if draft is None else SAFE_TOOLS | {NAME}
    schemas = chat_tool_schemas() + ([SCHEMA] if draft is not None else [])
    messages = list(req.messages)
    calls_used = 0
    tokens_used = 0
    latency_ms = 0.0

    for round_number in range(MAX_TOOL_ROUNDS + 1):
        context = pad.to_context_block()
        current_messages = ([ChatMessage(role="system", content=context)] if context else []) + messages
        current = replace(req, messages=current_messages,
                          tools=schemas if round_number < MAX_TOOL_ROUNDS else [])
        response = await provisioner.complete(current)
        tokens_used += response.tokens_used
        latency_ms += response.latency_ms
        response.tokens_used = tokens_used
        response.latency_ms = latency_ms
        if response.error or not response.tool_calls:
            return response

        calls = response.tool_calls
        if (round_number >= MAX_TOOL_ROUNDS or len(calls) > MAX_CALLS_PER_ROUND
                or calls_used + len(calls) > MAX_TOTAL_CALLS):
            response.error = "tool-call limit reached"
            response.content = ""
            return response

        # Preserve the exact assistant calls and follow each with its result.
        # Reject malformed IDs before dispatching any side effect.
        if any(not isinstance(call, dict) or not isinstance(call.get("id"), str)
               or not call["id"] or len(call["id"]) > 128
               or not isinstance(call.get("function"), dict)
               for call in calls):
            response.error = "malformed tool call from provider"
            response.content = ""
            return response
        messages.append(ChatMessage(role="assistant", content=response.content,
                                    tool_calls=calls))
        for call in calls:
            name = call["function"].get("name")
            if not isinstance(name, str) or name not in allowed:
                result = json.dumps({"error": "tool is not permitted"})
            else:
                try:
                    args = _arguments(name, call["function"].get("arguments", "{}"))
                    if name == NAME and draft is not None:
                        result = json.dumps(draft.stage(args))
                    else:
                        tool_call = ToolCall(id=call["id"], name=name, arguments=args)
                        result = dispatcher.dispatch(tool_call)
                except (TypeError, ValueError) as exc:
                    result = json.dumps({"error": str(exc)})
            messages.append(ChatMessage(role="tool", content=result,
                                        tool_call_id=call["id"]))
        calls_used += len(calls)

    raise AssertionError("unreachable tool loop state")
