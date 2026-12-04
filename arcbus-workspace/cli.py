#!/usr/bin/env python3
"""ArcBus local tasks, memory, diagnostics and explicit Codex/GitHub adapters."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import uuid
from core import ROOT, Store, integrations, text

def import_legacy(store, path):
    path = Path(path).expanduser().resolve()
    events = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    prev = '0' * 64
    tasks = {}
    for seq, entry in enumerate(events, 1):
        event = dict(entry); h = event.pop('hash')
        if event['seq'] != seq or event['prev'] != prev or hashlib.sha256(json.dumps(event,sort_keys=True).encode()).hexdigest() != h:
            raise ValueError(f'Legacy chain failed at event {seq}; no tasks imported')
        prev = h
        payload = event['payload']; kind = event['type']
        if kind == 'task':
            tasks[payload['id']] = {'goal':payload['goal'],'chunks':
                [{'text':c,'owner':None,'result':None} for c in payload['chunks']]}
        elif kind in {'claim','chunk_done'} and payload['task'] in tasks:
            chunk = tasks[payload['task']]['chunks'][payload['i']]
            if kind == 'claim': chunk['owner'] = event['agent']
            else: chunk['result'] = payload['result']
    added = 0
    with store.transaction() as db:
        for tid, task in tasks.items():
            for i, chunk in enumerate(task['chunks']):
                id = uuid.uuid5(uuid.NAMESPACE_URL, str(path) + ':' + tid + ':' + str(i)).hex
                status = 'done' if chunk['result'] is not None else 'active' if chunk['owner'] else 'pending'
                cursor = db.execute('INSERT OR IGNORE INTO tasks VALUES(?,?,?,?,?,?,?,?)',
                    (id, text(task['goal'],'goal',240), text(chunk['text']), 'local', status,
                     chunk['owner'], chunk['result'], events[0]['ts'] if events else 0))
                added += cursor.rowcount
        store.event(db,'legacy.imported',{'source':str(path),'events':len(events),'tasks_added':added,'head':prev})
    return {'tasks_added':added,'legacy_events_verified':len(events),'source_unchanged':True,
            'note':'One-time snapshot. Existing imported tasks are not overwritten on repeated import.'}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db')
    commands = parser.add_subparsers(dest='command',required=True)
    commands.add_parser('state')
    commands.add_parser('doctor')
    commands.add_parser('mcp-config')
    t = commands.add_parser('task'); t.add_argument('title'); t.add_argument('--body',default=''); t.add_argument('--target',default='local')
    c = commands.add_parser('claim'); c.add_argument('--agent',required=True); c.add_argument('--target')
    c = commands.add_parser('complete'); c.add_argument('id'); c.add_argument('--agent',required=True); c.add_argument('--result',required=True)
    m = commands.add_parser('memory'); m.add_argument('text')
    g = commands.add_parser('goal'); g.add_argument('title')
    s = commands.add_parser('scratchpad'); s.add_argument('--file',type=Path); s.add_argument('--revision',type=int)
    h = commands.add_parser('handoff'); h.add_argument('text'); h.add_argument('--target',required=True)
    c = commands.add_parser('codex-send'); c.add_argument('--thread',required=True); c.add_argument('--text',required=True)
    g = commands.add_parser('github-status'); g.add_argument('repository')
    commands.add_parser('marketplace')
    i = commands.add_parser('import-legacy'); i.add_argument('path',type=Path)
    args = parser.parse_args()
    store = Store(args.db)
    if args.command == 'state': result = store.state()
    elif args.command == 'doctor': result = {'integrations':integrations(),'database':str(store.path),'chain_valid':store.state()['chain_valid']}
    elif args.command == 'mcp-config':
        result = {'mcpServers':{'arcbus':{'command':sys.executable,'args':[str(ROOT/'mcp_server.py')],
                                        'env':{'ARCBUS_DB':str(store.path.resolve())}}}}
    elif args.command == 'task': result = store.create_task(args.title,args.body,args.target)
    elif args.command == 'claim': result = store.claim(args.agent,args.target)
    elif args.command == 'complete': result = store.complete(args.id,args.agent,args.result)
    elif args.command == 'memory': result = store.memory(args.text)
    elif args.command == 'goal': result = store.goal(args.title)
    elif args.command == 'scratchpad':
        if args.file is None: result = store.state()['scratchpad']
        elif args.revision is None: raise ValueError('--revision is required when saving')
        else: result = store.scratchpad(args.file.read_text(),args.revision)
    elif args.command == 'handoff': result = store.handoff(args.text,args.target)
    elif args.command == 'codex-send':
        from adapters import codex_send
        result = codex_send(store,args.thread,args.text)
    elif args.command == 'github-status':
        from adapters import github_status
        result = github_status(args.repository)
    elif args.command == 'marketplace':
        from adapters import marketplace
        result = marketplace()
    elif args.command == 'import-legacy': result = import_legacy(store,args.path)
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__ == '__main__':
    try: main()
    except (ValueError,RuntimeError,OSError,KeyError,sqlite3.Error,subprocess.SubprocessError) as exc:
        print('ArcBus: '+str(exc),file=sys.stderr); sys.exit(1)
