"""Response reuse is confined to an exact, trusted agent/Locus request."""

import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.api_provision import (APIKeys, APIProvisioner, ChatMessage,
                                CompletionRequest, Provider)
from core.cache_layer import AgentCacheScope, AgentResponseCache, PromptCacheLayer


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


class AgentResponseCacheTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.prov = APIProvisioner(APIKeys(local="test-key"))
        self.prov._session = _Session()
        self.orientation = patch("core.orientation.orientation_system_message",
                                 return_value="Arc operational orientation snapshot: fixed")
        self.orientation.start()

    async def asyncTearDown(self):
        self.orientation.stop()

    @staticmethod
    def request(*, agent="agent-a", locus="locus-1", task="task-1",
                prompt="calculate 2+2", temperature=0, **changes):
        args = dict(messages=[ChatMessage("system", "Stable agent instructions"),
                              ChatMessage("user", prompt)],
                    model="test-model", provider=Provider.LOCAL,
                    temperature=temperature,
                    agent_cache_scope=AgentCacheScope("project-a", agent, locus, task))
        args.update(changes)
        return CompletionRequest(**args)

    async def test_hit_requires_exact_agent_locus_task_and_prompt(self):
        first = await self.prov.complete(self.request())
        second = await self.prov.complete(self.request())
        self.assertFalse(first.cache_hit)
        self.assertTrue(second.cache_hit)
        self.assertEqual(second.tokens_used, 0)
        self.assertEqual(self.prov._session.posts, 1)

        for changed in ({"agent": "agent-b"}, {"locus": "locus-2"},
                        {"task": "task-2"}, {"prompt": "calculate 3+3"},
                        {"model": "other-model"}):
            response = await self.prov.complete(self.request(**changed))
            self.assertFalse(response.cache_hit)
        self.assertEqual(self.prov._session.posts, 6)

    async def test_dynamic_orientation_change_and_opt_out_bypass(self):
        await self.prov.complete(self.request())
        with patch("core.orientation.orientation_system_message", return_value="changed snapshot"):
            self.assertFalse((await self.prov.complete(self.request())).cache_hit)
        self.assertFalse((await self.prov.complete(self.request(temperature=0.5))).cache_hit)
        self.assertFalse((await self.prov.complete(self.request(enable_caching=False))).cache_hit)
        self.assertFalse((await self.prov.complete(self.request(tools=[{"name": "action"}]))).cache_hit)
        self.assertEqual(self.prov._session.posts, 5)

    async def test_http_style_request_never_uses_agent_cache(self):
        req = self.request(agent_cache_scope=None)
        await self.prov.complete(req)
        await self.prov.complete(req)
        self.assertEqual(self.prov._session.posts, 2)


class CacheBoundaryTests(unittest.TestCase):
    def test_capacity_ttl_and_no_prompt_storage(self):
        cache = AgentResponseCache(ttl_seconds=1, max_entries=1, max_bytes=20)
        scope = AgentCacheScope("p", "a", "l", "t")
        one = cache.fingerprint(scope, "LOCAL", {"prompt": "private prompt"})
        two = cache.fingerprint(scope, "LOCAL", {"prompt": "other prompt"})
        cache.put(one, "one")
        cache.put(two, "two")
        self.assertIsNone(cache.get(one))
        self.assertEqual(cache.get(two), "two")
        self.assertNotIn("private prompt", repr(cache._entries))
        with patch("core.cache_layer.time.monotonic", return_value=float("inf")):
            self.assertIsNone(cache.get(two))

    def test_dynamic_system_and_user_loci_context_are_not_annotated(self):
        cache = PromptCacheLayer()
        messages = [
            {"role": "system", "content": "<scratchpad>private</scratchpad>"},
            {"role": "user", "content": "<loci_context>private</loci_context>"},
        ]
        annotated, _ = cache.annotate(messages, retrieved_items=[], model="claude-test")
        self.assertEqual(annotated, messages)

    def test_encrypted_offline_cache_survives_restart_and_is_scope_isolated(self):
        with tempfile.TemporaryDirectory() as directory:
            first = AgentResponseCache(disk_dir=directory)
            scope = AgentCacheScope("project", "agent-a", "locus-a", "task")
            payload = {"messages": [{"role": "user", "content": "private prompt"}]}
            fingerprint = first.fingerprint(scope, "LOCAL", payload, "private credential")
            first.put(fingerprint, "private answer")
            key_path = Path(directory) / "key"
            cipher_path = Path(directory) / f"{fingerprint}.bin"
            self.assertEqual(key_path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(cipher_path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(b"private answer", cipher_path.read_bytes())
            self.assertNotIn(b"private prompt", cipher_path.read_bytes())
            self.assertFalse(list(Path(directory).glob("*.tmp")))

            restarted = AgentResponseCache(disk_dir=directory)
            self.assertEqual(restarted.fingerprint(scope, "LOCAL", payload,
                                                   "private credential"), fingerprint)
            self.assertEqual(restarted.get(fingerprint), "private answer")
            other_scope = AgentCacheScope("project", "agent-b", "locus-a", "task")
            other_locus = AgentCacheScope("project", "agent-a", "locus-b", "task")
            self.assertIsNone(restarted.get(restarted.fingerprint(other_scope, "LOCAL", payload,
                                                                  "private credential")))
            self.assertIsNone(restarted.get(restarted.fingerprint(other_locus, "LOCAL", payload,
                                                                  "private credential")))

    def test_encrypted_offline_cache_rejects_tamper_and_expiry(self):
        # Encryption/fsync/pruning can exceed the 10ms fixture TTL on a busy
        # runner. Hold wall time until the explicit expiry step below.
        with tempfile.TemporaryDirectory() as directory, patch("core.cache_layer.time.time", return_value=100.0):
            cache = AgentResponseCache(disk_dir=directory, ttl_seconds=0.01)
            scope = AgentCacheScope("project", "agent", "locus", "task")
            fingerprint = cache.fingerprint(scope, "LOCAL", {"prompt": "x"})
            cache.put(fingerprint, "answer")
            path = Path(directory) / f"{fingerprint}.bin"
            path.write_bytes(path.read_bytes()[:-4] + b"BAD!")
            restarted = AgentResponseCache(disk_dir=directory, ttl_seconds=0.01)
            self.assertIsNone(restarted.get(fingerprint))
            self.assertFalse(path.exists())

            cache.put(fingerprint, "answer")
            with patch("core.cache_layer.time.time", return_value=100.02):
                expired = AgentResponseCache(disk_dir=directory, ttl_seconds=0.01)
                self.assertIsNone(expired.get(fingerprint))
            self.assertFalse(path.exists())

    def test_encrypted_offline_cache_rejects_broad_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            os.chmod(directory, 0o755)
            with self.assertRaises(ValueError):
                AgentResponseCache(disk_dir=directory)

        with tempfile.TemporaryDirectory() as directory:
            AgentResponseCache(disk_dir=directory)
            os.chmod(Path(directory) / "key", 0o644)
            with self.assertRaises(ValueError):
                AgentResponseCache(disk_dir=directory)

    def test_encrypted_offline_cache_is_bounded_on_disk(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = AgentResponseCache(disk_dir=directory, max_entries=1, max_bytes=500)
            scope = AgentCacheScope("project", "agent", "locus", "task")
            first = cache.fingerprint(scope, "LOCAL", {"prompt": "first"})
            second = cache.fingerprint(scope, "LOCAL", {"prompt": "second"})
            cache.put(first, "answer one")
            cache.put(second, "answer two")
            entries = list(Path(directory).glob("*.bin"))
            self.assertEqual(len(entries), 1)
            self.assertLessEqual(sum(path.stat().st_size for path in entries), 500)
            restarted = AgentResponseCache(disk_dir=directory, max_entries=1, max_bytes=500)
            self.assertIsNone(restarted.get(first))
            self.assertEqual(restarted.get(second), "answer two")


if __name__ == "__main__":
    unittest.main()
