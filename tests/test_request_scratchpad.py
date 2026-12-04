import asyncio
import json
import unittest

from core.scratchpad import RequestScratchPad, current_scratchpad, request_scratchpad, scratch
from core.tool_dispatcher import ToolCall, dispatcher


class RequestScratchpadTest(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_requests_keep_tool_state_isolated(self):
        async def request(value):
            with request_scratchpad() as pad:
                result = json.loads(dispatcher.dispatch(ToolCall(
                    id="write", name="scratch_write",
                    arguments={"key": "note", "value": value, "tier": "kernel"},
                )))
                self.assertEqual(result["output"]["status"], "ok")
                await asyncio.sleep(0)
                read = json.loads(dispatcher.dispatch(ToolCall(
                    id="read", name="scratch_read", arguments={"key": "note"},
                )))
                return pad, read["output"]["value"]

        (pad_a, read_a), (pad_b, read_b) = await asyncio.gather(
            request("alpha"), request("beta")
        )
        self.assertEqual((read_a, read_b), ("alpha", "beta"))
        self.assertIsNot(pad_a, pad_b)
        self.assertEqual(current_scratchpad(), scratch)

    async def test_context_is_reset_after_failure(self):
        with self.assertRaisesRegex(RuntimeError, "boom"):
            with request_scratchpad() as pad:
                pad.push("private", "value", tier="kernel")
                self.assertIs(current_scratchpad(), pad)
                raise RuntimeError("boom")
        self.assertIs(current_scratchpad(), scratch)
        self.assertIsNone(scratch.get("private"))

    async def test_kernel_rendering_is_confined_to_bound_pad(self):
        first = RequestScratchPad()
        second = RequestScratchPad()
        first.push("secret", "request one only", tier="kernel")
        with request_scratchpad(second):
            self.assertEqual(current_scratchpad().to_context_block(), "")
        with request_scratchpad(first):
            self.assertIn("request one only", current_scratchpad().to_context_block())


if __name__ == "__main__":
    unittest.main()
