# Verified staged inference

`TierStream` and `ModelStager` still own heat, layer order, ETA, phase and
placement predictions. Their DDR5 and VRAM counters are simulated. A successful
`posix_fadvise(WILLNEED)` is a prefetch hint, not proof of cached pages or
device residency. The legacy stager queries (`target_can_load`,
`speculative_ready`, `who_generates`) remain planning APIs.

`StagedInference.status()` reports that plan under `predicted` and reports
separate backend observations under `runtime`. Observations have a monotonic
sample time and are diagnostic only. The generation path always probes again.

## Caller sequence

1. Configure one `InferenceRuntimeAdapter` per device ownership domain with a
   trusted `RuntimeBackend` and explicit per-device budgets. Subtract non-Arc
   commitments and headroom from physical VRAM before supplying those budgets.
2. Set a stable device identity and immutable artifact identity for each role.
   Construct `StagedInference` with those keys and the existing stager.
3. Drive `stager.begin()` and the existing ticks. Call `prepare_draft` before
   `generate_draft`. After the draft pass, call `stager.scaffold_done()` and
   continue ticking until the target prefetch hint.
4. Call `prepare_target`. For overlap, runtime capacity can still reject a
   plan that fits in the staging ledger. For handoff, it confirms draft
   release before starting target load. The two steps share one timeout.
5. Use `generate_target`. Only request `speculative=True` during overlap.
   Both leases are pinned and freshly verified before a paired dispatch.
   Use `runtime.unload(key, timeout=...)` for terminal cleanup or a recovery
   retry. Do not drive multiple staging cycles through the same stager at once.

Reservations are atomic within one event loop and held through load,
generation and cleanup. A lease's byte ceiling covers weights, scratch,
allocator overhead, and KV, including transient allocation. Lease ceilings
are not derived from GGUF file sizes or reduced because a probe reports
lower usage. Admission does not coordinate across processes or control
other GPU consumers. Size and enforce the ceiling in the backend.

## Failure and cancellation

- Load and generation use one monotonic deadline each, covering verification
  as well as the backend call. Cancelling the caller cancels the worker and
  invalidates readiness immediately. There is no late result publication.
- Rollback waits in the background for the worker to settle before releasing
  its lease. A still-running worker, failed rollback, or unconfirmed release
  keeps the reservation and fences new loads and generation on that device.
  Independent devices remain available. Fencing is not a preemption of
  work already dispatched.
- An unload does not race an in-flight load or generation. Cancel or await the
  owning operation first. If an unload caller times out or is cancelled, its
  cleanup continues independently. If the release itself exceeds its timeout
  or returns anything other than `True`, retry unload after the prior attempt
  settles. Cleanup is idempotent and confirmed release alone frees capacity.
- Abort and retry are explicit. Failed target admission does not silently
  unload an overlap draft. A failed target load after a completed handoff rolls
  back the target but does not restart the released draft or rewind the
  staging ledger. The caller can begin a fresh staging cycle after cleanup.
- Bounds apply to caller wait time on a responsive event loop. Python cannot
  forcibly interrupt blocking native code. A backend that never settles
  remains fenced. A real integration needs an independently controllable
  worker and a confirmed teardown path for this case. Do not treat adapter
  recreation as a way to clear uncertainty on a live device.

## Backend obligations and scope

`load` may allocate only under the supplied lease. `observe` must verify that
exact lease, correct model artifact and GPU, full weight residency, actual
resident bytes, VRAM commitment within the lease, and backend readiness.
A reachable HTTP endpoint, a model alias, a ledger entry or health alone is
insufficient. `generate` must atomically validate the lease at dispatch
(including both leases for a pair), preventing a restart or eviction between
probe and dispatch from generating on another model or CPU. `release` must
verify that all lease-owned work and allocations have ended, including any
backend operations that outlive the caller. It must not affect other leases.

No concrete GPU backend, process launcher, weight fetch, streaming transport,
HTTP or WebSocket routing change is included. The existing provisioner and
endpoints are unchanged. Only calls made through this adapter use its gate.
The mock tests validate orchestration and refusal behavior, not physical GPU
residency or a specific backend's ability to honor the byte ceiling.
