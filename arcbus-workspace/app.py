#!/usr/bin/env python3
"""Loopback-only ArcBus HTTP UI. No third-party dependencies."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import signal
from pathlib import Path
import urllib.parse
from core import Store, Conflict, integrations
from service import operate

STATIC = Path(__file__).resolve().parent / 'static'
ROUTES = {'/api/tasks': 'arc_create_task', '/api/claim': 'arc_claim_task',
          '/api/complete': 'arc_complete_task', '/api/goals': 'arc_add_goal',
          '/api/goals/update': 'arc_update_goal', '/api/memory': 'arc_add_memory',
          '/api/scratchpad': 'arc_save_scratchpad', '/api/messages': 'arc_add_message',
          '/api/handoff': 'arc_handoff', '/api/chat': 'arc_chat'}

class Handler(BaseHTTPRequestHandler):
    server_version = 'ArcBus/1.0'
    def reply(self, obj, status=200, content_type='application/json; charset=utf-8'):
        data = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def trusted(self):
        port = self.server.server_address[1]
        hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}
        if self.headers.get('Host') not in hosts:
            self.reply({'error': 'Unexpected host'}, 403); return False
        origin = self.headers.get('Origin')
        if origin and origin not in {f'http://{h}' for h in hosts}:
            self.reply({'error': 'Cross-origin access is not allowed'}, 403); return False
        return True

    def do_GET(self):
        if not self.trusted(): return
        path = urllib.parse.urlsplit(self.path).path
        if path == '/api/state': return self.reply(self.server.store.state())
        if path == '/api/comms':
            try:
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                return self.reply(operate(self.server.store, 'arc_comms_read', {
                    'channel': query.get('channel', ['general'])[0],
                    'after': int(query.get('after', ['0'])[0])}))
            except ValueError as exc: return self.reply({'error': str(exc)}, 400)
        if path == '/api/terminal/output':
            terminal = getattr(self.server, 'terminal', None)
            if terminal is None: return self.reply({'enabled':False,'output':'Start with --terminal to enable the workspace shell.','cursor':0})
            try:
                since = int(urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get('since',['0'])[0])
                if since < 0: raise ValueError()
                return self.reply(terminal.output(since))
            except ValueError: return self.reply({'error':'Invalid terminal cursor'},400)
        if path == '/api/diagnostics':
            return self.reply({'integrations': integrations(), 'transport': 'loopback HTTP + stdio MCP',
                               'desktop_control': False, 'external_memory_sync': False,
                               'github_mutations': False, 'hardware_acceleration': 'unverified'})
        if path == '/health': return self.reply({'ok': True, 'app': 'ArcBus'})
        files = {'/': ('index.html', 'text/html; charset=utf-8'),
                 '/communications': ('communications.html', 'text/html; charset=utf-8'),
                 '/communications.js': ('communications.js', 'text/javascript; charset=utf-8'),
                 '/communications.css': ('communications.css', 'text/css; charset=utf-8'),
                 '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
                 '/style.css': ('style.css', 'text/css; charset=utf-8')}
        if path in files:
            name, mime = files[path]
            try: return self.reply((STATIC / name).read_bytes(), content_type=mime)
            except OSError: return self.reply({'error': 'UI asset unavailable'}, 503)
        self.reply({'error': 'Not found'}, 404)

    def do_POST(self):
        if not self.trusted(): return
        if self.headers.get('Content-Type', '').split(';')[0].strip() != 'application/json':
            return self.reply({'error': 'Use application/json'}, 415)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 200000: return self.reply({'error': 'Invalid request size'}, 413)
            args = json.loads(self.rfile.read(size))
            if not isinstance(args,dict): raise ValueError('Expected an object')
            # Compatibility endpoints for the existing ArcWorkspace worker.
            # Each new workspace task is one legacy chunk (index zero).
            if self.path == '/claim':
                task = self.server.store.claim(args['agent'])
                return self.reply({'task':task['id'],'i':0,'text':task['body'] or task['title']} if task else None)
            if self.path == '/publish':
                if args.get('type') != 'chunk_done' or args.get('payload',{}).get('i') != 0:
                    raise ValueError('Legacy publishing accepts only completion of chunk zero')
                payload = args['payload']
                return self.reply(self.server.store.complete(payload['task'],args['agent'],payload['result']))
            if self.path in {'/api/terminal/input','/api/terminal/resize'}:
                terminal = getattr(self.server, 'terminal', None)
                if terminal is None: return self.reply({'error':'Terminal disabled. Start the workspace with --terminal.'},409)
                if not isinstance(args,dict): raise ValueError('Expected an object')
                result = terminal.input(args['text']) if self.path.endswith('/input') else terminal.resize(args['cols'],args['rows'])
                return self.reply(result)
            name = 'arc_comms_send' if self.path == '/api/comms' else ROUTES.get(self.path)
            if not name: return self.reply({'error': 'Not found'}, 404)
            self.reply(operate(self.server.store, name, args))
        except Conflict as exc: self.reply({'error': str(exc)}, 409)
        except (KeyError, TypeError, ValueError) as exc: self.reply({'error': str(exc)}, 400)
        except RuntimeError as exc: self.reply({'error': str(exc)}, 503)
        except Exception:
            self.reply({'error': 'Internal workspace error; no operation confirmed'}, 500)

    def do_OPTIONS(self): self.reply({'error': 'Cross-origin requests are not supported'}, 403)
    def log_message(self, *args): pass

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--db')
    parser.add_argument('--terminal',action='store_true',help='Enable a local Bash PTY in the bottom console')
    args = parser.parse_args()
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    server.daemon_threads = True
    server.store = Store(args.db)
    server.terminal = None
    if args.terminal:
        from terminal import Terminal
        try: server.terminal = Terminal(Path(__file__).resolve().parent)
        except Exception:
            server.server_close()
            raise
    print(f'ArcBus workspace: http://127.0.0.1:{server.server_address[1]}', flush=True)
    def stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally:
        server.server_close()
        if server.terminal: server.terminal.close()

if __name__ == '__main__': main()
