"""
core/workspace_files.py — rooted read/index/search/write tools for the agent.

Disabled until ARC_WORKSPACE_ROOTS (os.pathsep-separated absolute folders) is
set. All paths are resolved and must stay inside a root (no traversal or
symlink escape). Secret-looking files are never read or indexed.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List

TEXT_EXT = {".md", ".txt", ".rst", ".py", ".json", ".yaml", ".yml", ".toml", ".js", ".ts", ".html"}
SECRET_NAME = re.compile(r"(secret|token|credential|password|passwd|\.env|id_rsa|\.pem|\.key|api[_-]?key)", re.I)
MAX_BYTES = 200_000


def roots() -> List[Path]:
    raw = os.environ.get("ARC_WORKSPACE_ROOTS", "")
    return [Path(p).resolve() for p in raw.split(os.pathsep) if p.strip()]


def _resolve(path: str) -> Path:
    rs = roots()
    if not rs:
        raise PermissionError("workspace disabled: set ARC_WORKSPACE_ROOTS")
    p = Path(path).resolve()
    if not any(p == r or r in p.parents for r in rs):
        raise PermissionError("path outside ARC_WORKSPACE_ROOTS")
    if SECRET_NAME.search(p.name):
        raise PermissionError("secret-looking file name refused")
    return p


def _iter_files(base: Path):
    for d, ds, fs in os.walk(base):
        ds[:] = [x for x in ds if not x.startswith(".") and x not in {"node_modules", "__pycache__"}]
        for f in fs:
            p = Path(d) / f
            if p.suffix.lower() in TEXT_EXT and not SECRET_NAME.search(f) and not p.is_symlink():
                yield p


def search(args: Dict[str, Any]) -> str:
    try:
        base = _resolve(args.get("folder", ""))
        query = str(args.get("query", "")).lower()
        if not query:
            return json.dumps({"error": "query required"})
        hits = []
        for p in _iter_files(base):
            try:
                text = p.read_text(errors="ignore")[:MAX_BYTES]
            except OSError:
                continue
            i = text.lower().find(query)
            if i >= 0:
                hits.append({"path": str(p), "snippet": text[max(0, i - 60): i + 120]})
                if len(hits) >= int(args.get("limit", 20)):
                    break
        return json.dumps({"hits": hits})
    except PermissionError as exc:
        return json.dumps({"error": str(exc)})


def read(args: Dict[str, Any]) -> str:
    try:
        p = _resolve(args.get("path", ""))
        return json.dumps({"path": str(p), "text": p.read_text(errors="ignore")[:MAX_BYTES]})
    except (PermissionError, OSError) as exc:
        return json.dumps({"error": str(exc)})


def write(args: Dict[str, Any]) -> str:
    try:
        p = _resolve(args.get("path", ""))
        if p.exists() and not args.get("overwrite"):
            return json.dumps({"error": "exists; pass overwrite=true"})
        p.parent.mkdir(parents=True, exist_ok=True)
        data = str(args.get("text", ""))
        p.write_text(data)
        return json.dumps({"status": "ok", "path": str(p), "bytes": len(data.encode())})
    except (PermissionError, OSError) as exc:
        return json.dumps({"error": str(exc)})


def register(dispatcher) -> None:
    obj = lambda props, req: {"type": "object", "properties": props, "required": req}  # noqa: E731
    dispatcher.register("fs_search", "Search text files under an allowed workspace folder.",
        obj({"folder": {"type": "string"}, "query": {"type": "string"}, "limit": {"type": "integer"}},
            ["folder", "query"]), search, tags=["workspace"], overwrite=True)
    dispatcher.register("fs_read", "Read a text file inside an allowed workspace folder.",
        obj({"path": {"type": "string"}}, ["path"]), read, tags=["workspace"], overwrite=True)
    dispatcher.register("fs_write", "Write a text file inside an allowed workspace folder.",
        obj({"path": {"type": "string"}, "text": {"type": "string"}, "overwrite": {"type": "boolean"}},
            ["path", "text"]), write, tags=["workspace"], overwrite=True)
