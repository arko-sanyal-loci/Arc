# Arc provenance and credit

## Credits for this stage

- Arko Sanyal: Arc/LOCI concept, requirements, repository ownership, and the
  direction for a private VPS inference service, model training, telemetry,
  compression, and continuous provenance.
- Codex: implementation of the separate Control Center, bounded request
  compression, key-file loading, and work-event hash chain in this change.
- LOCI Memory Engine: source of the deterministic TF-IDF compressor copied to
  `core/context_compressor.py`; keep its upstream source linked when revising.
- LOCI Memory Engine `loci_engine/heat.py` and ADR 0001: source of the unified
  HOT/VRAM boundary at 0.70. LOCI `AUTHORS.md` credits Arko Sanyal for the
  architecture, Arc for heat math formalization and `heat.py`, Gemini Spark
  for parameter verification, and Claude Sonnet 4.6 for the ADR text. The
  sweep is synthetic; our boundary test verifies code alignment, not live
  recall.

Credit labels in a software log are claims supplied by the writer. They do not
establish a person's identity or attest to authorship without independent
evidence.

## Continuous software record

New `offline_ledger.record_work()` events now append a SHA-256 chain entry in
the same SQLite transaction. Each digest binds the previous digest and the
canonical work-event row. `verify_work_provenance()` checks the chain and
reports older events that predate it. The Control Center shows this status.
The request and inference ledger stores fingerprints and metadata, not prompt
or response bodies.

Keep signed Git commits, release manifests, checksums, test results, and
deployment logs alongside the chain head. Copy the head hash to a separate
trusted location after each release; an attacker with full database access
could replace the whole local database and its chain. A hash chain alone is
tamper-evident only when the trusted head is retained elsewhere.

## Identity verification boundary

The owner's continuous authorship verification proposal includes multiple
behavior and device signals, risk-based step-up, and FIDO2 assertions. That
proposal is a design source, not a deployed Arc identity check. This stage
does not collect keystrokes or acoustic signals and does not label any action
as FIDO2 verified. A future implementation must document enrollment,
consent, retention, false-positive review, re-enrollment, and recovery before
using those signals for access decisions.
