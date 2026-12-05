"""Durable acceptance of reference bundles; no consent or dispatch authority.

The operator supplies a dedicated, protected SQLite connection separate from
untrusted cache files and personal stores. No paths, keys or stores are discovered.
"""
import hashlib
import sqlite3
import threading
from cryptography.hazmat.primitives import serialization
from core.arcnet_policy_bundle import BundleError, TrustAnchor, verify_bundle

_TABLE = 'arcnet_policy_floor'
_SCHEMA = '''CREATE TABLE arcnet_policy_floor (
 singleton INTEGER PRIMARY KEY CHECK(singleton=1),
 public_key_sha256 TEXT NOT NULL,
 revision INTEGER NOT NULL CHECK(revision>=1),
 bundle_sha256 TEXT
)'''


def _connection(db):
    if not isinstance(db, sqlite3.Connection) or db.isolation_level is not None or db.in_transaction:
        raise BundleError('dedicated idle autocommit SQLite connection required')
    if db.execute('PRAGMA synchronous').fetchone()[0] < 2:
        raise BundleError('FULL or stronger SQLite synchronization required')
    if db.execute('PRAGMA journal_mode').fetchone()[0].lower() in ('off', 'memory'):
        raise BundleError('persistent SQLite journal required')
    if not any(row[1] == 'main' and row[2] for row in db.execute('PRAGMA database_list')):
        raise BundleError('persistent trusted floor database required')


def _fingerprint(trust):
    if not isinstance(trust, TrustAnchor):
        raise BundleError('operator trust anchor required')
    return hashlib.sha256(trust.public_key.public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)).hexdigest()


def provision_consumer(db, trust):
    """Explicit operator bootstrap on an empty dedicated metadata database only.

    Never call this to recover a missing or damaged floor. Operators must protect
    the file, backups and rollback state; SQLite cannot prevent database rollback.
    """
    _connection(db)
    fingerprint = _fingerprint(trust)
    db.execute('BEGIN IMMEDIATE')
    try:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchone():
            raise BundleError('bootstrap requires an empty dedicated metadata database')
        db.execute(_SCHEMA)
        db.execute('INSERT INTO arcnet_policy_floor VALUES(1,?,?,NULL)',
                   (fingerprint, trust.minimum_revision))
        db.commit()
    except BaseException:
        db.rollback()
        raise


class PolicyConsumerState:
    """Persist revision/hash before returning immutable verified reference bytes.

    Retain encoded bundles separately; this API neither installs a cache nor
    executes it. Every restart must reopen the same protected floor database.
    Missing state fails closed and is never implicitly initialized.
    Use a dedicated connection per instance; do not share it with other callers.
    """
    def __init__(self, db, trust):
        _connection(db)
        self.db, self.trust = db, trust
        self.fingerprint = _fingerprint(trust)
        self.lock = threading.RLock()
        self._read()

    def _read(self):
        try:
            tables = {row[0] for row in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if tables != {_TABLE}:
                raise BundleError('existing dedicated floor database required')
            rows = self.db.execute('SELECT singleton,public_key_sha256,revision,bundle_sha256 FROM arcnet_policy_floor').fetchall()
        except sqlite3.DatabaseError as exc:
            raise BundleError('consumer floor unavailable') from exc
        if len(rows) != 1 or rows[0][0] != 1:
            raise BundleError('consumer floor unavailable')
        _, key, revision, digest = rows[0]
        if key != self.fingerprint or type(revision) is not int or not 1 <= revision <= 2**63-1:
            raise BundleError('consumer trust or floor mismatch')
        if digest is not None and (type(digest) is not str or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest)):
            raise BundleError('consumer receipt invalid')
        return revision, digest

    def accept_reference(self, encoded):
        with self.lock:
            _connection(self.db)
            self.db.execute('BEGIN IMMEDIATE')
            try:
                revision, digest = self._read()
                verified = verify_bundle(encoded, TrustAnchor(self.trust.public_key,
                    max(revision, self.trust.minimum_revision)))
                if verified.revision == revision and digest is not None and verified.bundle_sha256 != digest:
                    raise BundleError('same-revision reference mismatch')
                self.db.execute('UPDATE arcnet_policy_floor SET revision=?,bundle_sha256=? WHERE singleton=1',
                                (verified.revision, verified.bundle_sha256))
                self.db.commit()
            except BaseException:
                self.db.rollback()
                raise
            return verified
