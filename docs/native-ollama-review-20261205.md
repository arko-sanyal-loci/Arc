# PR8 native metrics and media review — 5 December 2026

[PR8](https://github.com/arko-sanyal-loci/Arc/pull/8), exact head
`c063564c72ee0badfa1fd29b73e3dd47d92a2a1f`, remains preserved and unmerged.
Its native Ollama timing fields are useful. Its older server, transport and UI
must not wholesale replace the canonical protected paths. No local model,
benchmark, camera, microphone or media stream was started during this review.

## Reconciled source

Seven recovered file snapshots match these exact Git blobs, including byte counts:

| Path | Bytes | Git blob |
| --- | ---: | --- |
| app/server.py | 19875 | 5f67d6e215cc230862ce4370d85b130717b31c76 |
| app/static/arc-motion.js | 5438 | 811ccc03268d78f37c9310c0afea79671dc8659f |
| app/static/arc-sound.js | 3221 | 07739d9d494df9737bfeaeb4ebb73771d394a622 |
| app/static/arc-ui.css | 5149 | 406afe28a2a101c5f665eeace396e797d4e1bb17 |
| app/static/index.html | 27467 | 14357ca95268bb33e51c8545bef79da362fddaf1 |
| core/ollama_client.py | 10067 | b2037a34cefdcbb6fb259e77d4dd35d89074307b |
| scripts/benchmark_ollama.py | 4334 | 1577ce1db085249ebac8a2eb6e96a878ae342863 |

Original native-client SHA-256:
`998597e5d7596fb3d9e6b24fcc4d7867de7f5d84b51e3f8a59330e619779f950`.
The separately proposed CalendarMemory module already exists canonically; it is
not another new file in this seven-file PR diff. Namespaces alone are not verified
human/workspace authorization. Source presence is not proof of live deployment.

## Narrow source integration

New `core/ollama_metrics.py` carries the useful native timing distinction into an
unwired, pure metadata parser. It performs no requests, imports no clients and
creates no singleton/database. It requires the explicit exact model tag, a
reported done=true/done_reason=stop receipt and strict bounded integer counters.
Zero cached-prompt tokens are allowed; zero output or zero/missing timing means
this generation-rate measurement is unavailable, not an assumed default. Error,
truncation, mismatched model and inconsistent server durations are rejected.
No prompt, answer, user identifier or shared last_stats is retained.

For N output tokens, server evaluation duration E nanoseconds and caller-observed
whole-request duration W nanoseconds, it exposes two distinctly named rates:

- Server evaluation throughput: N × 1e9 / E tokens/second.
- Observed output throughput: N × 1e9 / W tokens/second.

For synthetic N=100, E=1 second and W=2 seconds these are 100 and 50 tokens/second.
They answer different questions. This example is not a GPU benchmark. No rounding
occurs in the library; presentation may round without replacing retained counters.
The parser does not compare wall/server durations from independently supplied
clocks as proof of causality or measurement authenticity.

Caller responsibilities remain HTTP success, strict bounded JSON decoding, a
complete valid stream and monotonic timing from before request to after body
completion. A terminal dictionary alone cannot prove these. Exact model text
also cannot prove a manifest digest, physical device, full residency, quality,
consent or authorization. No request budget, output correctness, tool semantics
or private disclosure is admitted by successful parsing. Existing engine
route_policy/dispatch_checks and all scoped runtime/quality gates still apply.

## Remaining PR8 findings

- Original missing eval_count defaults to0, eval_duration to1nanosecond and model
  to the requested name. Missing counters can therefore fabricate extreme rates
  instead of proving a valid measurement. Strict completion/typed-counter checks
  are missing in both chat paths. The new pure parser replaces those assumptions
  as a reusable contract; the original transport is not activated or copied.
- Streaming ignores content carried in the terminal chunk and can end without
  any terminal receipt. A shared singleton last_stats is overwritten/reset by
  concurrent streams. Future integration needs a request-local terminal result,
  exact full-stream validation and uncertainty/cancellation fencing before reuse.
- Original benchmark sorts native decode timing against compatibility whole-
  request timing, with fixed native-first order. Loading, prefix/prompt caching,
  first-listed/guessed model, backend options and unmatched denominators confound
  a speed comparison. Advertised throughput targets are not observed results.
  A future matched protocol must freeze digest/lane/context/prompt/options, retain
  both timing measures, randomize/counterbalance order and preserve every failure.
- GET /api/benchmark starts generation and accepts limits without a demonstrated
  resource/consent boundary. Do not expose it by porting the old server. Current
  protected login/media guards and fail-closed legacy routes must remain intact.
- Motion assets and synthesized Web Audio cues are visual/audio output. Sound is
  initially disabled; initial reduced-motion disables particle startup. Dynamic
  preference changes/cleanup and safe text rendering still need review. Some model,
  answer and error strings are inserted as HTML. These assets do not implement
  camera/mic selection, recording consent, music ingestion or streaming analysis.
- Global calendar endpoints and recovered UI must not revive shared-memory access.
  Canonical loopback administrator media quarantine is not verified end-user
  Google consent or a way to access Roza's private memories. New camera/mic features
  still need explicit device selection, purpose, visible start/stop and revocation.

Independent source review corroborated these findings. All 104 runtime unittest
cases and 72 OIDC/scoped-note checks pass against pinned engine e96ce454. Twelve
new metrics cases use synthetic receipts only, including missing/invalid counters,
exact model/terminal fields, bounds, distinct request snapshots and no content
retention. Lint and diff checks pass. No hardware performance was measured.
No service changes, model pulls, private ingestion, production profile, main merge,
Billo/Evolution deployment or live media activation follows from this module.
