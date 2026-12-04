import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi.responses import RedirectResponse
from core.oidc_login import install_google_login, Sessions, COOKIE, ISSUER

ENV={'ARC_AUTH_MODE':'google','ARC_PUBLIC_ORIGIN':'https://arc.example','GOOGLE_CLIENT_ID':'fixture','GOOGLE_CLIENT_SECRET':'fixture-secret','ARC_OIDC_SUBJECTS':'{"opaque-sub":"user1"}'}
class Provider:
    failure=None
    subject='opaque-sub'
    async def authorize_redirect(self,request,uri,**kwargs):
        assert kwargs['nonce'];assert uri=='https://arc.example/auth/callback'
        request.session['state']='expected';return RedirectResponse('https://accounts.google.com/fixture')
    async def authorize_access_token(self,request):
        assert request.session.pop('state',None)=='expected'
        if self.failure:raise ValueError(self.failure)
        return {'userinfo':{'iss':ISSUER,'sub':self.subject}}

def setup():
    app=FastAPI();provider=Provider();sessions=Sessions()
    install_google_login(app,ENV,client=provider,sessions=sessions)
    return TestClient(app,base_url='https://arc.example',follow_redirects=False),provider,sessions

def test_login_rotation_logout_and_gate():
    c,p,s=setup()
    assert c.get('/api/chat').status_code==401
    r=c.get('/auth/login');old=c.cookies.get(COOKIE)
    assert 'Secure' in r.headers['set-cookie'] and 'HttpOnly' in r.headers['set-cookie']
    assert c.get('/auth/callback').status_code==303
    assert old not in s.rows and c.cookies.get(COOKIE)!=old
    assert c.get('/auth/session').json()['principal']=='user1'
    assert c.post('/api/chat').status_code==503
    assert c.post('/auth/logout').status_code==403
    assert c.post('/auth/logout',headers={'Origin':'https://arc.example'}).status_code==200
    assert c.get('/auth/session').status_code==401

@pytest.mark.parametrize('failure',['invalid state','invalid nonce','invalid signature'])
def test_provider_validation_failure_denies(failure):
    c,p,s=setup();c.get('/auth/login');p.failure=failure
    assert c.get('/auth/callback').status_code==401
    assert not s.rows

def test_missing_state_replay_and_unmapped_subject():
    c,p,s=setup();assert c.get('/auth/callback').status_code==401
    c.get('/auth/login');p.subject='different-sub'
    assert c.get('/auth/callback').status_code==401
    p.subject='opaque-sub';c.get('/auth/login');assert c.get('/auth/callback').status_code==303
    assert c.get('/auth/callback').status_code==401

def test_expiry_and_incomplete_configuration():
    now=[0];s=Sessions(clock=lambda:now[0]);key=s.create();now[0]=601;assert s.get(key) is None
    with pytest.raises(ValueError):install_google_login(FastAPI(),{'ARC_AUTH_MODE':'google'})
    assert install_google_login(FastAPI(),{}) is None

def test_websocket_denied_before_and_after_login():
    from starlette.websockets import WebSocketDisconnect
    c,p,s=setup()
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect('/ws/chat'):pass
    c.get('/auth/login');c.get('/auth/callback')
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect('/ws/chat'):pass


def test_protected_landing_does_not_render_shared_profile():
    c,p,s=setup()
    page=c.get('/')
    assert 'Sign in with Google' in page.text
    assert 'Arko' not in page.text and 'user1' not in page.text
    assert page.headers['cache-control']=='no-store'
    c.get('/auth/login');c.get('/auth/callback')
    page=c.get('/')
    assert 'You are signed in.' in page.text and 'Sign out' in page.text
    assert 'unavailable' in page.text and 'Arko' not in page.text
