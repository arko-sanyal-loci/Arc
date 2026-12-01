import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

from app import server
from core.api_provision import CompletionResponse, Provider
from core.inference_runtime import InferenceRuntimeAdapter, ModelKey, Observation
from core.staged_project_runtime import StagedProjectRuntime


class Backend:
    def __init__(self):
        self.sent = []
        self.error = None
        self.provider = Provider.LOCAL
        self.confirmed = True

    async def load(self, lease): pass

    async def observe(self, lease):
        return Observation(lease.key, lease.id, self.confirmed, True, 4, 8)

    async def generate(self, target, request, *, draft):
        self.sent.append((target, request, draft))
        if self.error:
            raise self.error
        return CompletionResponse('synthetic answer', self.provider, target.key.name, 6, 1.5)

    async def release(self, lease): return True


class StagedRouteTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        snapshot = Path(self.tmp.name) / 'snapshot.db'
        subprocess.run([sys.executable, str(Path(__file__).with_name('project_memory_fixture.py')), str(snapshot)], check=True)
        self.apply(patch.dict(os.environ, {
            'ARC_PROJECT_MEMORY_SNAPSHOT': str(snapshot), 'ARC_AGENT_CREDENTIALS_FILE': '',
            'ARC_AGENT_CREDENTIALS_JSON': json.dumps({'agent-a': {
                'token':'a'*40, 'projects':{'project-a':['locus-1']}, 'providers':['LOCAL']}}),
        }))
        self.legacy = type('LegacyFixture', (), {})()
        self.legacy.complete = AsyncMock(side_effect=AssertionError('legacy completion not authorized'))
        self.apply(patch.object(server, 'provisioner', self.legacy))
        self.backend = Backend()
        self.key = ModelKey('pinned-model', 'fixture-digest', 'fixture-gpu')
        self.adapter = InferenceRuntimeAdapter(self.backend, {'fixture-gpu':16})
        server.app.state.staged_project_runtime = StagedProjectRuntime(self.adapter,self.key,1)
        self.addCleanup(delattr, server.app.state, 'staged_project_runtime')

    def apply(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    async def request(self, **overrides):
        doc = {'agent_id':'agent-a','project_id':'project-a','locus_id':'locus-1','task_id':'fixture',
               'messages':[{'role':'user','content':'Maintenance?'}], 'memory_enabled':True,
               'memory_facts':[{'entity_id':'lyra-device','key':'interval'}]} | overrides
        transport = httpx.ASGITransport(app=server.app, client=('127.0.0.1',12345))
        async with httpx.AsyncClient(transport=transport,base_url='http://arc') as client:
            return await client.post('/api/agent/chat', json=doc, headers={'Authorization': 'Bearer '+'a'*40})

    async def test_pinned_ready_model_gets_only_approved_corrected_evidence(self):
        await self.adapter.load(self.key,8,timeout=1)
        response = await self.request()
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['model'],self.key.name)
        self.assertEqual(response.json()['project_memory']['sources'][0]['source_uri'],'https://example.com/synthetic/corrected#v12')
        lease, request, draft = self.backend.sent[0]
        self.assertEqual(lease.key,self.key)
        self.assertIsNone(draft)
        self.assertTrue(request.private_project_memory)
        self.assertFalse(request.enable_caching or request.stream or request.tools)
        evidence, = json.loads(request.messages[-1].content.rsplit('\n',1)[-1])
        self.assertEqual(evidence['value'],{'days':12})
        self.legacy.complete.assert_not_awaited()

    async def test_unready_and_wrong_identity_never_fall_back(self):
        response = await self.request()
        self.assertEqual(response.status_code,503)
        self.assertFalse(self.backend.sent)
        await self.adapter.load(self.key,8,timeout=1)
        self.backend.confirmed = False
        self.assertEqual((await self.request()).status_code,503)
        self.assertFalse(self.backend.sent)
        self.legacy.complete.assert_not_awaited()

    async def test_backend_error_is_redacted_and_not_retried(self):
        await self.adapter.load(self.key,8,timeout=1)
        self.backend.error = ValueError('fixture private error')
        response = await self.request()
        self.assertEqual(response.status_code,503)
        self.assertNotIn('fixture private error',response.text)
        self.assertEqual(len(self.backend.sent),1)
        self.legacy.complete.assert_not_awaited()

    async def test_wrong_project_and_client_model_are_rejected_before_backend(self):
        await self.adapter.load(self.key,8,timeout=1)
        self.assertEqual((await self.request(project_id='project-b')).status_code,403)
        self.assertEqual((await self.request(model='other')).status_code,403)
        self.assertFalse(self.backend.sent)
        self.legacy.complete.assert_not_awaited()

    async def test_unexpected_provider_is_rejected_and_not_retried(self):
        await self.adapter.load(self.key,8,timeout=1)
        self.backend.provider = Provider.XAI
        self.assertEqual((await self.request()).status_code,503)
        self.assertEqual(len(self.backend.sent),1)
        self.legacy.complete.assert_not_awaited()
