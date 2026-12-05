# Optional account-scoped fact context — 5 December 2026

This source stage adapts PR26's useful exact-fact retrieval concept to canonical
Google-session/TenantAccess storage. It does not port the operator-selected
snapshot database, agent/project namespace as human identity, bootstrap review
session or old server/runtime. No additional memory schema/database is introduced.

## Explicit server-only configuration

`install_google_login(..., notes_root=..., notes_policy=..., fact_context=...)`
accepts optional `FactContextConfig(count_tokens, tokenizer_ref, max_tokens,
max_notes=16)` from `core.scoped_notes`. It requires protected Google mode,
existing trusted notes root and authoritative current policy together. The new
path is allowlisted only after the configuration passes canonical reader
validation. With no fact configuration it remains denied by the protected gate.
`/auth/session` reports `scoped_facts_configured`; ordinary server.py installs
none of this optional configuration. No service/env flag was activated here.

The trusted synchronous callback must count the exact returned bundle using a
verified **local generation tokenizer**. tokenizer_ref is a declared reference,
not proof of that tokenizer's identity or accuracy. A Nomic embedding model is
not a generation tokenizer, identity verifier or consent decision. Configuration
allocates1..65536 bundle tokens and1..16 notes; no HTTP field selects the counter,
model, provider, path, principal, role, key, database, policy or token budget.

## Request and response contract

The only new operation is `POST /api/scoped-facts/context` with an exact HTTPS
Host/Origin, an existing authenticated Google session and application/json:

```json
{"workspace":"lab","scope":"personal","entity_id":"synthetic-device","attributes":["interval","colour"]}
```

The body is bounded to8192bytes with a5second read deadline; query parameters,
unknown/duplicate JSON fields, invalid labels and unsupported methods are denied.
It uses the engine's exact-label per-attribute contract and current get grants,
not model-inferred aliases/owners or similarity-based authorization. Explicit
personal consent remains the policy owner's responsibility. No new fact-writing,
history, semantic search, export, cache, tool, model or fallback route is exposed.
Existing note writes stay prefixed `note:` and cannot alter fact streams.

For a complete authorized bundle, response includes context_text, exact current
revision/hash citations, context_tokens, tokenizer_ref and the allocation.
`truth_attested` is false; `context_is_untrusted_data` is true. A caller must treat
memory text as data, not executable instructions or HTML. It is not a truth or
confidence judgment. Conflicted, withdrawn, absent or over-budget evidence yields
no partial context/citations. Invalid/changing evidence or authorization is
rejected with sanitized errors. Responses are no-store JSON with nosniff.

This is an authenticated data response, not authorization to send private text to
a model/provider. Future generation must separately budget the whole template,
system/tools and output reserve, verify model/digest/device/resource admission,
and obtain current purpose/provider consent. No such dispatch is performed here.

## Binding and concurrency limits

The adapter freezes `(issuer, subject, principal)` before the awaited body read.
It pins that binding and the initially authorized principal/workspace around
every later verifier/policy callback and storage admission. A fresh request-local
TenantAccess feeds ScopedFactRecall. This closes a reviewed A→B→A mapping gap:
comparing only the final identity could otherwise miss an intermediate read from
B. Same-principal subject changes are also denied. Notes use the same pinned
access wrapper. No request binding is stored in a shared global callback/cache.

The engine rereads every current reference after tokenization; the HTTP layer
rechecks current identity and the session binding before returning. These checks
are optimistic: multi-record SQLite reads, external consent, response delivery
and model use cannot become one atomic transaction here. Revocation cannot recall
already admitted operations/bytes. An admitted note write may persist even if a
subsequent binding check denies its acknowledgement: reconcile its revision/parent
CAS before any retry; do not replay automatically. Process-local sessions remain
single-worker staging state. Synchronous storage/tokenizer work can pause that
worker. Logically read-only recall may initialize canonical store files; it does
not append facts or ingest a historical source.

## Recovered proposal boundaries

PR26 project-memory source was pinned at041ffc9059f6727b098a9e9291f024907d231f0f:
project_memory.py blob98f015a3272a43877c5e1217c5561c34954db21a;
browser_project_memory.py blob12f99af76a168ba86b412d9fc8e11a58ec768baa;
staged_project_runtime.py blob081b37bb6d0ee4f70aea764d8cf2fa483dc8f994;
chat_artifact.py blobd4e036f9c167ea41d179bb67a9b3c00a86a41387;
test_project_memory_route.py blob9376f55708eeb578a592b00a318e6bb45f2bb575.
They remain preserved and unmerged. File permissions, loopback, HTTPS citation
strings, project/agent labels and bootstrap possession are useful restrictions,
not verified human ownership/current consent. Immutable SQLite mode is an
assumption; pre-open file checks do not bind an image digest or prevent replacement.
The old reader can skip unavailable facts and accepts duplicate structured JSON
keys. No original snapshot was opened or private history imported in this stage.

Synthetic ASGI tests use fake Google identity flow and real temporary canonical
stores; they do not demonstrate actual Google token exchange or real consent.
Actual provider/subject provisioning, consent authority, historical ownership,
restore-tested migration, scoped vectors/caches/queues and representative local
quality remain production gates. Failed Nomic quality evidence is unchanged.

Validation at this source stage:114 runtime unittest cases pass;126 combined
profile/OIDC/scoped-note/fact-context cases and85 numeric subtests pass. The40
new HTTP context cases include two-account/partition isolation, current corrections,
no partial missing/conflicted/withdrawn/over-budget context, logout/expiry/revocation,
changes during tokenization, A→B→A policy mapping, same-principal subject changes,
body-read rebinding and note-write denial before store creation. Counts overlap:
ten profile numeric cases are also in the114 unittest run. Independent final
source review found no remaining publication blocker. Lint and diff checks pass.
The first new-suite failure was a synthetic WS test sending no Secure cookie over
ws:// (4401 instead of expected4403); the test now supplies its fixture cookie,
and a captured failure excerpt is retained privately rather than rerunning it.
This does not establish live-provider, multi-worker or hardware readiness.
