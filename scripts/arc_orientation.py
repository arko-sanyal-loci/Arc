#!/usr/bin/env python3
"""Bounded, local metadata orientation. No network probes or goal mutations."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import itertools
import json
import os
from pathlib import Path
import platform
import pwd
import re
import selectors
import shutil
import socket
import stat
import subprocess
import tempfile
import time
from zoneinfo import ZoneInfo

MAX_DIRS = 200
MAX_DEPTH = 2
MAX_ENTRIES = 1000
MAX_OUTPUT = 32768
EXCLUDED = {"node_modules", "vendor", "dist", "build", "__pycache__",
            "cache", "caches", "private", "personal", "backup", "backups",
            "secrets", "credentials", "memory", "memories"}


def excluded(name):
    value = name.casefold()
    tokens = set(filter(None, re.split(r"[^a-z0-9]+", value)))
    sensitive = {"secret", "secrets", "credential", "credentials"}
    memory_data = {"export", "exports", "exported", "dump", "dumps", "data",
                   "store", "stores", "archive", "archives", "snapshot", "snapshots"}
    return (value.startswith(".") or value in EXCLUDED or
            any(word in value for word in ("private", "personal", "backup", "cache")) or
            bool(tokens & sensitive) or
            bool(tokens & {"memory", "memories"} and tokens & memory_data))


def safe_ancestors(path):
    """Fail closed on unavailable paths or links, inspecting parents first."""
    path = Path(path).expanduser().absolute()
    try:
        for component in reversed([path, *path.parents]):
            if stat.S_ISLNK(component.lstat().st_mode):
                return False
    except OSError:
        return False
    return True


def command(argv):
    """Read at most 32 KiB and wait at most four seconds; never use a shell."""
    if not shutil.which(argv[0]):
        return {"status": "unknown", "reason": f"missing tool: {argv[0]}"}
    process = None
    try:
        process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   stdin=subprocess.DEVNULL)
        output = bytearray()
        deadline = time.monotonic() + 4
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return {"status": "unknown", "reason": "command timed out"}
                if not selector.select(remaining):
                    continue
                chunk = os.read(process.stdout.fileno(), min(4096, MAX_OUTPUT + 1 - len(output)))
                if not chunk:
                    break
                output.extend(chunk)
                if len(output) > MAX_OUTPUT:
                    return {"status": "unknown", "reason": "output limit exceeded"}
        code = process.wait(timeout=max(0.01, deadline - time.monotonic()))
        if code:
            return {"status": "unknown", "reason": f"command exited {code}"}
        return {"status": "observed", "output": output.decode("utf-8", "replace").strip()}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"status": "unknown", "reason": type(exc).__name__}
    finally:
        if process:
            if process.poll() is None:
                process.kill()
            process.wait()
            process.stdout.close()


def folder_map(roots):
    """Directory names only, no symlink traversal or file-content reads."""
    rows, notices = [], []
    pending = [(Path(root), 0) for root in roots]
    while pending and len(rows) < MAX_DIRS:
        path, depth = pending.pop(0)
        try:
            if not safe_ancestors(path):
                notices.append({"path": str(path), "status": "unknown",
                                "reason": "symlink ancestor or unavailable path"})
                continue
            info = path.lstat()
            if not stat.S_ISDIR(info.st_mode):
                notices.append({"path": str(path), "status": "unknown", "reason": "missing directory or symlink"})
                continue
            rows.append({"path": str(path), "depth": depth})
            if depth >= MAX_DEPTH:
                continue
            with os.scandir(path) as entries:
                batch = list(itertools.islice(entries, MAX_ENTRIES + 1))
            if len(batch) > MAX_ENTRIES:
                notices.append({"path": str(path), "reason": "entry limit reached"})
            children = [Path(entry.path) for entry in batch[:MAX_ENTRIES]
                        if not excluded(entry.name) and entry.is_dir(follow_symlinks=False)]
            pending.extend((child, depth + 1) for child in sorted(children))
        except OSError as exc:
            notices.append({"path": str(path), "status": "unknown", "reason": type(exc).__name__})
    return {"directories": rows, "notices": notices,
            "truncated": bool(pending), "max_depth": MAX_DEPTH,
            "max_directories": MAX_DIRS, "max_entries_per_directory": MAX_ENTRIES}


def system_file(path, limit=8192):
    try:
        with open(path, "rb") as handle:
            data = handle.read(limit + 1)
        if len(data) > limit:
            return {"status": "unknown", "reason": "size limit exceeded"}
        return {"status": "observed", "output": data.decode("utf-8", "replace").strip()}
    except OSError as exc:
        return {"status": "unknown", "reason": type(exc).__name__}


def git_metadata(repo):
    prefix = ["git", "--no-optional-locks", "-c", "core.fsmonitor=false",
              "-c", "core.hooksPath=/dev/null", "-C", str(repo)]
    result = {"path": str(repo), "dirty": "not_inspected",
              "scope": "selected_git_checkout_only",
              "installed_source_revision": "unknown (installation receipt not inspected)"}
    for key, args in (("head", ["rev-parse", "--verify", "HEAD"]),
                      ("branch", ["symbolic-ref", "--quiet", "--short", "HEAD"])):
        result[key] = command(prefix + args)
    return result


def allowed_roots():
    home = Path.home()
    return [Path("/workspace"), home / "Desktop" / "GitHub",
            home / "LOCI-Workspace" / "repos"]


def collect(roots, repo=None):
    now = datetime.now(timezone.utc)
    machine_id = system_file("/etc/machine-id", 256)
    fingerprint = (hashlib.sha256(machine_id["output"].encode()).hexdigest()
                   if machine_id["status"] == "observed" and machine_id["output"] else "unknown")
    interfaces = []
    try:
        for entry in sorted(Path("/sys/class/net").iterdir())[:64]:
            interfaces.append({"name": entry.name, "operstate": system_file(entry / "operstate", 128)})
    except OSError:
        interfaces = [{"status": "unknown", "reason": "interface metadata unavailable"}]
    try:
        dhaka = now.astimezone(ZoneInfo("Asia/Dhaka")).isoformat()
    except (KeyError, OSError):
        dhaka = "unknown (timezone database unavailable)"
    result = {"schema": 1, "time_utc": now.isoformat(), "time_dhaka": dhaka,
              "hostname": socket.gethostname(), "user": pwd.getpwuid(os.getuid()).pw_name,
              "host_fingerprint_sha256": fingerprint,
              "fingerprint_note": "Local machine-id digest; not SSH identity or authentication proof.",
              "os_release": system_file("/etc/os-release"), "kernel": platform.release(),
              "interfaces": interfaces, "own_addresses": command(["ip", "-o", "address", "show"]),
              "default_routes_v4": command(["ip", "-4", "route", "show", "default"]),
              "default_routes_v6": command(["ip", "-6", "route", "show", "default"]),
              "network_note": "Link, addresses and routes do not establish Internet connectivity or service health.",
              "folder_map": folder_map(roots)}
    if repo is not None:
        result["selected_repository"] = git_metadata(repo)
    return result


def write_receipt(data):
    # A fresh owner-only directory prevents collisions and shared-file replacement.
    directory = Path(tempfile.mkdtemp(prefix="arc-orientation-"))
    directory.chmod(0o700)
    path = directory / "receipt.json"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", action="append",
                        help="Only /workspace, ~/Desktop/GitHub or ~/LOCI-Workspace/repos; repeatable")
    parser.add_argument("--repo", type=Path, help="One selected repository under an authorized root")
    args = parser.parse_args()
    allowed = allowed_roots()
    roots = ([Path(value).expanduser().absolute() for value in args.root] if args.root
             else [p for p in allowed if safe_ancestors(p) and p.is_dir()])
    if any(path not in allowed or not safe_ancestors(path) for path in roots):
        parser.error("folder-map roots must be available authorized paths without symlink ancestors")
    repo = args.repo.expanduser().absolute() if args.repo else None
    if repo and not safe_ancestors(repo):
        parser.error("selected repository must be available without symlink ancestors")
    if repo and not any(repo == root or root in repo.parents for root in allowed):
        parser.error("selected repository must be under an authorized root")
    if repo and any(excluded(part) for root in allowed if root in repo.parents
                    for part in repo.relative_to(root).parts):
        parser.error("selected repository is under an excluded tree")
    print(write_receipt(collect(roots, repo)))


if __name__ == "__main__":
    main()
