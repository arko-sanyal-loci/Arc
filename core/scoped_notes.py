"""Opt-in account notes over the canonical LOCI store; no legacy profile access.

Trusted server configuration supplies current membership/consent policy. Google
sessions are validated by the existing login foundation; no owner/email/role is
accepted from request data. This is not a policy service, backup API, semantic
search, model route or production deployment. The service OS UID remains trusted.
"""
import json
import asyncio
import math
import re
from urllib.parse import urlsplit

from starlette.requests import Request, ClientDisconnect
from starlette.responses import JSONResponse

from loci_engine.tenant_access import TenantAccess, VerifiedSession, AccessDenied
from loci_engine.tenant_storage import IsolationError

PATHS = frozenset({'/api/scoped-notes/write', '/api/scoped-notes/read'})
_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', re.ASCII)
_BODY_TIMEOUT = 5.0
_REV = re.compile(r'[0-9a-f]{32}', re.ASCII)


def _unique(pairs):
    row = {}
    for key, value in pairs:
        if key in row:
            raise ValueError('duplicate field')
        row[key] = value
    return row


def _invalid_constant(_):
    raise ValueError('nonfinite JSON')


class ScopedNotesAPI:
    """Server-created adapter for explicit notes only; disabled by default.

    `policy` must return authoritative current AccessPolicy/Grant objects for
    each operation, including explicit personal consent. It is not request data.
    Fresh admission cannot atomically cancel an operation against an external
    policy service; previously admitted operations may finish during revocation.
    No plaintext response cache, queue, caller-selected path, owner or model.
    """
    def __init__(self, root, sessions, *, policy, origin, issuer):
        if not callable(policy) or not callable(sessions.clock):
            raise TypeError('trusted current policy and session clock required')
        if not hasattr(TenantAccess, 'get_record'):
            raise RuntimeError('current LOCI revision-read support required')
        self.sessions, self.origin, self.issuer = sessions, origin, issuer
        self.host = urlsplit(origin).netloc
        self.access = TenantAccess(root, verify=self._verify, policy=policy, clock=sessions.clock)

    def _row(self, credential):
        if type(credential) is not str or not 1 <= len(credential) <= 128:
            raise AccessDenied('verified session required')
        row = self.sessions.get(credential)
        if type(row) is not dict or type(row.get('data')) is not dict:
            raise AccessDenied('verified session required')
        data = row['data']
        if (data.get('issuer') != self.issuer or type(data.get('subject')) is not str
                or not data['subject'] or type(data.get('principal')) is not str
                or not data['principal'] or type(row.get('expires')) not in (int, float)
                or not math.isfinite(row['expires'])):
            raise AccessDenied('verified session required')
        return row

    def _verify(self, credential):
        row = self._row(credential)
        return VerifiedSession(row['data']['issuer'], row['data']['subject'], row['expires'])

    def _identity(self, credential, workspace, scope, operation):
        identity = self.access.authorized_identity(credential, workspace, scope, operation)
        if self._row(credential)['data']['principal'] != identity.principal:
            raise AccessDenied('principal mapping changed; sign in again')
        return identity

    @staticmethod
    async def _reply(scope, receive, send, status, body):
        await JSONResponse(body, status_code=status,
                           headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})(scope, receive, send)

    async def __call__(self, scope, receive, send):
        if scope.get('type') != 'http' or scope.get('path') not in PATHS:
            raise RuntimeError('scoped notes require exact HTTP dispatch')
        request = Request(scope, receive)
        status, response = 503, {'error': 'Scoped notes unavailable'}
        try:
            if request.method != 'POST':
                return await self._reply(scope, receive, send, 405, {'error': 'POST required'})
            if (request.url.scheme != 'https' or request.headers.getlist('host') != [self.host]
                    or request.headers.getlist('origin') != [self.origin]):
                return await self._reply(scope, receive, send, 403, {'error': 'Exact secure origin required'})
            types = request.headers.getlist('content-type')
            if len(types) != 1 or types[0].partition(';')[0].strip().lower() != 'application/json':
                return await self._reply(scope, receive, send, 415, {'error': 'JSON required'})
            credential = scope.get('arc_session_id')
            self._row(credential)  # Authenticate before reading even bounded body data.
            async def payload():
                raw = bytearray()
                async for chunk in request.stream():
                    if len(raw) + len(chunk) > 8192:
                        raise OverflowError('request too large')
                    raw.extend(chunk)
                return raw
            try:
                raw = await asyncio.wait_for(payload(), timeout=_BODY_TIMEOUT)
            except OverflowError:
                return await self._reply(scope, receive, send, 413, {'error': 'Request too large'})
            except asyncio.TimeoutError:
                return await self._reply(scope, receive, send, 408, {'error': 'Request timed out'})
            body = json.loads(bytes(raw).decode('utf-8'), object_pairs_hook=_unique,
                              parse_constant=_invalid_constant)
            writing = scope['path'] == '/api/scoped-notes/write'
            fields = {'workspace', 'scope', 'record_id'} | ({'text', 'expected_parent'} if writing else set())
            if (request.url.query or type(body) is not dict or set(body) != fields
                    or type(body['record_id']) is not str or not _ID.fullmatch(body['record_id'])):
                raise ValueError('exact note fields required')
            workspace, memory_scope = body['workspace'], body['scope']
            identity = self._identity(credential, workspace, memory_scope, 'put' if writing else 'get')
            # The browser cannot overwrite imported claims, policy records or core identity.
            record_id = 'note:' + body['record_id']
            if writing:
                parent, text = body['expected_parent'], body['text']
                if (type(text) is not str or not 1 <= len(text.encode('utf-8')) <= 4096
                        or (parent is not None and (type(parent) is not str or not _REV.fullmatch(parent)))):
                    raise ValueError('bounded text and explicit parent required')
                revision = self.access.put(credential, workspace, memory_scope, record_id, text,
                                           expected_identity=identity, expected_parent=parent)
                status, response = 200, {'record_id': body['record_id'], 'revision_id': revision, 'stored': True}
            else:
                record = self.access.get_record(credential, workspace, memory_scope, record_id,
                                                expected_identity=identity)
                if self._identity(credential, workspace, memory_scope, 'get') != identity:
                    raise AccessDenied('identity changed')
                if record is None:
                    status, response = 404, {'error': 'Note not found'}
                else:
                    if len(record['value'].encode('utf-8')) > 4096:
                        raise IsolationError('unsupported note size')
                    status, response = 200, {'record_id': body['record_id'], 'text': record['value'],
                        'citation': {k: record[k] for k in ('revision_id', 'parent_id', 'content_sha256', 'recorded_at')}}
        except AccessDenied:
            status, response = 403, {'error': 'Current account permission required'}
        except IsolationError:
            status, response = 409, {'error': 'Storage state or revision conflict'}
        except (ValueError, TypeError, UnicodeError):
            status, response = 422, {'error': 'Invalid note request'}
        except ClientDisconnect:
            return
        except Exception:
            # Write completion may be unknown; callers must reconcile by revision,
            # never automatically replay after an unavailable response.
            status, response = 503, {'error': 'Scoped notes unavailable; reconcile before retry'}
        await self._reply(scope, receive, send, status, response)
