#!/usr/bin/env python3
"""Local goal/learning handoff with leases and a compact context projection.

Agent and Locus names are coordination scopes, not authentication. The journal
hashes detect accidental changes; they are not signatures or identity proof.
Only metadata belongs here, never private session contents or credentials.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import time


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def bounded(value, maximum):
    if not value or len(value) > maximum:
        raise ValueError(f"text must contain 1–{maximum} characters")
    return value


def verify(state):
    previous = "0" * 64
    for event in state["events"]:
        payload = {key: value for key, value in event.items() if key != "hash"}
        if payload["previous"] != previous or hashlib.sha256(canonical(payload).encode()).hexdigest() != event["hash"]:
            raise ValueError("goal event hash chain does not verify")
        previous = event["hash"]


def append(state, kind, **details):
    event = {"kind": kind, "at": time.time(), "details": details,
             "previous": state["events"][-1]["hash"] if state["events"] else "0" * 64}
    event["hash"] = hashlib.sha256(canonical(event).encode()).hexdigest()
    state["events"].append(event)


def projection(state):
    events = state["events"]
    initial = events[0]["details"]
    latest = next((e for e in reversed(events) if e["kind"] == "checkpoint"), None)
    claim = next((e for e in reversed(events) if e["kind"] in {"claim", "checkpoint", "release"}), None)
    details = claim["details"] if claim else {}
    view = {
        "goal": initial["goal"], "acceptance": initial["acceptance"],
        "stage_minutes": 25, "context_character_budget": 8000,
        "status": latest["details"]["status"] if latest else "ready",
        "next_action": latest["details"]["next_action"] if latest else "Inspect current evidence and choose one bounded stage.",
        "lease": {"agent": details.get("agent"), "locus": details.get("locus"),
                  "until": details.get("lease_until", 0)},
        "recent_checkpoints": [e for e in events if e["kind"] == "checkpoint"][-3:],
        "event_count": len(events), "head_hash": events[-1]["hash"],
    }
    while len(canonical(view)) > view["context_character_budget"] and view["recent_checkpoints"]:
        view["recent_checkpoints"].pop(0)
    return view


def owns(view, args):
    lease = view["lease"]
    return (lease["agent"] == args.agent and lease["locus"] == args.locus and
            lease["until"] > time.time())


def run(args):
    directory = Path(args.state_dir).expanduser().absolute()
    if not directory.exists():
        directory.mkdir(parents=True, mode=0o700)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("state directory must be owner-only and not a symlink")
    lock_fd = os.open(directory / "goal.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock_fd, "r+") as lock:
        info = os.fstat(lock.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("goal lock must be an owner-only regular file")
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = directory / "goal.json"
        if path.exists() or path.is_symlink():
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd) as handle:
                info = os.fstat(handle.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                    raise ValueError("goal state must be owner-only")
                state = json.load(handle)
            verify(state)
        elif args.command == "init":
            state = {"version": 1, "events": []}
        else:
            raise ValueError("run init first")

        changed = False
        if args.command == "init" and not state["events"]:
            append(state, "init", goal=bounded(args.goal, 1500),
                   acceptance=[bounded(item, 400) for item in args.acceptance[:8]])
            changed = True
        elif args.command == "claim":
            view = projection(state)
            if view["lease"]["until"] > time.time() and not owns(view, args):
                raise ValueError("another agent/Locus holds the active lease; inspect status or wait for expiry")
            append(state, "claim", agent=bounded(args.agent, 80), locus=bounded(args.locus, 80),
                   lease_until=time.time() + 1800)
            changed = True
        elif args.command in {"checkpoint", "release"}:
            if not owns(projection(state), args):
                raise ValueError("an active matching agent/Locus lease is required; claim first")
            details = {"agent": args.agent, "locus": args.locus, "lease_until": 0}
            if args.command == "checkpoint":
                details.update(status=args.status, evidence=bounded(args.evidence, 700),
                               learning=bounded(args.learning, 500),
                               next_action=bounded(args.next_action, 500))
            append(state, args.command, **details)
            changed = True

        if changed:
            fd, temporary = tempfile.mkstemp(dir=directory, prefix=".goal-", suffix=".json")
            try:
                with os.fdopen(fd, "w") as handle:
                    handle.write(canonical(state) + "\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, path)
                directory_fd = os.open(directory, os.O_DIRECTORY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
        print(canonical(projection(state)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init")
    init.add_argument("--goal", required=True)
    init.add_argument("--acceptance", action="append", default=[])
    commands.add_parser("status")
    for command in ("claim", "checkpoint", "release"):
        item = commands.add_parser(command)
        item.add_argument("--agent", required=True)
        item.add_argument("--locus", required=True)
        if command == "checkpoint":
            item.add_argument("--status", choices=("progress", "blocked", "done"), required=True)
            item.add_argument("--evidence", required=True)
            item.add_argument("--learning", required=True)
            item.add_argument("--next-action", required=True)
    args = parser.parse_args()
    try:
        run(args)
    except (ValueError, KeyError, OSError, json.JSONDecodeError) as exc:
        parser.exit(1, f"goal loop: {exc}\n")


if __name__ == "__main__":
    main()
