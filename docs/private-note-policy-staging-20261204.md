# Private persistent note policy — review stage

`core.file_notes_policy.FileNotesPolicy` implements the existing trusted policy
callback. It reads a fixed private JSON snapshot for every note admission. This
is account/membership/grant metadata, not a third conversation database. No
memory files, vectors, queues, sessions or personal histories are copied into it.

Nothing is enabled automatically. A trusted installer can explicitly pass
`FileNotesPolicy('/absolute/private-policy/current.json')` as `notes_policy` to
the existing `install_google_login` call, together with the canonical notes root.
The current Google issuer/sub-to-principal mapping and session consistency checks
remain mandatory. This does not discover Google accounts, grant administrator
access to private memories, enable shared chat or install a live service.

The snapshot format is exactly:

```json
{
  "format": "arc.notes-policy.v1",
  "revision": "synthetic-review-1",
  "expires_at": 0,
  "memberships": [{
    "issuer": "https://accounts.google.com",
    "subject": "synthetic-subject",
    "principal": "synthetic-account",
    "workspace": "synthetic-workspace",
    "expires_at": 0,
    "revoked": true,
    "grants": [{
      "scope": "personal",
      "operation": "get",
      "expires_at": 0,
      "revoked": true,
      "evidence_ref": "synthetic-example-not-a-consent-record"
    }]
  }]
}
```

This deliberately expired/revoked example grants nothing. Provisioning requires
verification of the actual stable Google subject and owner-authorized membership,
plus explicit current consent for each personal operation. `evidence_ref` records
the operator's provenance assertion; its presence does not authenticate a human,
validate the referenced evidence or create consent. A person named in a transcript
is not thereby an account owner. No consent collection or grant-writing endpoint
is supplied by this stage. The file is authoritative only when a trusted installer
has appointed it as the policy source and a trusted provisioning process maintains it.

The service UID must own the direct parent directory with mode 0700 and the regular,
single-link file with mode 0600. Absolute paths without traversal are required;
linked ancestors, file links, FIFOs, unsafe modes and oversized files are refused.
The validated parent is opened as a directory descriptor; the file is opened
relative to it with `O_NOFOLLOW` and `O_NONBLOCK`. No file or directory is created.
Trusted deployment ancestors, root and the service UID remain security assumptions;
these checks do not sandbox malicious same-UID/root code or arbitrary mount changes.

The entire snapshot is validated before selecting a membership: duplicate keys,
unknown fields, nonfinite times, conflicting identity bindings, repeated memberships
or grants and unsupported operations deny admission. One verified identity may have
multiple workspaces, but cannot map to multiple principals or share its principal
with another identity. Only exact `get`/`put` and `work`/`personal` grants are supported.
Snapshot and matching membership expiry are checked after parsing; individual grant
revocation/expiry is still enforced by canonical TenantAccess before storage.
Returned membership expiry is also capped by snapshot expiry, so TenantAccess's
later admission-time check cannot outlive the snapshot read by this callback.

Replace the file atomically with another private, validated snapshot when changing
policy; do not edit it in place. Every lookup rereads it, with no cached fallback.
Missing, invalid or expired replacements fail closed. An already admitted operation
may finish during revocation. An old valid policy restored from backup can revive
its grants: there is no rollback detector, distributed epoch or independent consent
service here. Keep policy recovery distinct from memory-data restoration and verify
current consent before reinstalling any policy. A file hash or revision string does
not prove freshness. Operators must update this source when external consent changes.

The snapshot is bounded at 256 KiB, 256 memberships and 16 grants per membership.
Reading/parsing is synchronous, so this remains a single-worker staging adapter,
not a measured production availability guarantee. No OAuth provider credentials,
real user policies, private histories, live imports, GPU calls or production rollout
are involved in its synthetic tests.

## Validation

Local Python 3.12: 54 focused cases pass; the combined existing OIDC/scoped-note
suite plus this adapter totals 72 passing cases. Run with the pinned scoped-note
dependencies:

```
python -m pytest tests/test_oidc_login.py tests_scoped_memory -q
```

Coverage includes fresh-instance persistence, atomic replacement, missing/malformed
replacements without stale reuse, full-snapshot validation, two-account HTTP
isolation, grant and membership revocation/expiry, downstream snapshot-expiry
enforcement, duplicate/conflicting identity bindings, strict JSON, resource bounds,
unsafe permissions and link/FIFO refusal. HTTP uses a mock Google provider with real
synthetic canonical storage. Revocation denies the next read while the stored
original remains available after a separately installed valid fixture policy.
Independent review and disposable expiry probes confirmed the bounded behavior;
none of this establishes real consent provenance or production readiness.
