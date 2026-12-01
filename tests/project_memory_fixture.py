"""Synthetic owner-side LOCI fixture; never call inside an Arc service."""
import os
import sqlite3
import sys
from pathlib import Path

from loci_engine.storage import StorageEngine

out = Path(sys.argv[1]).resolve()
schema_source = out.with_name("writer.sqlite")
store = StorageEngine(str(schema_source))
for namespace, rows in {
    "arc-project:project-a:locus-1": [(28, "old"), (12, "corrected")],
    "arc-project:project-b:locus-1": [(91, "other-project")],
    "arc-project:project-a:locus-2": [(67, "other-locus")],
    "project-a": [(77, "legacy")],
}.items():
    for days, version in rows:
        created = store.upsert_fact("lyra-device", "interval", {"days": days},
                                    namespace=namespace, source_actor="synthetic")
        assert created["accepted"]
        with sqlite3.connect(schema_source) as conn:
            conn.execute("UPDATE memory_item SET source_uri=? WHERE id=?",
                         (f"https://example.com/synthetic/{version}#v{days}", created["id"]))
missing_source = store.upsert_fact("lyra-device", "unsigned", "unverified", namespace="arc-project:project-a:locus-1")
assert missing_source["accepted"]
fd = os.open(out, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
os.close(fd)
with sqlite3.connect(schema_source) as source, sqlite3.connect(out) as snapshot:
    source.backup(snapshot)
os.chmod(out, 0o400)
