# Arc command center — dispatch and infrastructure contract (2026-12-01)

Status: isolated planning prototype, not a running job service. Integrate into the existing chat UI only after reconciling Arc PR #23 (governed agent workflow) and PR #24 (authenticated scoped runtime). Do not overwrite either branch.

## Chat interaction

A compose control offers recipient: Public Agency (public read/research), User Admin (authenticated operator approval or decision), Arc Director (orchestration), or registered Module (capability-scoped worker). The sender's position is resolved on the server from authenticated identity; selecting a recipient cannot elevate privileges. A separate execution choice is Foreground, Background, or Auto (recipient chooses within approved scope). Explicit user mode wins. Public agency receives only approved public data. Module names resolve to a server-owned registry.

Foreground shows progress in chat. Background must persist a job before acknowledging it; return job ID, recipient, operation, scope, queued time, mode, and cancel/status controls. Notify the requesting user immediately on accepted background dispatch and again on blocked, failed, approval-needed or completed transitions. Auto resolving to background requires the same receipt. Never imply a proposal was queued. Keep notifications durable even after the UI disconnects. Show reason and request approval if switching from explicit foreground to background.

## Single-operation director

Chat -> authenticated task envelope -> LOCI GovernanceGate observation / existing enforcement -> approval and capability checks -> durable job/outbox -> build once -> signed artifact + manifest -> per-node stage/verify/apply workers -> ACK ledger -> chat notification. Preserve existing consent semantics; never substitute claimed intent or model-generated approval for operator authorization. No new enforcement thresholds in LOCI ethics shadow path. A job binds idempotency key, artifact digest, action, approved target set, requester, approver, expiry and capability; replays must be idempotent and not run duplicate builds. Reject mismatched approval and changed targets/digests. Distinguish planned, approved, queued, running, staged, verified, applied, acknowledged, failed, quarantined and cancelled. Record per-node evidence, not global success on partial completion.

## KVM standby and clocks

The new KVM VPS is a candidate standby until its identity and health are verified. Read-only inventory first. Use one authoritative writer, immutable SQLite backup snapshots or signed ordered event deltas, durable per-target outbox, checksum/signature validation, SQLite integrity/foreign-key checks, Glassbox chain verification, schema compatibility, disk capacity and rollback baseline. No direct live DB file copy, automatic promotion, bidirectional sync, remote execution by public agency, or destructive updates. Stage on standby without replacing live state. Require an authenticated approval binding artifact hash and target before applying. Report the actual acknowledgment and preserve the last known good copy; quarantine corrupt or incomplete payloads.

Use a monitored chrony/NTP client on each VPS and workstation, with multiple trusted time sources. Prefer independent upstreams; optionally a restricted internal time relay, not a single mandatory time server. Keep UTC timestamps, monotonic local durations and version vectors/sequence IDs for causal ordering. Never treat NTP as a replacement for causal ordering. Proposed initial clock gate: alert on absolute estimated offset plus uncertainty above 100 ms, suspend new replication applies above 500 ms or unsynchronized/unknown clock; calibrate with observed infrastructure. Do not step a live database clock automatically. Existing source event time, last observed time, updated time, restore time, delta generated time, received time, applied time and acknowledged time are distinct fields; missing values stay null. Never replace historical time with ingestion or restoration time.

## Heat propagation

LOCI node_sync_daemon currently detects content_hash/updated_at changes, uses last-writer-wins heat, and generates serialized deltas without proven delivery. Arc EngineSync records a local heartbeat/database summary, not a cross-VPS replication acknowledgment. Existing thermal_gradient is local semantic conduction. Transport and causal heat reconciliation are separate: record immutable reinforcement events with unique IDs, origin sequence, source observation time, policy version and weight; deduplicate and apply exactly once, recompute heat as of a defined timestamp with a single decay anchor, preserve status lattice and original event time. Test delayed, duplicate, reversed and concurrent events before changing production heat logic. No claim of synchronized clocks or live replication until observed.

## Acceptance tests and handoff

- Isolated planning contract: 18 CPU tests passed; compileall passed (no network/DB or app server).
- Integrate authenticated UI selector, server-validated data classification, registry, existing approval and scoped-runtime adapters; add durable queue, notifications and restart/idempotency tests.
- Verify foreground/background/Auto, authorization boundaries, absent/double approvals, cancellations, queue receipt after commit, notification persistence and no false success.
- Laptop Codex: review LOCI PR #17 plus historical observe-only ethics and unified ethics/learning/store patches. Compare against LOCI #16, restore only missing tests. Run full package suites with synthetic fixtures, no live credentials. Test heat event replay, timestamp separation, clock skew, corruption, interruption and recovery.
- Arc integration references: PR #19 (VPS/provenance), PR #23 (agent workflow), PR #24 (scoped runtime); use existing app/server.py, app/static/index.html, core/tool_dispatcher.py, core/engine_sync.py and authenticated agent adapters. No automatic merge or production deploy.

This prototype plans routes only. It is not an auth system, queue, notifier, time server or deployment engine.
