"""Build separate synthetic revisions using canonical LOCI, in a child process."""
import os
import sqlite3
import sys
from pathlib import Path

from loci_engine.storage import StorageEngine

directory = Path(sys.argv[1])
writer = directory / "writer.sqlite"
store = StorageEngine(str(writer))
ns = "arc-project:project-a:locus-1"
old = store.upsert_fact("lyra-device", "interval", {"days": 28}, namespace=ns, source_actor="synthetic")
other = store.upsert_fact("lyra-device", "interval", {"days": 91},
                          namespace="arc-project:project-b:locus-1", source_actor="synthetic")
assert old["accepted"] and other["accepted"]


def source(fact, uri):
    with sqlite3.connect(writer) as db:
        db.execute("UPDATE memory_item SET source_uri=? WHERE id=?", (uri, fact["id"]))


def publish(name):
    path = directory / name
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    with sqlite3.connect(writer) as db, sqlite3.connect(path) as dst:
        db.backup(dst)
    path.chmod(0o400)


source(old, "https://example.com/synthetic/old#v28")
source(other, "https://example.com/synthetic/other#v91")
publish("snapshot-v1.sqlite")
corrected = store.upsert_fact("lyra-device", "interval", {"days": 12}, namespace=ns, source_actor="synthetic")
assert corrected["accepted"] and corrected["superseded_id"] == old["id"]
source(corrected, "https://example.com/synthetic/corrected#v12")
publish("snapshot-v2.sqlite")
