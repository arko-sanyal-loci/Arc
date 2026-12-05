"""Private /arcnet control-center HTTP adapter. Google protocol validation: Authlib.

Source-review profile: one worker, process-local opaque browser sessions; restart
revokes sessions. Control metadata/receipts are durable. No legacy Arc data routes,
private-memory adapter, executor or vault-plaintext endpoint is installed.
"""
from collections.abc import Mapping
import hmac
from dataclasses import asdict
import json
from pathlib import Path
import secrets
import time
from urllib.parse import urlsplit
from authlib.integrations.starlette_client import OAuth
from fastapi import FastAPI,Request,HTTPException
from fastapi.responses import HTMLResponse,JSONResponse,RedirectResponse,FileResponse
from core.oidc_login import Sessions
from core.arcnet_control import Identity

COOKIE='__Host-arcnet-session'
GOOGLE_ISSUER='https://accounts.google.com'
CSP="default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'self'"


def create_arcnet_app(control, *, origin, google_client_id=None, google_client_secret=None,
                      google_client=None, sessions=None, asset_root=None, topology=None):
    parsed=urlsplit(origin)
    if parsed.scheme!='https' or not parsed.netloc or parsed.path or parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise ValueError('exact trusted HTTPS origin required')
    if (google_client_id is None)!=(google_client_secret is None):
        raise ValueError('complete server-side Google configuration required')
    if google_client is None and google_client_id:
        google_client=OAuth().register(name='arcnet_google',client_id=google_client_id,
            client_secret=google_client_secret,server_metadata_url=GOOGLE_ISSUER+'/.well-known/openid-configuration',
            client_kwargs={'scope':'openid email','code_challenge_method':'S256'})
    from core.arcnet_topology import Topology,project
    topology=topology if topology is not None else Topology()
    if type(topology) is not Topology:raise ValueError('trusted typed topology required')
    sessions=sessions or Sessions(clock=time.monotonic)
    assets=Path(asset_root) if asset_root else Path(__file__).parents[1]/'website/arcnet'
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)

    def session(request):
        return sessions.get(request.cookies.get(COOKIE))

    def identity(request):
        row=session(request)
        if not row or type(row['data'].get('identity')) is not dict:
            raise HTTPException(401,'Authentication required')
        claims=row['data']['identity']
        if set(claims)!={'issuer','subject'} or claims['issuer']!=GOOGLE_ISSUER:
            raise HTTPException(401,'Identity unavailable')
        value=Identity(claims['issuer'],claims['subject'])
        try:control.role(value)
        except PermissionError:raise HTTPException(403,'Current role required') from None
        return value

    def csrf(request):
        row=session(request)
        expected=row['data'].get('csrf') if row else None
        supplied=request.headers.get('x-arcnet-csrf','')
        if request.headers.get('origin')!=origin or not expected or not hmac.compare_digest(supplied,expected):
            raise HTTPException(403,'Current same-origin request required')

    async def body(request):
        if request.headers.get('content-type','').split(';')[0].strip().lower()!='application/json':raise HTTPException(415,'JSON required')
        data=bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data)>8192:raise HTTPException(413,'Request too large')
        def pairs(items):
            result={}
            for key,value in items:
                if key in result:raise ValueError('duplicate field')
                result[key]=value
            return result
        def invalid(value):raise ValueError('nonfinite JSON')
        try:value=json.loads(data,object_pairs_hook=pairs,parse_constant=invalid)
        except (ValueError,TypeError,UnicodeError):raise HTTPException(400,'Invalid JSON') from None
        if type(value) is not dict:raise HTTPException(400,'Object required')
        return value

    @app.middleware('http')
    async def boundary(request,call_next):
        if request.url.path!='/healthz' and request.url.netloc!=parsed.netloc:
            return JSONResponse({'error':'Untrusted host'},status_code=400)
        row=session(request)
        request.scope['session']=row['data'] if row else {}
        try:response=await call_next(request)
        except PermissionError:response=JSONResponse({'error':'Current authorization required'},status_code=403)
        except (ValueError,TypeError,KeyError):response=JSONResponse({'error':'Invalid control request'},status_code=400)
        except RuntimeError:response=JSONResponse({'error':'Operation unavailable; review required'},status_code=503)
        response.headers.update({'Cache-Control':'no-store','Content-Security-Policy':CSP,
            'X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','Permissions-Policy':'camera=(), microphone=(), geolocation=()'})
        return response

    @app.get('/healthz')
    async def health():return {'service':'arcnet','state':'alive'}

    @app.get('/arcnet')
    async def root():return RedirectResponse('/arcnet/',status_code=307)

    @app.get('/arcnet/')
    async def center(request:Request):
        try:identity(request)
        except HTTPException:
            link='<a href="/arcnet/auth/google/login">Sign in with Google</a>' if google_client else '<p>Administrator sign-in is not configured on this server.</p>'
            return HTMLResponse('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ArcNet · Billo Tech</title><link rel="stylesheet" href="/arcnet/assets/style.css"></head><body><main class="login"><p class="eyebrow">Billo Tech / ArcNet</p><h1>One fleet. Clear authority.</h1><p>Private registration and operations for Arc systems.</p>'+link+'<p class="muted">Provisioned identities only. Apple sign-in is not configured.</p></main></body></html>')
        return FileResponse(assets/'index.html',media_type='text/html')

    @app.get('/arcnet/assets/{name}')
    async def asset(name:str):
        if name not in ('style.css','app.js'):raise HTTPException(404,'Not found')
        return FileResponse(assets/name,media_type='text/css' if name.endswith('.css') else 'text/javascript')

    @app.get('/arcnet/auth/google/login')
    async def login(request:Request):
        if google_client is None:raise HTTPException(503,'Google sign-in not configured')
        sessions.remove(request.cookies.get(COOKIE))
        key=sessions.create();request.scope['session']=sessions.get(key)['data'];request.scope['session']['oauth_pending']=True
        try:response=await google_client.authorize_redirect(request,origin+'/arcnet/auth/google/callback',nonce=secrets.token_urlsafe(32))
        except Exception:
            sessions.remove(key);raise HTTPException(503,'Identity provider unavailable') from None
        response.set_cookie(COOKIE,key,secure=True,httponly=True,samesite='lax',max_age=600,path='/')
        return response

    @app.get('/arcnet/auth/google/callback')
    async def callback(request:Request):
        if google_client is None:raise HTTPException(503,'Google sign-in not configured')
        old=request.cookies.get(COOKIE)
        try:
            row=sessions.get(old)
            if not row or row['data'].pop('oauth_pending',False) is not True:raise ValueError('missing current transaction')
            # Authlib validates state, signature, issuer, audience, expiry, nonce/PKCE.
            token=await google_client.authorize_access_token(request);claims=token.get('userinfo')
            if not isinstance(claims,Mapping) or claims.get('iss')!=GOOGLE_ISSUER or type(claims.get('sub')) is not str or not claims['sub'] or len(claims['sub'])>256:raise ValueError('invalid subject')
            value=Identity(GOOGLE_ISSUER,claims['sub']);control.role(value)
        except Exception:
            sessions.remove(old);raise HTTPException(401,'Provisioned identity required') from None
        sessions.remove(old);key=sessions.create(3600)
        sessions.get(key)['data'].update(identity={'issuer':value.issuer,'subject':value.subject},csrf=secrets.token_urlsafe(32))
        response=RedirectResponse('/arcnet/',status_code=303)
        response.set_cookie(COOKIE,key,secure=True,httponly=True,samesite='lax',max_age=3600,path='/')
        return response

    @app.get('/arcnet/api/session')
    async def current(request:Request):
        value=identity(request);row=session(request)
        return {**control.role(value),'csrf':row['data']['csrf'],'google_configured':google_client is not None,
                'apple_configured':False,'profile':'single-worker source review','private_memory_connected':False}

    @app.post('/arcnet/auth/logout')
    async def logout(request:Request):
        csrf(request);sessions.remove(request.cookies.get(COOKIE))
        response=JSONResponse({'signed_out':True});response.delete_cookie(COOKIE,path='/',secure=True,httponly=True,samesite='lax');return response

    @app.get('/arcnet/api/state')
    async def state(request:Request):return control.snapshot(identity(request))

    @app.get('/arcnet/api/topology')
    async def fleet_topology(request:Request):
        control.snapshot(identity(request))  # current fleet role, no personal data
        return {'projection':asdict(project(topology,now=int(time.time()))),
                'evidence_is_supplied':True,'personal_memory_access':False}

    @app.get('/arcnet/privacy')
    async def privacy():return FileResponse(assets/'privacy.html',media_type='text/html')

    @app.post('/arcnet/api/enrollments')
    async def enrollment(request:Request):
        value=identity(request);csrf(request);data=await body(request)
        if set(data)!={'label','operations'} or type(data['operations']) is not list:raise HTTPException(400,'Exact enrollment fields required')
        return control.enroll_token(value,data['label'],tuple(data['operations']))

    @app.post('/arcnet/api/nodes/{node_id}/approve')
    async def approve_node(node_id:str,request:Request):
        value=identity(request);csrf(request)
        if await body(request):raise HTTPException(400,'No additional fields accepted')
        control.approve_node(value,node_id);return {'approved':True}

    @app.post('/arcnet/api/nodes/{node_id}/revoke')
    async def revoke_node(node_id:str,request:Request):
        value=identity(request);csrf(request)
        if await body(request):raise HTTPException(400,'No additional fields accepted')
        control.revoke_node(value,node_id);return {'revoked':True}

    @app.post('/arcnet/api/jobs')
    async def job(request:Request):
        value=identity(request);csrf(request);data=await body(request)
        if set(data)!={'node_id','operation','payload','request_id'}:raise HTTPException(400,'Exact job fields required')
        return control.create_job(value,data['node_id'],data['operation'],data['payload'],request_id=data['request_id'])

    @app.post('/arcnet/api/jobs/{job_id}/approve')
    async def approve_job(job_id:str,request:Request):
        value=identity(request);csrf(request)
        if await body(request):raise HTTPException(400,'No additional fields accepted')
        control.approve_job(value,job_id);return {'approved':True}

    @app.post('/arcnet/api/agents/register')
    async def register(request:Request):
        if request.headers.get('origin'):raise HTTPException(403,'Device enrollment is not a browser flow')
        data=await body(request)
        if set(data)!={'enrollment_token'}:raise HTTPException(400,'Exact enrollment token required')
        return control.register(data['enrollment_token'])

    @app.post('/arcnet/api/agents/events')
    async def events(request:Request):
        if request.headers.get('origin'):raise HTTPException(403,'Device events are not a browser flow')
        authorization=request.headers.get('authorization','')
        if not authorization.startswith('Bearer '):raise HTTPException(401,'Device credential required')
        return control.node_event(authorization[7:],await body(request))

    return app
