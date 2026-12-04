"""Focused checks for request-time orientation and profile references."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core.api_provision import ChatMessage
from core.orientation import orientation_system_message, orient_messages
from core.profiles import load_profiles


class OrientationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.snapshot = {
            "timestamp": 123.0,
            "host": {"hostname": "private-host", "system": "Linux", "release": "test",
                     "architecture": "x86_64", "processor": "test CPU",
                     "logical_cpus": 8, "memory_total_mb": 4096,
                     "working_directory_disk": {"total_gb": 10, "free_gb": 5}},
            "network": {
                "interfaces": {"available": True, "interfaces": [{"name": "eth0", "state": "UP",
                    "addresses": [{"address": "192.168.1.4", "family": "inet", "scope": "global"}]}]},
                "default_routes": {"available": True, "routes": [{"gateway": "192.168.1.1", "dev": "eth0"}]},
            },
            "gpu": {"available": True, "devices": [{"vendor": "Test", "name": "GPU",
                "temperature_c": 40, "gpu_util_pct": 10, "memory_used_mb": 100,
                "memory_total_mb": 1000}]},
        }

    def test_model_orientation_redacts_host_and_network_identifiers(self) -> None:
        with patch("core.orientation.collect_orientation", return_value=self.snapshot):
            prompt = orientation_system_message({"id": "arko", "name": "Arko", "role": "owner"})
        self.assertNotIn("private-host", prompt)
        self.assertNotIn("192.168.1.4", prompt)
        self.assertNotIn("192.168.1.1", prompt)
        self.assertIn("not authenticated", prompt)
        self.assertIn("x86_64", prompt)

    def test_orientation_is_added_without_mutating_original_messages(self) -> None:
        original = [ChatMessage("system", "existing rules"), ChatMessage("user", "hello")]
        with patch("core.orientation.collect_orientation", return_value=self.snapshot):
            sent = orient_messages(original)
        self.assertEqual(len(sent), 2)
        self.assertIn("existing rules", sent[0].content)
        self.assertIn("spatial_context", sent[0].content)
        self.assertNotIn("spatial_context", original[0].content)

    def test_clean_checkout_uses_generic_example(self) -> None:
        # Never consult a developer's ignored personal profile store.
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "absent.json"
            example = Path(__file__).resolve().parents[1] / "config/member_profiles.example.json"
            expected = json.loads(example.read_text())["profiles"]
            with patch("core.profiles.PROFILES_PATH", missing), patch("core.profiles.EXAMPLE_PATH", example):
                profiles = load_profiles()
        self.assertEqual(profiles, expected)
        self.assertTrue(profiles)
        ids = [profile["id"] for profile in profiles]
        self.assertEqual(len(ids), len(set(ids)))
        # The committed example has one profile; owner-specific profiles live
        # in ignored local data and must not be required by repository tests.
        self.assertGreaterEqual(len(profiles), 1)
        for profile in profiles:
            self.assertIsInstance(profile["works"], list)
            self.assertTrue(all(work["url"].startswith("https://") for work in profile["works"]))

    def test_local_profiles_take_precedence_without_reading_example(self) -> None:
        expected = [{"id": "synthetic", "works": [{"url": "https://example.org/work"}]}]
        with tempfile.TemporaryDirectory() as directory:
            local = Path(directory) / "local.json"
            local.write_text(json.dumps({"profiles": expected}))
            # Invalid fallback proves it is not read when local data exists.
            example = Path(directory) / "example.json"
            example.write_text("not json")
            with patch("core.profiles.PROFILES_PATH", local), patch("core.profiles.EXAMPLE_PATH", example):
                self.assertEqual(load_profiles(), expected)

    def test_malformed_profile_list_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            local = Path(directory) / "local.json"
            local.write_text('{"profiles": {"id": "wrong-shape"}}')
            with patch("core.profiles.PROFILES_PATH", local):
                with self.assertRaisesRegex(ValueError, "profiles must be a list"):
                    load_profiles()


if __name__ == "__main__":
    unittest.main()
