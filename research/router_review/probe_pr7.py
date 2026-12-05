"""Offline negative probes for exact PR7 source, not a runtime router.

Pass a separately retrieved core/gradient_router.py from commit 14f658a.
Only reviewed pure definitions/methods are compiled; the original module is
never imported and no original constructor, transport or file access executes.
The exact source hash is mandatory; this is not an arbitrary-code sandbox.
"""
import ast
import asyncio
import hashlib
import json
import sys
from enum import Enum, auto
from pathlib import Path
from types import SimpleNamespace
from dataclasses import dataclass, field

SOURCE_SHA256 = '03ceb82b36d759ffb74cf7f288a2e4c5b90b78d4f0dda97e74344a2c2a036e78'


class Provider(Enum):
    LOCAL = auto()
    LOCAL_INTEL = auto()
    LOCAL_SGLANG = auto()
    NEXOS = auto()
    XAI = auto()
    ANTHROPIC = auto()


def reviewed_definitions(raw):
    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA256:
        raise ValueError('exact reviewed PR7 source required')
    tree = ast.parse(raw)
    selected = [ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0)]
    constants = {'ALPHA', 'W_THROUGHPUT', 'W_ERROR', 'W_VRAM', 'REF_TOK_PER_S'}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id in constants for t in targets):
                selected.append(node)
        if isinstance(node, ast.ClassDef):
            if node.name in {'ProviderScore', 'BudgetLedger'}:
                selected.append(node)
            if node.name in {'GradientRouter', 'OllamaClient'}:
                methods = {'_vram_pressure', '_pick_by_gradient'} if node.name == 'GradientRouter' else {'is_loaded'}
                node.body = [n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in methods]
                selected.append(node)
    env = {'Provider': Provider, 'dataclass': dataclass, 'field': field,
           'time': SimpleNamespace(time=lambda: 864000), 'DEFAULT_DAILY_REMOTE_TOKEN_CAP': 200000,
           'query_vram': lambda lane: SimpleNamespace(utilisation=None), 'LANE_RTX': 0, 'LANE_ARC': 1}
    exec(compile(ast.fix_missing_locations(ast.Module(body=selected, type_ignores=[])),
                 '<hash-verified reviewed definitions only>', 'exec'), env)
    return env


def main(source_path):
    raw = Path(source_path).read_bytes()
    env = reviewed_definitions(raw)
    Score, Budget, Router = (env[name] for name in ('ProviderScore', 'BudgetLedger', 'GradientRouter'))

    def router(providers, cap=200000):
        result = Router()
        result._scores = {p: Score(p) for p in providers}
        result._budget = Budget(cap=cap)
        result._prov = SimpleNamespace(health={p: SimpleNamespace(reachable=True) for p in providers},
                                       _pick_provider=lambda preferred: Provider.NEXOS)
        return result

    def error_name(callback):
        try:
            callback()
        except Exception as exc:
            return type(exc).__name__
        return 'NO_ERROR'

    results = {}
    r = router([Provider.NEXOS, Provider.XAI])
    results['equal_initial_remote_scores'] = error_name(lambda: r._pick_by_gradient(Provider.NEXOS, 1))
    assert results['equal_initial_remote_scores'] == 'TypeError'
    r = router([Provider.LOCAL])
    results['unknown_vram'] = error_name(lambda: r._pick_by_gradient(Provider.LOCAL, 1))
    assert results['unknown_vram'] == 'TypeError'
    r = router([Provider.NEXOS], cap=0)
    results['exhausted_cap_fallback_provider'] = r._pick_by_gradient(Provider.LOCAL, 1).name
    assert results['exhausted_cap_fallback_provider'] == 'NEXOS'
    r = router([Provider.LOCAL, Provider.XAI])
    r._vram_pressure = lambda provider: 0.0
    r._scores[Provider.LOCAL].score = 0.1
    r._scores[Provider.XAI].score = 0.9
    results['local_preference_can_select'] = r._pick_by_gradient(Provider.LOCAL, 1).name
    assert results['local_preference_can_select'] == 'XAI'
    client = env['OllamaClient']()
    async def names():
        return ['qwen2:99b']
    client.list_models = names
    results['wrong_model_prefix_is_loaded'] = asyncio.run(client.is_loaded('qwen:7b'))
    assert results['wrong_model_prefix_is_loaded'] is True
    fast, slow = Score(Provider.LOCAL), Score(Provider.LOCAL)
    for _ in range(30):
        fast.update(100, 100, False)
        slow.update(10000, 100, False)
    results['transport_success_fast_score'] = round(fast.score, 6)
    results['transport_success_slow_score'] = round(slow.score, 6)
    assert fast.score > slow.score
    # Source-only call inventory: no stream body is run.
    tree = ast.parse(raw)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'GradientRouter')
    stream = next(n for n in cls.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'stream_route')
    calls = {n.func.attr for n in ast.walk(stream) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    results['stream_route_records_spending_or_score'] = bool(calls & {'_record', 'spend'})
    assert not results['stream_route_records_spending_or_score']
    print(json.dumps({'source_commit': '14f658afcff86df639500c14338124c4be79fcdd',
                      'source_sha256': SOURCE_SHA256, 'fixtures': 'synthetic CPU-only',
                      'hardware_or_provider_calls': 0, 'results': results}, indent=2))


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('usage: python probe_pr7.py HASH_VERIFIED_SOURCE.py')
    main(sys.argv[1])
