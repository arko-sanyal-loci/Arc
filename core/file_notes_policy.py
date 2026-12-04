"""Opt-in, operator-provisioned policy callback for scoped-note staging only.

This reads metadata, not memories. No HTTP grant writer, account discovery,
consent collection, credential verification, cache or default activation exists.
The service UID and deployment ancestors are trusted. A provenance reference is
an operator assertion, not proof of the human's consent. Restoring an older valid
policy may revive grants: rollback detection is outside this adapter.
"""
import json
import math
import os
from pathlib import Path
import stat
import time

from loci_engine.tenant_access import AccessDenied, AccessPolicy, Grant
from loci_engine.tenant_storage import Identity

ISSUER = 'https://accounts.google.com'
MAX_BYTES = 256 * 1024


def _keys(value, keys):
    if type(value) is not dict or set(value) != set(keys):
        raise ValueError('policy schema mismatch')


def _label(value):
    if (type(value) is not str or not 1 <= len(value) <= 512
            or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        raise ValueError('bounded policy label required')
    return value


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError('finite policy time required')
    return value


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def _constant(_):
    raise ValueError('nonfinite JSON constant')


class FileNotesPolicy:
    """Reload a private policy snapshot before every storage admission.

    Trusted provisioning must verify identity and actual scoped consent before
    installing a file, then atomically replace it for updates/revocations. No
    stale fallback is used. Already admitted operations cannot be recalled.
    Constructor performs no I/O and never creates directories or storage.
    """
    def __init__(self, path, *, clock=time.time):
        if not isinstance(path, (str, Path)) or not callable(clock):
            raise TypeError('fixed policy path and trusted clock required')
        self.path = Path(path)
        if not self.path.is_absolute() or '..' in self.path.parts:
            raise ValueError('absolute policy path without traversal required')
        self.clock = clock

    def _read(self):
        parent = self.path.parent
        # Refuse linked ancestors; same-UID/root pathname races are not sandboxed.
        for directory in reversed((parent, *parent.parents)):
            info = directory.lstat()
            if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
                raise ValueError('linked or non-directory policy ancestor')
        directory_fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(directory_fd)
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise ValueError('private service-owned policy directory required')
            fd = os.open(self.path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=directory_fd)
            try:
                before = os.fstat(fd)
                if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.getuid()
                        or before.st_nlink != 1 or stat.S_IMODE(before.st_mode) != 0o600
                        or before.st_size > MAX_BYTES):
                    raise ValueError('bounded private single-link policy file required')
                parts = []
                remaining = MAX_BYTES + 1
                while remaining:
                    part = os.read(fd, min(65536, remaining))
                    if not part:
                        break
                    parts.append(part)
                    remaining -= len(part)
                after = os.fstat(fd)
                if (remaining == 0 or before.st_size != after.st_size
                        or before.st_mtime_ns != after.st_mtime_ns
                        or before.st_ctime_ns != after.st_ctime_ns):
                    raise ValueError('oversized or changing policy snapshot')
                return b''.join(parts).decode('utf-8')
            finally:
                os.close(fd)
        finally:
            os.close(directory_fd)

    def __call__(self, issuer, subject, workspace):
        try:
            if issuer != ISSUER:
                raise ValueError('unsupported issuer')
            _label(subject)
            Identity('policy-check', workspace, 'work')
            data = json.loads(self._read(), object_pairs_hook=_pairs, parse_constant=_constant)
            _keys(data, ('format', 'revision', 'expires_at', 'memberships'))
            if data['format'] != 'arc.notes-policy.v1':
                raise ValueError('unsupported policy format')
            Identity(data['revision'], 'policy', 'work')
            snapshot_expiry = _number(data['expires_at'])
            if type(data['memberships']) is not list or len(data['memberships']) > 256:
                raise ValueError('bounded memberships required')
            subjects, principals, memberships = {}, {}, set()
            selected = None
            for member in data['memberships']:
                _keys(member, ('issuer', 'subject', 'principal', 'workspace',
                               'expires_at', 'revoked', 'grants'))
                if member['issuer'] != ISSUER or type(member['revoked']) is not bool:
                    raise ValueError('invalid membership issuer/revocation')
                pair = (member['issuer'], _label(member['subject']))
                identity = Identity(member['principal'], member['workspace'], 'work')
                key = (*pair, identity.workspace)
                if (key in memberships or subjects.get(pair, identity.principal) != identity.principal
                        or principals.get(identity.principal, pair) != pair):
                    raise ValueError('duplicate or conflicting identity binding')
                memberships.add(key)
                subjects[pair], principals[identity.principal] = identity.principal, pair
                expiry = _number(member['expires_at'])
                if type(member['grants']) is not list or len(member['grants']) > 16:
                    raise ValueError('bounded grants required')
                grants, seen = [], set()
                for grant in member['grants']:
                    _keys(grant, ('scope', 'operation', 'expires_at', 'revoked', 'evidence_ref'))
                    if (type(grant['scope']) is not str or grant['scope'] not in ('work', 'personal')
                            or type(grant['operation']) is not str or grant['operation'] not in ('get', 'put')
                            or type(grant['revoked']) is not bool):
                        raise ValueError('exact note grant required')
                    _label(grant['evidence_ref'])
                    gkey = (grant['scope'], grant['operation'])
                    if gkey in seen:
                        raise ValueError('duplicate grant')
                    seen.add(gkey)
                    grants.append(Grant(identity.principal, identity.workspace, *gkey,
                                        _number(grant['expires_at']), grant['revoked']))
                policy = AccessPolicy(*pair, identity.principal, identity.workspace, True,
                                      min(expiry, snapshot_expiry), member['revoked'], tuple(grants))
                if key == (issuer, subject, workspace):
                    selected = policy
            now = _number(self.clock())
            if (snapshot_expiry <= now or selected is None or selected.revoked
                    or selected.membership_expires_at <= now):
                raise ValueError('current policy membership unavailable')
            return selected
        except Exception as exc:
            raise AccessDenied('current private note policy unavailable') from exc
