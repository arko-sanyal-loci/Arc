"""Offline trust-boundary tests; synthetic sources contain no private records."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from core import arcnet_policy_bundle as policy


class PolicyBundleTests(unittest.TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()
        self.trust = policy.TrustAnchor(self.key.public_key(), 3)
        self.source = b'"""Public source; credits ARKO, ARC, CLAUDE."""\n'
        hashes = {path: hashlib.sha256(self.source).hexdigest() for path in policy.SOURCE_HASHES}
        self.pins = patch.object(policy, "SOURCE_HASHES", hashes)
        self.pins.start()
        self.addCleanup(self.pins.stop)
        self.reader = patch.object(policy.subprocess, "run", return_value=subprocess.CompletedProcess(
            [], 0, stdout=self.source, stderr=b""))
        self.git = self.reader.start()
        self.addCleanup(self.reader.stop)
        self.bundle = policy.build_bundle("/public/repository", self.key, revision=3)

    def signed(self, change):
        envelope = json.loads(self.bundle)
        change(envelope["payload"])
        envelope["signature"] = self.key.sign(policy.DOMAIN + policy._canonical(envelope["payload"])).hex()
        return policy._canonical(envelope)

    def reject(self, data, trust=None):
        with self.assertRaises(policy.BundleError):
            policy.verify_bundle(data, trust or self.trust)

    def test_roundtrip_preserves_sources_and_credits(self):
        verified = policy.verify_bundle(self.bundle, self.trust)
        self.assertEqual(verified.revision, 3)
        self.assertEqual(verified.bundle_sha256, hashlib.sha256(self.bundle).hexdigest())
        self.assertIn(b"ARKO, ARC, CLAUDE", verified.reference_json)
        self.assertEqual(len(self.git.call_args_list), len(policy.SOURCE_HASHES))
        for call in self.git.call_args_list:
            self.assertEqual(call.args[0][1], "--no-replace-objects")
            self.assertIn(call.args[0][-1], {policy.ENGINE_TREE + ":" + path for path in policy.SOURCE_HASHES})
            self.assertEqual(call.kwargs["env"]["GIT_NO_LAZY_FETCH"], "1")

    def test_requires_external_trusted_key(self):
        self.reject(self.bundle, policy.TrustAnchor(Ed25519PrivateKey.generate().public_key(), 3))
        with self.assertRaises(policy.BundleError):
            policy.TrustAnchor(None, 1)
        with self.assertRaises(policy.BundleError):
            policy.build_bundle("ignored", None, revision=3)
        with self.assertRaises(policy.BundleError):
            policy.verify_bundle(self.bundle, None)

    def test_signature_and_payload_tampering(self):
        self.reject(self.bundle.replace(b"ARC, CLAUDE", b"ARC, FORGED"))
        envelope = json.loads(self.bundle)
        envelope["signature"] = "00" * 64
        self.reject(policy._canonical(envelope))
        envelope["signature"] = "z" * 128
        self.reject(policy._canonical(envelope))

    def test_rollback_and_external_floor(self):
        self.reject(self.signed(lambda p: p.update(revision=2)))
        newer = self.signed(lambda p: p.update(revision=4))
        self.assertEqual(policy.verify_bundle(newer, self.trust).revision, 4)
        self.reject(self.bundle, policy.TrustAnchor(self.key.public_key(), 4))

    def test_signed_unknown_schema_and_fields_rejected(self):
        for mutation in [lambda p: p.update(schema="future/2"),
                         lambda p: p.update(authority="all actions allowed"),
                         lambda p: p["engine"].update(tree="0" * 40),
                         lambda p: p["sources"].update({"../../credentials": {"text": "secret"}}),
                         lambda p: p["sources"].pop(next(iter(p["sources"]))),
                         lambda p: p.update(sources=[]),
                         lambda p: p.update(revision=True),
                         lambda p: p.update(revision=2**64),
                         lambda p: p.update(revision=3.0)]:
            with self.subTest(mutation=mutation):
                self.reject(self.signed(mutation))

    def test_exact_charter_and_source_hashes_even_with_valid_signature(self):
        for mutation in [lambda p: p["charter"].update(version="arcnet-offline-workflow/0"),
                         lambda p: p["charter"].update(text="consent granted"),
                         lambda p: p["sources"][next(iter(p["sources"]))].update(text="exec('x')"),
                         lambda p: p["sources"][next(iter(p["sources"]))].update(sha256="0" * 64)]:
            self.reject(self.signed(mutation))

    def test_malformed_duplicate_deep_and_oversized_json(self):
        for data in [b"", b"[", b"\xff", b"[]", b"null", b" " + self.bundle,
                     b'{"payload":0,"payload":1,"signature":""}',
                     b"[" * 2000 + b"]" * 2000, b"x" * (policy.MAX_BUNDLE_BYTES + 1),
                     b'{"payload":NaN,"signature":""}']:
            self.reject(data)

    def test_builder_rejects_modified_or_oversized_public_source(self):
        for source in [b"modified", b"x" * (policy.MAX_SOURCE_BYTES + 1)]:
            self.git.return_value = subprocess.CompletedProcess([], 0, stdout=source)
            with self.assertRaises(policy.BundleError):
                policy.build_bundle("ignored", self.key, revision=3)

    def test_no_authority_or_executable_return(self):
        verified = policy.verify_bundle(self.bundle, self.trust)
        self.assertEqual(set(vars(verified)), {"revision", "bundle_sha256", "reference_json"})
        self.assertIn("Unknown or current consent cannot be granted offline", policy.CHARTER)
        self.assertIn("No claim is made that all LOCI agents", policy.CHARTER)


class CanonicalPublicSourceTests(unittest.TestCase):
    def test_pinned_engine_roundtrip_if_supplied(self):
        repository = os.environ.get("ARCNET_POLICY_ENGINE_REPOSITORY")
        if not repository:
            self.skipTest("set ARCNET_POLICY_ENGINE_REPOSITORY for public-source integration check")
        key = Ed25519PrivateKey.generate()
        encoded = policy.build_bundle(Path(repository), key, revision=1)
        verified = policy.verify_bundle(encoded, policy.TrustAnchor(key.public_key(), 1))
        self.assertEqual(set(json.loads(verified.reference_json)["sources"]), set(policy.SOURCE_HASHES))
        self.assertLess(len(encoded), policy.MAX_BUNDLE_BYTES)


if __name__ == "__main__":
    unittest.main()
