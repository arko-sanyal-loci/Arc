# Arc changelog

## Unreleased

- Add durable staged tool proposals and explicit authorization metadata.
- Add isolated Chromium search/fetch tools with URL, credential and SSRF guards.
- Synchronize bounded browser evidence into request scratch state.
- Add fact-locked writing/reflection components and concise-output boundary.
- Expose governed browser tools through the existing MCP endpoint.
- Add focused governance, browser-security and writing tests.
- Add Google research guidance and shadow-only category-adaptation research notes.
- Record measured before/after evidence and known deployment limitations.

## 0.2.0 — draft, not released

### Added

- Opt-in inference runtime adapter for the PR #14 tier-stream planner.
- Per-device VRAM reservations, a readiness check tied to the model artifact,
  GPU, and lease, and verified draft-to-target handoff.
- Bounded waits for cancellation and timeouts, rollback, and GPU quarantine
  when release cannot be verified.
- Mock lifecycle tests and a repeatable compatibility endurance benchmark.

### Clarified

- Staging placement and ETA are predictions. GGUF prefetch is advisory. Neither
  proves GPU residency or authorizes generation.

### Compatibility

- Core Arc and Arc Chat Hub share a source version. Their OpenAPI metadata
  changes from `0.1.0` to `0.2.0`. Server routing and provider fallback are
  unchanged. No concrete GPU backend or LOCI storage change is included.
- Review [compatibility results](docs/RUNTIME_COMPATIBILITY.md) and the
  [runtime contract](docs/INFERENCE_RUNTIME_ADAPTER.md) before enabling a backend.
- This draft depends on Arc PR #14, stacked on PR #13. No release tag is created.

## 0.1.0 — previous source version

- Existing Arc and Arc Chat Hub API metadata before the runtime adapter.
