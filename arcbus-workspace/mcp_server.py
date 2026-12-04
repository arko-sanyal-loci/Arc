#!/usr/bin/env python3
"""ArcBus MCP server over newline-delimited JSON-RPC stdio."""
import json
from pathlib import Path
import sys
from core import Store
from service import operate

URI = 'ui://arcbus/workspace-v1.html'
MIME = 'text/html;profile=mcp-app'

def schema(properties=None, required=None):
    return {'type': 'object', 'properties': properties or {}, 'required': required or [], 'additionalProperties': False}

STRING = {'type': 'string'}
TARGET = {'type': 'string', 'enum': ['chatgpt', 'codex', 'research', 'local']}
SPECS = [
 ('arc_comms_read', 'Read shared local chat channels after a cursor. Does not read external conversations.', {'channel': STRING, 'after': {'type':'integer','minimum':0}}, [], True),
 ('arc_comms_send', 'Post an explicitly authorized message to a shared local channel. Sender is a display label, not verified identity. Reuse request_id on retries.', {'channel': STRING, 'sender': STRING, 'text': STRING, 'request_id': STRING}, ['channel','sender','text','request_id'], False),
 ('arc_get_state', 'Open ArcBus workspace: local tasks, goals, memory, scratchpad and activity.', {}, [], True),
 ('arc_create_task', 'Create a local work item; does not start an external agent.', {'title': STRING, 'body': STRING, 'target': TARGET}, ['title'], False),
 ('arc_claim_task', 'Atomically claim one pending work item.', {'agent': STRING, 'target': TARGET}, ['agent'], False),
 ('arc_complete_task', 'Complete an active work item owned by this agent.', {'id': STRING, 'agent': STRING, 'result': STRING}, ['id','agent','result'], False),
 ('arc_add_goal', 'Create a workspace goal, separate from native Codex goals.', {'title': STRING}, ['title'], False),
 ('arc_update_goal', 'Update a workspace goal.', {'id': STRING, 'status': {'type': 'string', 'enum': ['active','complete','paused']}}, ['id','status'], False),
 ('arc_add_memory', 'Save a note in local workspace memory, separate from ChatGPT Memory.', {'text': STRING}, ['text'], False),
 ('arc_save_scratchpad', 'Save shared scratchpad with revision conflict detection.', {'text': STRING, 'revision': {'type':'integer','minimum':0}}, ['text','revision'], False),
 ('arc_handoff', 'Queue a local handoff and return text to copy or send explicitly.', {'text': STRING, 'target': TARGET}, ['text','target'], False),
 ('arc_github_status', 'Read metadata for one selected GitHub owner/name using separately authenticated gh CLI.', {'repository':STRING}, ['repository'], True),
 ('arc_marketplace_list', 'Inspect available Codex plugins. Does not install, purchase or authenticate.', {}, [], True),
 ('arc_codex_queue', 'Explicitly send the given message to one user-selected existing Codex thread. Queueing does not prove execution.', {'thread':STRING,'text':STRING}, ['thread','text'], False)
]

def tools():
    result = []
    for name, desc, props, required, read_only in SPECS:
        tool = {'name': name, 'description': desc, 'inputSchema': schema(props, required),
                'outputSchema': {'type':'object', 'additionalProperties': True},
                'annotations': {'readOnlyHint': read_only, 'destructiveHint': False,
                                'openWorldHint': name in {'arc_github_status','arc_marketplace_list','arc_codex_queue'}},
                '_meta': {'ui': {'visibility': ['model','app']}, 'openai/widgetAccessible': True}}
        if name == 'arc_get_state':
            tool['_meta']['ui']['resourceUri'] = URI
            tool['_meta']['openai/outputTemplate'] = URI
        result.append(tool)
    return result

def call(store, name, args):
    spec = next((s for s in SPECS if s[0] == name), None)
    if not spec: raise ValueError('Unknown tool')
    if not isinstance(args, dict) or set(args) - set(spec[2]) or set(spec[3]) - set(args):
        raise ValueError('Invalid tool arguments')
    for key, value in args.items():
        item = spec[2][key]
        if item['type'] == 'string' and not isinstance(value, str): raise ValueError('Expected string: ' + key)
        if item['type'] == 'integer' and (type(value) is not int or value < 0): raise ValueError('Expected nonnegative integer: ' + key)
        if 'enum' in item and value not in item['enum']: raise ValueError('Unsupported value: ' + key)
    value = operate(store, name, args)
    if value is None: value = {'task': None}
    return {'structuredContent': value, 'content': [{'type':'text', 'text': json.dumps(value, ensure_ascii=False)}]}

def handle(store, request):
    if not isinstance(request, dict) or request.get('jsonrpc') != '2.0' or not isinstance(request.get('method'), str):
        return {'jsonrpc':'2.0', 'id':request.get('id') if isinstance(request,dict) else None,
                'error': {'code':-32600,'message':'Invalid JSON-RPC request'}}
    if 'id' not in request: return None
    id = request['id']; method = request['method']; params = request.get('params', {})
    try:
        if method == 'initialize':
            result = {'protocolVersion':'2025-03-26','capabilities':{'tools':{},'resources':{}},
                      'serverInfo':{'name':'arcbus-workspace','version':'1.0.0'},
                      'instructions':'Use this local workspace for shared notes and explicit work claims. External ChatGPT/Codex conversations are not automatically synchronized.'}
        elif method == 'ping': result = {}
        elif method == 'tools/list': result = {'tools': tools()}
        elif method == 'tools/call':
            try: result = call(store, params['name'], params.get('arguments', {}))
            except (ValueError, KeyError, TypeError, RuntimeError) as exc:
                result = {'isError':True,'content':[{'type':'text','text':str(exc)}]}
        elif method == 'resources/list':
            result = {'resources':[{'uri':URI,'name':'ArcBus workspace','mimeType':MIME}]}
        elif method == 'resources/read':
            if params.get('uri') != URI: raise ValueError('Unknown resource')
            html = (Path(__file__).resolve().parent/'static/widget.html').read_text()
            result = {'contents':[{'uri':URI,'mimeType':MIME,'text':html,
                                   '_meta':{'ui':{'prefersBorder':True,'csp':{'connectDomains':[],'resourceDomains':[]}}}}]}
        else: return {'jsonrpc':'2.0','id':id,'error':{'code':-32601,'message':'Method not found'}}
        return {'jsonrpc':'2.0','id':id,'result':result}
    except (ValueError, KeyError, TypeError):
        return {'jsonrpc':'2.0','id':id,'error':{'code':-32602,'message':'Invalid parameters'}}
    except Exception:
        return {'jsonrpc':'2.0','id':id,'error':{'code':-32603,'message':'Internal workspace error'}}

def main():
    store = Store()
    while True:
        line = sys.stdin.buffer.readline(1_000_001)
        if not line: break
        if len(line) > 1_000_000: return 1
        try: response = handle(store, json.loads(line))
        except (ValueError, UnicodeError): response = {'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Parse error'}}
        if response is not None: print(json.dumps(response,ensure_ascii=False),flush=True)
    return 0

if __name__ == '__main__': sys.exit(main())
