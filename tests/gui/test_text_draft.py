import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import server
from core.api_provision import CompletionResponse,Provider

class Model:
    def __init__(self, calls):
        self.calls=calls
        self.requests=[]
    async def complete(self, req):
        self.requests.append(req)
        return CompletionResponse("ready" if len(self.requests)>1 else "",Provider.LOCAL,"test",
                 tokens_used=1,latency_ms=1,tool_calls=self.calls if len(self.requests)==1 else [])

def call(name,args,index=0):
    return {"id":str(index),"type":"function","function":{"name":name,"arguments":json.dumps(args)}}

class Tests(unittest.TestCase):
    def request(self, calls, consent=False):
        with tempfile.TemporaryDirectory() as folder:
            model=Model(calls)
            with patch.object(server,"provisioner",model),patch.dict(os.environ,{"ARC_OFFLINE_CACHE_DB":str(Path(folder)/"ledger.db")}):
                r=TestClient(server.app).post("/api/chat",json={"messages":[{"role":"user","content":"draft"}],
                                "allow_text_draft":consent})
            self.assertEqual(r.status_code,200,r.text)
            return r.json(),model
    def test_off_means_no_draft_even_when_model_calls(self):
        out,m=self.request([call("arc_stage_text_draft",{"text":"test"})])
        self.assertIsNone(out["text_draft"])
        self.assertNotIn("arc_stage_text_draft",{t["function"]["name"] for t in m.requests[0].tools})
    def test_approved_returns_literal_text_fixed_name(self):
        out,m=self.request([call("arc_stage_text_draft",{"text":"<b>literal</b>"})],True)
        self.assertEqual(out["text_draft"]["text"],"<b>literal</b>")
        self.assertEqual(out["text_draft"]["name"],"arc-draft.txt")
        self.assertEqual(out["text_draft"]["mime"],"text/plain")
        self.assertIn("arc_stage_text_draft",{t["function"]["name"] for t in m.requests[0].tools})
    def test_no_path(self):
        out,_=self.request([call("arc_stage_text_draft",{"text":"text","path":"custom.txt"})],True)
        self.assertIsNone(out["text_draft"])
    def test_only_one(self):
        out,m=self.request([call("arc_stage_text_draft",{"text":"first"}),call("arc_stage_text_draft",{"text":"second"},1)],True)
        self.assertEqual(out["text_draft"]["text"],"first")
        self.assertIn("only one",m.requests[1].messages[-1].content)
    def test_over_limit(self):
        out,_=self.request([call("arc_stage_text_draft",{"text":"a"*6145})],True)
        self.assertIsNone(out["text_draft"])
    def test_fresh_request_does_not_inherit_draft(self):
        self.request([call("arc_stage_text_draft",{"text":"first"})],True)
        out,_=self.request([call("arc_calculate",{"operation":"add","a":1,"b":2})],True)
        self.assertIsNone(out["text_draft"])
    def test_other_tool_still_denied(self):
        out,m=self.request([call("arc_browser_fetch",{"url":"https://example.invalid"})],True)
        self.assertIsNone(out["text_draft"])
        self.assertIn("not permitted",m.requests[1].messages[-1].content)

if __name__=="__main__": unittest.main(verbosity=2)
