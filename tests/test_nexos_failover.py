import os
import unittest
from unittest.mock import AsyncMock, patch

import aiohttp

from core.api_provision import (
    APIKeys,
    APIProvisioner,
    CompletionRequest,
    CompletionResponse,
    Provider,
)


class NexosFailoverTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.provisioner = APIProvisioner(APIKeys(nexos="test-key"))
        env = patch.dict(os.environ, {"ARC_NEXOS_FALLBACK_MODEL": "workspace-sonnet-5"})
        env.start()
        self.addCleanup(env.stop)

    async def test_503_retries_at_nexos_but_local_only_does_not(self):
        for provider in (Provider.LOCAL_INTEL, Provider.LOCAL_SGLANG, Provider.LOCAL):
            with self.subTest(provider=provider):
                req = CompletionRequest(messages=[], provider=provider, model="local-model")
                down = CompletionResponse("", provider, "local-model", 0, 0, status=503)
                up = CompletionResponse("ok", Provider.NEXOS, "workspace-sonnet-5", 1, 0)
                call = AsyncMock(side_effect=[down, up])
                with patch.object(self.provisioner, "_complete_once", call):
                    result = await self.provisioner.complete(req)
                if provider == Provider.LOCAL:
                    self.assertIs(result, down)
                    self.assertEqual(call.await_count, 1)
                else:
                    self.assertIs(result, up)
                    self.assertEqual(call.await_count, 2)
                    self.assertEqual(call.await_args.args[1:], (Provider.NEXOS, "workspace-sonnet-5"))

    async def test_stream_does_not_retry_after_output(self):
        req = CompletionRequest(messages=[], provider=Provider.LOCAL_INTEL)
        calls = []

        async def partial(request, provider, fallback):
            calls.append(provider)
            yield "partial"
            raise aiohttp.ClientResponseError(None, (), status=503)

        stream = self.provisioner.stream(req)
        with patch.object(self.provisioner, "_stream_once", partial):
            self.assertEqual(await anext(stream), "partial")
            with self.assertRaises(aiohttp.ClientResponseError):
                await anext(stream)
        self.assertEqual(calls, [Provider.LOCAL_INTEL])
