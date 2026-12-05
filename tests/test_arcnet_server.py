"""Owned configuration fixtures; no actual provider or device access."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from app.arcnet_server import owner_file, load_control, reported_topology, create_app
from core.arcnet_topology import project


class ArcNetConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def private(self, name, data):
        path = self.root / name
        path.write_bytes(data)
        path.chmod(0o600)
        return path

    def test_keys_require_private_regular_files_and_bounds(self):
        key = self.private('key', b's' * 32)
        self.assertEqual(owner_file(key, limit=32), b's' * 32)
        with self.assertRaises(ValueError): owner_file(key, limit=31)
        key.chmod(0o644)
        with self.assertRaises(ValueError): owner_file(key, limit=32)
        link = self.root / 'link'
        link.symlink_to(key)
        with self.assertRaises(OSError): owner_file(link, limit=32)

    def test_multiworker_and_partial_google_configuration_fail_before_state_creation(self):
        key = self.private('key', b's' * 32)
        state = self.root / 'state'
        env = {'ARCNET_STATE_DIR': str(state), 'ARCNET_STATE_KEY_FILE': str(key)}
        with self.assertRaises(ValueError): load_control(dict(env, WEB_CONCURRENCY='2'))
        self.assertFalse(state.exists())
        with patch.dict(os.environ, dict(env, ARCNET_PUBLIC_ORIGIN='https://billo.tech', GOOGLE_CLIENT_ID='fixture'), clear=True):
            with self.assertRaises(ValueError): create_app()
        self.assertFalse(state.exists())

    def test_factory_has_no_implicit_dispatch_or_private_memory(self):
        key = self.private('key', b's' * 32)
        env = {'ARCNET_STATE_DIR': str(self.root / 'state'), 'ARCNET_STATE_KEY_FILE': str(key)}
        control = load_control(env)
        self.addCleanup(control.close)
        self.assertIsNone(control.policy_admit)

    def test_declarations_cannot_self_assert_verification_or_metrics(self):
        data = {'reported_at': 200000, 'nodes': [{'ref': 'fixture-kvm', 'owner_ref': 'fixture-owner', 'kind': 'kvm', 'role': None, 'reported_provisioned': True}]}
        path = self.private('inventory', json.dumps(data).encode())
        view = project(reported_topology(path), now=200000)
        record = next(record for domain in view.domains for record in domain.nodes)
        self.assertEqual(record.state, 'declared')
        self.assertTrue(all(value is None for _, value in record.metrics))
        data['nodes'][0]['verified'] = True
        path.write_text(json.dumps(data))
        with self.assertRaises(ValueError): reported_topology(path)
        path.write_text('{"reported_at":1,"reported_at":2,"nodes":[]}')
        with self.assertRaises(ValueError): reported_topology(path)
