# Arc complexity-graded inference review — 2026-12-01

Stacked candidate on PR #23 (1cfcadb64faa52ae9c6e5b4892dc1d9abeff17ff). No production activation.

## Root causes and corrections

- The weight-step ladder is a failure fallback, not task complexity scheduling.
  The trusted scheduler now has a deterministic planning API requiring exact installed
  model names. Unknown tasks default to STANDARD; uncertain, critical, cross-system
  and end-to-end tasks require DEEP. Graded requests pin LOCAL and do not downshift.
- Retries previously lacked a global attempt/output reservation/deadline limit.
  Every attempt now reserves requested completion tokens; legacy runs are bounded
  at 12 attempts and 8,192 reserved output tokens. The monotonic deadline bounds
  inference awaits; it does not prove remote generation cancellation or interrupt
  synchronous tools.
- REVIEW hid schemas but did not prevent hallucinated read-tool execution. Execution
  now requires membership in the exact exposed schema set, known-tool policy and
  optional server-owned authorization. The final iteration cannot execute tools
  without a subsequent model turn. The existing ethics policy itself is unchanged.
- Actual usage is separate from requested reservations. Missing usage remains unknown.

## Illustrative allocation (not actual inference)

Six LIGHT, four STANDARD, two DEEP single-attempt jobs: graded requested output
ceilings total 7,680 versus 18,432 all-DEEP, a 58.33% ceiling reduction. No claim
about actual prompt/completion usage, cost, speed or quality.

19 isolated checks passed in 0.08s using the exact pinned workflow source and
fixture provider, dispatcher and ethics API shapes. The actual repository
dependency stack, existing endpoint tests, real model inventory, physical GPU,
Ollama throughput, input context limits, and true end-to-end quality remain unverified.

## Mandatory integration gates

1. Integrate the trusted scheduler with authenticated project/locus scope from
   PR #24. Do not expose arbitrary RoutingPlan objects or caller-controlled
   authorization to HTTP clients.
2. The existing PR #23 agent endpoint lacks scoped authentication. Loopback
   binding alone does not establish multi-user authorization. Do not deploy this
   endpoint until the shared authentication and server-owned per-principal tool
   permissions are enforced. No second credential scheme is introduced here.
3. Inventory installed models on the authorized VPS; bind operator-reviewed
   model IDs to grades. No model downloads or silent fallback.
4. Run the full existing test suite, real provider and tool authorization tests,
   bounded tool cancellation tests, input/context limits and usage verification.
5. Run matched synthetic and real inference with quality, latency, token and
   timeout measurements. Use a verified DEEP model for independent final review.
6. Resolve overlap with PR #24/#26 before promotion. No automatic merge or deployment.
