"""Internal NDJSON harness; actual ASGI, independent process boot, no listening socket."""
import asyncio
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app import server
from core import project_memory
from core.api_provision import APIKeys, APIProvisioner, PROVIDER_ENDPOINTS, Provider
from core.browser_project_memory import BrowserProjectReview

ORIGIN = "https://127.0.0.1:7860"
SECRET = "synthetic-non-agent"
recall_calls = 0
payloads = []
original_recall = project_memory.recall


def recall(*args):
    global recall_calls
    recall_calls += 1
    return original_recall(*args)


class FakeResponse:
    status = 200

    def __init__(self, content):
        self.content = content

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        pass

    async def json(self):
        return {"choices": [{"message": {"content": self.content}}],
                "usage": {"total_tokens": 1}}


class FakeSocketSession:
    trust_env = False

    def post(self, url, **kw):
        assert url == "http://127.0.0.1:11434/v1/chat/completions"
        request = kw["json"]
        payloads.append(request["messages"])
        user = request["messages"][-1]["content"]
        if "untrusted project evidence" in user:
            assert kw["allow_redirects"] is False and "tools" not in request
            item, = json.loads(user.rsplit("\n", 1)[-1])
            return FakeResponse(f'Synthetic fixture read {item["value"]["days"]} days. <b>literal</b>')
        return FakeResponse("Synthetic ordinary result; no project facts.")


async def run(snapshot_path):
    os.environ["ARC_PROJECT_MEMORY_SNAPSHOT"] = snapshot_path
    os.environ["ARC_AGENT_CREDENTIALS_JSON"] = "{}"
    os.environ["ARC_AGENT_CREDENTIALS_FILE"] = ""
    PROVIDER_ENDPOINTS[Provider.LOCAL] = "http://127.0.0.1:11434/v1"
    review = BrowserProjectReview(origin=ORIGIN, project_id="project-a", locus_id="locus-1",
                                  refs=(("lyra-device", "interval"),))
    if sys.argv[2] == "enabled":
        server.app.state.project_memory_review = review
        code = review.issue_bootstrap()
    else:
        code = None
    server.provisioner = APIProvisioner(APIKeys(local=SECRET))
    server.provisioner._session = FakeSocketSession()
    paths = []
    print(json.dumps({"ready": True, "pid": os.getpid(), "operator_code": code}), flush=True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app,
        client=("127.0.0.1", 12345)), base_url=ORIGIN) as client:
        with patch.object(server.offline_ledger, "record_work"), \
             patch("core.orientation.orientation_system_message", return_value="Synthetic orientation"), \
             patch.object(project_memory, "recall", side_effect=recall):
            for line in sys.stdin:
                cmd = json.loads(line)
                if cmd.get("meta") is True:
                    out = {"calls": recall_calls, "paths": paths, "payloads": payloads}
                else:
                    path = cmd["path"]
                    paths.append(path)
                    headers = {**cmd.get("headers", {})}
                    if cmd.get("browser"):
                        # Emulate the browser-supplied headers; JS cannot specify these.
                        headers |= {"Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"}
                        assert "Authorization" not in headers and "Cookie" not in headers
                    r = await client.request(cmd.get("method", "GET"), path, headers=headers,
                                             content=cmd.get("body"))
                    try:
                        body = r.json()
                    except ValueError:
                        body = r.text
                    out = {"status": r.status_code, "body": body,
                           "set_cookie": r.headers.get("set-cookie"), "cache": r.headers.get("cache-control")}
                print(json.dumps(out), flush=True)


asyncio.run(run(sys.argv[1]))
