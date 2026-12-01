"""In-process HTTP round-trip; no startup, live sockets, GPU access, or external tools."""
import asyncio
import json
from pathlib import Path
import sys
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app import server
from core.api_provision import CompletionResponse, Provider
from core.tool_loop import SAFE_TOOLS, dispatcher

PROMPT = "Calculate 17 × 23 and report the result."
TOOL = {"id":"calc-1","type":"function","function":{"name":"arc_calculate",
        "arguments":json.dumps({"operation":"multiply","a":17,"b":23})}}
EXPECTED = {"messages":[{"role":"user","content":PROMPT}],"provider":"LOCAL","profile_id":None,"allow_text_draft":False}

class FakeProvisioner:
    def __init__(self):
        self.requests = []
    async def complete(self, req):
        self.requests.append(req)
        n=len(self.requests)
        assert req.provider == Provider.LOCAL
        if n == 2:
            tool = req.messages[-1]
            assert tool.role == "tool" and tool.tool_call_id == "calc-1"
            assert json.loads(tool.content)["result"] == "391"
        return CompletionResponse(content="" if n == 1 else "The result is **391**. <b>fixture</b>",
            tokens_used=8, latency_ms=11, model="fixture-model", provider=Provider.LOCAL_INTEL,
            tool_calls=[TOOL] if n == 1 else [])

def write_out(root, pages, data):
    root.mkdir(exist_ok=True, parents=True)
    (root/"index.html").write_text(pages)
    (root/"http_fixture.json").write_text(json.dumps(data,indent=2))

async def test(root: Path):
    transport=httpx.ASGITransport(app=server.app)
    fake=FakeProvisioner()
    async with httpx.AsyncClient(transport=transport,base_url="http://arc.fixture.invalid") as client:
        page=await client.get("/")
        assert page.status_code==200 and "Make something with Arc" in page.text
        with patch.object(server,"provisioner",None):
            unavailable=await client.get("/api/chat/capabilities")
            assert unavailable.json()["dispatcher_initialized"] is False
            failure=await client.post("/api/chat",json=EXPECTED)
            assert failure.status_code==503
        with patch.object(server,"provisioner",fake), patch.object(dispatcher,"dispatch",wraps=dispatcher.dispatch) as call, \
                patch.object(server.offline_ledger,"record_work") as ledger, patch(
                    "core.browser.fetch_page", side_effect=AssertionError("browser not allowed")
                ), patch.object(server,"collect_gpu_telemetry",side_effect=AssertionError("not a live GPU test")):
            caps=await client.get("/api/chat/capabilities")
            reply=await client.post("/api/chat",json=EXPECTED)
        assert caps.status_code==200
        cap=caps.json()
        assert cap["dispatcher_initialized"] is True
        assert {x["name"] for x in cap["tools"]}==SAFE_TOOLS
        assert cap["gpu_attribution"]=="unverified"
        assert len(fake.requests)==2
        assert {x["function"]["name"] for x in fake.requests[0].tools}==SAFE_TOOLS
        assert [x.args[0].name for x in call.call_args_list]==["arc_calculate"]
        assert reply.status_code==200,reply.text
        assert reply.json()["provider"]=="LOCAL_INTEL" and reply.json()["model"]=="fixture-model"
        assert reply.json()["tokens_used"]==16
        assert ledger.call_count==1
    write_out(root,page.text,{"prompt":PROMPT,"request":EXPECTED,"capabilities":cap,
              "reply":reply.json(),"unavailable":{"status":failure.status_code,"body":failure.json()}})
    print("PASS ASGI served page + exact REST request + mocked model + real calculator 391 + reported receipt")
    print("PASS capabilities exposes actual safe schemas; no runtime/GPU claimed")
    print("PASS uninitialized service returns 503 and unavailable inventory status")

if __name__=="__main__":
    asyncio.run(test(Path(sys.argv[1])))
