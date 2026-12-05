# Measured workflow gains — 5 December 2026

**Native parallel validation reduced median completion time by 38.3%** in this small Cloud CPU test. The scratchpad tool showed no additional measured speed or quality benefit. Keep parallel execution for independent work; use an optional bounded planning tool when it adds useful structure.

| Condition | Median | Observed range | Declared suite checks |
|---|---:|---:|---|
| Serial | 6.60 s | 6.50–9.48 s | All passed each run |
| Parallel, 3 jobs | 4.07 s | 3.98–5.21 s | All passed each run |
| Public-plan tool + parallel | 4.17 s | 3.73–4.74 s | All passed each run |

Three repetitions per condition, balanced execution order, no discarded warm-up or failed run. Each repetition ran the same 142 runtime, 115 scoped-OIDC and 7 permission-card checks: 264 declared check executions, not 264 independent research examples. All 9 repetitions passed. Paired parallel/serial speedups were 1.82×, 1.66×, 1.60×; median paired speedup 1.66× differs from the ratio of medians.

## Optional planning tool overhead

The official Sequential Thinking 2.2.1 package was installed only in a new isolated measurement folder with lifecycle scripts disabled; npm lock integrity was retained. Node 24.22.3 and Python MCP client 1.30.0 completed a real stdio handshake and advertised-tool check. No CLI/global configuration, app tool registry, database, service or provider routing was changed.

The warm tool received two **prewritten public task checklists** per planning condition, not model-generated private reasoning. Six calls had median latency 5.24ms. Cold server start/discovery cost 0.560s separately. Tool-schema JSON was 2,896bytes; six argument packets totaled 1,437bytes and results 2,154bytes. Those are logical JSON bytes, not exact transport traffic or billed tokens. History was configured with a cap of 64, logging disabled; a public canary did not appear in stderr. The MCP connection was reused, so cold-start cost is excluded from warm condition times.

Plan+parallel's median was about 97ms above direct parallel. Observed ranges overlap and n=3 is too small for significance or stable-tail claims; do not infer that the scratchpad itself improves reasoning from these timings.

## Context aggregation

Across all 9 runs, raw child logs were 199,544UTF-8 bytes versus 4,036bytes for fixed task/status/count/duration/log-hash summaries: **98.0% smaller**. Raw logs remain preserved and retrievable. This filtering can also be used serially; it is separate from the scheduling gain. It preserves the declared completion contract, not every log fact or arbitrary semantic recall. Planning metadata/calls are additional overhead and are not included in that reduction. No 8–10% semantic quality-loss bound, model-token or Cloud-credit saving is established.

## Reproducibility and limits

Frozen protocol SHA256 `d27403a41b7d9845d76f6a39099c117750d73659e8c7672376f0428a70b9bfb7`. Arc tree`ef5ca8533ba473e6e747cbf052eb99610a8193cf`, Engine tree`2e4e32e24ea856d5e5e52e97e02a6da2f1e26752`; tracked source remained unchanged. Each child had a fresh private HOME/cache location and no provider credentials. No model API calls, GPU jobs, private corpus, new weights or frozen-study reruns occurred. Cold filesystem/import caches, CPU contention and scheduler variation remain possible effects despite balanced ordering. These are already-exposed software tests, not independent answer-quality or native subagent-inference comparisons.

Results, exact executed harness, frozen protocol and package lock are included here. Raw-log hashes are retained; the full raw-log archive remains in the operator review workspace. The executed harness contains paths for this recorded Cloud snapshot; other hosts must use a separately identified configuration rather than claim these timings. No automatic deployment or dependency promotion follows.

Primary setup sources: [Sequential Thinking](https://github.com/modelcontextprotocol/servers/blob/main/src/sequentialthinking/README.md), [OpenCode tools](https://opencode.ai/docs/tools/), [Claude agent teams](https://code.claude.com/docs/en/agent-teams). These explain tool/orchestration behavior, not the measured numerical result above.
