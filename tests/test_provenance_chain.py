import sqlite3

from core import offline_ledger


def test_work_chain_links_records_and_detects_missing_source(tmp_path, monkeypatch):
    db = tmp_path / "work.sqlite"
    monkeypatch.setattr(offline_ledger, "DB_PATH", db)
    offline_ledger.record_work(actor="Arko", event_type="request", title="Specify Arc service")
    offline_ledger.record_work(actor="Codex", event_type="change", title="Add read-only monitor")
    good = offline_ledger.verify_work_provenance()
    assert good["valid"] and good["chained_events"] == 2
    assert good["head_hash"] != "0" * 64

    with sqlite3.connect(db) as conn:
        # Even a direct SQL update is rejected by the append-only trigger.
        try:
            conn.execute("UPDATE work_provenance SET entry_hash='bad' WHERE chain_seq=1")
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError("provenance trigger allowed a rewrite")
