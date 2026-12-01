"""Bound disposable heartbeat telemetry; never prune memory/provenance ledgers."""
from __future__ import annotations

import math
import sqlite3

SYNC_MAX_AGE_SECONDS = 7 * 86400
SYNC_MAX_ROWS = 100_000


def prune_sync_telemetry(conn: sqlite3.Connection, *, now: float,
                         max_age_seconds: float = SYNC_MAX_AGE_SECONDS,
                         max_rows: int = SYNC_MAX_ROWS) -> None:
    """Apply age and count ceilings in the caller's write transaction.

    Monotonic AUTOINCREMENT IDs make the second DELETE a conservative row
    ceiling even if some IDs have gaps. No VACUUM, commit, or ledger deletion.
    Callers must back up existing telemetry before enabling this policy.
    """
    if (not math.isfinite(now) or not math.isfinite(max_age_seconds)
            or max_age_seconds <= 0 or type(max_rows) is not int or max_rows < 1):
        raise ValueError("invalid sync telemetry retention policy")
    conn.execute("DELETE FROM engine_syncs WHERE timestamp < ?", (now - max_age_seconds,))
    conn.execute("DELETE FROM engine_syncs WHERE sync_id <= "
                 "(SELECT MAX(sync_id) FROM engine_syncs) - ?", (max_rows,))
