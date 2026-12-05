"""ArcNet control-plane storage. No shell, provider, device or deployment executor.

Identities must come from a verified server authentication adapter. Roles are read
from operator-provisioned bindings inside each operation, never from a request.
This database contains control metadata, not personal LOCI memories.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import base64
import hashlib
import json
import math
import os
import re
from pathlib import Path
import secrets
import sqlite3
import stat
import time
import threading
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

OPERATIONS = frozenset(('probe', 'inventory', 'reconcile', 'stage_release', 'apply_release'))
ROLES = frozenset(('administrator', 'arc_director', 'arc_service'))


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True,
                      allow_nan=False).encode()


def text(value, limit=128):
    if type(value) is not str or not value or len(value.encode()) > limit or '\x00' in value:
        raise ValueError('bounded nonempty text required')
    return value


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def sha(value):
    if type(value) is not str or len(value) != 64 or any(c not in '0123456789abcdef' for c in value):
        raise ValueError('SHA-256 hex required')
    return value


@dataclass(frozen=True)
class Identity:
    issuer: str
    subject: str


class ControlPlane:
    def __init__(self, root, *, state_key, vault_key=None, clock=time.time, policy_admit=None):
        if type(state_key) is not bytes or len(state_key) != 32:
            raise ValueError('operator-provisioned 256-bit state key required')
        if vault_key is not None and (type(vault_key) is not bytes or len(vault_key) != 32):
            raise ValueError('separate 256-bit Arc vault key required')
        if vault_key is not None and secrets.compare_digest(vault_key,state_key):
            raise ValueError('state and vault keys must be distinct')
        if policy_admit is not None and not callable(policy_admit): raise ValueError('trusted policy admission callback required')
        self.policy_admit=policy_admit
        self.root = Path(root).absolute()
        if any(p.is_symlink() for p in (self.root, *self.root.parents)):
            raise ValueError('symlink state paths refused')
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = self.root.stat()
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise ValueError('state root must already be owner-only')
        path = self.root / 'arcnet.sqlite3'
        fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError('owner-only regular state database required')
        finally:
            os.close(fd)
        self.db = sqlite3.connect(path, timeout=10, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        existing = {r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        expected={'arcnet_meta','bindings','enrollment','nodes','jobs','receipts','vault','audit','key_checks'}
        if existing and {name for name in existing if not name.startswith('sqlite_')} != expected:
            self.db.close()
            raise ValueError('unrecognized database; no migration attempted')
        if existing:
            try:
                versions=self.db.execute('SELECT version FROM arcnet_meta').fetchall()
                if len(versions)!=1 or versions[0][0]!=1: raise ValueError('unsupported control-plane schema')
            except BaseException:
                self.db.close();raise
        self._lock=threading.RLock()
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''
          BEGIN IMMEDIATE;
          CREATE TABLE IF NOT EXISTS arcnet_meta(version INTEGER NOT NULL);
          INSERT INTO arcnet_meta SELECT 1 WHERE NOT EXISTS(SELECT 1 FROM arcnet_meta);
          CREATE TABLE IF NOT EXISTS bindings(issuer TEXT,subject TEXT,principal TEXT,role TEXT,active INTEGER,PRIMARY KEY(issuer,subject));
          CREATE TABLE IF NOT EXISTS enrollment(hash TEXT PRIMARY KEY,node_id TEXT,label TEXT,operations TEXT,expires REAL,used INTEGER DEFAULT 0);
          CREATE TABLE IF NOT EXISTS nodes(id TEXT PRIMARY KEY,label TEXT,token_hash TEXT UNIQUE,status TEXT,operations TEXT,last_seen REAL,last_sequence INTEGER DEFAULT 0,summary TEXT DEFAULT '{}');
          CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,node_id TEXT,operation TEXT,payload TEXT,state TEXT,created REAL,approved_by TEXT,FOREIGN KEY(node_id) REFERENCES nodes(id));
          CREATE TABLE IF NOT EXISTS receipts(node_id TEXT,event_id TEXT,payload_hash TEXT,response BLOB,PRIMARY KEY(node_id,event_id));
          CREATE TABLE IF NOT EXISTS vault(id TEXT,purpose TEXT,version INTEGER,encrypted BLOB,PRIMARY KEY(id,version));
          CREATE TABLE IF NOT EXISTS key_checks(name TEXT PRIMARY KEY,encrypted BLOB);
          CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY,event TEXT,at REAL,metadata TEXT);
          COMMIT;
        ''')
        if self.db.execute('SELECT version FROM arcnet_meta').fetchall()[0][0] != 1:
            self.db.close()
            raise ValueError('unsupported control-plane schema')
        try:
            with self.transaction() as db:
                for name,key in (('state',state_key),('vault',vault_key)):
                    if key is None:continue
                    old=db.execute('SELECT encrypted FROM key_checks WHERE name=?',(name,)).fetchone()
                    if old:
                        blob=old['encrypted']
                        if AESGCM(key).decrypt(blob[:12],blob[12:],name.encode())!=b'arcnet-key-check-v1':raise ValueError('key check failed')
                    else:
                        if existing and (name=='state' or db.execute('SELECT count(*) FROM vault').fetchone()[0]):raise ValueError('missing existing key check; operator recovery required')
                        nonce=secrets.token_bytes(12)
                        blob=nonce+AESGCM(key).encrypt(nonce,b'arcnet-key-check-v1',name.encode())
                        db.execute('INSERT INTO key_checks VALUES(?,?)',(name,blob))
        except BaseException:
            self.db.close();raise ValueError('configured key does not match control state; original data preserved') from None
        self.clock, self.state_key, self.vault_key = clock, state_key, vault_key

    def close(self):
        with self._lock:
            self.db.close()

    @contextmanager
    def transaction(self):
        with self._lock:
            self.db.execute('BEGIN IMMEDIATE')
            try:
                yield self.db
                self.db.execute('COMMIT')
            except BaseException:
                self.db.execute('ROLLBACK')
                raise

    def _authorize(self, db, identity, roles):
        if type(identity) is not Identity:
            raise PermissionError('verified identity required')
        row = db.execute('SELECT principal,role FROM bindings WHERE issuer=? AND subject=? AND active=1',
                         (text(identity.issuer,512), text(identity.subject,256))).fetchone()
        if not row or row['role'] not in roles:
            raise PermissionError('current role required')
        return row['principal']

    def provision_identity(self, identity, principal, role, *, active=True):
        """Local operator API only. Never expose as an unauthenticated HTTP route."""
        if type(identity) is not Identity or role not in ROLES or type(active) is not bool:
            raise ValueError('explicit identity/role binding required')
        with self.transaction() as db:
            db.execute('INSERT OR REPLACE INTO bindings VALUES(?,?,?,?,?)',
                       (text(identity.issuer, 512), text(identity.subject, 256), text(principal), role, int(active)))

    def role(self, identity):
        with self.transaction() as db:
            principal = self._authorize(db, identity, ROLES)
            row = db.execute('SELECT role FROM bindings WHERE issuer=? AND subject=?',
                             (identity.issuer, identity.subject)).fetchone()
            return {'principal': principal, 'role': row['role']}

    def _audit(self, db, event, **metadata):
        db.execute('INSERT INTO audit(event,at,metadata) VALUES(?,?,?)',
                   (event, self.clock(), canonical(metadata).decode()))

    def enroll_token(self, identity, label, operations):
        if type(operations) is not tuple or not operations or not set(operations) <= OPERATIONS:
            raise ValueError('explicit allowlisted device operations required')
        token, node_id = secrets.token_urlsafe(32), secrets.token_hex(16)
        with self.transaction() as db:
            actor = self._authorize(db, identity, {'administrator'})
            if db.execute('SELECT count(*) FROM enrollment').fetchone()[0]>=10000: raise RuntimeError('enrollment capacity reached; operator archive required')
            db.execute('INSERT INTO enrollment(hash,node_id,label,operations,expires) VALUES(?,?,?,?,?)',
                       (digest(token), node_id, text(label), canonical(operations).decode(), self.clock()+600))
            self._audit(db, 'enrollment.created', actor=actor, node_id=node_id)
        return {'node_id': node_id, 'enrollment_token': token, 'expires_in_seconds': 600}

    def register(self, token):
        text(token, 256)
        credential = secrets.token_urlsafe(32)
        with self.transaction() as db:
            row = db.execute('SELECT * FROM enrollment WHERE hash=?', (digest(token),)).fetchone()
            if not row or row['used'] or row['expires'] <= self.clock():
                raise PermissionError('enrollment invalid or already consumed; reconcile lost acknowledgment')
            db.execute('UPDATE enrollment SET used=1 WHERE hash=?', (digest(token),))
            db.execute('INSERT INTO nodes(id,label,token_hash,status,operations) VALUES(?,?,?,?,?)',
                       (row['node_id'], row['label'], digest(credential), 'pending', row['operations']))
            self._audit(db, 'node.registered_pending', node_id=row['node_id'])
        return {'node_id': row['node_id'], 'device_token': credential, 'status': 'pending'}

    def approve_node(self, identity, node_id):
        with self.transaction() as db:
            actor = self._authorize(db, identity, {'administrator'})
            if db.execute("UPDATE nodes SET status='approved' WHERE id=? AND status='pending'", (node_id,)).rowcount != 1:
                raise ValueError('pending node required')
            self._audit(db, 'node.approved', actor=actor, node_id=node_id)

    def revoke_node(self, identity, node_id):
        with self.transaction() as db:
            actor=self._authorize(db,identity,{'administrator'})
            if db.execute("UPDATE nodes SET status='revoked' WHERE id=? AND status IN ('pending','approved')",(node_id,)).rowcount!=1:
                raise ValueError('current node required')
            db.execute("UPDATE jobs SET state='unknown' WHERE node_id=? AND state='claimed'",(node_id,))
            db.execute("UPDATE jobs SET state='cancelled' WHERE node_id=? AND state IN ('pending_approval','queued')",(node_id,))
            self._audit(db,'node.revoked',actor=actor,node_id=node_id)

    def create_job(self, identity, node_id, operation, payload, *, request_id):
        if operation not in OPERATIONS or type(payload) is not dict:
            raise ValueError('allowlisted operation required; no shell commands')
        required = {'release_id'} if operation in {'stage_release', 'apply_release'} else set()
        if set(payload) != required:
            raise ValueError('exact operation payload required')
        if required:
            text(payload['release_id'])
            raise RuntimeError('OTA execution is disabled until a verified artifact catalogue and installer are provisioned')
        text(request_id)
        with self.transaction() as db:
            actor = self._authorize(db, identity, {'administrator', 'arc_director'})
            job_id=hashlib.sha256(canonical([actor,request_id])).hexdigest()
            old=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
            if old:
                if old['node_id']!=node_id or old['operation']!=operation or old['payload']!=canonical(payload).decode():raise ValueError('conflicting administrator request replay')
                return {'job_id':job_id,'state':old['state']}
            node = db.execute("SELECT operations FROM nodes WHERE id=? AND status='approved'", (node_id,)).fetchone()
            if not node or operation not in json.loads(node['operations']):
                raise PermissionError('approved device capability required')
            if db.execute('SELECT count(*) FROM jobs').fetchone()[0]>=100000: raise RuntimeError('job capacity reached; operator archive required')
            db.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?)',
                       (job_id, node_id, operation, canonical(payload).decode(), 'pending_approval', self.clock(), None))
            self._audit(db, 'job.proposed', actor=actor, job_id=job_id, node_id=node_id)
        return {'job_id': job_id, 'state': 'pending_approval'}

    def approve_job(self, identity, job_id):
        with self.transaction() as db:
            actor = self._authorize(db, identity, {'administrator'})
            if db.execute("UPDATE jobs SET state='queued',approved_by=? WHERE id=? AND state='pending_approval'", (actor, job_id)).rowcount != 1:
                raise ValueError('pending job required')
            self._audit(db, 'job.approved', actor=actor, job_id=job_id)

    def _policy_ready(self, node_id, job):
        # Trusted local, bounded, pure verification hook. Never a body/agent flag.
        if self.policy_admit is None: return False
        try: return self.policy_admit(node_id,dict(job)) is True
        except Exception: return False

    def node_event(self, token, envelope):
        if type(envelope) is not dict or set(envelope) != {'event_id','sequence','kind','payload'}:
            raise ValueError('exact node envelope required')
        event_id = text(envelope['event_id'])
        sequence, kind, payload = envelope['sequence'], envelope['kind'], envelope['payload']
        if type(sequence) is not int or sequence < 1 or sequence > 2**63-1 or kind not in {'heartbeat','poll','job_result'} or type(payload) is not dict:
            raise ValueError('bounded sequence/type required')
        encoded = canonical(envelope)
        if len(encoded) > 8192: raise ValueError('event too large')
        with self.transaction() as db:
            node = db.execute("SELECT * FROM nodes WHERE token_hash=? AND status='approved'", (digest(text(token,256)),)).fetchone()
            if not node: raise PermissionError('approved device credential required')
            old = db.execute('SELECT * FROM receipts WHERE node_id=? AND event_id=?', (node['id'], event_id)).fetchone()
            fingerprint = hashlib.sha256(encoded).hexdigest()
            aad = (node['id']+':'+event_id).encode()
            if old:
                if old['payload_hash'] != fingerprint: raise ValueError('conflicting replay')
                previous=json.loads(AESGCM(self.state_key).decrypt(old['response'][:12],old['response'][12:],aad))
                if previous.get('job'):
                    current=db.execute('SELECT * FROM jobs WHERE id=?',(previous['job']['id'],)).fetchone()
                    if not current or current['state']!='claimed':
                        return {'accepted':True,'job':None,'progress_verified':False,'hold_reason':'prior_claim_requires_reconciliation'}
                    if not self._policy_ready(node['id'],current):
                        db.execute("UPDATE jobs SET state='unknown' WHERE id=?",(current['id'],))
                        return {'accepted':False,'job':None,'progress_verified':False,'hold_reason':'required_policy_unavailable'}
                return previous
            if db.execute('SELECT count(*) FROM receipts').fetchone()[0]>=100000: raise RuntimeError('receipt capacity reached; reconcile without replay')
            if sequence <= node['last_sequence']: raise ValueError('stale device sequence; reconcile instead of replay')
            reply = {'accepted': True, 'kind': kind, 'progress_verified': False}
            if kind == 'heartbeat':
                required={'agent_version','uptime_seconds','active_jobs','health'}
                if set(payload)!=required: raise ValueError('exact minimized telemetry required; no raw logs or addresses')
                version=payload['agent_version'];uptime=payload['uptime_seconds'];active=payload['active_jobs']
                if type(version) is not str or len(version)>64 or re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:[-a-zA-Z0-9.]*)',version) is None: raise ValueError('version required')
                if type(uptime) not in (int,float) or not math.isfinite(uptime) or not 0<=uptime<=10*366*86400: raise ValueError('bounded uptime required')
                if type(active) is not int or not 0<=active<=100000 or payload['health'] not in ('ok','degraded','unknown'): raise ValueError('bounded reported status required')
                db.execute('UPDATE nodes SET summary=? WHERE id=?', (canonical({'reported':payload,'attested':False}).decode(),node['id']))
            elif kind == 'poll':
                if payload: raise ValueError('poll has no client-selected command')
                job = db.execute("SELECT id,operation,payload FROM jobs WHERE node_id=? AND state='queued' ORDER BY created,id LIMIT 1", (node['id'],)).fetchone()
                active=db.execute("SELECT count(*) FROM jobs WHERE node_id=? AND state IN ('claimed','unknown')",(node['id'],)).fetchone()[0]
                if active:
                    reply.update(job=None,hold_reason='prior_claim_requires_reconciliation')
                elif job and self._policy_ready(node['id'],job):
                    db.execute("UPDATE jobs SET state='claimed' WHERE id=?", (job['id'],))
                    reply['job'] = {'id':job['id'],'operation':job['operation'],'payload':json.loads(job['payload'])}
                elif job:
                    reply.update(job=None,hold_reason='required_policy_unavailable')
                else: reply['job'] = None
            else:
                if set(payload) != {'job_id','state','evidence_sha256'} or payload['state'] not in {'reported_complete','failed','unknown'}: raise ValueError('exact reported outcome required')
                evidence = sha(payload['evidence_sha256'])
                if db.execute("UPDATE jobs SET state=? WHERE id=? AND node_id=? AND state='claimed'", (payload['state'],payload['job_id'],node['id'])).rowcount != 1: raise ValueError('owned claimed job required')
                self._audit(db,'job.reported',job_id=payload['job_id'],state=payload['state'],evidence_sha256=evidence)
            db.execute('UPDATE nodes SET last_seen=?,last_sequence=? WHERE id=?', (self.clock(),sequence,node['id']))
            nonce = secrets.token_bytes(12)
            encrypted = nonce+AESGCM(self.state_key).encrypt(nonce,canonical(reply),aad)
            db.execute('INSERT INTO receipts VALUES(?,?,?,?)', (node['id'],event_id,fingerprint,encrypted))
            return reply

    def snapshot(self, identity):
        with self.transaction() as db:
            self._authorize(db, identity, {'administrator','arc_director'})
            nodes = [dict(r) for r in db.execute('SELECT id,label,status,last_seen,last_sequence,summary FROM nodes ORDER BY label')]
            jobs = [dict(r) for r in db.execute('SELECT id,node_id,operation,state,created FROM jobs ORDER BY created DESC LIMIT 200')]
            return {'nodes':nodes,'jobs':jobs,'vault_state':'sealed' if self.vault_key else 'unconfigured',
                    'remote_execution_enabled':False,'private_memory_connected':False,
                    'policy_admission_configured':self.policy_admit is not None}

    def put_vault(self, identity, ref, purpose, value):
        if self.vault_key is None: raise RuntimeError('separate Arc vault key not provisioned')
        text(ref);text(purpose);text(value,16384)
        with self.transaction() as db:
            actor = self._authorize(db, identity, {'administrator'})
            old = db.execute('SELECT version FROM vault WHERE id=? ORDER BY version DESC LIMIT 1', (ref,)).fetchone()
            version = old['version']+1 if old else 1
            nonce = secrets.token_bytes(12);aad=canonical([ref,purpose,version])
            blob=nonce+AESGCM(self.vault_key).encrypt(nonce,value.encode(),aad)
            db.execute('INSERT INTO vault VALUES(?,?,?,?)', (ref,purpose,version,blob))
            self._audit(db,'vault.rotated',actor=actor,ref=ref,version=version)
            return {'reference':ref,'version':version}

    def use_vault(self, identity, ref, purpose, consumer):
        """Trusted Arc-service runner callback only. Never install as HTTP/model tool."""
        if self.vault_key is None or not callable(consumer): raise RuntimeError('Arc vault unavailable')
        with self.transaction() as db:
            actor=self._authorize(db,identity,{'arc_service'})
            row=db.execute('SELECT * FROM vault WHERE id=? ORDER BY version DESC LIMIT 1',(ref,)).fetchone()
            if not row or row['purpose']!=purpose: raise PermissionError('exact secret purpose required')
            value=AESGCM(self.vault_key).decrypt(row['encrypted'][:12],row['encrypted'][12:],canonical([ref,purpose,row['version']]))
            self._audit(db,'vault.used',actor=actor,ref=ref,version=row['version'])
            # Consumer must be trusted, local, bounded and return no plaintext.
            consumer(value)
            return {'reference':ref,'consumed':True,'plaintext_returned':False}


def verify_release(manifest, signature, public_key, *, platform, architecture, minimum_counter, now):
    """Verify signed metadata only; this never downloads or installs an artifact."""
    fields={'release_id','platform','architecture','counter','expires','artifact_sha256','artifact_bytes'}
    if type(manifest) is not dict or set(manifest)!=fields: raise ValueError('exact release manifest required')
    if type(minimum_counter) is not int or minimum_counter < 0: raise ValueError('trusted monotonic release counter required')
    if type(now) not in (int,float) or not math.isfinite(now): raise ValueError('trusted current time required')
    text(manifest['release_id']);sha(manifest['artifact_sha256'])
    text(platform);text(architecture);text(manifest['platform']);text(manifest['architecture'])
    if type(signature) is not str or len(signature)!=88: raise ValueError('exact Ed25519 signature encoding required')
    if manifest['platform']!=platform or manifest['architecture']!=architecture: raise PermissionError('wrong release target')
    if type(manifest['counter']) is not int or not minimum_counter<manifest['counter']<=2**63-1: raise PermissionError('replay/downgrade refused')
    if type(manifest['expires']) not in (int,float) or not math.isfinite(manifest['expires']) or manifest['expires']<=now: raise PermissionError('expired release')
    if type(manifest['artifact_bytes']) is not int or not 1<=manifest['artifact_bytes']<=1024**3: raise ValueError('bounded artifact required')
    if type(public_key) is not bytes or len(public_key)!=32: raise ValueError('trusted Ed25519 public key required')
    Ed25519PublicKey.from_public_bytes(public_key).verify(base64.b64decode(signature,validate=True),canonical(manifest))
    return {'release_id':manifest['release_id'],'signature_verified':True,'artifact_verified':False,'installation_authorized':False}
