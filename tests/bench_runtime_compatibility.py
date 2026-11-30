"""Compare baseline and candidate API contracts with in-process mocks."""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sqlite3
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch


def probe(tree: Path, repetitions: int) -> dict:
    sys.path.insert(0, str(tree.resolve()))
    from app import arc_chat, server
    from core.api_provision import CompletionResponse, Provider
    from core.context_compression import LociMemorySource
    from fastapi.testclient import TestClient

    logging.getLogger("httpx").setLevel(logging.WARNING)

    def schema(app):
        spec = app.openapi()
        version = spec["info"].pop("version")
        rendered = json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()
        return {"version": version, "schema_sha256_excluding_version": hashlib.sha256(rendered).hexdigest()}

    class MockProvider:
        def check(self, req):
            assert req.provider is Provider.LOCAL  # existing unknown-provider default
            assert req.model == "mock"
            assert req.messages[0].role == "system"
            assert "synthetic fixture" in req.messages[0].content

        async def complete(self, req):
            self.check(req)
            return CompletionResponse(content="mock-ok", model="mock", provider=Provider.LOCAL,
                                      tokens_used=1, latency_ms=0.0)

        async def stream(self, req):
            self.check(req)
            yield "mock-ok"

    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "fixture.db"
        with sqlite3.connect(db) as conn:
            conn.execute("CREATE TABLE memory_item (id TEXT, namespace TEXT, canonical_text TEXT, "
                         "heat REAL, status TEXT, metadata_json TEXT)")
            conn.execute("INSERT INTO memory_item VALUES (?, ?, ?, ?, ?, ?)",
                         ("fixture", "arc.compat", "synthetic fixture", 0.9, "active", "{}"))

        # Deliberately bypass startup and all real providers and ledger writes.
        client = TestClient(server.app)
        request = {"model": "mock", "provider": "missing",
                   "messages": [{"role": "user", "content": "mock input"}]}
        with (
            patch.object(server, "provisioner", MockProvider()),
            patch.object(server.offline_ledger, "record_work"),
            patch.object(LociMemorySource, "from_env", return_value=LociMemorySource(db)),
        ):
            with client.websocket_connect("/ws/chat") as ws:
                for _ in range(repetitions):
                    response = client.post("/api/chat", json=request)
                    assert response.status_code == 200, response.text
                    assert response.json()["content"] == "mock-ok"
                    ws.send_json(request)
                    assert ws.receive_json() == {"type": "start"}
                    assert ws.receive_json() == {"type": "chunk", "content": "mock-ok"}
                    assert ws.receive_json() == {"type": "done"}

    return {"arc": schema(server.app), "chat_hub": schema(arc_chat.app),
            "rest_requests": repetitions, "websocket_requests": repetitions}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tree", type=Path, default=Path.cwd())
    parser.add_argument("--repetitions", type=int, default=128)
    options = parser.parse_args()
    if options.repetitions < 1:
        parser.error("repetitions must be positive")
    print(json.dumps(probe(options.tree, options.repetitions), indent=2))
