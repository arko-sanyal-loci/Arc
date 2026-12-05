"""Google OIDC staging foundation; protected mode does not enable shared chat/data.

Authlib owns protocol validation. Process-local state is suitable only for a
single-worker review deployment; restart revokes all sessions. No token or
provider secret is stored in browser cookies. No account linking by email.
"""
import json
import os
import secrets
import time
from urllib.parse import urlsplit

from authlib.integrations.starlette_client import OAuth
from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse, JSONResponse, HTMLResponse

COOKIE = '__Host-arc-session'
ISSUER = 'https://accounts.google.com'


class Sessions:
    def __init__(self, clock=time.time):
        self.clock=clock; self.rows={}

    def create(self, ttl=600):
        now=self.clock()
        self.rows={k:v for k,v in self.rows.items() if v['expires']>now}
        if len(self.rows)>=1000:raise HTTPException(503,'Session capacity reached')
        key=secrets.token_urlsafe(32);self.rows[key]={'expires':now+ttl,'data':{}}
        return key

    def get(self,key):
        row=self.rows.get(key)
        if row and row['expires']>self.clock():return row
        self.rows.pop(key,None);return None

    def remove(self,key):self.rows.pop(key,None)


class ProtectedGate:
    def __init__(self, app, sessions, origin, scoped_notes=None):
        self.app,self.sessions,self.origin=app,sessions,origin
        self.scoped_notes = scoped_notes

    async def __call__(self,scope,receive,send):
        if scope['type'] not in ('http','websocket'):
            return await self.app(scope,receive,send)
        from starlette.requests import HTTPConnection
        conn=HTTPConnection(scope);row=self.sessions.get(conn.cookies.get(COOKIE))
        scope['session']=row['data'] if row else {}
        scope['arc_session_id']=conn.cookies.get(COOKIE)
        path=scope['path']
        # Only explicitly installed canonical-memory endpoints bypass the legacy
        # data gate. All shared chat/profile/MCP/WS paths remain unavailable.
        if (scope['type']=='http' and self.scoped_notes is not None
                and path in self.scoped_notes.paths):
            if not row or not row['data'].get('principal'):
                return await JSONResponse({'error':'Authentication required'},status_code=401,
                                          headers={'Cache-Control':'no-store'})(scope,receive,send)
            return await self.scoped_notes(scope,receive,send)
        if scope['type']=='http' and path=='/':
            # Protected landing page never renders the legacy shared profile UI.
            authenticated=bool(row and row['data'].get('principal'))
            body = ('<p>You are signed in.</p><form method="post" action="/auth/logout"><button>Sign out</button></form>'
                    if authenticated else '<p>Sign in securely with your provisioned Google account.</p><a href="/auth/login">Sign in with Google</a>')
            page = '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Arc — Secure access</title><body><main><h1>Arc</h1><h2>Secure access</h2>'+body+'<p>Chat and personal data access are unavailable while user-scoped integration is being reviewed.</p></main></body></html>'
            return await HTMLResponse(page,headers={'Cache-Control':'no-store','Content-Security-Policy':"default-src 'none'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"})(scope,receive,send)
        public=scope['type']=='http' and (path in ('/auth/login','/auth/callback') or path=='/' or path.startswith('/static/'))
        if not public:
            if not row or not row['data'].get('principal'):
                code=401
            elif scope['type']=='websocket' or not path.startswith('/auth/'):
                # Authenticated login is not authorization to shared memory/chat.
                code=503
            elif scope.get('method') not in ('GET','HEAD') and conn.headers.get('origin')!=self.origin:
                code=403
            else:code=0
            if code:
                if scope['type']=='websocket':
                    return await send({'type':'websocket.close','code':4401 if code==401 else 4403})
                return await JSONResponse({'error':'Authentication required' if code==401 else 'Protected operation unavailable'},status_code=code)(scope,receive,send)
        await self.app(scope,receive,send)


def install_google_login(app, env=None, *, client=None, sessions=None,
                         notes_root=None, notes_policy=None, fact_context=None):
    """Opt-in; absent/off preserves local behavior, invalid config aborts startup."""
    env=os.environ if env is None else env
    mode=env.get('ARC_AUTH_MODE','off')
    if mode=='off':
        if notes_root is not None or notes_policy is not None or fact_context is not None:
            raise ValueError('scoped memory requires protected Google mode')
        return None
    if mode!='google':raise ValueError('Unsupported ARC_AUTH_MODE')
    origin=env.get('ARC_PUBLIC_ORIGIN','');url=urlsplit(origin)
    if url.scheme!='https' or not url.netloc or url.path or url.query or url.fragment or url.username:
        raise ValueError('Exact HTTPS public origin required')
    if not env.get('GOOGLE_CLIENT_ID') or not env.get('GOOGLE_CLIENT_SECRET'):
        raise ValueError('Server-side Google credentials required')
    mapping=json.loads(env.get('ARC_OIDC_SUBJECTS','{}'))
    if not isinstance(mapping,dict) or not mapping or any(not isinstance(k,str) or not k or not isinstance(v,str) or not v for k,v in mapping.items()) or len(set(mapping.values()))!=len(mapping):
        raise ValueError('Explicit unique Google subject-to-principal mapping required')
    if client is None:
        oauth=OAuth()
        client=oauth.register(name='google',client_id=env['GOOGLE_CLIENT_ID'],client_secret=env['GOOGLE_CLIENT_SECRET'],server_metadata_url=ISSUER+'/.well-known/openid-configuration',client_kwargs={'scope':'openid','code_challenge_method':'S256'})
    sessions=sessions or Sessions()
    scoped_notes=None
    if notes_root is not None or notes_policy is not None or fact_context is not None:
        if notes_root is None or not callable(notes_policy):
            raise ValueError('trusted notes root and current policy required together')
        from core.scoped_notes import ScopedNotesAPI
        scoped_notes=ScopedNotesAPI(notes_root,sessions,policy=notes_policy,origin=origin,issuer=ISSUER,
                                    fact_context=fact_context)
    app.add_middleware(ProtectedGate,sessions=sessions,origin=origin,scoped_notes=scoped_notes)

    @app.get('/auth/login')
    async def login(request: Request):
        sessions.remove(request.scope.get('arc_session_id'))
        key=sessions.create();request.scope['session']=sessions.get(key)['data']
        try:response=await client.authorize_redirect(request,origin+'/auth/callback',nonce=secrets.token_urlsafe(32))
        except Exception:
            sessions.remove(key);raise HTTPException(503,'Identity provider unavailable')
        response.set_cookie(COOKIE,key,max_age=600,secure=True,httponly=True,samesite='lax',path='/')
        return response

    @app.get('/auth/callback')
    async def callback(request: Request):
        old=request.scope.get('arc_session_id')
        try:
            if not sessions.get(old):raise ValueError('missing login session')
            # Authlib consumes state and verifies ID-token signature/issuer/audience,
            # time and nonce using discovery/JWKS. Do not parse JWT ourselves.
            token=await client.authorize_access_token(request)
            claims=token.get('userinfo')
            if not claims or claims.get('iss')!=ISSUER or claims.get('sub') not in mapping:
                raise ValueError('unprovisioned verified subject')
            principal=mapping[claims['sub']]
        except Exception:
            sessions.remove(old);raise HTTPException(401,'OIDC login rejected')
        sessions.remove(old);key=sessions.create(3600)
        sessions.get(key)['data'].update(principal=principal,issuer=ISSUER,subject=claims['sub'])
        response=RedirectResponse('/',status_code=303)
        response.set_cookie(COOKIE,key,max_age=3600,secure=True,httponly=True,samesite='lax',path='/')
        return response

    @app.get('/auth/session')
    async def session(request: Request):
        return {'principal':request.session['principal'],'protected_operations_enabled':False,
                'scoped_notes_configured':scoped_notes is not None,
                'scoped_facts_configured':scoped_notes is not None and scoped_notes.fact_recall is not None}

    @app.post('/auth/logout')
    async def logout(request: Request):
        sessions.remove(request.scope.get('arc_session_id'))
        response=JSONResponse({'logged_out':True});response.delete_cookie(COOKIE,secure=True,httponly=True,samesite='lax',path='/');return response
    return sessions
