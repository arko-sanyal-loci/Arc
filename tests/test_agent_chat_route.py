"""Authenticated loopback agent requests reach the scoped cache."""

import json
import os
import tempfile
import unittest
from unittest.mock import patch

import httpx

from app import server
from core.api_provision import APIKeys, APIProvisioner


class _Response:
    status = 200

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def json(self):
        return {"choices": [{"message": {"content": "agent answer"}}],
                "usage": {"total_tokens": 7}}


class _Session:
    def __init__(self):
        self.posts = 0

    def post(self, *_args, **_kwargs):
        self.posts += 1
        return _Response()


class AgentChatRouteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.old_provisioner = server.provisioner
        server.provisioner = APIProvisioner(APIKeys(local="test-key"))
        server.provisioner._session = _Session()
        credentials = {
            "agent-a": {"token": "a" * 40,
                        "projects": {"project-a": ["locus-1", "locus-2"]}},
            "agent-b": {"token": "b" * 40,
                        "projects": {"project-a": ["locus-1"]}},
        }
        self.environment = patch.dict(os.environ, {"ARC_AGENT_CREDENTIALS_JSON": json.dumps(credentials)})
        self.environment.start()
        self.orientation = patch("core.orientation.orientation_system_message",
                                 return_value="Arc operational orientation snapshot: fixed")
        self.orientation.start()

    async def asyncTearDown(self):
        self.orientation.stop()
        self.environment.stop()
        server.provisioner = self.old_provisioner

    @staticmethod
    def body(**changes):
        base = {"agent_id": "agent-a", "project_id": "project-a",
                "locus_id": "locus-1", "task_id": "task-1",
                "messages": [{"role": "user", "content": "calculate 2+2"}]}
        base.update(changes)
        return base

    async def _post(self, body, token="a" * 40, client_host="127.0.0.1"):
        transport = httpx.ASGITransport(app=server.app, client=(client_host, 12345))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post("/api/agent/chat", json=body,
                                     headers={"Authorization": f"Bearer {token}"})

    async def test_live_route_hits_cache_only_within_same_agent_and_locus(self):
        first = await self._post(self.body())
        second = await self._post(self.body())
        self.assertEqual(first.status_code, 200)
        self.assertFalse(first.json()["cache_hit"])
        self.assertTrue(second.json()["cache_hit"])
        self.assertEqual(server.provisioner._session.posts, 1)

        changed_locus = await self._post(self.body(locus_id="locus-2"))
        changed_agent = await self._post(self.body(agent_id="agent-b"), token="b" * 40)
        self.assertFalse(changed_locus.json()["cache_hit"])
        self.assertFalse(changed_agent.json()["cache_hit"])
        self.assertEqual(server.provisioner._session.posts, 3)

    async def test_impersonation_scope_and_remote_requests_are_rejected(self):
        self.assertEqual((await self._post(self.body(agent_id="agent-b"))).status_code, 403)
        self.assertEqual((await self._post(self.body(locus_id="other"))).status_code, 403)
        self.assertEqual((await self._post(self.body(project_id="other"))).status_code, 403)
        self.assertEqual((await self._post(self.body(), client_host="203.0.113.1")).status_code, 403)
        self.assertEqual((await self._post(self.body(), token="wrong")).status_code, 403)
        self.assertEqual(server.provisioner._session.posts, 0)

    async def test_tools_and_temperature_cannot_be_supplied(self):
        self.assertEqual((await self._post(self.body(tools=[{"name": "shell"}]))).status_code, 422)
        self.assertEqual((await self._post(self.body(temperature=1))).status_code, 422)
        self.assertEqual(server.provisioner._session.posts, 0)

    async def test_private_credential_file_overrides_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "agents.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"agent-a": {"token": "c" * 40,
                                       "projects": {"project-a": ["locus-1"]}}}, handle)
            os.chmod(path, 0o600)
            with patch.dict(os.environ, {"ARC_AGENT_CREDENTIALS_FILE": path}):
                self.assertEqual((await self._post(self.body())).status_code, 403)
                self.assertEqual((await self._post(self.body(), token="c" * 40)).status_code, 200)
                os.chmod(path, 0o644)
                self.assertEqual((await self._post(self.body(), token="c" * 40)).status_code, 403)


if __name__ == "__main__":
    unittest.main()
