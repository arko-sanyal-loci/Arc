import unittest
from types import SimpleNamespace
from core.grainbus_inference import BandwidthGovernor, ReferencePublisher, packet, validate
from scripts import ollama_local_preflight as preflight
from unittest.mock import patch

A = 'a' * 64
B = 'b' * 64


class GrainBusTests(unittest.TestCase):
    def setUp(self):
        self.t = 0
        self.g = BandwidthGovernor(clock=lambda: self.t)
        self.data = packet('task_ref', A, evidence_sha256s=(B, B))
        self.heartbeat = packet('heartbeat', A)

    def test_no_data_without_measurement(self):
        self.assertFalse(self.g.admit(self.data))
        self.assertTrue(self.g.admit(self.heartbeat))

    def test_backoff_and_ramp(self):
        self.assertEqual(self.g.observe_delivery(acknowledged_bytes=20000, elapsed_seconds=1), 10000)
        self.assertEqual(self.g.observe_delivery(acknowledged_bytes=100000, elapsed_seconds=1), 11000)
        self.assertEqual(self.g.observe_delivery(acknowledged_bytes=2000, elapsed_seconds=1), 1000)

    def test_stale_pauses_evidence_not_control(self):
        self.g.observe_delivery(acknowledged_bytes=20000, elapsed_seconds=1)
        self.t = 1
        self.assertTrue(self.g.admit(self.data))
        self.t = 16
        self.assertFalse(self.g.admit(self.data))
        self.assertTrue(self.g.admit(self.heartbeat))

    def test_bounded_burst_and_reserved_control(self):
        self.g.observe_delivery(acknowledged_bytes=100000, elapsed_seconds=1)
        self.t = 1
        count = 0
        while self.g.admit(self.data):
            count += 1
        self.assertLessEqual(count * validate(self.data), 8192)
        self.assertTrue(self.g.admit(self.heartbeat))

    def test_zero_delivery_clears_credit(self):
        self.g.observe_delivery(acknowledged_bytes=100000, elapsed_seconds=1)
        self.t = 1
        self.assertTrue(self.g.admit(self.data))
        self.g.observe_delivery(acknowledged_bytes=0, elapsed_seconds=1)
        self.assertFalse(self.g.admit(self.data))

    def test_strict_payload(self):
        with self.assertRaises(ValueError):
            validate({**self.data, 'prompt': 'private'})
        with self.assertRaises(ValueError):
            packet('task_ref', 'not a hash')
        with self.assertRaises(ValueError):
            packet('heartbeat', A, evidence_sha256s=(B,))
        self.assertEqual(self.data['evidence_sha256s'], [B])

    def test_invalid_sample(self):
        for seconds in (0, float('nan'), -1):
            with self.assertRaises(ValueError):
                self.g.observe_delivery(acknowledged_bytes=100, elapsed_seconds=seconds)

    def test_bound_identity_and_bus_backpressure(self):
        events = []
        bus = SimpleNamespace(publish=lambda **kwargs: events.append(kwargs) or kwargs)
        p = ReferencePublisher(bus, self.g, agent='arc', project='runtime', allowed_peers={'worker'})
        with self.assertRaises(PermissionError):
            p.publish('other', self.heartbeat)
        self.assertIsNone(p.publish('worker', self.data))
        self.assertEqual(events, [])
        p.publish('worker', self.heartbeat)
        self.assertEqual(events[0]['event_type'], 'agent.message')
        self.assertEqual(events[0]['sender_agent'], 'arc')
        self.assertEqual(events[0]['payload']['task_sha256'], A)
        self.assertNotIn('task_id', events[0])


class PreflightTests(unittest.TestCase):
    @patch.object(preflight, 'models', return_value=[{'name': 'active'}])
    def test_busy_model_not_disturbed(self, _):
        with self.assertRaises(RuntimeError):
            preflight.require_idle()

    @patch.object(preflight, 'available_memory', return_value=1)
    @patch.object(preflight, 'models', return_value=[])
    def test_insufficient_ram(self, *_):
        with self.assertRaises(RuntimeError):
            preflight.require_idle()

    def test_exact_digest_required(self):
        with self.assertRaises(RuntimeError):
            preflight.find_model([{'name': preflight.MODEL, 'digest': 'wrong'}])
        self.assertEqual(preflight.find_model([{'name': preflight.MODEL, 'digest': A}])['digest'], A)

    @patch.object(preflight, 'run_readonly', side_effect=['123', 'LISTEN 0 4096 0.0.0.0:11434 0.0.0.0:* users:(("ollama",pid=123,fd=3))'])
    @patch.object(preflight.Path, 'resolve', return_value=preflight.Path('/usr/bin/ollama'))
    def test_wildcard_listener_rejected(self, *_):
        with self.assertRaises(RuntimeError):
            preflight.verify_local_service()

    @patch.object(preflight, 'run_readonly', side_effect=['123', 'LISTEN 0 4096 127.0.0.1:11434 0.0.0.0:* users:(("ssh",pid=456,fd=3))'])
    @patch.object(preflight.Path, 'resolve', return_value=preflight.Path('/usr/bin/ollama'))
    def test_forwarded_listener_rejected(self, *_):
        with self.assertRaises(RuntimeError):
            preflight.verify_local_service()

    @patch.object(preflight, 'run_readonly', side_effect=['123', 'LISTEN 0 4096 127.0.0.1:11434 0.0.0.0:* users:(("ollama",pid=123,fd=3))'])
    @patch.object(preflight.Path, 'resolve', return_value=preflight.Path('/usr/bin/ollama'))
    def test_local_listener_admitted(self, *_):
        self.assertEqual(preflight.verify_local_service()['pid'], 123)


if __name__ == '__main__':
    unittest.main()
