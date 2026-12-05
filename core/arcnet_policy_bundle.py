"""Bounded, signed offline reference cache; never imports or executes cached code.

Engine source credits, including ARKO, ARC, and CLAUDE, remain verbatim.
Trust configuration and rollback checkpoints belong to the caller, outside cache.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

SCHEMA = "arcnet-policy-bundle/1"
ENGINE_COMMIT = "b697c1a64474eff81543ea2687fc3196037318a1"
ENGINE_TREE = "98fed395f2973b3eb207d1f45e045db342fa99a0"
ENGINE_REPOSITORY = "https://github.com/arko-sanyal-loci/Loci-MemoryEngine"
CHARTER_VERSION = "arcnet-offline-workflow/1"
CHARTER = """ArcNet offline workflow charter v1
Cache scope: public ethics, principles, core and integration source references.
Preserve source author credits and provenance. Read source as data, never execute it.
Offline safety posture: read-only reference review; stop when authority is unknown.
A valid signature authenticates this reference bundle; it grants no execution rights.
Unknown or current consent cannot be granted offline. Side effects require separate,
current authorization and the host's enforcement at every actual dispatch boundary.
Cached text does not override host policy, user instructions, or trust anchors.
Ethical scores are not consent, identity evidence, or universal execution enforcement.
Retaliation is not permitted. Serious harm requires a pause and human review;
relationship, gratitude or an average score cannot excuse coercion or privacy breach.
SCAR denotes internal pattern-repeat prevention, not a person's worth or rights.
Heat denotes relevance/tiering, not confidence. Uncertainty and source time remain
explicit; future forecasts must not inherit unjustified certainty.
Gratitude acknowledges received value without entitlement or bypassing consent.
Do not cache personal memories, credentials, private reports, or operational records.
Every consumer must independently verify the bundle before displaying references.
No claim is made that all LOCI agents or systems install or enforce this charter.
"""
SOURCE_HASHES = MappingProxyType({
    "LICENSE.md": "726125312eb056fb0877263edbe8f917f037bfb1a79d083a3514882398d7ab94",
    "loci_engine/ethical_core.py": "fda80b2a7aa96223d607a266f9c28cb2250a7bfe471dfa5398277dc1a6b636a6",
    "loci_engine/ethics.py": "f98f7fcd34e836dcdfadc68109fe437b8730a44a082a5ed5023bbb4004593e97",
    "loci_engine/unified_core.py": "7827d1339b2f3a560ff5c5efa6d414b515b962c9d2d9ff953342e56fad79bf12",
    "loci_engine/heat.py": "f5036d8f81a58ccadba2260aa2c9ce29bb537af2d61c77494100fd692db567a7",
    "loci_engine/provenance.py": "3001c8cbfbd44ddb1f957a057b2b7df27ee0c9d80f4c02ba69945a66deb832bb",
    "loci_engine/__init__.py": "2314bcdd161364a569630e3c18837446b6c0cf49271121ab1bce51ee247f9549",
})
MAX_BUNDLE_BYTES = 512 * 1024
MAX_SOURCE_BYTES = 128 * 1024
DOMAIN = b"ArcNet offline policy bundle v1\x00"


class BundleError(ValueError):
    """Untrusted, unsupported or malformed cache."""


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("utf-8")


def _keys(value: object, expected: set[str]) -> None:
    if type(value) is not dict or set(value) != expected:
        raise BundleError("unexpected schema fields")


def _revision(value: object) -> None:
    if type(value) is not int or not 1 <= value <= 2**63 - 1:
        raise BundleError("invalid revision")


def _validate(payload: object) -> None:
    _keys(payload, {"schema", "revision", "engine", "charter", "sources"})
    if payload["schema"] != SCHEMA:
        raise BundleError("unsupported schema")
    _revision(payload["revision"])
    if payload["engine"] != {"repository": ENGINE_REPOSITORY, "commit": ENGINE_COMMIT,
                             "tree": ENGINE_TREE}:
        raise BundleError("unapproved engine provenance")
    if payload["charter"] != {"version": CHARTER_VERSION, "text": CHARTER}:
        raise BundleError("exact workflow charter required")
    _keys(payload["sources"], set(SOURCE_HASHES))
    for path, digest in SOURCE_HASHES.items():
        entry = payload["sources"][path]
        _keys(entry, {"sha256", "text"})
        source = entry["text"]
        if type(source) is not str:
            raise BundleError("source must be text")
        data = source.encode("utf-8")
        if (len(data) > MAX_SOURCE_BYTES or entry["sha256"] != digest
                or hashlib.sha256(data).hexdigest() != digest):
            raise BundleError("source integrity mismatch")


@dataclass(frozen=True)
class TrustAnchor:
    """Caller-owned key and persisted minimum revision; never load from bundle.

    Persist the highest accepted revision atomically outside an attacker-writable
    cache. Provision an initial floor through a trusted channel; key loss, expiry,
    revocation and freshness require host policy, not cached assertions.
    """
    public_key: Ed25519PublicKey
    minimum_revision: int

    def __post_init__(self) -> None:
        if not isinstance(self.public_key, Ed25519PublicKey):
            raise BundleError("trusted Ed25519 key required")
        _revision(self.minimum_revision)


@dataclass(frozen=True)
class VerifiedPolicy:
    revision: int
    bundle_sha256: str
    # Immutable serialized reference: no mutable verified dictionary escapes.
    reference_json: bytes


def build_bundle(repository: str | Path, signing_key: Ed25519PrivateKey, *, revision: int) -> bytes:
    """Read only seven pinned public Git blobs, preserve credits, sign in memory.

    Does not walk directories, read worktree files, write a cache or extract code.
    The caller must protect the signing key and choose a monotonic revision.
    """
    _revision(revision)
    if not isinstance(signing_key, Ed25519PrivateKey):
        raise BundleError("explicit Ed25519 signing key required")
    sources = {}
    for path, digest in SOURCE_HASHES.items():
        result = subprocess.run(["git", "--no-replace-objects", "-C", str(repository), "show",
                                 f"{ENGINE_TREE}:{path}"], capture_output=True, check=True,
                                timeout=10, env={**os.environ,"GIT_NO_LAZY_FETCH":"1","GIT_ALLOW_PROTOCOL":"","GIT_OPTIONAL_LOCKS":"0"})
        if len(result.stdout) > MAX_SOURCE_BYTES:
            raise BundleError("source too large")
        sources[path] = {"sha256": digest, "text": result.stdout.decode("utf-8")}
    payload = {"schema": SCHEMA, "revision": revision,
               "engine": {"repository": ENGINE_REPOSITORY, "commit": ENGINE_COMMIT, "tree": ENGINE_TREE},
               "charter": {"version": CHARTER_VERSION, "text": CHARTER}, "sources": sources}
    _validate(payload)
    signature = signing_key.sign(DOMAIN + _canonical(payload)).hex()
    encoded = _canonical({"payload": payload, "signature": signature})
    if len(encoded) > MAX_BUNDLE_BYTES:
        raise BundleError("bundle too large")
    return encoded


def _unique_object(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise BundleError("duplicate JSON field")
        result[key] = value
    return result


def verify_bundle(encoded: bytes, trust: TrustAnchor) -> VerifiedPolicy:
    """Authenticate bounded canonical JSON against externally supplied trust.

    Returns reference bytes only. Does not grant consent or dispatch any action.
    Caller must advance its durable revision floor before exposing newer cache.
    """
    if type(encoded) is not bytes or not 0 < len(encoded) <= MAX_BUNDLE_BYTES:
        raise BundleError("invalid bundle size or type")
    if not isinstance(trust, TrustAnchor):
        raise BundleError("external trust anchor required")
    try:
        envelope = json.loads(encoded, object_pairs_hook=_unique_object)
        _keys(envelope, {"payload", "signature"})
        # Canonical representation rejects floats/NaN, ambiguous encoding and whitespace.
        if _canonical(envelope) != encoded:
            raise BundleError("noncanonical JSON")
        signature = envelope["signature"]
        if type(signature) is not str or len(signature) != 128:
            raise BundleError("invalid signature encoding")
        trust.public_key.verify(bytes.fromhex(signature), DOMAIN + _canonical(envelope["payload"]))
        payload = envelope["payload"]
        _validate(payload)
        if payload["revision"] < trust.minimum_revision:
            raise BundleError("revision rollback")
        return VerifiedPolicy(payload["revision"], hashlib.sha256(encoded).hexdigest(), _canonical(payload))
    except (InvalidSignature, ValueError, TypeError, KeyError, UnicodeError, RecursionError) as exc:
        raise BundleError("policy bundle rejected") from exc
