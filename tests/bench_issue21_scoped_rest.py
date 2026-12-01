"""Matched in-process synthetic REST observations, not a compute benchmark."""
import asyncio, json, os, subprocess, sys, tempfile, time
from pathlib import Path
from statistics import median

import httpx

root=Path(sys.argv[1]).resolve()
mode=sys.argv[2]
sys.path.insert(0,str(root))
from app import server
from core.api_provision import CompletionResponse, PROVIDER_ENDPOINTS, Provider


def reply():
    return CompletionResponse('synthetic answer', Provider.LOCAL, 'pinned-model', 6, 1.5)


class Legacy:
    async def complete(self, request):
        assert request.private_project_memory and not request.enable_caching
        return reply()


class TestBackend:
    async def load(self, lease): pass
    async def observe(self, lease):
        return Observation(lease.key, lease.id, True, True, 4, 8)
    async def generate(self, target, request, *, draft):
        assert request.private_project_memory and not request.enable_caching
        return reply()
    async def release(self, lease): return True


async def run(path):
    server.provisioner=Legacy()
    PROVIDER_ENDPOINTS[Provider.LOCAL]='http://127.0.0.1:11434/v1'
    if mode == 'candidate':
        global Observation
        from core.inference_runtime import InferenceRuntimeAdapter, ModelKey, Observation
        from core.staged_project_runtime import StagedProjectRuntime
        key=ModelKey('pinned-model','synthetic-digest','synthetic-device')
        adapter=InferenceRuntimeAdapter(TestBackend(),{'synthetic-device':16})
        await adapter.load(key,8,timeout=1)
        server.app.state.staged_project_runtime=StagedProjectRuntime(adapter,key,1)
    transport=httpx.ASGITransport(app=server.app,client=('127.0.0.1',12345))
    body={'agent_id':'agent-a','project_id':'project-a','locus_id':'locus-1','task_id':'bench-fixture',
          'messages':[{'role':'user','content':'Maintenance?'}],'memory_enabled':True,
          'memory_facts':[{'entity_id':'lyra-device','key':'interval'}]}
    results=[]
    async with httpx.AsyncClient(transport=transport,base_url='http://arc') as c:
        for n in range(60):
            start=time.perf_counter()
            res=await c.post('/api/agent/chat',json=body,headers={'Authorization':'Bearer '+'a'*40})
            elapsed=(time.perf_counter()-start)*1000
            assert res.status_code==200 and res.json()['content']=='synthetic answer'
            assert res.json()['project_memory']['sources'][0]['source_uri'].endswith('#v12')
            if n>=10:
                results.append(elapsed)
    print(json.dumps({'mode':mode,'samples':len(results),'warmup':10,'median_ms':round(median(results),3),'p95_ms':round(sorted(results)[47],3)}))


with tempfile.TemporaryDirectory() as tmp:
    target=Path(tmp)/'snapshot.db'
    subprocess.run([sys.executable,str(root/'tests/project_memory_fixture.py'),str(target)],check=True)
    os.environ['ARC_PROJECT_MEMORY_SNAPSHOT']=str(target)
    os.environ['ARC_AGENT_CREDENTIALS_FILE']=''
    os.environ['ARC_AGENT_CREDENTIALS_JSON']=json.dumps({'agent-a':{'token':'a'*40,'projects':{'project-a':['locus-1']},'providers':['LOCAL']}})
    asyncio.run(run(target))
