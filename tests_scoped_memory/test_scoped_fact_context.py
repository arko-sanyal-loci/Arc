"""Synthetic authenticated HTTP reads of operator-seeded canonical fact streams only."""
from dataclasses import replace
import hashlib
import json

import pytest
from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from core.oidc_login import install_google_login, Sessions, ISSUER
from core.scoped_notes import FactContextConfig
from loci_engine.tenant_access import AccessPolicy, Grant
from loci_engine.tenant_storage import Identity, TenantStore
from loci_engine.scoped_fact_recall import fact_record_id, fact_value

ORIGIN = 'https://arc.example'
ENDPOINT = '/api/scoped-facts/context'
HEADERS = {'Origin': ORIGIN}
ENV = {'ARC_AUTH_MODE': 'google', 'ARC_PUBLIC_ORIGIN': ORIGIN,
       'GOOGLE_CLIENT_ID': 'synthetic-fixture', 'GOOGLE_CLIENT_SECRET': 'synthetic-not-live',
       'ARC_OIDC_SUBJECTS': '{"subject-a":"account-a","subject-b":"account-b"}'}
BASE = {'workspace': 'lab', 'scope': 'personal', 'entity_id': 'instrument',
        'attributes': ['offset', 'gain']}


class Provider:
    subject = 'subject-a'

    async def authorize_redirect(self, request, uri, **kwargs):
        assert kwargs['nonce'] and uri == ORIGIN + '/auth/callback'
        request.session['state'] = 'synthetic-state'
        return RedirectResponse('https://accounts.google.com/synthetic')

    async def authorize_access_token(self, request):
        assert request.session.pop('state', None) == 'synthetic-state'
        return {'userinfo': {'iss': ISSUER, 'sub': self.subject}}


class Counter:
    def __init__(self):
        self.action = None
        self.calls = []

    def __call__(self, text):
        self.calls.append(text)
        if self.action:
            self.action()
        return len(text.encode('utf-8'))  # Explicit synthetic counter, not a model tokenizer.


class Authority:
    def __init__(self):
        self.revoked = set()
        self.remap = None
        self.calls = []
        self.after = None

    def __call__(self, issuer, subject, workspace):
        self.calls.append((issuer, subject, workspace))
        principal = self.remap or {'subject-a': 'account-a', 'subject-b': 'account-b'}[subject]
        selected = workspace if workspace in ('lab', 'other') else 'lab'
        result = AccessPolicy(issuer, subject, principal, selected, True, 10000, False,
            tuple(Grant(principal, selected, scope, operation, 10000)
                  for scope in ('work', 'personal') for operation in ('get', 'put'))
            if subject not in self.revoked else ())
        if self.after:
            result = self.after(result)
        return result


@pytest.fixture
def stage(tmp_path):
    class Stage:
        pass

    s = Stage()
    s.root = tmp_path / 'canonical'
    s.now = [100.0]
    s.sessions = Sessions(clock=lambda: s.now[0])
    s.provider, s.counter, s.authority = Provider(), Counter(), Authority()
    s.config = FactContextConfig(s.counter, 'synthetic-utf8-bytes-fixture', 65536)
    s.app = FastAPI()
    install_google_login(s.app, ENV, client=s.provider, sessions=s.sessions,
                         notes_root=s.root, notes_policy=s.authority, fact_context=s.config)
    s.a = TestClient(s.app, base_url=ORIGIN, follow_redirects=False)
    s.b = TestClient(s.app, base_url=ORIGIN, follow_redirects=False)

    def login(client, subject):
        s.provider.subject = subject
        assert client.get('/auth/login').status_code == 307
        assert client.get('/auth/callback').status_code == 303

    def seed(attribute, text=None, *, principal='account-a', workspace='lab',
             scope='personal', state='asserted', parent=None, raw=None):
        store = TenantStore(s.root, Identity(principal, workspace, scope))
        rid = fact_record_id('instrument', attribute)
        value = raw if raw is not None else fact_value('instrument', attribute, state=state, text=text)
        revision = store.put(rid, value, personal_consent=scope == 'personal', expected_parent=parent)
        return store.get_record(rid, personal_consent=scope == 'personal') | {'revision_id': revision}

    s.seed, s.login = seed, login
    login(s.a, 'subject-a')
    login(s.b, 'subject-b')
    return s


def request(client, **changes):
    return client.post(ENDPOINT, headers=HEADERS, json=BASE | changes)


def empty_context(response):
    assert response.status_code == 200
    body = response.json()
    assert body['complete'] is False and body['context_text'] == '' and body['citations'] == []
    return body


def test_multiattribute_current_citations_exact_rendered_count_and_correction(stage):
    offset = stage.seed('offset', 'Synthetic offset 3 mV')
    gain = stage.seed('gain', 'Synthetic gain 1.2')
    response = request(stage.a)
    assert response.status_code == 200
    result = response.json()
    assert result['complete'] is True and result['context_is_untrusted_data'] is True
    assert result['truth_attested'] is False
    assert result['context_tokens'] == len(result['context_text'].encode('utf-8'))
    assert stage.counter.calls == [result['context_text']]
    assert json.loads(result['context_text'])['facts'][0]['text'] == 'Synthetic offset 3 mV'
    assert result['citations'] == [{k: row[k] for k in ('record_id', 'revision_id', 'content_sha256')}
                                   for row in (offset, gain)]
    assert response.headers['cache-control'] == 'no-store'
    corrected = stage.seed('gain', 'Synthetic gain corrected 1.4', parent=gain['revision_id'])
    next_result = request(stage.a).json()
    assert 'corrected 1.4' in next_result['context_text']
    assert next_result['citations'][1]['revision_id'] == corrected['revision_id']
    assert next_result['citations'][1]['content_sha256'] == hashlib.sha256(corrected['value'].encode()).hexdigest()


def test_two_accounts_workspace_and_work_personal_are_separate(stage):
    for attribute in BASE['attributes']:
        stage.seed(attribute, 'A personal ' + attribute)
    before={str(p.relative_to(stage.root)) for p in stage.root.rglob('*')}
    response=request(stage.b)
    assert response.status_code==409 and 'context_text' not in response.json()
    assert before=={str(p.relative_to(stage.root)) for p in stage.root.rglob('*')}
    for attribute in BASE['attributes']:
        stage.seed(attribute, 'B personal ' + attribute, principal='account-b')
        stage.seed(attribute, 'A work ' + attribute, scope='work')
        stage.seed(attribute, 'A other workspace ' + attribute, workspace='other')
    assert 'A personal' in request(stage.a).json()['context_text']
    assert 'B personal' in request(stage.b).json()['context_text']
    assert 'A work' in request(stage.a, scope='work').json()['context_text']
    assert 'A other workspace' in request(stage.a, workspace='other').json()['context_text']
    assert request(stage.a, workspace='not-authorized').status_code == 403


@pytest.mark.parametrize('state', ['missing', 'conflicted', 'withdrawn', 'malformed'])
def test_unavailable_current_fact_never_returns_partial_or_old_text(stage, state):
    stage.seed('offset', 'Available offset must not leak in partial bundle')
    if state != 'missing':
        prior = stage.seed('gain', 'Old gain must not be fallback')
        if state == 'malformed':
            stage.seed('gain', parent=prior['revision_id'], raw='{"invalid":"current fact"}')
        else:
            stage.seed('gain', parent=prior['revision_id'], state=state)
    response = request(stage.a)
    if state == 'malformed':
        assert response.status_code == 403
        assert 'context_text' not in response.json() and 'citations' not in response.json()
    else:
        body = empty_context(response)
        assert body['unavailable_attributes'] == ['gain']
    assert b'Old gain' not in response.content and b'Available offset' not in response.content


def test_overbudget_is_empty_without_dropping_whole_requested_fact(stage):
    for attribute in BASE['attributes']:
        stage.seed(attribute, 'Synthetic nonempty ' + attribute)
    app = FastAPI()
    install_google_login(app, ENV, client=stage.provider, sessions=stage.sessions,
                         notes_root=stage.root, notes_policy=stage.authority,
                         fact_context=replace(stage.config, max_tokens=1))
    client = TestClient(app, base_url=ORIGIN, follow_redirects=False)
    stage.login(client, 'subject-a')
    body = empty_context(request(client))
    assert body['allocation_exceeded'] is True and body['context_tokens'] == 0


def test_revoked_grant_logout_and_expiry_deny_without_erasing_facts(stage):
    for attribute in BASE['attributes']:
        stage.seed(attribute, 'Preserved synthetic ' + attribute)
    assert request(stage.a).status_code == 200
    stage.authority.revoked.add('subject-a')
    denied = request(stage.a)
    assert denied.status_code == 403 and 'context_text' not in denied.json()
    stage.authority.revoked.clear()
    assert 'Preserved synthetic' in request(stage.a).json()['context_text']
    assert stage.a.post('/auth/logout', headers=HEADERS).status_code == 200
    assert request(stage.a).status_code == 401
    stage.login(stage.a, 'subject-a')
    stage.now[0] = 4000
    assert request(stage.a).status_code == 401


@pytest.mark.parametrize('action', ['revoke', 'remap', 'correct', 'subject-change'])
def test_tokenizer_time_changes_cannot_return_stale_or_foreign_context(stage, action):
    stage.seed('offset', 'Synthetic own offset')
    gain = stage.seed('gain', 'Synthetic own gain')
    if action == 'revoke':
        stage.counter.action = lambda: stage.authority.revoked.add('subject-a')
    elif action == 'remap':
        stage.counter.action = lambda: setattr(stage.authority, 'remap', 'account-b')
    elif action == 'correct':
        stage.counter.action = lambda: stage.seed('gain', 'Changed during count', parent=gain['revision_id'])
    else:
        def change_subject():
            for row in stage.sessions.rows.values():
                if row['data'].get('subject') == 'subject-a':
                    row['data']['subject'] = 'subject-b'
        stage.counter.action = change_subject
    result = request(stage.a)
    assert result.status_code == 403
    assert 'context_text' not in result.json() and b'Synthetic own' not in result.content


def test_initial_http_identity_is_pinned_through_policy_aba(stage):
    for attribute in BASE['attributes']:
        stage.seed(attribute, 'A authorized ' + attribute)
        stage.seed(attribute, 'B foreign ' + attribute, principal='account-b')
    calls = [0]
    final_lookups = [None]

    def policy_after(result):
        calls[0] += 1
        if calls[0] == 1:
            stage.authority.remap = 'account-b'
        elif final_lookups[0] is not None:
            final_lookups[0] -= 1
            if final_lookups[0] == 0:
                stage.authority.remap = None
        return result

    stage.authority.after = policy_after
    stage.counter.action = lambda: final_lookups.__setitem__(0, 3)  # Two rereads plus helper final admission.
    response = request(stage.a)
    assert response.status_code == 403
    assert b'B foreign' not in response.content and 'context_text' not in response.json()


@pytest.mark.parametrize('extra', ['owner', 'path', 'provider', 'tokenizer', 'max_tokens', 'record_id', 'existing_only'])
def test_http_cannot_supply_owner_paths_or_runtime_configuration(stage, extra):
    response = request(stage.a, **{extra: 'caller-selected'})
    assert response.status_code == 422 and 'context_text' not in response.json()


@pytest.mark.parametrize('change', [
    {'attributes': []}, {'attributes': ['gain', 'gain']}, {'attributes': 'gain'},
    {'attributes': [True]}, {'attributes': ['x' * 257]}, {'attributes': [str(n) for n in range(17)]},
    {'entity_id': None}, {'entity_id': True}, {'entity_id': 'x' * 257},
])
def test_bad_fact_request_fields_are_rejected(stage, change):
    assert request(stage.a, **change).status_code == 422


@pytest.mark.parametrize('raw', [b'{broken', b'[]', b'null', b'\xff',
    b'{"workspace":"lab","scope":"personal","entity_id":"instrument","attributes":["gain"],"attributes":["gain"]}',
    b'{"workspace":"lab","scope":"personal","entity_id":NaN,"attributes":["gain"]}',
])
def test_strict_json_invalid_or_duplicate_fields(stage, raw):
    response = stage.a.post(ENDPOINT, headers=HEADERS | {'Content-Type': 'application/json'}, content=raw)
    assert response.status_code == 422 and 'context_text' not in response.json()


def test_method_origin_query_content_type_and_size(stage):
    assert stage.a.get(ENDPOINT).status_code == 405
    assert stage.a.post(ENDPOINT, json=BASE).status_code == 403
    assert stage.a.post(ENDPOINT, headers={'Origin': 'https://foreign.example'}, json=BASE).status_code == 403
    assert stage.a.post(ENDPOINT, headers=[('Origin', ORIGIN), ('Origin', ORIGIN)], json=BASE).status_code == 403
    assert stage.a.post(ENDPOINT, headers=HEADERS | {'Host': 'foreign.example'}, json=BASE).status_code == 403
    assert stage.a.post(ENDPOINT + '?owner=account-b', headers=HEADERS, json=BASE).status_code == 422
    assert stage.a.post(ENDPOINT, headers=HEADERS, content='{}').status_code == 415
    assert stage.a.post(ENDPOINT, headers=HEADERS | {'Content-Type': 'application/json'},
                        content='x' * 8193).status_code == 413


def test_default_disabled_missing_config_and_legacy_routes_stay_blocked(stage):
    app = FastAPI()
    install_google_login(app, ENV, client=stage.provider, sessions=stage.sessions,
                         notes_root=stage.root, notes_policy=stage.authority)
    client = TestClient(app, base_url=ORIGIN, follow_redirects=False)
    stage.login(client, 'subject-a')
    assert client.get('/auth/session').json()['scoped_facts_configured'] is False
    assert request(client).status_code == 503
    assert stage.a.get('/auth/session').json()['scoped_facts_configured'] is True
    for path in ('/api/chat', '/api/profiles', '/mcp'):
        assert stage.a.post(path, headers=HEADERS, json={}).status_code == 503
    with pytest.raises(WebSocketDisconnect) as stopped:
        with stage.a.websocket_connect('/ws', headers={'Cookie': '; '.join(
                key + '=' + value for key, value in stage.a.cookies.items())}):
            pass
    assert stopped.value.code == 4403
    for arguments in ({'fact_context': stage.config}, {'notes_root': stage.root, 'fact_context': stage.config}):
        with pytest.raises(ValueError):
            install_google_login(FastAPI(), ENV, client=stage.provider, **arguments)
    with pytest.raises(ValueError):
        install_google_login(FastAPI(), {}, fact_context=stage.config)
    with pytest.raises(TypeError):
        install_google_login(FastAPI(), ENV, client=stage.provider, notes_root=stage.root,
                             notes_policy=stage.authority, fact_context=replace(stage.config, count_tokens=None))


def test_notes_endpoint_cannot_write_fact_streams(stage):
    row = stage.seed('gain', 'Operator fact must remain unchanged')
    rid = row['record_id']
    response = stage.a.post('/api/scoped-notes/write', headers=HEADERS,
        json={'workspace': 'lab', 'scope': 'personal', 'record_id': rid,
              'text': 'HTTP fact replacement forbidden', 'expected_parent': row['revision_id']})
    assert response.status_code == 422
    note = stage.a.post('/api/scoped-notes/write', headers=HEADERS,
        json={'workspace': 'lab', 'scope': 'personal', 'record_id': rid.replace(':', '-'),
              'text': 'A distinct harmless note', 'expected_parent': None})
    assert note.status_code == 200
    result = request(stage.a, attributes=['gain']).json()
    assert result['complete'] and 'Operator fact must remain unchanged' in result['context_text']
    assert result['citations'][0]['revision_id'] == row['revision_id']


def test_same_principal_subject_rebind_in_final_outer_policy_cannot_disclose(stage, monkeypatch):
    from loci_engine.scoped_fact_recall import ScopedFactRecall

    for attribute in BASE['attributes']:
        stage.seed(attribute, 'Original subject fact ' + attribute)
    finished = [False]
    rebound = [False]
    original = ScopedFactRecall.read

    def read_then_flag(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        finished[0] = True
        return result

    def policy_after(result):
        if finished[0]:
            for row in stage.sessions.rows.values():
                if row['data'].get('subject') == 'subject-a':
                    row['data']['subject'] = 'subject-b'
                    # Both sessions would map to the original principal under
                    # this trusted synthetic policy; subject pin must still deny.
                    row['data']['principal'] = 'account-a'
            stage.authority.remap = 'account-a'
            rebound[0] = True
        return result

    monkeypatch.setattr(ScopedFactRecall, 'read', read_then_flag)
    stage.authority.after = policy_after
    response = request(stage.a)
    assert finished[0] and rebound[0]
    assert response.status_code == 403
    assert 'context_text' not in response.json() and b'Original subject fact' not in response.content


def test_session_binding_is_frozen_before_awaited_body(stage):
    for attribute in BASE['attributes']:
        stage.seed(attribute, 'Original A body-read fact ' + attribute)
    raw = json.dumps(BASE).encode()
    changed = [False]

    def chunks():
        yield raw[:8]
        for row in stage.sessions.rows.values():
            if row['data'].get('subject') == 'subject-a':
                row['data']['subject'] = 'subject-b'
                row['data']['principal'] = 'account-a'
        stage.authority.remap = 'account-a'
        changed[0] = True
        yield raw[8:]

    response = stage.a.post(ENDPOINT, headers=HEADERS | {'Content-Type': 'application/json'}, content=chunks())
    assert changed[0] and response.status_code == 403
    assert 'context_text' not in response.json() and b'Original A body-read fact' not in response.content


def test_note_write_subject_rebind_in_put_policy_denied_before_storage(stage):
    calls = [0]
    rebound = [False]

    def policy_after(result):
        calls[0] += 1
        if calls[0] == 2:  # Bootstrap admission first, actual put policy second.
            for row in stage.sessions.rows.values():
                if row['data'].get('subject') == 'subject-a':
                    row['data']['subject'] = 'subject-b'
                    row['data']['principal'] = 'account-a'
            stage.authority.remap = 'account-a'
            rebound[0] = True
        return result

    stage.authority.after = policy_after
    response = stage.a.post('/api/scoped-notes/write', headers=HEADERS,
        json={'workspace': 'lab', 'scope': 'personal', 'record_id': 'synthetic-note',
              'text': 'Must not be written after subject change', 'expected_parent': None})
    assert rebound[0] and calls[0] == 2
    assert response.status_code == 403 and 'revision_id' not in response.json()
    assert not stage.root.exists()  # Denial precedes even canonical-store initialization.
