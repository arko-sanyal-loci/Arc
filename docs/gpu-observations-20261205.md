# GPU memory observations — 5 December 2026

The old legacy monitor fabricated capacity when measurements failed: a mocked
NVIDIA free-memory result of zero became 12,384 MiB, and missing Intel counters
became 24,768 MiB. Its Intel path also treated activity percentage as used memory.
These observations cannot support admission, performance or cross-device pooling.

The monitor now reads NVIDIA total/used/free together and validates one bounded
counter row, preserving a legitimate zero and driver-reserved gaps. Missing,
malformed, negative, inconsistent, permission-denied and timed-out observations
produce unavailable/null values. The unverified Intel adapter returns unknown;
activity counters and advertised capacity are never substituted for free VRAM.
Legacy *_mb fields contain MiB; util/util_pct mean memory occupancy, not compute
utilization. NVIDIA index zero is a legacy display selection, not attested device
identity. Every status explicitly disclaims admission authority.

Unknown, invalid, stale, future or wrong-lane samples prevent simulated layer
movement. The layer ledger only changes labels: physical transfer is not
implemented and state now says so. The existing direction/capacity heuristic is
not validated for actual transfers; this change does not authorize it. The
separate deployment planner still requires verified profile/device evidence.

The sidebar labels memory occupancy as NVIDIA/Intel VRAM, displays Unknown for
unavailable counters, and clears the reading after failed status requests.

Validation: 92 full-runtime unittest cases (including seven observation cases
and 16 subtests) and 72 OIDC/scoped-note cases pass against engine e96ce454.
Observation tests mock every command/device read and use temporary state paths;
they exercise the actual async status function without application startup.
All inline JavaScript parses in Node; isolated mock-DOM/network checks cover
zero, null, absent, invalid/out-of-range counters and failed-fetch stale clearing.
This is not a screenshot or live-browser/hardware validation. No model calls,
private memory ingestion, service changes, downloads, pooling or physical
transfer occurred. Workstation reverse SSH was unavailable at this checkpoint;
live Intel counter verification and device backup remain pending.
