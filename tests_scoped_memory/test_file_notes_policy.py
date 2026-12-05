"""Synthetic fresh-file policy admission; operator attestations are not verified consent proof."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.testclient import TestClient

from core.file_notes_policy import FileNotesPolicy
from core.oidc_login import install_google_login, Sessions, ISSUER
from loci_engine.tenant_access import AccessDenied, TenantAccess, VerifiedSession

ORIGIN = 'https://arc.example'
HEADERS = {'Origin': ORIGIN}
ENV = {'ARC_AUTH_MODE': 'google', 'ARC_PUBLIC_ORIGIN': ORIGIN,
       'GOOGLE_CLIENT_ID': 'synthetic', 'GOOGLE_CLIENT_SECRET': 'synthetic-not-live',
       'ARC_OIDC_SUBJECTS': '{"subject-a":"account-a","subject-b":"account-b"}'}


def membership(subject='subject-a', principal='account-a', workspace='lab'):
    return {'issuer': ISSUER, 'subject': subject, 'principal': principal, 'workspace': workspace,
            'expires_at': 1000, 'revoked': False,
            'grants': [{'scope': scope, 'operation': operation, 'expires_at': 900,
                        'revoked': False, 'evidence_ref': 'operator-attestation:synthetic-only'}
                       for scope in ('work', 'personal') for operation in ('get', 'put')]}


def snapshot():
    return {'format': 'arc.notes-policy.v1', 'revision': 'synthetic-v1', 'expires_at': 1200,
            'memberships': [membership(), membership('subject-b', 'account-b')]}


def write_private(path, value, *, raw=False):
    replacement = path.with_name(path.name + '.replacement')
    replacement.write_text(value if raw else json.dumps(value), encoding='utf-8')
    replacement.chmod(0o600)
    replacement.replace(path)


@pytest.fixture
def policy_file(tmp_path):
    parent = tmp_path / 'private-policy'
    parent.mkdir(mode=0o700)
    path = parent / 'notes.json'
    write_private(path, snapshot())
    return path


def lookup(policy):
    return policy(ISSUER, 'subject-a', 'lab')


def assert_put_denied(policy, root):
    access = TenantAccess(root, verify=lambda _: VerifiedSession(ISSUER, 'subject-a', 1000),
                          policy=policy, clock=lambda: 100)
    with pytest.raises(AccessDenied):
        access.authorized_identity('synthetic-credential', 'lab', 'personal', 'put')


def test_restart_reloads_exact_subject_workspace_and_grant_bindings(policy_file):
    for policy in (FileNotesPolicy(policy_file, clock=lambda: 100),
                   FileNotesPolicy(policy_file, clock=lambda: 100)):
        current = lookup(policy)
        assert current.issuer == ISSUER and current.subject == 'subject-a'
        assert current.principal == 'account-a' and current.workspace == 'lab'
        assert current.member is True and current.revoked is False
        assert {(g.scope, g.operation) for g in current.grants} == {
            ('work', 'get'), ('work', 'put'), ('personal', 'get'), ('personal', 'put')}
        assert all(g.principal == 'account-a' and g.workspace == 'lab' for g in current.grants)
        with pytest.raises(AccessDenied):
            policy(ISSUER, 'unknown-subject', 'lab')
        with pytest.raises(AccessDenied):
            policy(ISSUER, 'subject-a', 'other')
        with pytest.raises(AccessDenied):
            policy('https://untrusted.example', 'subject-a', 'lab')


def test_atomic_replacement_revocation_missing_and_malformed_never_reuses_cached_policy(policy_file):
    policy = FileNotesPolicy(policy_file, clock=lambda: 100)
    assert lookup(policy).principal == 'account-a'
    revoked = snapshot()
    revoked['memberships'][0]['revoked'] = True
    write_private(policy_file, revoked)
    with pytest.raises(AccessDenied):
        lookup(policy)
    write_private(policy_file, snapshot())
    assert lookup(policy).principal == 'account-a'
    policy_file.unlink()
    with pytest.raises(AccessDenied):
        lookup(policy)
    write_private(policy_file, '{broken', raw=True)
    with pytest.raises(AccessDenied):
        lookup(policy)


@pytest.mark.parametrize('field', ['expires_at', 'membership_expiry'])
def test_snapshot_and_membership_expire_at_boundary(policy_file, field):
    value = snapshot()
    if field == 'expires_at':
        value['expires_at'] = 100
    else:
        value['memberships'][0]['expires_at'] = 100
    write_private(policy_file, value)
    with pytest.raises(AccessDenied):
        lookup(FileNotesPolicy(policy_file, clock=lambda: 100))


@pytest.mark.parametrize('revoked', [True, False])
def test_personal_put_requires_fresh_nonrevoked_unexpired_exact_grant(policy_file, tmp_path, revoked):
    value = snapshot()
    for grant in value['memberships'][0]['grants']:
        if grant['scope'] == 'personal' and grant['operation'] == 'put':
            grant['revoked'] = revoked
            grant['expires_at'] = 900 if revoked else 100
    write_private(policy_file, value)
    assert_put_denied(FileNotesPolicy(policy_file, clock=lambda: 100), tmp_path / 'unused-store')
    assert not (tmp_path / 'unused-store').exists()


@pytest.mark.parametrize('mutation', [
    lambda v: v.update(unexpected=True),
    lambda v: v.update(format='arc.notes-policy.v0'),
    lambda v: v.update(revision='../bad'),
    lambda v: v.update(expires_at=True),
    lambda v: v['memberships'][1].update(unexpected=True),
    lambda v: v['memberships'][1].update(issuer='https://untrusted.example'),
    lambda v: v['memberships'][1].update(subject='bad\nsubject'),
    lambda v: v['memberships'][1].update(principal='../bad'),
    lambda v: v['memberships'][1].update(workspace='../bad'),
    lambda v: v['memberships'][1].update(revoked=1),
    lambda v: v['memberships'][1]['grants'][0].update(unexpected=True),
    lambda v: v['memberships'][1]['grants'][0].update(scope='global'),
    lambda v: v['memberships'][1]['grants'][0].update(operation='history'),
    lambda v: v['memberships'][1]['grants'][0].pop('evidence_ref'),
    lambda v: v['memberships'][1]['grants'][0].update(evidence_ref=''),
    lambda v: v['memberships'][1]['grants'][0].update(expires_at=False),
    lambda v: v['memberships'][1]['grants'].append(deepcopy(v['memberships'][1]['grants'][0])),
    lambda v: v['memberships'].append(deepcopy(v['memberships'][0])),
])
def test_full_snapshot_invalid_unselected_membership_fails_closed(policy_file, mutation):
    value = snapshot()
    mutation(value)
    write_private(policy_file, value)
    with pytest.raises(AccessDenied):
        lookup(FileNotesPolicy(policy_file, clock=lambda: 100))


def test_cross_workspace_identity_binding_is_consistent(policy_file):
    value = snapshot()
    value['memberships'].append(membership(workspace='other'))
    write_private(policy_file, value)
    assert lookup(FileNotesPolicy(policy_file, clock=lambda: 100)).principal == 'account-a'
    value['memberships'][-1]['principal'] = 'different-principal'
    write_private(policy_file, value)
    with pytest.raises(AccessDenied):
        lookup(FileNotesPolicy(policy_file, clock=lambda: 100))


def test_principal_cannot_bind_two_verified_subjects(policy_file):
    value = snapshot()
    value['memberships'][1]['principal'] = 'account-a'
    write_private(policy_file, value)
    with pytest.raises(AccessDenied):
        lookup(FileNotesPolicy(policy_file, clock=lambda: 100))


@pytest.mark.parametrize('raw', [
    '{"format":"arc.notes-policy.v1","format":"arc.notes-policy.v1"}',
    '{"format":"arc.notes-policy.v1","revision":"synthetic","expires_at":NaN,"memberships":[]}',
    '{"format":"arc.notes-policy.v1","revision":"synthetic","expires_at":Infinity,"memberships":[]}',
    '{"format":"arc.notes-policy.v1","revision":"synthetic","expires_at":1e999,"memberships":[]}',
    '[]', 'null', '{broken',
])
def test_strict_json_has_no_duplicate_or_nonfinite_escape(policy_file, raw):
    write_private(policy_file, raw, raw=True)
    with pytest.raises(AccessDenied):
        lookup(FileNotesPolicy(policy_file, clock=lambda: 100))


def test_duplicate_nested_keys_are_rejected(policy_file):
    raw = json.dumps(snapshot()).replace('"subject": "subject-b"',
                                        '"subject": "subject-b", "subject": "subject-b"')
    write_private(policy_file, raw, raw=True)
    with pytest.raises(AccessDenied):
        lookup(FileNotesPolicy(policy_file, clock=lambda: 100))


@pytest.mark.parametrize('kind', ['file-size', 'memberships', 'grants'])
def test_snapshot_resource_bounds(policy_file, kind):
    value = snapshot()
    if kind == 'file-size':
        write_private(policy_file, ' ' * (256 * 1024 + 1), raw=True)
    elif kind == 'memberships':
        value['memberships'] = [membership(f'subject-{n}', f'principal-{n}') for n in range(257)]
        write_private(policy_file, value)
    else:
        value['memberships'][0]['grants'] = [deepcopy(value['memberships'][0]['grants'][0]) for _ in range(17)]
        write_private(policy_file, value)
    with pytest.raises(AccessDenied):
        lookup(FileNotesPolicy(policy_file, clock=lambda: 100))


@pytest.mark.parametrize('mode', [0o644, 0o640])
def test_policy_file_must_be_private(policy_file, mode):
    policy_file.chmod(mode)
    with pytest.raises(AccessDenied):
        lookup(FileNotesPolicy(policy_file, clock=lambda: 100))


def test_parent_directory_must_be_private(policy_file):
    policy_file.parent.chmod(0o755)
    with pytest.raises(AccessDenied):
        lookup(FileNotesPolicy(policy_file, clock=lambda: 100))


@pytest.mark.parametrize('kind', ['symlink-file', 'symlink-parent', 'hardlink'])
def test_unsafe_file_names_and_links_are_rejected(policy_file, tmp_path, kind):
    target = policy_file
    if kind == 'symlink-file':
        target = policy_file.parent / 'linked.json'
        target.symlink_to(policy_file)
    elif kind == 'symlink-parent':
        linked = tmp_path / 'linked-parent'
        linked.symlink_to(policy_file.parent, target_is_directory=True)
        target = linked / policy_file.name
    elif kind == 'hardlink':
        target = policy_file.parent / 'hard.json'
        os.link(policy_file, target)
    with pytest.raises(AccessDenied):
        lookup(FileNotesPolicy(target, clock=lambda: 100))


def test_fifo_refused_without_blocking(policy_file):
    policy_file.unlink()
    os.mkfifo(policy_file, 0o600)
    script = ('from core.file_notes_policy import FileNotesPolicy; '
              'from loci_engine.tenant_access import AccessDenied\n'
              'try:\n FileNotesPolicy(__import__("sys").argv[1], clock=lambda:100)('
              '"https://accounts.google.com","subject-a","lab")\n'
              'except AccessDenied:\n raise SystemExit(0)\n'
              'raise SystemExit(1)\n')
    result = subprocess.run([sys.executable, '-c', script, str(policy_file)],
                            timeout=3, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_expiry_is_checked_after_json_parse(policy_file, monkeypatch):
    import core.file_notes_policy as module

    now = [100]
    parse = module.json.loads

    def advance_clock(*args, **kwargs):
        result = parse(*args, **kwargs)
        now[0] = 2000
        return result

    monkeypatch.setattr(module.json, 'loads', advance_clock)
    with pytest.raises(AccessDenied):
        lookup(FileNotesPolicy(policy_file, clock=lambda: now[0]))


def test_http_persistent_policy_scopes_two_accounts_and_next_read_revocation(policy_file, tmp_path):
    class Provider:
        subject = 'subject-a'

        async def authorize_redirect(self, request, uri, **kwargs):
            request.session['state'] = 'synthetic-state'
            return RedirectResponse('https://accounts.google.com/synthetic')

        async def authorize_access_token(self, request):
            assert request.session.pop('state', None) == 'synthetic-state'
            return {'userinfo': {'iss': ISSUER, 'sub': self.subject}}

    provider = Provider()
    app = FastAPI()
    install_google_login(app, ENV, client=provider, sessions=Sessions(clock=lambda: 100),
                         notes_root=tmp_path / 'canonical',
                         notes_policy=FileNotesPolicy(policy_file, clock=lambda: 100))
    a = TestClient(app, base_url=ORIGIN, follow_redirects=False)
    b = TestClient(app, base_url=ORIGIN, follow_redirects=False)
    for client, subject in ((a, 'subject-a'), (b, 'subject-b')):
        provider.subject = subject
        assert client.get('/auth/login').status_code == 307
        assert client.get('/auth/callback').status_code == 303
    base = {'workspace': 'lab', 'scope': 'personal', 'record_id': 'same'}
    for client, text in ((a, 'Synthetic A original'), (b, 'Synthetic B original')):
        assert client.post('/api/scoped-notes/write', headers=HEADERS,
                           json={**base, 'text': text, 'expected_parent': None}).status_code == 200
    read_a = lambda: a.post('/api/scoped-notes/read', headers=HEADERS, json=base)
    assert read_a().json()['text'] == 'Synthetic A original'
    assert b.post('/api/scoped-notes/read', headers=HEADERS, json=base).json()['text'] == 'Synthetic B original'
    value = snapshot()
    value['memberships'][0]['revoked'] = True
    write_private(policy_file, value)
    assert read_a().status_code == 403
    assert b.post('/api/scoped-notes/read', headers=HEADERS, json=base).status_code == 200
    write_private(policy_file, snapshot())
    assert read_a().json()['text'] == 'Synthetic A original'


@pytest.mark.parametrize('kind', ['dotdot', 'relative'])
def test_constructor_rejects_misconfigured_path_without_admission(policy_file, kind):
    if kind == 'dotdot':
        target = policy_file.parent / '..' / policy_file.parent.name / policy_file.name
    else:
        target = Path(os.path.relpath(policy_file))
    with pytest.raises(ValueError, match='absolute'):
        FileNotesPolicy(target, clock=lambda: 100)


@pytest.mark.parametrize('now', [True, None, float('nan'), float('inf'), '100'])
def test_invalid_authorization_clock_is_denied(policy_file, now):
    with pytest.raises(AccessDenied):
        lookup(FileNotesPolicy(policy_file, clock=lambda: now))


def test_snapshot_expiry_bounds_downstream_authorization_after_policy_returns(policy_file, tmp_path):
    value = snapshot()
    value['expires_at'] = 150
    write_private(policy_file, value)
    policy = FileNotesPolicy(policy_file, clock=lambda: 100)
    assert lookup(policy).membership_expires_at == 150
    # TenantAccess samples its trusted clock after policy lookup. Snapshot validity
    # must remain represented in the returned policy when admission happens later.
    access = TenantAccess(tmp_path / 'unused-store',
                          verify=lambda _: VerifiedSession(ISSUER, 'subject-a', 1000),
                          policy=policy, clock=lambda: 200)
    with pytest.raises(AccessDenied):
        access.authorized_identity('synthetic', 'lab', 'personal', 'put')
    assert not (tmp_path / 'unused-store').exists()
