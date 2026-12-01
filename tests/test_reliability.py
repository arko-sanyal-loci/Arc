import itertools
import sqlite3
from dataclasses import replace

import pytest
from core.profile_relevance import RelevanceCandidate, rank_for_profile
from core.sync_retention import prune_sync_telemetry


def candidate(record, semantic, **changes):
    return replace(RelevanceCandidate('db', record, 'owner', 1000, None,
                                      semantic, .8, ('research',)), **changes)


def rank(rows):
    return rank_for_profile(rows, profile_id='owner', interest_weights={}, now=1000)


def test_duplicate_order_and_multiplicity():
    low, high, other = candidate('a', .1), candidate('a', .9), candidate('b', .5)
    expected = rank([high, other])
    for rows in itertools.permutations([low, high, other]):
        assert rank(rows) == expected
        assert rank(list(rows) * 10) == expected


def test_scope_before_scoring_and_restoration_not_recency():
    a = candidate('a', .7, restored_at=99999)
    b = candidate('a', .7, restored_at=0)
    foreign = candidate('a', float('nan'), profile_id='foreign')
    assert rank([a, b, foreign]) == rank([foreign, b, a])
    assert rank([a])[0].score == rank([b])[0].score


def test_bad_duplicate_cannot_hide_behind_valid_one():
    good, bad = candidate('a', .5), candidate('a', float('nan'))
    for rows in ([good, bad], [bad, good]):
        with pytest.raises(ValueError):
            rank(rows)


def test_tie_order_stable():
    a, b = candidate('a', .7), candidate('b', .7)
    assert rank([b, a]) == rank([a, b])


def db():
    conn = sqlite3.connect(':memory:')
    conn.executescript('''CREATE TABLE engine_syncs (sync_id INTEGER PRIMARY KEY AUTOINCREMENT,
                      timestamp REAL); CREATE INDEX engine_syncs_timestamp ON engine_syncs(timestamp);
                      CREATE TABLE ledger (entry_id INTEGER PRIMARY KEY, entry_hash TEXT);
                      INSERT INTO ledger VALUES (1, 'keep');''')
    return conn


def insert(conn, timestamps):
    conn.executemany('INSERT INTO engine_syncs(timestamp) VALUES (?)', ((v,) for v in timestamps))


def count(conn):
    return conn.execute('SELECT COUNT(*) FROM engine_syncs').fetchone()[0]


def test_age_and_cap_preserve_ledger():
    with db() as conn:
        insert(conn, [0, 20, 30, 40, 50, 60])
        prune_sync_telemetry(conn, now=60, max_age_seconds=40, max_rows=3)
        assert conn.execute('SELECT timestamp FROM engine_syncs ORDER BY sync_id').fetchall() == [(40,), (50,), (60,)]
        assert conn.execute('SELECT entry_hash FROM ledger').fetchone() == ('keep',)


def test_row_cap_with_gaps_and_long_run():
    with db() as conn:
        for i in range(1000):
            insert(conn, [i]); prune_sync_telemetry(conn, now=i, max_age_seconds=10000, max_rows=30)
        assert count(conn) == 30
        conn.execute('DELETE FROM engine_syncs WHERE sync_id % 2=0')
        insert(conn, [1001]); prune_sync_telemetry(conn, now=1001, max_rows=30)
        assert count(conn) <= 30


def test_age_cutoff_boundary():
    with db() as conn:
        insert(conn, [0, 10, 20]); prune_sync_telemetry(conn, now=20, max_age_seconds=10)
        assert conn.execute('SELECT timestamp FROM engine_syncs').fetchall() == [(10,), (20,)]


def test_caller_transaction_rolls_back():
    conn = db()
    with conn: insert(conn, [0, 1, 2])
    with pytest.raises(RuntimeError):
        with conn:
            insert(conn, [3]); prune_sync_telemetry(conn, now=3, max_rows=1)
            raise RuntimeError('abort')
    assert count(conn) == 3


def test_invalid_retention_no_changes():
    with db() as conn:
        insert(conn, [0]);
        with pytest.raises(ValueError): prune_sync_telemetry(conn, now=1, max_rows=0)
        assert count(conn) == 1
