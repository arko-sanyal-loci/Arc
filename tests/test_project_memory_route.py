"""In-process ASGI + actual Arc APIProvisioner + fake outbound socket/session."""
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from app import server
from core import project_memory
from core.api_provision import APIKeys, APIProvisioner, PROVIDER_ENDPOINTS, Provider


class FakeResponse:
    def __init__(self, status):
        self.status = status
    async def __aenter__(self):
        return self
    async def __aexit__(self, *_):
        return None
    async def json(self):
        return {"choices": [{"message": {"content": "synthetic answer"}}],
                "usage": {"total_tokens": 7}, "error": "private upstream detail"}


class FakeSession:
    trust_env = False
    def __init__(self, status=200):
        self.posts = []
        self.status = status
    def post(self, url, **kwargs):
        self.posts.append((url, kwargs))
        return FakeResponse(self.status)


class Tests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.tempdir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tempdir.cleanup)
        cls.path = Path(cls.tempdir.name) / "snapshot.db"
        subprocess.run([sys.executable, str(Path(__file__).with_name("project_memory_fixture.py")),
                        str(cls.path)], check=True)
        cls.snapshot_hash = hashlib.sha256(cls.path.read_bytes()).hexdigest()

    async def asyncSetUp(self):
        self.outbound = FakeSession()
        self.provisioner = APIProvisioner(APIKeys(local="synthetic-key"))
        self.provisioner._session = self.outbound
        p = patch.object(server, "provisioner", self.provisioner)
        p.start()
        self.addCleanup(p.stop)
        p = patch("core.orientation.orientation_system_message", return_value="Synthetic orientation")
        p.start()
        self.addCleanup(p.stop)
        self.credentials = {
           "agent-a": {"token": "a"*40, "projects": {"project-a": ["locus-1", "locus-2"]},
                       "providers": ["LOCAL", "LOCAL_INTEL", "ANTHROPIC"]},
           "agent-b": {"token": "b"*40, "projects": {"project-b": ["locus-1"]}, "providers": ["LOCAL"]},
        }
        p = patch.dict(os.environ, {"ARC_PROJECT_MEMORY_SNAPSHOT": str(self.path),
               "ARC_AGENT_CREDENTIALS_JSON": json.dumps(self.credentials),
               "ARC_AGENT_CREDENTIALS_FILE": ""})
        p.start()
        self.addCleanup(p.stop)
        p = patch.dict(PROVIDER_ENDPOINTS, {Provider.LOCAL: "http://localhost:11434/v1"})
        p.start()
        self.addCleanup(p.stop)

    def body(self, **changes):
        args = {"agent_id": "agent-a", "project_id": "project-a", "locus_id": "locus-1",
                "task_id": "test-1", "messages": [{"role": "user", "content": "Maintenance?"}],
                "memory_enabled": True, "memory_facts": [{"entity_id": "lyra-device", "key": "interval"}]}
        return args | changes

    async def req(self, body, token="a"*40, client_ip="127.0.0.1", path="/api/agent/chat", method="POST"):
        t = httpx.ASGITransport(app=server.app, client=(client_ip, 12345))
        async with httpx.AsyncClient(transport=t, base_url="http://arc") as c:
            return await c.request(method, path, json=body, headers={"Authorization": f"Bearer {token}"})

    def evidence(self):
        url, sent = self.outbound.posts[-1]
        self.assertEqual(url, "http://127.0.0.1:11434/v1/chat/completions")
        self.assertIs(sent["allow_redirects"], False)
        self.assertNotIn("tools", sent["json"])
        return json.loads(sent["json"]["messages"][-1]["content"].rsplit("\n", 1)[-1])

    async def test_corrected_source_isolated_after_independent_writer_exit(self):
        r = await self.req(self.body())
        self.assertEqual(r.status_code, 200, r.text)
        source, = r.json()["project_memory"]["sources"]
        item, = self.evidence()
        self.assertEqual(item["value"], {"days": 12})
        self.assertEqual(source["source_uri"], "https://example.com/synthetic/corrected#v12")
        self.assertEqual(item["version_id"], source["version_id"])
        self.assertNotEqual(item["supersedes_id"], item["version_id"])
        self.assertFalse(r.json()["cache_hit"])
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(), self.snapshot_hash)

    async def test_agent_cannot_switch_project_or_use_other_agent_bearer(self):
        with patch.object(project_memory, "recall", side_effect=AssertionError("SQL not allowed")):
            self.assertEqual((await self.req(self.body(project_id="project-b"))).status_code, 403)
            self.assertEqual((await self.req(self.body(agent_id="agent-b", project_id="project-b"))).status_code, 403)
            self.assertEqual((await self.req(self.body(), token="")).status_code, 403)
            self.assertEqual((await self.req(self.body(), client_ip="203.0.113.1")).status_code, 403)
        self.assertEqual(self.outbound.posts, [])

    async def test_authorized_second_project_and_locus_only_get_their_rows(self):
        r = await self.req(self.body(locus_id="locus-2"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.evidence()[0]["value"], {"days": 67})
        r = await self.req(self.body(agent_id="agent-b", project_id="project-b"), token="b"*40)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.evidence()[0]["value"], {"days": 91})

    async def test_explicit_off_skips_both_memory_and_response_cache(self):
        with patch.object(project_memory, "recall", side_effect=AssertionError("unexpected SQL")), \
                patch.object(self.provisioner._agent_cache, "get", side_effect=AssertionError("unexpected read")), \
                patch.object(self.provisioner._agent_cache, "put", side_effect=AssertionError("unexpected write")):
            r = await self.req(self.body(memory_enabled=False, memory_facts=[]))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["project_memory"], {"enabled": False, "sources": []})

    async def test_remote_config_and_fallback_labels_fail_before_retrieval(self):
        with patch.object(project_memory, "recall", side_effect=AssertionError("unexpected SQL")):
            for provider in ("LOCAL_INTEL", "ANTHROPIC"):
                self.assertEqual((await self.req(self.body(provider=provider))).status_code, 403)
            self.assertEqual((await self.req(self.body(model="client-chosen"))).status_code, 403)
            for endpoint in ("https://example.invalid/v1", "http://local.example:123/v1",
                             "http://user@127.0.0.1:11434/v1", "http://127.0.0.1:11434/v1?a=1"):
                with patch.dict(PROVIDER_ENDPOINTS, {Provider.LOCAL: endpoint}):
                    self.assertEqual((await self.req(self.body())).status_code, 503)
        self.assertEqual(self.outbound.posts, [])

    async def test_no_redirect_and_private_upstream_error_not_reflected(self):
        self.outbound.status = 307
        with patch.object(self.provisioner, "_pick_provider", side_effect=AssertionError("fallback")):
            r = await self.req(self.body())
        self.assertEqual(r.status_code, 502)
        self.assertNotIn("private upstream detail", r.text)
        self.assertEqual(len(self.outbound.posts), 1)
        self.evidence()

    async def test_unsourced_active_fact_omitted_not_fabricated(self):
        r = await self.req(self.body(memory_facts=[{"entity_id": "lyra-device","key": "unsigned"}]))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["project_memory"]["sources"], [])
        self.assertNotIn("unverified", json.dumps(self.outbound.posts[-1][1]["json"]))

    async def test_receipt_removed_in_fresh_off_request(self):
        self.assertEqual((await self.req(self.body())).status_code, 200)
        r = await self.req(self.body(memory_enabled=False, memory_facts=[]))
        self.assertEqual(r.json()["project_memory"]["sources"], [])
        self.assertNotIn("corrected", json.dumps(self.outbound.posts[-1][1]["json"]))

    async def test_approved_private_reply_never_uses_reuse_cache(self):
        cache = self.provisioner._agent_cache
        with patch.object(cache, "fingerprint", side_effect=AssertionError("cache fingerprint forbidden")), \
                patch.object(cache, "get", side_effect=AssertionError("cache read forbidden")), \
                patch.object(cache, "put", side_effect=AssertionError("cache write forbidden")):
            for _ in range(2):
                r = await self.req(self.body())
                self.assertEqual(r.status_code, 200, r.text)
                self.assertIs(r.json()["cache_hit"], False)
            self.outbound.status = 503
            failed = await self.req(self.body())
        self.assertEqual(failed.status_code, 502)
        self.assertEqual(failed.json(), {"error": "project memory inference unavailable"})
        self.assertEqual(len(self.outbound.posts), 3)
        self.assertTrue(all(x[0] == "http://127.0.0.1:11434/v1/chat/completions"
                            and x[1]["allow_redirects"] is False for x in self.outbound.posts))

    async def test_legacy_direct_and_mcp_cannot_open_memory(self):
        self.assertEqual((await self.req(None, path="/api/memory/search", method="GET")).status_code, 403)
        self.assertEqual((await self.req({}, path="/api/memory/ingest")).status_code, 403)
        r = await self.req({"method": "tools/call", "params":{"name": "arc_memory_search",
                           "arguments": {"query": "lyra"}}}, path="/mcp")
        self.assertIs(r.json()["isError"], True)
        self.assertEqual(self.outbound.posts, [])

    async def test_reused_credential_fails_before_retrieval(self):
        self.credentials["agent-b"]["token"] = "a"*40
        with patch.dict(os.environ, {"ARC_AGENT_CREDENTIALS_JSON": json.dumps(self.credentials)}), \
                patch.object(project_memory, "recall", side_effect=AssertionError("unexpected SQL")):
            self.assertEqual((await self.req(self.body())).status_code, 403)

    async def test_default_denies_unconfigured_registry(self):
        with patch.dict(os.environ, {"ARC_AGENT_CREDENTIALS_JSON": "{}"}), \
                patch.object(project_memory, "recall", side_effect=AssertionError("unexpected SQL")):
            self.assertEqual((await self.req(self.body())).status_code, 403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
