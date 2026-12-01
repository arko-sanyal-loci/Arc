"""Build a category-tagged JSONL LoRA dataset from a folder you name.

    python training/arc_lora/build_dataset.py --src ~/my-writing --out ~/arc-data/writing.jsonl

Local only. Skips secret-looking files, redacts key/token-like strings, and
writes outside the repo by default-refusal: --out inside the repo is rejected
so personal text is never committed.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SECRET_NAME = re.compile(r"(secret|token|credential|password|\.env|id_rsa|\.pem|\.key|api[_-]?key)", re.I)
SECRET_VALUE = re.compile(r"(sk-[A-Za-z0-9_-]{16,}|xai-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}"
                          r"|-----BEGIN [A-Z ]*PRIVATE KEY-----)")
CODE_EXT = {".py", ".js", ".ts", ".go", ".rs", ".c", ".cpp", ".java", ".sh"}
PROSE_EXT = {".md", ".txt", ".rst"}


def chunks(text: str, size: int = 1800):
    paras, cur = [p for p in text.split("\n\n") if p.strip()], ""
    for p in paras:
        if len(cur) + len(p) > size and cur:
            yield cur.strip()
            cur = ""
        cur += p + "\n\n"
    if cur.strip():
        yield cur.strip()


def build(src: Path, out: Path) -> dict:
    out = out.resolve()
    if REPO in out.parents:
        raise SystemExit("refusing to write dataset inside the repo")
    counts = {"writing": 0, "code": 0, "skipped": 0}
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w") as fh:
        for p in sorted(src.rglob("*")):
            if not p.is_file() or p.is_symlink() or SECRET_NAME.search(p.name) or p.suffix.lower() not in CODE_EXT | PROSE_EXT:
                continue
            cat = "code" if p.suffix.lower() in CODE_EXT else "writing"
            try:
                text = SECRET_VALUE.sub("[REDACTED]", p.read_text(errors="ignore"))
            except OSError:
                counts["skipped"] += 1
                continue
            for c in chunks(text):
                if len(c) < 200:
                    continue
                fh.write(json.dumps({"category": cat, "text": c, "source": p.name}) + "\n")
                counts[cat] += 1
    return counts


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    print(json.dumps(build(a.src.expanduser(), a.out.expanduser())))
