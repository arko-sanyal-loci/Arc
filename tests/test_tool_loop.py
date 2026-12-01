import asyncio
import json
import os
import unittest
from unittest.mock import patch

from core.api_provision import (
    APIKeys, APIProvisioner, ChatMessage, CompletionRequest, CompletionResponse, Provider,
)
from core.scratchpad import request_scratchpad
from core.tool_loop import SAFE_TOOLS, complete_with_tools, dispatcher


def reply(content="", calls=None):
    return CompletionResponse(content=content, provider=Provider.LOCAL, model="test",
                              tokens_used=2, latency_ms=3, tool_calls=calls or [])


def call(call_id, name, args):
    return {"id": call_id, "type": "function", "function": {
        "name": name, "arguments": json.dumps(args),
    }}


class FakeProvisioner:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    async def complete(self, req):
        self.requests.append(req)
        await asyncio.sleep(0)
        return self.responses.pop(0)


class ToolLoopTest(unittest.IsolatedAsyncioTestCase):
    def request(self):
        return CompletionRequest(messages=[ChatMessage("user", "calculate then remember")])

    async def test_dispatches_and_replays_with_request_local_scratchpad(self):
        model = FakeProvisioner([
            reply(calls=[call("one", "arc_calculate", {"operation": "add", "a": 2, "b": 3}),
                         call("two", "scratch_write", {"key": "sum", "value": "5", "tier": "kernel"})]),
            reply(calls=[call("three", "scratch_read", {"key": "sum"})]),
            reply("The answer is 5."),
        ])
        with request_scratchpad() as pad:
            result = await complete_with_tools(model, self.request(), pad)
            self.assertEqual(pad.get("sum"), "5")
        self.assertEqual(result.content, "The answer is 5.")
        self.assertEqual((result.tokens_used, result.latency_ms), (6, 9))
        advertised = {s["function"]["name"] for s in model.requests[0].tools}
        self.assertEqual(advertised, SAFE_TOOLS)
        replay = model.requests[1].messages
        self.assertEqual([m.role for m in replay[-4:]], ["user", "assistant", "tool", "tool"])
        self.assertEqual(replay[-2].tool_call_id, "one")
        self.assertEqual(json.loads(replay[-2].content)["result"], "5")
        self.assertEqual(replay[-1].tool_call_id, "two")
        self.assertIn("5", model.requests[1].messages[0].content)
        self.assertEqual(json.loads(model.requests[2].messages[-1].content)["value"], "5")

    async def test_unadvertised_browser_call_is_never_dispatched(self):
        model = FakeProvisioner([
            reply(calls=[call("browser", "arc_browser_fetch", {"url": "https://example.com"})]),
            reply("I cannot fetch that page."),
        ])
        with request_scratchpad() as pad:
            result = await complete_with_tools(model, self.request(), pad)
        self.assertEqual(result.content, "I cannot fetch that page.")
        self.assertNotIn("arc_browser_fetch", {s["function"]["name"] for s in model.requests[0].tools})
        self.assertEqual(json.loads(model.requests[1].messages[-1].content)["error"], "tool is not permitted")

    async def test_browser_flag_is_not_chat_authorization_and_calculator_still_works(self):
        model = FakeProvisioner([
            reply(calls=[call("browser", "arc_browser_fetch", {"url": "https://example.invalid"}),
                         call("calc", "arc_calculate", {"operation": "add", "a": 2, "b": 3})]),
            reply("The answer is 5; browser unavailable."),
        ])
        with patch.dict(os.environ, {"ARC_BROWSER_FETCH_ENABLED": "1"}), patch(
            "core.browser.fetch_page", return_value={"text": "not reached"}
        ) as fetch, patch.object(dispatcher, "dispatch", wraps=dispatcher.dispatch) as execute, \
                request_scratchpad() as pad:
            result = await complete_with_tools(model, self.request(), pad)
        # External tool must be denied *before* dispatcher/handler; the real
        # inert calculator dispatch is retained to prove a usable chat path.
        fetch.assert_not_called()
        self.assertEqual([c.args[0].name for c in execute.call_args_list], ["arc_calculate"])
        self.assertEqual(result.content, "The answer is 5; browser unavailable.")
        advertised = {s["function"]["name"] for s in model.requests[0].tools}
        self.assertEqual(advertised, {"scratch_write", "scratch_read", "scratch_clear",
                                      "arc_calculate", "arc_tool_health"})
        browser, calc = model.requests[1].messages[-2:]
        self.assertEqual(browser.tool_call_id, "browser")
        self.assertEqual(json.loads(browser.content)["error"], "tool is not permitted")
        self.assertEqual(calc.tool_call_id, "calc")
        self.assertEqual(json.loads(calc.content)["result"], "5")

    async def test_malformed_and_oversized_arguments_return_errors_without_writing(self):
        model = FakeProvisioner([
            reply(calls=[call("bad", "scratch_write", {"key": "x", "value": "a" * 5000}),
                         {"id": "json", "type": "function", "function": {
                             "name": "scratch_write", "arguments": "{"}}]),
            reply("done"),
        ])
        with request_scratchpad() as pad:
            await complete_with_tools(model, self.request(), pad)
            self.assertIsNone(pad.get("x"))
        errors = [json.loads(m.content)["error"] for m in model.requests[1].messages[-2:]]
        self.assertIn("scratch value", errors[0])
        self.assertIn("valid JSON", errors[1])

    async def test_bound_stops_repeated_calls(self):
        model = FakeProvisioner([reply(calls=[call(str(i), "arc_tool_health", {}) for i in range(5)])])
        with request_scratchpad() as pad:
            result = await complete_with_tools(model, self.request(), pad)
        self.assertEqual(result.error, "tool-call limit reached")
        self.assertEqual(len(model.requests), 1)

    async def test_calculator_rejects_division_by_zero(self):
        model = FakeProvisioner([
            reply(calls=[call("zero", "arc_calculate", {"operation": "divide", "a": 5, "b": 0})]),
            reply("Cannot divide by zero."),
        ])
        with request_scratchpad() as pad:
            await complete_with_tools(model, self.request(), pad)
        self.assertEqual(json.loads(model.requests[1].messages[-1].content)["error"], "division by zero")

    async def test_rest_chat_reaches_loop(self):
        from app import server
        model = FakeProvisioner([
            reply(calls=[call("health", "arc_tool_health", {})]),
            reply("Tools are available."),
        ])
        with patch.object(server, "provisioner", model), patch.object(
            server.offline_ledger, "record_work"
        ):
            result = await server.chat(server.ChatRequest(messages=[{"role": "user", "content": "check tools"}]))
        self.assertEqual(result["content"], "Tools are available.")
        self.assertEqual(model.requests[1].messages[-1].tool_call_id, "health")

    async def test_provider_preserves_openai_tool_wire_format(self):
        class HTTPReply:
            status = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return None

            async def json(self):
                return {"choices": [{"message": {"content": None, "tool_calls": [
                    call("one", "arc_tool_health", {})
                ]}}], "usage": {"total_tokens": 7}}

        class Session:
            def __init__(self):
                self.payload = None

            def post(self, url, *, json, **kwargs):
                self.payload = json
                return HTTPReply()

        provisioner = APIProvisioner(APIKeys())
        provisioner._session = Session()
        req = CompletionRequest(messages=[
            ChatMessage("user", "check"),
            ChatMessage("assistant", "", tool_calls=[call("old", "arc_tool_health", {})]),
            ChatMessage("tool", '{"status": "ok"}', tool_call_id="old"),
        ], tools=[{"type": "function", "function": {"name": "arc_tool_health"}}],
            enable_caching=False)
        response = await provisioner.complete(req)
        self.assertEqual(response.content, "")
        self.assertEqual(response.tool_calls[0]["id"], "one")
        self.assertEqual(provisioner._session.payload["messages"][-2]["tool_calls"][0]["id"], "old")
        self.assertEqual(provisioner._session.payload["messages"][-1]["tool_call_id"], "old")


if __name__ == "__main__":
    unittest.main()
