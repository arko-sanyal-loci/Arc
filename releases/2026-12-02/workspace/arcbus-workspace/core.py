"""Shared local ArcBus store for HTTP, CLI and MCP clients. Standard library only."""
from contextlib import contextmanager, closing
from pathlib import Path
import hashlib
import importlib.util
import json
import os
import shutil
import sqlite3
import time
import uuid

ROOT = Path(__file__).resolve().parent
TARGETS = {'chatgpt', 'codex', 'research', 'local'}

class Conflict(ValueError):
    pass

def text(value, name='text', limit=32000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f'{name} must contain 1–{limit} characters')
    return value.strip()

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)

class Store:
    def __init__(self, path=None):
        self.path = Path(path or os.environ.get('ARCBUS_DB', str(ROOT / '.data/workspace.sqlite3')))
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with closing(self.connect()) as db:
            db.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,title TEXT,body TEXT,target TEXT,
              status TEXT,owner TEXT,result TEXT,created_at REAL);
            CREATE TABLE IF NOT EXISTS goals(id TEXT PRIMARY KEY,title TEXT,status TEXT);
            CREATE TABLE IF NOT EXISTS memories(id TEXT PRIMARY KEY,text TEXT,created_at REAL);
            CREATE TABLE IF NOT EXISTS scratchpad(id INTEGER PRIMARY KEY,text TEXT,revision INTEGER);
            INSERT OR IGNORE INTO scratchpad VALUES(1,'',0);
            CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY,role TEXT,content TEXT);
            CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY,ts REAL,type TEXT,payload TEXT,
              prev TEXT,hash TEXT);
            ''')
        self.path.chmod(0o600)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        return db

    @contextmanager
    def transaction(self):
        db = self.connect()
        try:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def event(db, kind, payload):
        row = db.execute('SELECT seq,hash FROM events ORDER BY seq DESC LIMIT 1').fetchone()
        e = {'seq': row['seq'] + 1 if row else 1, 'ts': time.time(), 'type': kind,
             'payload': payload, 'prev': row['hash'] if row else '0' * 64}
        e['hash'] = hashlib.sha256(canonical(e).encode()).hexdigest()
        db.execute('INSERT INTO events VALUES(?,?,?,?,?,?)',
                   (e['seq'], e['ts'], kind, canonical(payload), e['prev'], e['hash']))
        return e

    def create_task(self, title, body='', target='local'):
        title = text(title, 'title', 240)
        if target not in TARGETS:
            raise ValueError('Unknown task target')
        if not isinstance(body, str) or len(body) > 32000:
            raise ValueError('Task body must be text up to 32000 characters')
        task = dict(id=uuid.uuid4().hex, title=title, body=body, target=target,
                    status='pending', owner=None, result=None, created_at=time.time())
        with self.transaction() as db:
            db.execute('INSERT INTO tasks VALUES(:id,:title,:body,:target,:status,:owner,:result,:created_at)', task)
            self.event(db, 'task.created', task)
        return task

    def claim(self, agent, target=None):
        agent = text(agent, 'agent', 120)
        if target is not None and target not in TARGETS:
            raise ValueError('Unknown task target')
        with self.transaction() as db:
            row = db.execute("SELECT * FROM tasks WHERE status='pending' AND (? IS NULL OR target=?) ORDER BY created_at LIMIT 1",
                             (target, target)).fetchone()
            if row is None:
                return None
            db.execute("UPDATE tasks SET status='active',owner=? WHERE id=?", (agent, row['id']))
            task = dict(row); task.update(status='active', owner=agent)
            self.event(db, 'task.claimed', {'id': task['id'], 'agent': agent})
            return task

    def complete(self, id, agent, result):
        result = text(result, 'result')
        with self.transaction() as db:
            row = db.execute('SELECT * FROM tasks WHERE id=?', (id,)).fetchone()
            if row is None:
                raise ValueError('Unknown task')
            if row['status'] != 'active' or row['owner'] != agent:
                raise Conflict('Only the current task owner can complete an active task')
            db.execute("UPDATE tasks SET status='done',result=? WHERE id=?", (result, id))
            self.event(db, 'task.completed', {'id': id, 'agent': agent, 'result': result})
        return {'id': id, 'status': 'done', 'result': result}

    def goal(self, title):
        goal = {'id': uuid.uuid4().hex, 'title': text(title, 'title', 240), 'status': 'active'}
        with self.transaction() as db:
            db.execute('INSERT INTO goals VALUES(:id,:title,:status)', goal)
            self.event(db, 'goal.created', goal)
        return goal

    def update_goal(self, id, status):
        if status not in {'active', 'complete', 'paused'}:
            raise ValueError('Unknown goal status')
        with self.transaction() as db:
            if db.execute('UPDATE goals SET status=? WHERE id=?', (status, id)).rowcount != 1:
                raise ValueError('Unknown goal')
            self.event(db, 'goal.updated', {'id': id, 'status': status})
        return {'id': id, 'status': status}

    def memory(self, value):
        m = {'id': uuid.uuid4().hex, 'text': text(value), 'created_at': time.time()}
        with self.transaction() as db:
            db.execute('INSERT INTO memories VALUES(:id,:text,:created_at)', m)
            self.event(db, 'memory.added', m)
        return m

    def scratchpad(self, value, revision):
        if not isinstance(value, str) or len(value) > 100000 or type(revision) is not int:
            raise ValueError('Scratchpad requires text up to 100000 characters and an integer revision')
        with self.transaction() as db:
            if db.execute('UPDATE scratchpad SET text=?,revision=revision+1 WHERE id=1 AND revision=?', (value, revision)).rowcount != 1:
                raise Conflict('Scratchpad changed in another client. Reload before saving.')
            self.event(db, 'scratchpad.saved', {'revision': revision + 1})
        return {'text': value, 'revision': revision + 1}

    def message(self, value, role='user'):
        if role not in {'user', 'assistant'}:
            raise ValueError('Unknown message role')
        value = text(value)
        with self.transaction() as db:
            db.execute('INSERT INTO messages(role,content) VALUES(?,?)', (role, value))
            self.event(db, 'message.added', {'role': role})
        return {'role': role, 'content': value}

    def handoff(self, value, target):
        value = text(value)
        task = self.create_task(value[:100], value, target)
        packet = f'ArcBus task {task["id"]}\nTarget: {target}\n\n{value}\n\nClaim and complete this task through the ArcBus MCP tools or CLI. Shared notes remain local to this workspace.'
        return {'id': task['id'], 'target': target, 'text': packet}

    def state(self):
        with closing(self.connect()) as db:
            db.execute('BEGIN')
            result = {table: [dict(r) for r in db.execute(f'SELECT * FROM {table} ORDER BY rowid DESC LIMIT 200')]
                      for table in ['tasks', 'goals', 'memories']}
            result['scratchpad'] = dict(db.execute('SELECT text,revision FROM scratchpad WHERE id=1').fetchone())
            result['messages'] = [dict(r) for r in db.execute('SELECT role,content FROM (SELECT * FROM messages ORDER BY id DESC LIMIT 100) ORDER BY id')]
            events = []
            prev = '0' * 64
            valid = True
            for row in db.execute('SELECT * FROM events ORDER BY seq'):
                e = dict(row); e['payload'] = json.loads(e['payload']); h = e.pop('hash')
                valid = valid and e['prev'] == prev and e['seq'] == len(events) + 1 and hashlib.sha256(canonical(e).encode()).hexdigest() == h
                e['hash'] = h; prev = h; events.append(e)
            result.update(events=events[-100:], chain_valid=bool(valid), workspace_name='ArcBus',
                          model={'configured': bool(os.environ.get('ARC_LLM_URL') and os.environ.get('ARC_LLM_MODEL'))})
        result['integrations'] = integrations()
        return result

def integrations():
    registered = False
    try:
        import tomllib
        with (Path.home() / '.codex/config.toml').open('rb') as f:
            registered = 'hostinger' in tomllib.load(f).get('mcp_servers', {})
    except (OSError, ValueError):
        pass
    return {
        'codex_cli': {'available': bool(shutil.which('codex')), 'detail': 'CLI presence only; use an explicit thread handoff from the ArcBus CLI.'},
        'github_cli': {'available': bool(shutil.which('gh')), 'detail': 'CLI presence only. Authentication and repository access require a separate check.'},
        'hostinger': {'available': registered, 'detail': 'Registered; connection not tested.' if registered else 'MCP connection not registered.'},
        'model': {'available': bool(os.environ.get('ARC_LLM_URL') and os.environ.get('ARC_LLM_MODEL')), 'detail': 'Configured; request required to verify.' if os.environ.get('ARC_LLM_URL') and os.environ.get('ARC_LLM_MODEL') else 'Set ARC_LLM_URL and ARC_LLM_MODEL to enable real model chat.'},
        'desktop': {'available': bool(importlib.util.find_spec('PySide6')), 'detail': 'Optional Qt WebEngine shell; GPU use must be checked at runtime.'},
        'chatgpt': {'available': False, 'detail': 'Register the ArcBus MCP server in ChatGPT using a supported tunnel or HTTPS connection.'},
        'memory': {'available': True, 'detail': 'Workspace SQLite memory. Separate from ChatGPT Memory.'},
        'goals': {'available': True, 'detail': 'Workspace goals. Separate from native Codex thread goals.'}
    }
