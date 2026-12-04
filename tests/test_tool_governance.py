import json

from core.tool_dispatcher import ToolCall, ToolDispatcher
from core.tool_governance import ProposalStore, ToolMetadata


def test_read_only_reaches_verified(tmp_path):
    d = ToolDispatcher(ProposalStore(tmp_path / "p.db"))
    d.register("read", "read", {"type": "object", "properties": {}},
               lambda _: {"ok": True}, metadata=ToolMetadata(
                   side_effects="none", externality="read", reversible=True,
                   approval_class="read_only"))
    result = json.loads(d.dispatch(ToolCall("c1", "read", {})))
    assert result["state"] == "VERIFIED"
    saved = d._proposal_store.load(result["proposal_id"])
    assert saved["execution_result_hash"]
    assert saved["verification_evidence"]


def test_dangerous_write_requires_exact_scope(tmp_path):
    calls = []
    d = ToolDispatcher(ProposalStore(tmp_path / "p.db"))
    d.register("publish", "publish", {"type": "object", "properties": {}},
               lambda _: calls.append(1) or "ok",
               metadata=ToolMetadata(side_effects="publication", externality="write",
                                     reversible=False, approval_class="publication"))
    denied = json.loads(d.dispatch(ToolCall("c2", "publish", {"authorization_scope": "post:7"})))
    assert denied["state"] == "DENIED"
    assert calls == []
    allowed = json.loads(d.dispatch(ToolCall("c3", "publish", {"authorization_scope": "post:7"}),
                                    authorization="post:7"))
    assert allowed["state"] == "VERIFIED"
    assert calls == [1]


def test_failed_forecast_never_calls_handler(tmp_path):
    calls = []
    d = ToolDispatcher(ProposalStore(tmp_path / "p.db"))
    d.register("read", "read", {"type": "object", "properties": {}},
               lambda _: calls.append(1) or "ok", metadata=ToolMetadata(
                   side_effects="none", externality="read", reversible=True,
                   approval_class="read_only"))
    result = json.loads(d.dispatch(ToolCall("c4", "read", {}), forecast_score=1))
    assert result["state"] == "REVISE"
    assert calls == []


def test_async_handler_from_running_event_loop(tmp_path):
    import asyncio
    d = ToolDispatcher(ProposalStore(tmp_path / "p.db"))

    async def handler(_):
        await asyncio.sleep(0)
        return {"stream": "traversed"}

    d.register("async_read", "async", {"type": "object", "properties": {}}, handler,
               metadata=ToolMetadata(side_effects="none", externality="read", reversible=True,
                                     approval_class="read_only"))

    async def invoke():
        return json.loads(d.dispatch(ToolCall("c5", "async_read", {})))

    result = asyncio.run(invoke())
    assert result["state"] == "VERIFIED"
    assert result["output"]["stream"] == "traversed"


def test_timeout_failure_is_recorded(tmp_path):
    d = ToolDispatcher(ProposalStore(tmp_path / "p.db"))

    def handler(_):
        raise TimeoutError("bounded timeout")

    d.register("timed", "timed", {"type": "object", "properties": {}}, handler,
               metadata=ToolMetadata(side_effects="none", externality="read", reversible=True,
                                     approval_class="read_only"))
    result = json.loads(d.dispatch(ToolCall("c6", "timed", {})))
    assert result["state"] == "FAILED"
    saved = d._proposal_store.load(result["proposal_id"])
    assert saved["state"] == "FAILED"
