"""HTTP→OIDC-session→current-policy→real canonical store, synthetic accounts only."""
from concurrent.futures import ThreadPoolExecutor
import asyncio
import hashlib
import shutil

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi.responses import RedirectResponse

from core.oidc_login import install_google_login, Sessions, ISSUER
from loci_engine.tenant_access import AccessPolicy, Grant
from loci_engine.tenant_storage import Identity, TenantStore

ORIGIN='https://arc.example'
HEADERS={'Origin':ORIGIN}
ENV={'ARC_AUTH_MODE':'google','ARC_PUBLIC_ORIGIN':ORIGIN,
     'GOOGLE_CLIENT_ID':'fixture','GOOGLE_CLIENT_SECRET':'fixture-not-live',
     'ARC_OIDC_SUBJECTS':'{"subject-a":"account-a","subject-b":"account-b"}'}


class Provider:
    subject='subject-a'
    async def authorize_redirect(self,request,uri,**kwargs):
        assert kwargs['nonce'] and uri==ORIGIN+'/auth/callback'
        request.session['state']='expected'
        return RedirectResponse('https://accounts.google.com/fixture')
    async def authorize_access_token(self,request):
        assert request.session.pop('state',None)=='expected'
        return {'userinfo':{'iss':ISSUER,'sub':self.subject}}


class Authority:
    def __init__(self):
        self.revoked=set();self.remap=None
    def __call__(self,issuer,subject,workspace):
        owner={'subject-a':'account-a','subject-b':'account-b'}[subject]
        if self.remap:owner=self.remap
        return AccessPolicy(issuer,subject,owner,'lab',True,10000,False,
            tuple(Grant(owner,'lab',scope,op,10000) for scope in ('work','personal')
                  for op in ('put','get')) if subject not in self.revoked else ())


@pytest.fixture
def stage(tmp_path):
    class Stage:
        pass
    s=Stage();s.root=tmp_path/'canonical';s.now=[100.0];s.sessions=Sessions(clock=lambda:s.now[0]);s.authority=Authority();s.provider=Provider()
    s.app=FastAPI()
    install_google_login(s.app,ENV,client=s.provider,sessions=s.sessions,
                         notes_root=s.root,notes_policy=s.authority)
    s.a=TestClient(s.app,base_url=ORIGIN,follow_redirects=False)
    s.b=TestClient(s.app,base_url=ORIGIN,follow_redirects=False)
    def login(client,subject):
        s.provider.subject=subject
        assert client.get('/auth/login').status_code==307
        assert client.get('/auth/callback').status_code==303
    s.login=login;login(s.a,'subject-a');login(s.b,'subject-b')
    return s


def read(client,record_id='same',**extra):
    return client.post('/api/scoped-notes/read',headers=HEADERS,
                       json=dict(workspace='lab',scope='personal',record_id=record_id,**extra))


def write(client,text,record_id='same',parent=None):
    return client.post('/api/scoped-notes/write',headers=HEADERS,
                       json=dict(workspace='lab',scope='personal',record_id=record_id,text=text,expected_parent=parent))


def test_two_accounts_same_id_citations_corrections_and_no_admin_shortcut(stage):
    first=write(stage.a,'Synthetic account A note.');assert first.status_code==200
    before={str(p.relative_to(stage.root)) for p in stage.root.rglob('*')}
    assert read(stage.b).status_code==409
    assert before=={str(p.relative_to(stage.root)) for p in stage.root.rglob('*')}
    assert write(stage.b,'Synthetic account B note.').status_code==200
    a=read(stage.a);b=read(stage.b)
    assert a.json()['text']=='Synthetic account A note.' and b.json()['text']=='Synthetic account B note.'
    assert a.json()['citation']['content_sha256']==hashlib.sha256(b'Synthetic account A note.').hexdigest()
    assert a.json()['citation']['parent_id'] is None
    assert a.headers['cache-control']=='no-store'
    assert a.headers['content-type'].startswith('application/json')
    second=write(stage.a,'Reviewed correction.',parent=first.json()['revision_id'])
    assert second.status_code==200
    assert write(stage.a,'Stale overwrite.',parent=first.json()['revision_id']).status_code==409
    assert read(stage.a).json()['citation']['parent_id']==first.json()['revision_id']
    assert read(stage.a,owner='account-b').status_code==422
    assert read(stage.a,role='administrator').status_code==422
    assert read(stage.a,'../account-b').status_code==422
    # Citation reads work with get permission, without granting access to history.
    store=TenantStore(stage.root,Identity('account-a','lab','personal'))
    assert len(store.history('note:same',personal_consent=True))==2


def test_revocation_denies_next_read_and_write_and_logout_rejects_session(stage):
    write(stage.a,'Retained original.')
    stage.authority.revoked.add('subject-a')
    assert read(stage.a).status_code==403
    assert write(stage.a,'Must not write.').status_code==403
    stage.authority.revoked.remove('subject-a')
    assert read(stage.a).json()['text']=='Retained original.'
    assert stage.a.post('/auth/logout',headers=HEADERS).status_code==200
    assert read(stage.a).status_code==401


def test_real_google_is_not_claimed_and_shared_legacy_routes_stay_blocked(stage):
    assert stage.a.get('/auth/session').json()['scoped_notes_configured'] is True
    assert stage.a.post('/api/chat',headers=HEADERS,json={}).status_code==503
    assert stage.a.get('/api/profiles').status_code==503
    assert stage.a.post('/mcp',headers=HEADERS,json={}).status_code==503
    assert read(stage.a).status_code==409
    assert not stage.root.exists()
    stage.authority.remap='account-b'
    assert read(stage.a).status_code==403


def test_csrf_method_payload_and_expiry_guards(stage):
    assert stage.a.post('/api/scoped-notes/read',json={}).status_code==403
    assert stage.a.post('/api/scoped-notes/read',headers={'Origin':'https://other.example'},json={}).status_code==403
    assert stage.a.get('/api/scoped-notes/read').status_code==405
    assert stage.a.post('/api/scoped-notes/read',headers=HEADERS,content='{}').status_code==415
    headers={**HEADERS,'Content-Type':'application/json'}
    assert stage.a.post('/api/scoped-notes/read',headers=headers,content='{"scope":1,"scope":2}').status_code==422
    assert stage.a.post('/api/scoped-notes/read',headers=headers,content='x'*8193).status_code==413
    stage.now[0]=4000
    assert read(stage.a).status_code==401


def test_workspace_and_work_personal_scope_are_independent(stage):
    write(stage.a,'Personal synthetic fixture.')
    assert stage.a.post('/api/scoped-notes/read',headers=HEADERS,
        json={'workspace':'other','scope':'personal','record_id':'same'}).status_code==403
    assert stage.a.post('/api/scoped-notes/read',headers=HEADERS,
        json={'workspace':'lab','scope':'work','record_id':'same'}).status_code==409


def test_read_never_initializes_storage_but_authorized_write_can(stage):
    assert not stage.root.exists()
    denied=read(stage.a)
    assert denied.status_code==409 and 'text' not in denied.json()
    assert not stage.root.exists()
    assert write(stage.a,'Explicit synthetic write.','existing').status_code==200
    assert read(stage.a,'absent').status_code==404
    assert read(stage.a,'existing').json()['text']=='Explicit synthetic write.'


def test_caller_cannot_disable_existing_only_reads(stage):
    assert read(stage.a,existing_only=False).status_code==422
    assert not stage.root.exists()


def test_quiescent_synthetic_backup_restore_keeps_current_policy_and_owner_binding(stage,tmp_path):
    write(stage.a,'Restore this approved fixture.')
    identity=Identity('account-a','lab','personal');source=stage.root/identity.key
    assert not list(source.glob('*-wal')) and not list(source.glob('*-journal'))
    restored=tmp_path/'restored';restored.mkdir(mode=0o700)
    shutil.copytree(source,restored/identity.key)
    # This is a quiescent fixture copy, not a concurrent/live backup API.
    app=FastAPI();sessions=Sessions(clock=lambda:100.0);provider=Provider()
    install_google_login(app,ENV,client=provider,sessions=sessions,
                         notes_root=restored,notes_policy=stage.authority)
    client=TestClient(app,base_url=ORIGIN,follow_redirects=False)
    client.get('/auth/login');client.get('/auth/callback')
    assert read(client).json()['text']=='Restore this approved fixture.'
    stage.authority.revoked.add('subject-a')
    assert read(client).status_code==403  # Restoring data does not restore a grant.
    stage.authority.revoked.remove('subject-a')
    wrong=Identity('account-b','lab','personal')
    shutil.copytree(source,restored/wrong.key)
    provider.subject='subject-b';other=TestClient(app,base_url=ORIGIN,follow_redirects=False)
    other.get('/auth/login');other.get('/auth/callback')
    assert read(other).status_code==409  # A copied foreign file cannot become B's memory.


def test_optional_integration_rejects_partial_or_unprotected_configuration(tmp_path):
    with pytest.raises(ValueError):
        install_google_login(FastAPI(),{},notes_root=tmp_path)
    with pytest.raises(ValueError):
        install_google_login(FastAPI(),ENV,client=Provider(),notes_root=tmp_path)


def test_concurrent_create_only_writes_preserve_one_revision(stage):
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda text:write(stage.a,text), ('First candidate.','Second candidate.')))
    assert sorted(r.status_code for r in results)==[200,409]
    record=read(stage.a).json()
    assert record['text'] in ('First candidate.','Second candidate.')
    store=TenantStore(stage.root,Identity('account-a','lab','personal'))
    assert len(store.history('note:same',personal_consent=True))==1


def test_request_boundaries_and_missing_session_do_not_initialize_store(stage):
    stranger=TestClient(stage.app,base_url=ORIGIN)
    assert read(stranger).status_code==401
    assert not stage.root.exists()
    assert stage.a.post('/api/scoped-notes/read',headers={**HEADERS,'Host':'other.example'},json={}).status_code==403
    assert stage.a.post('/api/scoped-notes/write',headers=HEADERS,
        json={'workspace':'lab','scope':'personal','record_id':'same','text':'No parent field.'}).status_code==422
    assert write(stage.a,'x'*4097).status_code==422
    assert not stage.root.exists()


def test_slow_request_has_bounded_wait(stage,monkeypatch):
    import httpx
    import core.scoped_notes as module
    monkeypatch.setattr(module,'_BODY_TIMEOUT',0.01)
    async def slow_body():
        yield b'{'
        await asyncio.sleep(1)
        yield b'}'
    async def run_request():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=stage.app),base_url=ORIGIN,
                                     cookies=dict(stage.a.cookies)) as client:
            result=await client.post('/api/scoped-notes/read',headers={**HEADERS,'Content-Type':'application/json'},content=slow_body())
        return result
    result=asyncio.run(run_request())
    assert result.status_code==408
    assert not stage.root.exists()
