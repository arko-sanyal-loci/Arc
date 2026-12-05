"""Frozen real validation jobs; no model generation or private source corpus."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import time

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent
ARC = Path('/workspace/arc-existing-only-review')
ENGINE = Path('/workspace/loci-cal-existing-read-review')
PROTOCOL_SHA = 'd27403a41b7d9845d76f6a39099c117750d73659e8c7672376f0428a70b9bfb7'
NODE = '/opt/codex/runtimes/codex-primary-runtime/dependencies/node/bin/node'
TASKS = [
    ('runtime', ['/workspace/arc-release-alignment-env/bin/python', '-m', 'unittest',
                 'discover', '-s', 'tests', '-p', 'test_*.py', '-v'], 142, r'Ran (\d+) tests'),
    ('scoped_oidc', ['/workspace/arc-scoped-memory-env/bin/python', '-m', 'pytest',
                    'tests/test_oidc_login.py', 'tests_scoped_memory', '-q'], 115, r'(\d+) passed'),
    ('permission_cards', [NODE, '--test', 'tests/test_permission_cards.cjs'], 7,
     r'(?:# tests |\u2139 tests )(\d+)'),
]


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def clean_source(path, tree):
    actual = subprocess.check_output(['git', 'rev-parse', 'HEAD^{tree}'], cwd=path, text=True).strip()
    assert actual == tree
    assert not subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=path)


def run_job(task, folder):
    name, command, expected, pattern = task
    home = folder / (name + '-home'); home.mkdir(mode=0o700)
    env = {'PATH': os.environ['PATH'], 'HOME': str(home), 'LANG': 'C.UTF-8',
           'PYTHONPATH': str(ENGINE), 'PYTHONDONTWRITEBYTECODE': '1',
           'ARC_OFFLINE_CACHE_DB': str(home / 'isolated-cache.sqlite')}
    before = time.perf_counter()
    result = subprocess.run(command, cwd=ARC, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
    elapsed = time.perf_counter() - before
    raw = result.stdout + b'\n' + result.stderr
    log = folder / (name + '.log'); log.write_bytes(raw); log.chmod(0o600)
    counts = re.findall(pattern, raw.decode('utf-8', 'replace'))
    count = int(counts[-1]) if counts else None
    summary = {'task': name, 'exit_code': result.returncode, 'checks': count,
               'elapsed_s': round(elapsed, 6), 'log_sha256': hashlib.sha256(raw).hexdigest()}
    receipt = {**summary, 'expected_checks': expected, 'raw_bytes': len(raw),
               'summary_bytes': len(encoded(summary)), 'log': str(log.relative_to(ROOT)),
               'passed': result.returncode == 0 and count == expected}
    if not receipt['passed']:
        raise RuntimeError('Validation failed; inspect preserved log: ' + str(log))
    return receipt


async def main():
    assert hashlib.sha256((ROOT / 'protocol.json').read_bytes()).hexdigest() == PROTOCOL_SHA
    protocol = json.loads((ROOT / 'protocol.json').read_text())
    clean_source(ARC, protocol['source_arc_tree']); clean_source(ENGINE, protocol['source_engine_tree'])
    runs = ROOT / 'runs'; runs.mkdir(mode=0o700)
    server_home = ROOT / 'server-home'; server_home.mkdir(mode=0o700)
    params = StdioServerParameters(command=NODE,
        args=[str(ROOT / 'node_modules/@modelcontextprotocol/server-sequential-thinking/dist/index.js')],
        cwd=str(ROOT), env={'PATH': os.environ['PATH'], 'HOME': str(server_home),
                           'DISABLE_THOUGHT_LOGGING': 'true', 'MAX_THOUGHT_HISTORY': '64'})
    receipts = []; tool_packets = []; canary = 'PUBLIC_VALIDATION_PLAN_CANARY_20261205'
    cold = time.perf_counter()
    with (ROOT / 'server-stderr.log').open('w') as errlog:
        async with stdio_client(params, errlog=errlog) as (read, write):
            async with ClientSession(read, write) as session:
                init = await asyncio.wait_for(session.initialize(), 10)
                tools = await asyncio.wait_for(session.list_tools(), 10)
                cold_s = time.perf_counter() - cold
                assert any(t.name == 'sequentialthinking' for t in tools.tools)
                tool_schema_bytes = len(encoded(tools.model_dump(mode='json')))
                (ROOT / 'handshake.json').write_text(json.dumps(init.model_dump(mode='json'), indent=2) + '\n')
                for round_id, order in enumerate(protocol['orders']):
                    for condition in order:
                        folder = runs / f'{round_id}-{condition}'; folder.mkdir(mode=0o700)
                        start = time.perf_counter(); plan_s = 0; argument_bytes = 0; result_bytes = 0
                        if condition == 'plan_parallel':
                            plan_start = time.perf_counter()
                            texts = [
                                canary + ': Run the fixed runtime, scoped-OIDC and permission-card validation jobs independently; retain the exact revisions and raw receipts.',
                                'Acceptance contract: all 264 declared checks pass, sources remain unchanged, and scheduling/context-byte results are not model-quality or billed-token claims.',
                            ]
                            for number, text in enumerate(texts, 1):
                                args = {'thought': text, 'thoughtNumber': number,
                                        'totalThoughts': 2, 'nextThoughtNeeded': number < 2}
                                sent = time.perf_counter()
                                answer = await asyncio.wait_for(session.call_tool('sequentialthinking', arguments=args), 10)
                                assert answer.isError is not True
                                a_bytes = len(encoded(args)); r_bytes = len(encoded(answer.model_dump(mode='json')))
                                argument_bytes += a_bytes; result_bytes += r_bytes
                                tool_packets.append({'round': round_id, 'packet': number,
                                    'elapsed_s': time.perf_counter() - sent,
                                    'argument_json_bytes': a_bytes, 'result_json_bytes': r_bytes})
                            plan_s = time.perf_counter() - plan_start
                        if condition == 'serial':
                            jobs = []
                            for task in TASKS:
                                jobs.append(await asyncio.to_thread(run_job, task, folder))
                        else:
                            jobs = await asyncio.gather(*(asyncio.to_thread(run_job, task, folder) for task in TASKS))
                        receipt = {'round': round_id, 'condition': condition,
                            'elapsed_s': time.perf_counter() - start, 'plan_s': plan_s,
                            'raw_job_output_bytes': sum(j['raw_bytes'] for j in jobs),
                            'job_summary_bytes': sum(j['summary_bytes'] for j in jobs),
                            'tool_argument_json_bytes': argument_bytes, 'tool_result_json_bytes': result_bytes,
                            'all_declared_checks_pass': all(j['passed'] for j in jobs), 'jobs': jobs}
                        receipts.append(receipt)
                        (ROOT / 'partial-results.json').write_text(json.dumps(receipts, indent=2) + '\n')
                        print(json.dumps({k: receipt[k] for k in ('round', 'condition', 'elapsed_s', 'all_declared_checks_pass')}), flush=True)
    assert canary not in (ROOT / 'server-stderr.log').read_text()
    clean_source(ARC, protocol['source_arc_tree']); clean_source(ENGINE, protocol['source_engine_tree'])
    summary = {}
    for condition in protocol['conditions']:
        values = [r['elapsed_s'] for r in receipts if r['condition'] == condition]
        summary[condition] = {'n': len(values), 'median_s': statistics.median(values),
                              'min_s': min(values), 'max_s': max(values)}
    for condition in ('parallel', 'plan_parallel'):
        ratios = [next(r['elapsed_s'] for r in receipts if r['round'] == i and r['condition'] == 'serial') /
                  next(r['elapsed_s'] for r in receipts if r['round'] == i and r['condition'] == condition) for i in range(3)]
        summary[condition]['median_paired_speedup'] = statistics.median(ratios)
        summary[condition]['paired_speedups'] = ratios
    result = {'protocol_sha256': PROTOCOL_SHA, 'scope': protocol['scope'], 'conditions': summary,
              'server_cold_start_s': cold_s, 'tool_schema_json_bytes': tool_schema_bytes,
              'public_plan_logging_absent': True, 'tool_packets': tool_packets, 'runs': receipts,
              'model_api_calls': 0, 'gpu_used': False, 'source_unchanged': True,
              'limits': ['Three repetitions only; no stable tail or significance claim.',
                         'Real validation scheduling, not native subagent reasoning or model quality.',
                         'Returned context sizes are UTF8 JSON/log bytes, not billed tokens.',
                         'Warm MCP connection; cold startup reported separately.',
                         'All tests were previously exposed; parity is not independent answer accuracy.']}
    (ROOT / 'results.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'summary': summary, 'cold_start_s': cold_s}), flush=True)


asyncio.run(main())
