# Arc integration boundaries — 5 December 2026

The current source stages separate three jobs: identify and authorize the user,
retrieve that user's current evidence, and dispatch an approved model request.
The first two have synthetic staging checks. They do not authorize the third.
Production identity/consent configuration, workstation access and measured local
quality remain prerequisites for private runtime rollout.

```mermaid
flowchart TD
    A[Google issuer and subject] --> B[Current workspace and consent policy]
    B --> C[Canonical user and work or personal partition]
    C --> D[Current exact facts and revision citations]
    D --> E[Bounded evidence bundle]
    E -. future integration .-> F[Full prompt budget and dispatch authorization]
    F -. planned .-> G[Fixed local model and backend-attested device lease]
    G -. planned .-> H[Current authorization before reply]
```

The solid retrieval path describes optional staging interfaces, not a configured
live login. The dotted dispatch integration is still pending. No new database or
project-labelled copy of personal memories is needed to bridge it.

| Source | Useful work to retain | Boundary before incorporation |
| --- | --- | --- |
| Arc PR34 a509aab6 | Request-bound issuer/subject/principal, current policy, canonical fact citations, no partial context | Real provider configuration and ownership-reviewed ingestion are still required |
| PR26 041ffc90 project recall | Explicit fact selection, source provenance, ambiguity rejection, operator-curated read-only snapshot; synthetic fixtures | Project/locus namespaces do not establish individual identity, personal consent or current canonical revisions |
| PR26 fixed runtime bridge | Local-only fixed target, no tools, no cache or implicit provider fallback | Adapt to the current request contract and enforce dispatch/reply authorization; backend readiness is separate from user authority |
| Canonical inference runtime | Lease readiness observations, bounded execution, cancellation cleanup and quarantine | Real backend resource observations and local model-quality evidence; fixture success is not GPU measurement |
| Current fact-context tokenizer | Token count for the exact returned evidence | Count the complete serialized model request, including system/history/user framing and output reservation, before dispatch |

PR26's staged runtime checks `request.private_project_memory` at
`core/staged_project_runtime.py:26`. Arc a509aab6's `CompletionRequest` at
`core/api_provision.py:357` has no such field. A compatible request passing the
preceding local/non-streaming/no-cache checks would reach an attribute lookup
failure before dispatch. Adding a truthy flag would only fix shape compatibility;
it would not establish authorization.

The recovered bridge's response checks at lines35–38 also accept the response
class/provider/model shape without rejecting its optional `error` or error
`status`. That is source-level missing validation, not an observed live response.
Define successful completion and bounded terminal output before private dispatch
is implemented. Backend artifact/device assurance must come from the lease
contract, not equality of a model-name string. The existing generic provider
fallback path must not be used for a private Intel job: local processing
permission does not authorize cloud fallback.

The project snapshot reader at PR26 `core/project_memory.py` selects an
`arc-project:<project>:<locus>` namespace. Its five reviewed source/test blobs
were checked against exact Git blob hashes and SHA256 without importing the
recovered modules. The project fixture's route checks are not evidence of a live
user-scoped implementation on current Arc.

Next integration acceptance requires the same pinned principal/workspace/scope
through recall, prompt construction, dispatch and reply; current grants at the
defined admission boundaries; canonical revision provenance; full-prompt budget;
fixed operator-approved local target; tools/caches/fallback disabled for the
private lane; cancellation/timeout cleanup; and no private prompt in logs. Tests
must cover denied and changed bindings, unavailable leases, over-budget prompts,
backend failure and late replies. External consent changes cannot retroactively
recall bytes already admitted to a model; document that limit rather than promise
atomic revocation across independent systems.

This is source review and an integration blueprint. No recovered code execution,
new runtime endpoint, private-data import, model call, service activation, merge,
deployment or change to the failed compression-quality gate occurred.
