"""Single set of operations used by browser, CLI and MCP."""
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from core import text

def operate(store, name, args):
    if not isinstance(args, dict):
        raise ValueError('Arguments must be an object')
    if name in {'arc_comms_read', 'arc_comms_send'}:
        from communications import Communications
        comms = Communications(store.path.with_name(store.path.stem + '-communications.sqlite3'))
        if name == 'arc_comms_read': return comms.read(args.get('channel', 'general'), args.get('after', 0))
        return comms.send(args['channel'], args['sender'], args['text'], args['request_id'])
    if name == 'arc_get_state': return store.state()
    if name == 'arc_create_task': return store.create_task(args['title'], args.get('body', ''), args.get('target', 'local'))
    if name == 'arc_claim_task': return store.claim(args['agent'], args.get('target'))
    if name == 'arc_complete_task': return store.complete(args['id'], args['agent'], args['result'])
    if name == 'arc_add_goal': return store.goal(args['title'])
    if name == 'arc_update_goal': return store.update_goal(args['id'], args['status'])
    if name == 'arc_add_memory': return store.memory(args['text'])
    if name == 'arc_save_scratchpad': return store.scratchpad(args['text'], args['revision'])
    if name == 'arc_handoff': return store.handoff(args['text'], args['target'])
    if name == 'arc_add_message':
        if args.get('role', 'user') != 'user': raise ValueError('Only user notes may be posted')
        return store.message(args['text'])
    if name == 'arc_chat': return chat(store, args['text'])
    if name == 'arc_github_status':
        from adapters import github_status
        return github_status(args['repository'])
    if name == 'arc_marketplace_list':
        from adapters import marketplace
        return marketplace()
    if name == 'arc_codex_queue':
        from adapters import codex_send
        return codex_send(store,args['thread'],args['text'])
    raise ValueError('Unknown operation')

def chat(store, prompt):
    prompt = text(prompt)
    url = os.environ.get('ARC_LLM_URL')
    model = os.environ.get('ARC_LLM_MODEL')
    if not url or not model:
        raise RuntimeError('Model chat needs ARC_LLM_URL and ARC_LLM_MODEL on the server. Use a local note or handoff meanwhile.')
    if urllib.parse.urlparse(url).scheme not in {'http', 'https'}:
        raise RuntimeError('Model endpoint must use HTTP or HTTPS')
    # Only conversation messages go to the chosen endpoint; memory and scratchpad
    # are not silently attached to third-party requests.
    messages = store.state()['messages'][-20:] + [{'role': 'user', 'content': prompt}]
    headers = {'Content-Type': 'application/json'}
    key = os.environ.get('ARC_LLM_KEY')
    if key: headers['Authorization'] = 'Bearer ' + key
    request = urllib.request.Request(url, json.dumps({'model': model, 'messages': messages}).encode(), headers)
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            raw = response.read(2_000_001)
            if len(raw) > 2_000_000: raise RuntimeError('Model response exceeded the size limit')
            content = json.loads(raw)['choices'][0]['message']['content']
        content = text(content, 'model response')
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f'Model endpoint returned HTTP {exc.code}') from None
    except (OSError, ValueError, KeyError, IndexError):
        raise RuntimeError('Model endpoint did not return a valid chat completion') from None
    store.message(prompt)
    return store.message(content, 'assistant')
