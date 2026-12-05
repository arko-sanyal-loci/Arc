# Opt-in canonical note staging — 4 December 2026

Arc's Google login foundation on main still blocks shared chat/profile/MCP/WebSocket
operations. This candidate adds only two explicitly installed POST APIs:
`/api/scoped-notes/read` and `/api/scoped-notes/write`. It does not activate them in
`app/server.py`, replace project-memory snapshots, ingest archives or launch a UI.

A trusted installer may pass `notes_root` and `notes_policy` together to
`install_google_login(...)` in protected Google mode. The callable policy must
return authoritative current LOCI AccessPolicy/Grant objects per issuer, subject
and workspace. Do not use the synthetic fixture authority for real users. Google
stable issuer/sub is resolved through the existing session; the current principal
must still match it. Request owners, emails, roles and paths are not accepted.
Persistent consent administration and verified real Google client/callback setup
are still deployment prerequisites; email similarity does not establish consent.
An optional private file-backed implementation of this policy callback is described
in [private-note-policy-staging-20261204.md](private-note-policy-staging-20261204.md).
It persists operator-provisioned grants without creating another memory database;
it does not collect or independently verify consent and is not enabled by default.

Bodies name `workspace`, `scope` and `record_id`; writes also require bounded `text`
and explicit `expected_parent` (null only for create). Canonical storage is the
existing LOCI TenantStore via TenantAccess, not another profile database. Note IDs
are restricted to a `note:` namespace. Reads use the get grant and checked current
revision metadata, not history permission. Corrections append with parent CAS;
reads return the exact current text with revision/parent/hash/time citation.
Neither hashes nor metadata establish truth, authorship or verified outcomes.

Both endpoints require exact HTTPS host/origin, session, current scope grant and
bounded JSON; responses disable caching. Revocation blocks the next admitted read
or write without deleting memories. An external policy change cannot atomically
cancel already admitted work; no distributed cancellation guarantee is claimed.
Unexpected write errors require reconciliation, not automatic replay.

Current runtime remains single-process review only. Sessions are process-local and
restart revokes them. Synchronous SQLite/admission calls can pause this async
worker for its lock timeout (up to five seconds); this candidate does not establish
production availability, policy-thread safety or a multiworker session service.
The host/service OS user remains trusted. No embeddings, model, cache, queue,
export, backup endpoint or cloud fallback is introduced.

## Reproduction and evidence

Install `requirements-scoped-notes.txt` in a disposable environment and run:

```
python -m pytest tests/test_oidc_login.py tests_scoped_memory -q
```

The file pins the engine prerequisite in PR28 at
`e96ce4540587264ae8214404825c345c7dfe3472`, including checked current-record reads,
opt-in coordination delivery tracking, the bounded corpus review exporter and
attempt-bound scoped reflection candidates. This candidate also reconciles the
main-side broker/proxy package and embedding/authentication repairs. None of the
exporter, reflection, broker, proxy or scoped-fact APIs is called or activated by
these notes routes. The current engine source passes 990 tests / 110 subtests
(eight cloud Ollama skips), eight isolated proxy tests and the existing 72 Arc
OIDC/scoped-note checks.
The broker additionally denies ambient recall, makes no constructor warmup,
requires explicit per-device estimates and quarantines unknown completion rather
than releasing/retrying it. Speculative dispatch is disabled pending scoped fencing.
These are legacy public-diagnostic safeguards, not a private dispatcher. Broker
coverage remains 18 cases / 23 subtests. The workstation independently passed
26 reflection and 18 broker
tests on local Python3.14 CPU;
these are synthetic authorization tests, not GPU or production validation.
The new opt-in fact reader derives separate record keys for each exact entity and
attribute, requires complete current evidence, counts rendered citations and
rechecks revisions/authorization after tokenization. Its 11 focused cases / 18
subtests use temporary synthetic stores; it does not attest truth or provide
atomic cross-record/consent admission. Notes routes remain unchanged and disabled
by default; this pin does not activate fact recall, migrate memories or improve
the earlier failed Nomic quality gate.
This aligns source versions only: Arc does not install or enable the coordination
bus, delivery callbacks, legacy services or a history/key migration.
It freezes this test environment, not a production deployment or complete Arc lock.
The dedicated CI job checks Python 3.11 and 3.12 separately from existing unittest
coverage; tests are not silently skipped when LOCI is absent.

Local Python 3.12: 18 passing tests (8 existing login cases, 10 scoped-note cases),
with mock Google provider and real canonical synthetic storage. This verifies same
record ID isolation for two accounts, work/personal/workspace separation, current
revocation, correction CAS including concurrent creates, citation hashes, malformed
requests, expiry/logout and bounded slow body handling. A quiescent fixture copy
restores the right owner's record; copied foreign storage is rejected and restoring
data does not restore a revoked grant. This is not a live or concurrent backup
procedure. No real Google token signature exchange, real-user memory, live service,
GPU call, public deployment or performance guarantee was tested.
