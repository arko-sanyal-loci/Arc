"""Run with the real Arc checkout; not part of isolated fixture results."""
import asyncio
import time

from core import engine_sync


def test_opt_in_retention_prunes_only_telemetry(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_sync, "_read_heartbeat_status", lambda: {})
    monkeypatch.setattr(engine_sync.EngineSync, "_publish_state", lambda self, state: None)
    sync = engine_sync.EngineSync(str(tmp_path / "arc.db"), reconcile_on_drift=False,
                                  telemetry_retention=True)
    sync.ensure_db()
    try:
        with sync._conn:
            sync._conn.execute("INSERT INTO engine_syncs(timestamp) VALUES (?)",
                               (time.time() - 8 * 86400,))
            sync._conn.execute("INSERT INTO ledger(entry_hash) VALUES ('keep')")
        result = asyncio.run(sync.sync_tick(1))
        assert not result.errors
        assert sync._conn.execute("SELECT COUNT(*) FROM engine_syncs").fetchone()[0] == 1
        assert sync._conn.execute("SELECT entry_hash FROM ledger").fetchone()[0] == "keep"
    finally:
        sync.close()


def test_retention_disabled_preserves_old_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_sync, "_read_heartbeat_status", lambda: {})
    monkeypatch.setattr(engine_sync.EngineSync, "_publish_state", lambda self, state: None)
    sync = engine_sync.EngineSync(str(tmp_path / "arc.db"), reconcile_on_drift=False,
                                  telemetry_retention=False)
    sync.ensure_db()
    try:
        with sync._conn:
            sync._conn.execute("INSERT INTO engine_syncs(timestamp) VALUES (0)")
        assert not asyncio.run(sync.sync_tick(1)).errors
        assert sync._conn.execute("SELECT COUNT(*) FROM engine_syncs").fetchone()[0] == 2
    finally:
        sync.close()
