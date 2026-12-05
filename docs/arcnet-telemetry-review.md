# Telemetry status hardening — 6 December 2026, Asia/Dhaka

The shared GPU telemetry parser accepted `NaN`, `Infinity` and `-inf` through
Python's `float` parser. A direct reproduction showed strict JSON serialization
raising `ValueError` for each reading. A status response containing such a reading
can fail at serialization. This is a reproduced parser failure, not evidence that
an observed workstation failure was caused by a non-finite driver reading.

`core.gpu_telemetry._number` now rejects non-finite values as `None`. Finite zero
remains zero, finite readings remain numeric, and missing or unsupported values
remain unknown. No design capacity, utilization-to-memory estimate or another
card's telemetry is substituted. The Intel sysfs inventory walker now accepts only
exact numeric DRM card directories; connector paths cannot inflate device counts.
These changes do not install telemetry tools, initialize GPUs, alter drivers,
change clocks/power, load models or grant resource admission.

Four synthetic tests reproduce the non-finite normalization and strict JSON path,
retain finite zero and saturation alerts, and exclude duplicate connector paths.
Together with the existing actual-status/offload-observation suite, 11 tests plus
25 subtests pass. The command mock and temporary sysfs tree perform no device work.
Existing unknown-Intel-memory, stale/future/wrong-lane refusal and simulation-only
allocation assertions remain in place. This is a source/runtime-status safety
repair, not a throughput, latency, model-quality or dual-GPU benchmark.

## Continuous worker implications

Reuse the existing `agent_routing_policy` grade/budget implementation and Engine
broker contracts; do not create a second hidden scheduler. The current Engine
broker documents instance-local reservations and uncertain-provider quarantine,
not durable fleet-wide admission. ArcNet can track approved metadata jobs, but
its source profile keeps policy dispatch on hold, and release execution disabled.

Before enabling an unattended worker, qualify fresh per-device free-memory,
thermal/utilization evidence, preserve interactive reservations, bind current
issuer/subject roles and current policy/consent, fence global reservations, and
reconcile uncertain completion before reusing capacity. Responsive endpoints,
installed model counts or signed reference bundles alone cannot satisfy these
conditions. Bounded local tests may prepare update proposals; no private-history
training, automatic production upgrade, weight download, paid fallback or frozen
study rerun is enabled by this repair. Remaining deployment gates are tracked in
[Arc issue #39](https://github.com/arko-sanyal-loci/Arc/issues/39).
