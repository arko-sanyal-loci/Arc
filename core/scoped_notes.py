"""Opt-in notes and exact fact context over canonical storage; no legacy access.

Trusted server configuration supplies current membership/consent policy. Google
sessions are validated by the existing login foundation; no owner/email/role is
accepted from request data. This is not a policy service, backup API, semantic
search, model route or production deployment. The service OS UID remains trusted.
"""
import json
from dataclasses import dataclass
import asyncio
import math
import re
from urllib.parse import urlsplit

from starlette.requests import Request, ClientDisconnect
from starlette.responses import JSONResponse

from loci_engine.tenant_access import TenantAccess, VerifiedSession, AccessPolicy, AccessDenied
from loci_engine.tenant_storage import IsolationError

PATHS = frozenset({'/api/scoped-notes/write', '/api/scoped-notes/read'})
FACT_CONTEXT_PATH = '/api/scoped-facts/context'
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


@dataclass(frozen=True)
class FactContextConfig:
    """Trusted local tokenizer configuration; never HTTP/model/profile input.

    Validated by ScopedFactRecall when the optional endpoint is installed. Counts
    only the exact returned evidence bundle, not a future whole model request.
    """
    count_tokens: object
    tokenizer_ref: str
    max_tokens: int
    max_notes: int = 16


class ScopedNotesAPI:
    """Server-created notes/optional fact adapter; disabled by default.

    `policy` must return authoritative current AccessPolicy/Grant objects for
    each operation, including explicit personal consent. It is not request data.
    Fresh admission cannot atomically cancel an operation against an external
    policy service; previously admitted operations may finish during revocation.
    No plaintext response cache, queue, caller-selected path, owner or model.
    """
    def __init__(self, root, sessions, *, policy, origin, issuer, fact_context=None):
        if not callable(policy) or not callable(sessions.clock):
            raise TypeError('trusted current policy and session clock required')
        if not hasattr(TenantAccess, 'get_record'):
            raise RuntimeError('current LOCI revision-read support required')
        self.sessions, self.origin, self.issuer = sessions, origin, issuer
        self.host = urlsplit(origin).netloc
        self.access = TenantAccess(root, verify=self._verify, policy=policy, clock=sessions.clock)
        self.fact_recall = None
        self.paths = PATHS
        if fact_context is not None:
            if type(fact_context) is not FactContextConfig:
                raise TypeError('trusted FactContextConfig required')
            from loci_engine.scoped_fact_recall import ScopedFactRecall
            self.fact_recall = ScopedFactRecall(
                self.access, count_tokens=fact_context.count_tokens,
                tokenizer_ref=fact_context.tokenizer_ref, max_tokens=fact_context.max_tokens,
                max_notes=fact_context.max_notes, existing_only=True)
            self.paths = PATHS | {FACT_CONTEXT_PATH}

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

    def _binding(self, credential):
        data = self._row(credential)['data']
        return data['issuer'], data['subject'], data['principal']

    def _assert_binding(self, credential, binding):
        if self._binding(credential) != binding:
            raise AccessDenied('request session binding changed')

    def _request_access(self, credential, binding, identity):
        # Preserve both the human session and initial storage identity across
        # every later callback. Checking only the final identity misses ABA.
        def verify(token):
            self._assert_binding(token, binding)
            session = self._verify(token)
            if (session.issuer, session.subject) != binding[:2]:
                raise AccessDenied('request subject changed')
            self._assert_binding(token, binding)
            return session

        def policy(issuer, subject, workspace):
            if (issuer, subject) != binding[:2] or workspace != identity.workspace:
                raise AccessDenied('request scope changed')
            value = self.access.policy(issuer, subject, workspace)
            self._assert_binding(credential, binding)
            if type(value) is not AccessPolicy or value.principal != identity.principal:
                raise AccessDenied('request principal mapping changed')
            return value

        return TenantAccess(self.access.root, verify=verify, policy=policy,
                            clock=self.access.clock)

    @staticmethod
    async def _reply(scope, receive, send, status, body):
        await JSONResponse(body, status_code=status,
                           headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})(scope, receive, send)

    async def __call__(self, scope, receive, send):
        if scope.get('type') != 'http' or scope.get('path') not in self.paths:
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
            binding = self._binding(credential)  # Freeze before the awaited body read.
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
            context = scope['path'] == FACT_CONTEXT_PATH
            writing = scope['path'] == '/api/scoped-notes/write'
            fields = ({'workspace', 'scope', 'entity_id', 'attributes'} if context else
                      {'workspace', 'scope', 'record_id'} | ({'text', 'expected_parent'} if writing else set()))
            if request.url.query or type(body) is not dict or set(body) != fields:
                raise ValueError('exact scoped request fields required')
            if not context and (type(body['record_id']) is not str or not _ID.fullmatch(body['record_id'])):
                raise ValueError('bounded note identifier required')
            workspace, memory_scope = body['workspace'], body['scope']
            self._assert_binding(credential, binding)
            identity = self._identity(credential, workspace, memory_scope, 'put' if writing else 'get')
            self._assert_binding(credential, binding)
            access = self._request_access(credential, binding, identity)
            if context:
                from loci_engine.scoped_fact_recall import ScopedFactRecall
                configured = self.fact_recall
                reader = ScopedFactRecall(access, count_tokens=configured.count_tokens,
                    tokenizer_ref=configured.tokenizer_ref, max_tokens=configured.max_tokens,
                    max_notes=configured.max_notes, existing_only=True)
                result = reader.read(credential, workspace, memory_scope,
                                     body['entity_id'], body['attributes'])
                if access.authorized_identity(credential, workspace, memory_scope, 'get') != identity:
                    raise AccessDenied('identity changed')
                status, response = 200, {**result, 'context_is_untrusted_data': True}
            else:
                # Notes cannot overwrite imported facts, policy or core identity.
                record_id = 'note:' + body['record_id']
                if writing:
                    parent, text = body['expected_parent'], body['text']
                    if (type(text) is not str or not 1 <= len(text.encode('utf-8')) <= 4096
                            or (parent is not None and (type(parent) is not str or not _REV.fullmatch(parent)))):
                        raise ValueError('bounded text and explicit parent required')
                    revision = access.put(credential, workspace, memory_scope, record_id, text,
                                               expected_identity=identity, expected_parent=parent)
                    status, response = 200, {'record_id': body['record_id'], 'revision_id': revision, 'stored': True}
                else:
                    record = access.get_record(credential, workspace, memory_scope, record_id,
                                                    expected_identity=identity, existing_only=True)
                    if access.authorized_identity(credential, workspace, memory_scope, 'get') != identity:
                        raise AccessDenied('identity changed')
                    if record is None:
                        status, response = 404, {'error': 'Note not found'}
                    else:
                        if len(record['value'].encode('utf-8')) > 4096:
                            raise IsolationError('unsupported note size')
                        status, response = 200, {'record_id': body['record_id'], 'text': record['value'],
                            'citation': {k: record[k] for k in ('revision_id', 'parent_id', 'content_sha256', 'recorded_at')}}
            self._assert_binding(credential, binding)
        except AccessDenied:
            status, response = 403, {'error': 'Current account permission required'}
        except IsolationError:
            status, response = 409, {'error': 'Storage state or revision conflict'}
        except (ValueError, TypeError, UnicodeError):
            status, response = 422, {'error': 'Invalid fact context request' if scope['path'] == FACT_CONTEXT_PATH else 'Invalid note request'}
        except ClientDisconnect:
            return
        except Exception:
            # Write completion may be unknown; callers must reconcile by revision,
            # never automatically replay after an unavailable response.
            status, response = 503, {'error': 'Scoped fact context unavailable' if scope['path'] == FACT_CONTEXT_PATH else 'Scoped notes unavailable; reconcile before retry'}
        await self._reply(scope, receive, send, status, response)
