"""Synthetic route guard: ordinary REST and WS never open a legacy LOCI DB."""
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import server
from core.api_provision import CompletionResponse, Provider


class LegacyLociRouteBoundary(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"LOCI_DB_PATH": "/synthetic-no-access/private-marker.db"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.db = patch("sqlite3.connect", side_effect=AssertionError("ordinary chat attempted to read memory"))
        self.db.start()
        self.addCleanup(self.db.stop)
        self.ledger = patch.object(server.offline_ledger, "record_work")
        self.ledger.start()
        self.addCleanup(self.ledger.stop)
        self.client = TestClient(server.app)
        self.addCleanup(self.client.close)

    def test_http_intel_fallback_request_carries_no_private_marker(self):
        reqs = []
        async def finish(_, req, *args, **kwargs):
            reqs.append(req)
            return CompletionResponse(content="synthetic answer", provider=Provider.NEXOS,
                                      model="fixture", latency_ms=1, tokens_used=2)
        with patch.object(server, "provisioner", object()), patch.object(server, "complete_with_tools", side_effect=finish):
            response = self.client.post("/api/chat", json={
                "provider": "LOCAL_INTEL", "messages": [{"role": "user", "content": "synthetic question"}]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["provider"], "NEXOS")
        self.assertEqual(len(reqs), 1)
        self.assertEqual([(m.role, m.content) for m in reqs[0].messages], [("user", "synthetic question")])

    def test_websocket_intel_request_carries_no_private_marker(self):
        reqs = []
        class Provisioner:
            async def stream(self, req):
                reqs.append(req)
                yield "synthetic stream"
        with patch.object(server, "provisioner", Provisioner()):
            with self.client.websocket_connect("/ws/chat") as ws:
                ws.send_json({"provider": "LOCAL_INTEL",
                              "messages": [{"role": "user", "content": "synthetic question"}]})
                self.assertEqual(ws.receive_json(), {"type": "start"})
                self.assertEqual(ws.receive_json(), {"type": "chunk", "content": "synthetic stream"})
                self.assertEqual(ws.receive_json(), {"type": "done"})
        self.assertEqual(len(reqs), 1)
        self.assertEqual([(m.role, m.content) for m in reqs[0].messages], [("user", "synthetic question")])
