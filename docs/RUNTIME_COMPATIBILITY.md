# Arc 0.2.0 runtime compatibility

Comparison date: 2026-12-01 (Asia/Dhaka).

The baseline is [Arc PR #14](https://github.com/arko-sanyal-loci/arc/pull/14) at
`e2c5d73c208c581787d8756b75d2296d57bef748`. Its direct parent and dependency
is [Arc PR #13](https://github.com/arko-sanyal-loci/arc/pull/13) at
`0b3cda6be2613d5385fb591e6b2fbfefaa78dcca`. The candidate is the adapter from
the isolated review package plus the source version bump and this evidence.
Follow the stack in that order. Do not apply the adapter to PR #13 alone.

## Regression matrix

Four full suite runs per row combination, for 36 suite runs total. Every
existing test preserved its individual outcome across the comparisons.

| Tree | Python 3.11.18 | Python 3.12.14 | Python 3.13.5 |
|---|---|---|---|
| PR #13 | 20 passed, 1 failed, 3 skipped | Same | Same |
| PR #14 | 39 passed, 1 failed, 3 skipped | Same | Same |
| Arc 0.2.0 draft | 71 passed, 1 failed, 3 skipped | Same | Same |

All 32 new runtime mock tests passed each time. The existing failure is
`test_profiles_have_unique_ids_and_https_work_links`. Without the ignored
local profile file, the clean checkout has one example profile and the test
expects at least ten. Three optional canonical LOCI parity tests were skipped
with the external engine absent. The full suite is not green.

## Endurance and API compatibility

One continuous 60-second adapter run per Python version. Each run reuses
the same adapter and stagers. A round covers one overlap, one handoff, two
capacity refusals, a cancellation during load, a stale lease refusal, and
quarantine recovery. A probe timeout is injected every 64 rounds. Each
round asserts no residual allocations, reservations, fences, or worker tasks.

| Python | Seconds | Mixed rounds | Mock dispatches | Probe timeout recoveries | Leftover mock allocations / tasks |
|---|---:|---:|---:|---:|---:|
| 3.11.18 | 60.001 | 26,579 | 106,316 | 416 | 0 / 0 |
| 3.12.14 | 60.001 | 31,072 | 124,288 | 486 | 0 / 0 |
| 3.13.5 | 60.001 | 29,104 | 116,416 | 455 | 0 / 0 |

Total: 86,755 mixed rounds and 347,020 mock dispatches. Endurance results
measure control flow, not real VRAM, throughput, or hardware stability.

In each Python version, both PR #14 and the candidate completed 128 REST
requests and 128 WebSocket requests with an in-process transport, a mock
provider and a temporary read-only LOCI fixture for the LDCE input. The
startup lifecycle, provider network and work-ledger writes were bypassed.
The two OpenAPI document hashes matched before and after, ignoring only
`info.version` (changed from `0.1.0` to `0.2.0`). Arc Chat Hub direct
execution produced identical `--help` output.

## Existing long-session limitation

A matched 10,000-tick synthetic test on Python 3.12.14 found that the
existing `TierStream.log` retained 1,000, 5,000 and 10,000 transfer events
at the corresponding checkpoints, on both PR #14 and the candidate. The
planner has no retention cap. This draft preserves its behavior. Track bounded
retention separately before treating long-running planner memory as validated.

## Reproduce

Use isolated Linux environments. The matrix used pytest 9.2.0, PyYAML
6.0.4, aiohttp 3.14.5, FastAPI 0.165.0, Starlette 1.10.0, Pydantic 2.14.4,
and httpx 0.29.0. Starlette emitted the same test-client deprecation warning
on both trees. No model files or live services are needed.

```sh
# On each tree and interpreter. Repeat the suite four times for the matrix.
python -B -m pytest -p no:cacheprovider -q -ra tests/

# From the candidate checkout.
python -B -m tests.bench_runtime_endurance --seconds 60 --minimum-rounds 1000
python -B -m tests.bench_runtime_compatibility --repetitions 128
python -B -m tests.bench_runtime_compatibility --tree /path/to/pr14-export --repetitions 128
python -B app/arc_chat.py --help
```

For the log-retention check, create a one-MiB `StreamItem` at `Tier.DDR5`
in a default `TierStream`. Alternate its `forced_tier` between `Tier.VRAM`
and `Tier.DDR5` and call `step(0.14)` each time. Inspect `len(stream.log)` at
the checkpoints. Compare baseline and candidate without changing the mover.

This is an opt-in foundation only. Before wiring live generation, verify
one concrete backend can bind dispatch to the observed GPU and model lease,
enforce the byte ceiling, and positively attest teardown on the intended hardware.
