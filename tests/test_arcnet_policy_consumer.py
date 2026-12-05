"""Owned persistent metadata and synthetic signed public references only."""
import hashlib
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from core import arcnet_policy_bundle as bundle
from core.arcnet_policy_consumer import PolicyConsumerState, provision_consumer


class PolicyConsumerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'trusted-floor.sqlite'
        self.key = Ed25519PrivateKey.generate()
        self.trust = bundle.TrustAnchor(self.key.public_key(), 3)
        self.db = self.connect()
        source = b'Public fixture; credits retained.'
        pins = {p: hashlib.sha256(source).hexdigest() for p in bundle.SOURCE_HASHES}
        self.pins = patch.object(bundle, 'SOURCE_HASHES', pins)
        self.pins.start(); self.addCleanup(self.pins.stop)
        self.reader = patch.object(bundle.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, stdout=source))
        self.reader.start(); self.addCleanup(self.reader.stop)

    def connect(self):
        db = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(db.close)
        return db

    def encoded(self, revision):
        return bundle.build_bundle('public-fixture', self.key, revision=revision)

    def test_missing_floor_never_bootstraps_implicitly(self):
        with self.assertRaises(bundle.BundleError): PolicyConsumerState(self.db, self.trust)
        self.assertEqual(self.db.execute('SELECT name FROM sqlite_master').fetchall(), [])

    def test_bootstrap_refuses_existing_tables_or_repeat_and_preserves_them(self):
        self.db.execute('CREATE TABLE existing(value)')
        with self.assertRaises(bundle.BundleError): provision_consumer(self.db, self.trust)
        self.assertEqual(self.db.execute('SELECT name FROM sqlite_master').fetchall(), [('existing',)])
        self.db.execute('DROP TABLE existing')
        provision_consumer(self.db, self.trust)
        with self.assertRaises(bundle.BundleError): provision_consumer(self.db, self.trust)

    def test_restart_and_other_connection_observe_persisted_floor(self):
        provision_consumer(self.db, self.trust)
        first = PolicyConsumerState(self.db, self.trust)
        second = PolicyConsumerState(self.connect(), self.trust)
        self.assertEqual(first.accept_reference(self.encoded(4)).revision, 4)
        with self.assertRaises(bundle.BundleError): second.accept_reference(self.encoded(3))
        same = second.accept_reference(self.encoded(4))
        self.assertEqual(same.revision, 4)
        self.assertIn(b'Public fixture', same.reference_json)
        restarted = PolicyConsumerState(self.connect(), self.trust)
        with self.assertRaises(bundle.BundleError): restarted.accept_reference(self.encoded(3))

    def test_tamper_wrong_key_and_higher_operator_floor_fail_closed(self):
        provision_consumer(self.db, self.trust)
        state = PolicyConsumerState(self.db, self.trust)
        with self.assertRaises(bundle.BundleError): state.accept_reference(self.encoded(4).replace(b'Public fixture', b'Forged fixture'))
        self.assertEqual(self.db.execute('SELECT revision,bundle_sha256 FROM arcnet_policy_floor').fetchone(), (3, None))
        with self.assertRaises(bundle.BundleError): PolicyConsumerState(self.db, bundle.TrustAnchor(Ed25519PrivateKey.generate().public_key(), 3))
        higher = PolicyConsumerState(self.db, bundle.TrustAnchor(self.key.public_key(), 5))
        with self.assertRaises(bundle.BundleError): higher.accept_reference(self.encoded(4))

    def test_interrupted_commit_returns_no_reference_and_keeps_previous_floor(self):
        provision_consumer(self.db, self.trust)
        state = PolicyConsumerState(self.db, self.trust)
        state.accept_reference(self.encoded(3))
        self.db.set_authorizer(lambda action, arg, *_: sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_TRANSACTION and arg == 'COMMIT' else sqlite3.SQLITE_OK)
        with self.assertRaises(sqlite3.DatabaseError): state.accept_reference(self.encoded(4))
        self.db.set_authorizer(None)
        self.assertEqual(self.db.execute('SELECT revision FROM arcnet_policy_floor').fetchone()[0], 3)
        self.assertEqual(state.accept_reference(self.encoded(4)).revision, 4)

    def test_corrupt_receipt_or_missing_row_is_not_repaired(self):
        provision_consumer(self.db, self.trust)
        state = PolicyConsumerState(self.db, self.trust)
        self.db.execute("UPDATE arcnet_policy_floor SET bundle_sha256='broken'")
        with self.assertRaises(bundle.BundleError): state.accept_reference(self.encoded(4))
        self.db.execute('DELETE FROM arcnet_policy_floor')
        with self.assertRaises(bundle.BundleError): state.accept_reference(self.encoded(4))
        self.assertEqual(self.db.execute('SELECT count(*) FROM arcnet_policy_floor').fetchone()[0], 0)

    def test_existing_transaction_is_not_committed_or_rolled_back(self):
        provision_consumer(self.db, self.trust)
        state = PolicyConsumerState(self.db, self.trust)
        self.db.execute('BEGIN IMMEDIATE')
        with self.assertRaises(bundle.BundleError): state.accept_reference(self.encoded(3))
        self.assertTrue(self.db.in_transaction)
        self.db.rollback()

    def test_nondurable_configuration_is_rejected_without_reconfiguring_it(self):
        self.db.execute('PRAGMA synchronous=OFF')
        with self.assertRaises(bundle.BundleError): provision_consumer(self.db, self.trust)
        self.assertEqual(self.db.execute('PRAGMA synchronous').fetchone()[0], 0)
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('PRAGMA journal_mode=MEMORY')
        with self.assertRaises(bundle.BundleError): provision_consumer(self.db, self.trust)
        memory = sqlite3.connect(':memory:', isolation_level=None)
        self.addCleanup(memory.close)
        with self.assertRaises(bundle.BundleError): provision_consumer(memory, self.trust)
