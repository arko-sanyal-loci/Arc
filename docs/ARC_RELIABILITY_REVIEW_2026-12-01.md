# Arc reliability review — 2026-12-01

Scope: staged follow-up to PR #24, pinned to 1a09ba3c4fa9250b7c6810b1e14a3ba541df825a. No production changes.

## Confirmed causes

* Profile ranking discarded subsequent observations of a source pair before scoring.
  Consequently the first observation won even when the input order changed. Now
  every authorized observation is scored; the best representative per source pair
  is chosen with deterministic ties. Identical multiplicity does not add score.
  Restoration timestamps are excluded from score and inter-record ordering; they
  only break otherwise identical representative ties. This is not cross-source
  entity deduplication, and does not establish that maximum-score observations are
  accurate or unbiased in real data.
* EngineSync inserted a telemetry row on each sync tick without retention.
  Retention now prunes only engine_syncs, using a seven-day age ceiling and
  conservative 100,000-row ceiling in the insert transaction. The timestamp index
  supports age pruning. Nodes, ledger and evidence are not pruned.
* Retention is deliberately disabled unless explicitly enabled by the operator
  (constructor override or the dedicated process setting). Back up and verify
  existing telemetry, assess lock duration/maintenance window on a copy, then
  authorize activation. Disable the setting to stop subsequent pruning. Recovery
  of pruned records requires the backup. No VACUUM or WAL truncation is performed.

## Isolated synthetic evidence

| Metric | Before | After |
|---|---:|---:|
| Distinct rankings across all six permutations of three candidates | 2 | 1 |
| Rows after 10,000 inserts, synthetic cap 100 | 10,000 | 100 |
| Ledger rows | 1 | 1 |

Nine isolated tests passed in 0.06s using the pinned profile ranking source and a
fixture of the relevant heat function/floor, plus an in-memory SQLite schema.
The repository integration tests in this PR, full regression suite, real data,
actual VPS/Ollama/GPU inference, migration duration, database file size, WAL
growth, quality and latency have NOT been measured. Row caps do not guarantee
physical file shrinkage or WAL size. The production cap is not the benchmark cap.

## Promotion gates

1. Run both regression files in the full pinned checkout, then full CI.
2. Verify real rank stability, source identity and scope with sanitized data.
3. Test retention and rollback against a snapshot; verify chain and database
   integrity and measure insert latency, lock contention, disk and WAL metrics.
4. Validate Ollama/runtime from an authorized runner. Review PR #24 integration
   and PR #23 separately; do not merge or deploy automatically.
5. Store actual benchmark reports in the access-controlled workspace, not in
   this public source repository. Do not treat synthetic evidence as live data.

Independent follow-up: reconcile currently builds drive and compendium indexes
from the same DB rows; it cannot establish cross-store integrity. Not changed here.
