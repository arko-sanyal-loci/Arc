"""Synthetic OIDC adapter and owned temporary control metadata; no real logins."""
from collections import UserDict
from pathlib import Path
import tempfile
import unittest
from fastapi.responses import RedirectResponse
from fastapi.testclient import TestClient
from core.arcnet_control import ControlPlane,Identity
from core.arcnet_web import create_arcnet_app,COOKIE,GOOGLE_ISSUER


class GoogleFixture:
    def __init__(self):self.subject='synthetic-admin';self.issuer=GOOGLE_ISSUER;self.redirect=None
    async def authorize_redirect(self,request,redirect_uri,nonce):
        request.session['fixture_state']='owned-state'
        self.redirect=redirect_uri
        assert nonce
        return RedirectResponse('https://accounts.google.com/owned-test-only')
    async def authorize_access_token(self,request):
        if request.session.pop('fixture_state',None)!='owned-state':raise ValueError('fixture state missing')
        return {'userinfo':UserDict(iss=self.issuer,sub=self.subject,email='not-an-authority@example.test',email_verified=True),
                'access_token':'synthetic-provider-token-never-a-cookie'}


class ArcNetWebTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.cp=ControlPlane(Path(self.tmp.name)/'control',state_key=b's'*32,vault_key=b'v'*32)
        self.addCleanup(self.cp.close)
        self.admin=Identity(GOOGLE_ISSUER,'synthetic-admin')
        self.director=Identity(GOOGLE_ISSUER,'synthetic-director')
        self.cp.provision_identity(self.admin,'arko','administrator')
        self.cp.provision_identity(self.director,'arc','arc_director')
        self.google=GoogleFixture()
        self.app=create_arcnet_app(self.cp,origin='https://billo.tech',google_client=self.google)
        self.client=TestClient(self.app,base_url='https://billo.tech',follow_redirects=False)
        self.addCleanup(self.client.close)

    def login(self,subject='synthetic-admin'):
        self.google.subject=subject
        self.assertEqual(self.client.get('/arcnet/auth/google/login').status_code,307)
        r=self.client.get('/arcnet/auth/google/callback?code=fixture&state=fixture')
        return r

    def headers(self):
        r=self.client.get('/arcnet/api/session');self.assertEqual(r.status_code,200)
        return {'Origin':'https://billo.tech','X-ArcNet-CSRF':r.json()['csrf']}

    def test_unconfigured_login_and_all_shared_legacy_routes_stay_closed(self):
        app=create_arcnet_app(self.cp,origin='https://billo.tech')
        with TestClient(app,base_url='https://billo.tech') as c:
            self.assertIn('not configured',c.get('/arcnet/').text)
            self.assertEqual(c.get('/arcnet/auth/google/login').status_code,503)
            self.assertEqual(c.get('/arcnet/api/state').status_code,401)
            for path in ('/api/chat','/mcp','/arcnet/api/vault','/arcnet/api/private-memory'):
                self.assertEqual(c.get(path).status_code,404)

    def test_oidc_mapping_rotation_secure_cookie_and_exact_arcnet_callback(self):
        before=self.client.get('/arcnet/auth/google/login')
        old=self.client.cookies.get(COOKIE)
        r=self.client.get('/arcnet/auth/google/callback?code=fixture&state=fixture')
        self.assertEqual(r.status_code,303)
        self.assertEqual(r.headers['location'],'/arcnet/')
        self.assertNotEqual(self.client.cookies.get(COOKIE),old)
        cookie=r.headers['set-cookie'].lower()
        for flag in ('secure','httponly','samesite=lax','path=/'):self.assertIn(flag,cookie)
        self.assertNotIn('synthetic-provider-token',cookie)
        self.assertEqual(self.google.redirect,'https://billo.tech/arcnet/auth/google/callback')
        self.assertEqual(self.client.get('/arcnet/api/session').json()['role'],'administrator')
        self.assertIn("default-src 'none'",before.headers['content-security-policy'])
        self.assertEqual(self.client.get('/arcnet/').status_code,200)

    def test_matching_email_unbound_subject_and_wrong_issuer_never_grant_admin(self):
        self.assertEqual(self.login('unprovisioned').status_code,401)
        self.assertEqual(self.client.get('/arcnet/api/state').status_code,401)
        self.google.issuer='https://untrusted.example.test'
        self.assertEqual(self.login().status_code,401)

    def test_callback_without_current_login_transaction_is_refused(self):
        self.assertEqual(self.client.get('/arcnet/auth/google/callback').status_code,401)
        self.login()
        self.assertEqual(self.client.get('/arcnet/auth/google/callback').status_code,401)

    def test_current_role_revocation_applies_to_existing_session(self):
        self.login();self.assertEqual(self.client.get('/arcnet/api/state').status_code,200)
        self.cp.provision_identity(self.admin,'arko','administrator',active=False)
        self.assertEqual(self.client.get('/arcnet/api/state').status_code,403)

    def test_csrf_origin_bounded_json_and_duplicate_fields(self):
        self.login();body={'label':'Owned fixture','operations':['probe']}
        self.assertEqual(self.client.post('/arcnet/api/enrollments',json=body).status_code,403)
        headers=self.headers()
        self.assertEqual(self.client.post('/arcnet/api/enrollments',json=body,headers=dict(headers,Origin='https://other.example.test')).status_code,403)
        duplicate='{"label":"one","label":"two","operations":["probe"]}'
        self.assertEqual(self.client.post('/arcnet/api/enrollments',content=duplicate,headers={**headers,'Content-Type':'application/json'}).status_code,400)
        self.assertEqual(self.client.post('/arcnet/api/enrollments',content='x'*8193,headers={**headers,'Content-Type':'application/json'}).status_code,413)
        self.assertEqual(self.client.post('/arcnet/api/enrollments',content='{}',headers=headers).status_code,415)
        self.assertEqual(self.cp.db.execute('SELECT count(*) FROM enrollment').fetchone()[0],0)

    def test_enrollment_approval_and_device_events_use_separate_credentials(self):
        self.login();headers=self.headers()
        invite=self.client.post('/arcnet/api/enrollments',json={'label':'Owned fixture','operations':['probe']},headers=headers)
        self.assertEqual(invite.status_code,200);self.assertEqual(invite.headers['cache-control'],'no-store')
        token=invite.json()['enrollment_token']
        self.assertEqual(self.client.post('/arcnet/api/agents/register',json={'enrollment_token':token},headers={'Origin':'https://billo.tech'}).status_code,403)
        node=self.client.post('/arcnet/api/agents/register',json={'enrollment_token':token}).json()
        event={'event_id':'first','sequence':1,'kind':'poll','payload':{}}
        self.assertEqual(self.client.post('/arcnet/api/agents/events',json=event).status_code,401)
        auth={'Authorization':'Bearer '+node['device_token']}
        self.assertEqual(self.client.post('/arcnet/api/agents/events',json=event,headers=auth).status_code,403)
        self.assertEqual(self.client.post('/arcnet/api/nodes/'+node['node_id']+'/approve',json={},headers=headers).status_code,200)
        self.assertEqual(self.client.post('/arcnet/api/agents/events',json=event,headers=auth).status_code,200)
        state=self.client.get('/arcnet/api/state').json()
        self.assertNotIn(token,str(state));self.assertNotIn(node['device_token'],str(state));self.assertNotIn('token_hash',str(state))

    def test_human_job_retry_is_idempotent_and_conflicting_reuse_refused(self):
        self.login();headers=self.headers();invite=self.cp.enroll_token(self.admin,'Owned',('probe','inventory'))
        node=self.cp.register(invite['enrollment_token']);self.cp.approve_node(self.admin,node['node_id'])
        data={'node_id':node['node_id'],'operation':'probe','payload':{},'request_id':'owned-request'}
        first=self.client.post('/arcnet/api/jobs',json=data,headers=headers)
        again=self.client.post('/arcnet/api/jobs',json=data,headers=headers)
        self.assertEqual(first.status_code,200);self.assertEqual(first.json(),again.json())
        self.assertEqual(self.cp.db.execute('SELECT count(*) FROM jobs').fetchone()[0],1)
        self.assertEqual(self.client.post('/arcnet/api/jobs',json=dict(data,operation='inventory'),headers=headers).status_code,400)
        self.assertEqual(self.client.post('/arcnet/api/jobs',json={k:v for k,v in data.items() if k!='request_id'},headers=headers).status_code,400)

    def test_director_cannot_approve_nodes_or_self_upgrade(self):
        self.login('synthetic-director');headers=self.headers()
        self.assertEqual(self.client.post('/arcnet/api/enrollments',json={'label':'own','operations':['probe']},headers=headers).status_code,403)
        self.assertEqual(self.client.get('/arcnet/api/state').status_code,200)
        self.assertFalse(self.client.get('/arcnet/api/state').json()['remote_execution_enabled'])

    def test_topology_requires_current_fleet_role_and_keeps_missing_metrics_unknown(self):
        self.assertEqual(self.client.get('/arcnet/api/topology').status_code,401)
        self.login();r=self.client.get('/arcnet/api/topology')
        self.assertEqual(r.status_code,200);data=r.json()
        self.assertEqual(len(data['projection']['domains']),5)
        self.assertTrue(all(not domain['nodes'] for domain in data['projection']['domains']))
        self.assertFalse(data['personal_memory_access'])
        self.assertEqual(self.client.get('/arcnet/privacy').status_code,200)

    def test_csp_assets_and_host_boundary(self):
        r=self.client.get('/arcnet/assets/app.js');self.assertEqual(r.status_code,200)
        self.assertIn('nosniff',r.headers['x-content-type-options']);self.assertIn('camera=()',r.headers['permissions-policy'])
        self.assertEqual(self.client.get('/arcnet/assets/unknown').status_code,404)
        self.assertEqual(self.client.get('/arcnet/',headers={'Host':'other.example.test'}).status_code,400)
        self.assertEqual(self.client.get('/healthz',headers={'Host':'localhost'}).status_code,200)
