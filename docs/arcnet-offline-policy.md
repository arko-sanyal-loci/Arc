# ArcNet offline policy reference bundle

`core/arcnet_policy_bundle.py` builds and verifies a bounded, signed, source-only
reference cache suitable for each LOCI agent/system consumer to verify independently.
It does not install a cache on any consumer, import cached Python, wire dispatch
checks, or establish universal execution enforcement. Distribution and per-consumer
integration remain explicit future host work.

## Public sources and credits

The allowlist contains the unchanged `LICENSE.md` notice plus `loci_engine/ethical_core.py`, `ethics.py`,
`unified_core.py`, `heat.py`, `provenance.py`, and `__init__.py` from public
[LOCI-MEMORY-ENGINE](https://github.com/arko-sanyal-loci/Loci-MemoryEngine), commit
`b697c1a64474eff81543ea2687fc3196037318a1`, tree
`98fed395f2973b3eb207d1f45e045db342fa99a0`.
These cover the philosophical spine/principles, ethical substrate, observe-only
ethics, unified-core integration, learning/provenance primitives and package
integration references. They are reference excerpts of the repository, not a
standalone executable Engine distribution or a full dependency closure.
Original source bytes and author credits, including ARKO (definitions/principles),
ARC (math formalization), and CLAUDE (session implementation), are preserved.

The exact charter `arcnet-offline-workflow/1` is newly authored ArcNet host policy
in this module, distinguished from those canonical Engine sources. Neither newer
research-only source nor private records/reports are included. The builder reads
seven fixed Git objects, never scans directories or ingests personal memories,
credentials, operational data or arbitrary attachments. It does not read a dirty
working tree. Any future source revision or charter change requires a reviewed
code/pin/schema update; a signing key alone cannot alter approved reference text.

## Trust and host integration contract

The envelope contains only a payload and Ed25519 signature. The payload contains
an exact schema version, integer release revision, pinned repository/commit/tree,
exact workflow charter and seven text/hash entries. SHA-256 pins authenticate each
source's expected bytes; a domain-separated Ed25519 signature binds all payload
fields. Unknown/missing fields, duplicate keys, noncanonical JSON, invalid UTF-8,
unexpected sources, malformed signatures and unsupported versions are rejected.
Limits are 512 KiB for serialized input and 128 KiB per source. There is no archive
extraction, embedded key discovery, remote fetch, executable deserialization or
cached-code execution.

The host must independently provision its trusted public key and initial minimum
revision outside the untrusted bundle/cache. It must protect and atomically persist
the highest accepted revision outside that cache, advancing it before exposing a
new reference. `TrustAnchor` is an explicit caller-owned input, not a persistent
anti-rollback database: resetting its floor loses rollback protection. Equal
revisions permit repeat offline reads of the same fixed policy. Signatures do not
establish freshness, current consent, key revocation status or wall-clock expiry.
If those are necessary and unavailable, stop the dependent operation. Protect
signing keys independently; this module never generates or persists production
keys. A compromised host/trust store is outside this verifier's boundary.

Example API sequence (keys and checkpoint come from the host's trusted store):

```python
from core.arcnet_policy_bundle import build_bundle, verify_bundle, TrustAnchor

# Release preparation: approved local public repository and pre-provisioned key.
encoded = build_bundle(public_repository, signing_key, revision=release_revision)
# Consumer: bounded byte input and separately provisioned public key/checkpoint.
verified = verify_bundle(encoded, TrustAnchor(trusted_public_key, persisted_floor))
# Host must atomically advance its protected floor before exposing these references.
reference_bytes = verified.reference_json
```

This API returns immutable reference bytes and verification metadata only. The
host must bound file reads *before* passing bytes to the verifier; this API does
not open consumer cache paths or manage filesystem permissions. No operational
cache is written by the API or by the tests.

Offline safety means read-only reference review. Unknown or current consent
cannot be granted offline. Side effects need separate current authorization and
actual host dispatch enforcement. Neither a valid signature, charter text,
principle, ethical score nor cached source grants execution permission, proves
identity, overrides user instructions, or makes observe-only ethics enforceable.
Consumer UI/model injection and tool authorization must maintain this boundary.

## Offline verification

```sh
ARCNET_POLICY_ENGINE_REPOSITORY=/workspace/loci-main-integration \
/workspace/arc-release-alignment-env/bin/python -m unittest tests.test_arcnet_policy_bundle -v
```

Ten tests cover a real canonical public-source roundtrip, credits, wrong/missing
keys, tampered payload/signature, validly signed rollback, external floor advance,
unknown schema/fields, unexpected/missing source paths, altered hashes/content,
exact charter version/text, booleans/floats/oversized revisions, duplicate/deep/
oversized/malformed JSON, builder source limits and reference-only return values.
The public-repository roundtrip is skipped unless its environment variable is set;
all trust-boundary tests use synthetic public fixture text and ephemeral keys.
`cryptography` must already be installed; no installation or network access occurs.

The published commit is the canonical GitHub commit, not a local integration SHA.
The builder reads its exact pinned tree object and SHA-256-pinned blobs; Git lazy
fetch/network protocols are disabled, so an incomplete local clone fails instead
of fetching. The existing license/notice is carried verbatim, with no license
change. Source-only research additions do not alter the six pinned Engine modules.

## Consumer acceptance checkpoint

`core.arcnet_policy_consumer` adds an optional reference-consumer bridge. The
operator explicitly provisions an **empty, dedicated, protected metadata database**
using `provision_consumer(connection, trust)`. This is revision/key/digest metadata,
not another personal-memory database. No bootstrap happens during normal reads;
missing, incompatible or damaged state is refused without repair. Connections
must be idle SQLite autocommit connections backed by a file, with persistent
journaling and FULL or stronger synchronization. The bridge checks these settings
and never silently reconfigures a caller's connection.

`PolicyConsumerState(connection, trust).accept_reference(encoded)` serializes
acceptance with `BEGIN IMMEDIATE`, rereads the current protected revision, verifies
the signed bundle using the higher of operator and stored revision floors, checks
same-revision digest consistency, and commits the new revision/digest **before**
returning immutable verified reference bytes. A second connection/restart sees the
same committed floor. Signature/commit failure returns no references; rollback
keeps the preceding floor. Caller-owned transactions are not committed or rolled
back by the bridge. Use a dedicated connection per consumer instance.

The host must store and protect the database and its journal/backups outside the
untrusted bundle cache, retain original encoded bundles separately, and reopen the
same database after restart. Cache loss is not permission to reprovision a floor.
SQLite durability depends on the filesystem/storage honoring its synchronization;
this API cannot prevent an administrator restoring an old database or attacker
replacing a trusted database. Protect anti-rollback state through the host's trust
boundary and backup procedures. Changing keys requires a separate reviewed
operator recovery/rotation procedure, not taking a key from an incoming bundle.

Eight owned temporary-state tests cover restart/second-connection rollback refusal,
explicit bootstrap bounds, tampering/key mismatch/operator-floor changes,
interrupted commit, corrupt/missing state, caller transactions and nondurable
settings. No private memories, external services or actual consumer state are used.
This bridge remains a reference API: no fleet cache installation, host startup
integration, freshness/revocation service, consent grant or executable policy
admission is implied. The ArcNet default dispatch hold remains unchanged.
