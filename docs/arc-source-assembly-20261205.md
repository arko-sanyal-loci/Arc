# Arc source assembly and existing-store reads — 5 December 2026

This review assembles Arc PR36 catalogue source (24ace282/treeb9a2e97f) and PR37
OptiX source (376dc855/tree153d9da9), both originally based on scoped notes/START/
permission-card PR34. The earlier combined-tree compatibility check is preserved.
No GitHub pull request was merged; no installed package, service, private database,
OAuth configuration or model state is changed by this source assembly.

The exact staged Engine dependency is now
`1c87c36b883278e2e5f7d4c6a128abd6120544a0`, tree
`2e4e32e24ea856d5e5e52e97e02a6da2f1e26752` (EnginePR38).
Both fact-reader constructors and the note-read operation force existing_only=True.
The browser cannot opt out. Reads never provision a missing database/schema;
authorized explicit writes retain the existing canonical create/write path.
An uninitialized store produces the existing generic HTTP409 storage-unavailable
response, with no text/context/citations. A missing record in an initialized store
still returns404. Clients must handle that cold-store state without write/retry
loops. No implicit database migration or third shared memory database is added.

The first integrated scoped suite retained four failures where older expectations
assumed reads initialized missing stores. Those expectations now explicitly verify
409 and no new paths; an authorized write followed by a missing-record404 and
successful existing-record read is separately covered. Current get/put, issuer/sub,
revocation, account remapping, CSRF/origin and exact revision guards remain.

Validation on Cloud CPU Python3.12 with the exact Engine source tree selected:

- 115 synthetic OIDC/scoped-memory cases passed.
- 142 isolated runtime unit cases passed.
- 3 private-media route cases passed; known pytest-asyncio fixture-scope deprecation
 warning retained. No camera or microphone was acquired.
- 7 Node permission-card mocks passed, including no-acquisition denial/revocation.
- Catalogue regenerated deterministically from the reviewed Engine Git tree without
 importing modules or runtime histories:108 unique records,81 tracked source files,
 13 research areas,9 supplied papers and5 components. New CAL and MCP source appear
 with review/deployment limits. Original paper metadata/credits are unchanged.
- Headless Chromium checked desktop1440x1000/mobile390x844 under deployment CSP:
 all108 records, filters/search/empty state/full titles, memento, no horizontal
 overflow/CSP errors/external requests. No-JS and failed-load memento retention,
 literal injection rendering and unsafe-link rejection also passed. This is local
 browser validation, not public hosting. Validation JSON binds the catalogue hash.

Raw test and browser receipts remain owner-private in the Cloud workspace. These
checks use synthetic accounts and temporary stores, not actual Google identities,
consent or private history. They do not qualify installed-device behavior, combined
GPU load, learned-model quality, token savings or a public MCP endpoint. The OptiX
adapter stays optional; its older hardware receipt remains a separate result.
Real identity/purpose grants, migration/restore, scoped durable dispatcher, current
quality gates, hosting access and authorized release rollout remain necessary.

## Initial push-CI failure and deterministic test repair

At assembled headdcadb7c1, PRCI47526161847 passed but pushCI47526159390 failed
unitPython3.12, job145693059264. The encrypted-cache tamper fixture used a10ms
real-wall-clock TTL. Its file was absent immediately after put/prune, before
tampering; no cache-write warning was logged. Advancing a synthetic clock20ms
during sync deterministically reproduces legitimate post-write expiry/pruning.
This identifies a timing-dependent fixture assumption; CI did not measure fsync
duration, so a specific observed filesystem delay is not claimed.

The test now holds wall time until its explicit expiry step and advances to a
finite time beyond the deadline. Tamper rejection and expiry cleanup assertions
remain; runtime cache code/TTL/security behavior are untouched. All142 unit tests
pass locally after the test-only repair. Initial failure evidence is retained;
new-head CI must pass before publication verification.
