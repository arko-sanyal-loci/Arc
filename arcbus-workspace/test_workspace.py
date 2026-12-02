"""Behavioral tests for shared work, durable notes and the MCP wire protocol."""
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from core import Conflict, Store
from mcp_server import MIME, URI, handle
from service import operate
from app import Handler

ROOT = Path(__file__).resolve().parent


class SharedWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='arcbus-test-')
        self.addCleanup(self.temporary.cleanup)
        self.database = Path(self.temporary.name) / 'workspace.sqlite3'
        self.store = Store(self.database)

    def test_claims_across_independent_stores_are_unique(self):
        expected = {self.store.create_task(f'Parallel work {i}', target='codex')['id']
                    for i in range(32)}
        stores = [Store(self.database) for _ in range(8)]
        ready = threading.Barrier(len(stores))

        def consume(index):
            ready.wait(timeout=10)
            claimed = []
            while True:
                task = stores[index].claim(f'worker-{index}', 'codex')
                if task is None:
                    return claimed
                claimed.append(task['id'])

        with ThreadPoolExecutor(max_workers=len(stores)) as pool:
            batches = list(pool.map(consume, range(len(stores))))
        ids = [id for batch in batches for id in batch]
        self.assertEqual(len(ids), len(expected))
        self.assertEqual(set(ids), expected)
        self.assertTrue(all(task['owner'] and task['status'] == 'active'
                            for task in self.store.state()['tasks']))
        self.assertTrue(self.store.state()['chain_valid'])

    def test_only_owner_can_complete_once_and_claim_respects_target(self):
        task = self.store.create_task('Review integration', target='research')
        self.assertIsNone(Store(self.database).claim('codex-worker', 'codex'))
        with self.assertRaises(Conflict):
            self.store.complete(task['id'], 'researcher', 'Unclaimed result')
        Store(self.database).claim('researcher', 'research')
        with self.assertRaises(Conflict):
            self.store.complete(task['id'], 'another-agent', 'Incorrect owner')
        pending = self.store.state()['tasks'][0]
        self.assertEqual((pending['status'], pending['owner'], pending['result']),
                         ('active', 'researcher', None))
        self.store.complete(task['id'], 'researcher', 'Verified evidence')
        with self.assertRaises(Conflict):
            self.store.complete(task['id'], 'researcher', 'Overwrite attempt')
        self.assertEqual(Store(self.database).state()['tasks'][0]['result'], 'Verified evidence')

    def test_stale_scratchpad_save_preserves_other_client_and_audit(self):
        other = Store(self.database)
        initial = self.store.state()['scratchpad']
        saved = other.scratchpad('Notes from the other conversation', initial['revision'])
        before = self.store.state()
        with self.assertRaises(Conflict):
            self.store.scratchpad('Stale notes must not win', initial['revision'])
        after = Store(self.database).state()
        self.assertEqual(after['scratchpad'], saved)
        self.assertEqual(after['events'], before['events'])
        self.assertTrue(after['chain_valid'])
        with self.assertRaises(ValueError):
            self.store.scratchpad('Boolean is not a revision', True)

    def test_valid_json_event_tampering_is_detected(self):
        self.store.memory('Retain the source of this decision')
        self.store.goal('Publish a reviewed integration')
        self.assertTrue(self.store.state()['chain_valid'])
        db = sqlite3.connect(self.database)
        try:
            db.execute('UPDATE events SET payload=? WHERE seq=1',
                       (json.dumps({'text': 'Rewritten without recomputing the chain'}),))
            db.commit()
        finally:
            db.close()
        self.assertFalse(Store(self.database).state()['chain_valid'])

    def test_goal_status_persists_without_creating_a_native_codex_goal(self):
        goal = operate(self.store, 'arc_add_goal', {'title': 'Finish the local review'})
        for status in ['paused', 'active', 'complete']:
            operate(self.store, 'arc_update_goal', {'id': goal['id'], 'status': status})
            self.assertEqual(Store(self.database).state()['goals'][0]['status'], status)
        with self.assertRaises(ValueError):
            self.store.update_goal(goal['id'], 'done')
        self.assertEqual(self.store.state()['goals'][0]['status'], 'complete')

    def test_chat_without_model_configuration_does_not_save_a_fake_reply(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, 'ARC_LLM_URL'):
                operate(self.store, 'arc_chat', {'text': 'Where is the research?'})
        self.assertEqual(self.store.state()['messages'], [])

    def test_model_chat_sends_messages_without_private_scratchpad_or_memory(self):
        self.store.scratchpad('PRIVATE scratchpad content', 0)
        self.store.memory('PRIVATE durable memory')
        self.store.message('Previous user question')
        self.store.message('Previous model answer', 'assistant')
        response = io.BytesIO(json.dumps({'choices': [{'message': {'content': 'Real endpoint reply'}}]}).encode())
        with patch.dict(os.environ, {'ARC_LLM_URL': 'http://127.0.0.1:11434/v1/chat/completions',
                                     'ARC_LLM_MODEL': 'configured-model'}):
            with patch('service.urllib.request.urlopen', return_value=response) as send:
                result = operate(self.store, 'arc_chat', {'text': 'Current question'})
        payload = json.loads(send.call_args.args[0].data)
        self.assertEqual(payload['model'], 'configured-model')
        self.assertEqual(payload['messages'], [
            {'role': 'user', 'content': 'Previous user question'},
            {'role': 'assistant', 'content': 'Previous model answer'},
            {'role': 'user', 'content': 'Current question'},
        ])
        self.assertNotIn('PRIVATE', json.dumps(payload))
        self.assertEqual(result, {'role': 'assistant', 'content': 'Real endpoint reply'})
        self.assertEqual(self.store.state()['messages'][-2:], [
            {'role': 'user', 'content': 'Current question'},
            {'role': 'assistant', 'content': 'Real endpoint reply'},
        ])


class McpProtocolTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='arcbus-mcp-test-')
        self.addCleanup(self.temporary.cleanup)
        self.database = Path(self.temporary.name) / 'workspace.sqlite3'
        self.store = Store(self.database)

    def request(self, method, params=None, id=1):
        return handle(self.store, {'jsonrpc': '2.0', 'id': id,
                                   'method': method, 'params': params or {}})

    def test_stdio_initialization_tool_calls_and_errors_round_trip(self):
        requests = [
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
             'params': {'protocolVersion': '2025-03-26', 'capabilities': {},
                        'clientInfo': {'name': 'test-client', 'version': '1'}}},
            {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
             'params': {'name': 'arc_create_task', 'arguments': {'title': 'Wire protocol task', 'target': 'codex'}}},
            {'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
             'params': {'name': 'arc_get_state', 'arguments': {}}},
            {'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call',
             'params': {'name': 'arc_save_scratchpad', 'arguments': {'text': 'Invalid revision', 'revision': True}}},
            {'jsonrpc': '2.0', 'id': 6, 'method': 'unrecognized/method'},
        ]
        env = os.environ.copy()
        env.update(ARCBUS_DB=str(self.database), PYTHONDONTWRITEBYTECODE='1')
        process = subprocess.run([sys.executable, '-B', str(ROOT / 'mcp_server.py')],
                                 input='\n'.join(json.dumps(r) for r in requests) + '\n{invalid-json}\n',
                                 capture_output=True, text=True, timeout=20, env=env, cwd=ROOT)
        self.assertEqual(process.returncode, 0, process.stderr)
        replies = [json.loads(line) for line in process.stdout.splitlines()]
        self.assertEqual(len(replies), 7)  # No response to initialized notification.
        by_id = {r['id']: r for r in replies}
        initialization = by_id[1]['result']
        self.assertEqual(initialization['protocolVersion'], '2025-03-26')
        self.assertIn('tools', initialization['capabilities'])
        self.assertIn('resources', initialization['capabilities'])
        descriptors = {t['name']: t for t in by_id[2]['result']['tools']}
        self.assertEqual(descriptors['arc_get_state']['_meta']['ui']['resourceUri'], URI)
        self.assertIn('app', descriptors['arc_save_scratchpad']['_meta']['ui']['visibility'])
        created = by_id[3]['result']['structuredContent']
        snapshot = by_id[4]['result']['structuredContent']
        self.assertEqual(snapshot['tasks'][0]['id'], created['id'])
        self.assertTrue(snapshot['chain_valid'])
        self.assertTrue(by_id[5]['result']['isError'])
        self.assertEqual(by_id[6]['error']['code'], -32601)
        self.assertEqual(by_id[None]['error']['code'], -32700)
        self.assertEqual(Store(self.database).state()['tasks'][0]['id'], created['id'])

    def test_failed_tool_operation_preserves_state_and_returns_tool_error(self):
        self.store.scratchpad('First saved text', 0)
        reply = self.request('tools/call', {'name': 'arc_save_scratchpad',
                                          'arguments': {'text': 'Stale overwrite', 'revision': 0}})
        self.assertTrue(reply['result']['isError'])
        self.assertEqual(self.store.state()['scratchpad']['text'], 'First saved text')
        self.assertTrue(self.request('tools/call', {'name': 'not_a_tool'})['result']['isError'])

    def test_resource_discovery_and_html_template_match_render_tool(self):
        if not (ROOT / 'static/widget.html').is_file():
            self.skipTest('Widget is still being authored by the UI task')
        discovered = self.request('resources/list')['result']['resources']
        self.assertEqual(discovered[0]['uri'], URI)
        self.assertEqual(discovered[0]['mimeType'], MIME)
        response = self.request('resources/read', {'uri': URI})
        item = response['result']['contents'][0]
        self.assertEqual((item['uri'], item['mimeType']), (URI, 'text/html;profile=mcp-app'))
        self.assertIn('<!doctype html', item['text'].lower())
        self.assertEqual(item['_meta']['ui']['csp']['connectDomains'], [])
        self.assertEqual(self.request('resources/read', {'uri': 'ui://unrelated/asset'})['error']['code'], -32602)


class HttpTrustTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='arcbus-http-test-')
        self.addCleanup(self.temporary.cleanup)
        self.store = Store(Path(self.temporary.name) / 'workspace.sqlite3')

    def handler(self, body, host='127.0.0.1:8766', origin=None, content_type='application/json'):
        handler = object.__new__(Handler)
        handler.server = SimpleNamespace(server_address=('127.0.0.1', 8766), store=self.store, terminal=None)
        handler.path = '/api/tasks'
        handler.headers = Message()
        handler.headers['Host'] = host
        if origin is not None:
            handler.headers['Origin'] = origin
        handler.headers['Content-Type'] = content_type
        data = json.dumps(body).encode()
        handler.headers['Content-Length'] = str(len(data))
        handler.rfile = io.BytesIO(data)
        handler.reply = unittest.mock.Mock()
        return handler

    def test_untrusted_hosts_origins_and_form_posts_cannot_mutate_workspace(self):
        variants = [
            ({'host': 'attacker.invalid:8766'}, 403),
            ({'origin': 'https://attacker.invalid'}, 403),
            ({'origin': 'null'}, 403),
            ({'content_type': 'text/plain'}, 415),
        ]
        for options, expected in variants:
            with self.subTest(options=options):
                handler = self.handler({'title': 'Must not be saved'}, **options)
                handler.do_POST()
                self.assertEqual(handler.reply.call_args.args[1], expected)
                self.assertEqual(self.store.state()['tasks'], [])

    def test_same_origin_can_write_but_stale_notes_return_conflict(self):
        handler = self.handler({'title': 'Allowed work'}, origin='http://127.0.0.1:8766')
        handler.do_POST()
        self.assertEqual(handler.reply.call_args.args[0]['title'], 'Allowed work')
        self.store.scratchpad('Newer notes', 0)
        handler = self.handler({'text': 'Stale notes', 'revision': 0})
        handler.path = '/api/scratchpad'
        handler.do_POST()
        self.assertEqual(handler.reply.call_args.args[1], 409)
        self.assertEqual(self.store.state()['scratchpad']['text'], 'Newer notes')

    def test_original_worker_protocol_shares_queue_and_enforces_owner(self):
        task=self.store.create_task('Legacy worker work','Use this exact task context')
        claim=self.handler({'agent':'old-worker'});claim.path='/claim';claim.do_POST()
        job=claim.reply.call_args.args[0]
        self.assertEqual(job,{'task':task['id'],'i':0,'text':'Use this exact task context'})
        completion={'agent':'wrong-worker','type':'chunk_done','payload':{'task':task['id'],'i':0,'result':'Result'}}
        reply=self.handler(completion);reply.path='/publish';reply.do_POST()
        self.assertEqual(reply.reply.call_args.args[1],409)
        completion['agent']='old-worker'
        reply=self.handler(completion);reply.path='/publish';reply.do_POST()
        self.assertEqual(reply.reply.call_args.args[0]['status'],'done')
        self.assertEqual(self.store.state()['tasks'][0]['result'],'Result')


if __name__ == '__main__':
    unittest.main()
