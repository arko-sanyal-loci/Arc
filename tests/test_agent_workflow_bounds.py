import asyncio
from dataclasses import replace
from types import SimpleNamespace

from core.agent_routing_policy import TaskGrade, plan_task
from core.agent_workflow import AgentWorkflow
from core.api_provision import ChatMessage, CompletionResponse, Provider


class Dispatcher:
    def __init__(self):
        self.hits = []
    def schemas(self):
        return [{'function': {'name': 'scratch_read'}}, {'function': {'name': 'unknown'}}]
    def dispatch_all(self, calls):
        self.hits.extend(calls)
        return [(calls[0], '{}')]


class ProviderFixture:
    def __init__(self, script):
        self.script = list(script)
        self.requests = []
    async def complete(self, req):
        self.requests.append(req)
        action = self.script.pop(0) if self.script else 'error'
        return CompletionResponse('ok', req.provider, req.model or 'default', 3, 0.1,
                                  error='fixture failure' if action == 'error' else None,
                                  tool_calls=action if isinstance(action, list) else [])


def call(name):
    return {'id': '1', 'function': {'name': name, 'arguments': '{}'}}


def run(wf, **kwargs):
    return asyncio.run(wf.run([ChatMessage('user', 'test')], **kwargs))


def deep_plan():
    return plan_task(models_by_grade={TaskGrade.DEEP: 'deep:test'},
                     installed_models={'deep:test'}, end_to_end=True)


def test_review_cannot_execute_hallucinated_read():
    d = Dispatcher(); p = ProviderFixture([[call('scratch_read')], 'ok'])
    w = AgentWorkflow(p, d)
    w._gate = SimpleNamespace(evaluate_input=lambda *a, **k:
                             SimpleNamespace(recommendation='REVIEW', log_entry={}))
    r = run(w)
    assert not d.hits and not p.requests[0].tools and not r.tool_log[0]['executed']


def test_unknown_and_server_disallowed_tools_never_execute():
    d = Dispatcher(); p = ProviderFixture([[call('unknown'), call('scratch_read')], 'ok'])
    r = run(AgentWorkflow(p, d), allowed_tools=['unknown'], authorized_tools=set())
    assert not d.hits and all(not v['executed'] for v in r.tool_log)


def test_grading_pins_exact_model_without_fallback():
    d = Dispatcher(); p = ProviderFixture(['error', 'ok'])
    r = run(AgentWorkflow(p, d), route_plan=deep_plan(), weight_steps=['light:test'])
    assert r.stopped == 'error' and len(p.requests) == 1
    assert p.requests[0].model == 'deep:test' and p.requests[0].max_tokens == 1536
    assert p.requests[0].metadata['allowed_providers'] == {Provider.LOCAL}


def test_token_reservations_bound_legacy_retries():
    p = ProviderFixture([])
    r = run(AgentWorkflow(p, Dispatcher()), max_tokens=4096,
            weight_steps=[str(x) for x in range(100)])
    assert r.attempts <= 12 and r.requested_output_tokens <= 8192
    assert sum(x.max_tokens for x in p.requests) == r.requested_output_tokens


def test_low_requested_max_tokens_is_not_raised_to_128():
    p = ProviderFixture(['ok'])
    r = run(AgentWorkflow(p, Dispatcher()), max_tokens=7)
    assert p.requests[0].max_tokens == 7 and r.requested_output_tokens == 7


def test_final_step_never_executes_tool_without_followup():
    d = Dispatcher(); p = ProviderFixture([[call('scratch_read')]])
    r = run(AgentWorkflow(p, d), max_steps=1)
    assert r.stopped == 'max_steps' and not d.hits


def test_tool_call_count_is_bounded_before_dispatch():
    d = Dispatcher(); p = ProviderFixture([[call('scratch_read')]*17])
    r = run(AgentWorkflow(p, d))
    assert r.stopped == 'budget_exhausted' and not d.hits


def test_inference_timeout():
    class Slow:
        async def complete(self, req):
            await asyncio.sleep(1)
    r = run(AgentWorkflow(Slow(), Dispatcher()), route_plan=replace(deep_plan(), deadline_seconds=0.01))
    assert r.stopped == 'timeout' and r.reported_total_tokens is None
