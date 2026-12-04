"""Hash-verified release promotion and rollback, isolated from runtime services.

This controller only snapshots caller-provided artifact directories and updates
small state pointers under a caller-provided state directory. It never runs
shell commands, changes system packages, or restarts services.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
from typing import Any, Literal

GENESIS = hashlib.sha256(b"ARC_ROLLBACK_EVENTS_V1").hexdigest()
_RELEASE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class RollbackError(RuntimeError):
    """A release is invalid, incomplete, or fails a promotion gate."""


@dataclass(frozen=True)
class RegressionGate:
    name: str
    metric: str
    direction: Literal["lower", "higher"]
    max_regression_fraction: float = 0.05

    def __post_init__(self) -> None:
        if not self.name or not self.metric:
            raise ValueError("gate name and metric are required")
        if self.direction not in {"lower", "higher"}:
            raise ValueError("direction must be lower or higher")
        if not math.isfinite(self.max_regression_fraction) or self.max_regression_fraction < 0:
            raise ValueError("max_regression_fraction must be finite and non-negative")

    def check(self, baseline: float, candidate: float) -> tuple[bool, float]:
        if not math.isfinite(baseline) or not math.isfinite(candidate):
            raise ValueError(f"gate {self.name}: metrics must be finite")
        allowance = abs(baseline) * self.max_regression_fraction
        passed = candidate <= baseline + allowance if self.direction == "lower" else candidate >= baseline - allowance
        return passed, allowance


class RollbackController:
    """Maintain immutable release snapshots and atomically switch state pointers."""

    def __init__(self, state_dir: str | Path) -> None:
        self.root = Path(state_dir).expanduser().resolve()
        self.releases = self.root / "releases"
        self.root.mkdir(parents=True, exist_ok=True)
        self.releases.mkdir(exist_ok=True)
        self.events = self.root / "events.jsonl"

    @staticmethod
    def _release_id(value: str) -> str:
        if not isinstance(value, str) or not _RELEASE_ID.fullmatch(value):
            raise ValueError("release_id must be 1-64 safe filename characters")
        return value

    @staticmethod
    def _json_bytes(value: Any) -> bytes:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()

    @staticmethod
    def _atomic_json(path: Path, value: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(json.dumps(value, sort_keys=True, indent=2).encode() + b"\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, path)
            dir_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)

    def _append_event(self, action: str, payload: dict[str, Any]) -> None:
        prev = GENESIS
        if self.events.exists():
            with self.events.open("rb") as stream:
                for line in stream:
                    prev = json.loads(line)["event_hash"]
        body = {"action": action, "occurred_at": time.time(), "payload": payload, "prev_hash": prev}
        record = {**body, "event_hash": hashlib.sha256(self._json_bytes(body)).hexdigest()}
        with self.events.open("ab") as stream:
            stream.write(self._json_bytes(record) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())

    def _pointer(self, name: str) -> dict[str, Any] | None:
        path = self.root / f"{name}.json"
        return json.loads(path.read_text()) if path.exists() else None

    def _manifest(self, release_id: str) -> dict[str, Any]:
        release_id = self._release_id(release_id)
        path = self.releases / release_id / "manifest.json"
        if not path.is_file():
            raise RollbackError(f"unknown release: {release_id}")
        return json.loads(path.read_text())

    def capture(self, release_id: str, source_dir: str | Path,
                metrics: dict[str, int | float]) -> dict[str, Any]:
        """Copy and hash a release snapshot; an existing ID is never replaced."""
        release_id = self._release_id(release_id)
        source = Path(source_dir).expanduser().resolve(strict=True)
        if not source.is_dir():
            raise ValueError("source_dir must be a directory")
        if source == self.root or source in self.root.parents or self.root in source.parents:
            raise ValueError("source_dir and state_dir must not overlap")
        if not isinstance(metrics, dict):
            raise ValueError("metrics must be a mapping")
        normalized_metrics: dict[str, float] = {}
        for key, value in metrics.items():
            if not isinstance(key, str) or not key or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                raise ValueError("metrics must have named finite numeric values")
            normalized_metrics[key] = float(value)
        dest = self.releases / release_id
        if dest.exists():
            raise FileExistsError(f"immutable release already exists: {release_id}")
        artifact = dest / "artifact"
        dest.mkdir(parents=True)
        try:
            files: dict[str, str] = {}
            for path in sorted(source.rglob("*")):
                rel = path.relative_to(source)
                if path.is_symlink():
                    raise RollbackError(f"symlinks are not allowed in release artifacts: {rel}")
                if path.is_file():
                    target = artifact / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, target)
                    files[rel.as_posix()] = hashlib.sha256(target.read_bytes()).hexdigest()
            if not files:
                raise RollbackError("release artifact must contain at least one regular file")
            manifest = {"release_id": release_id, "created_at": time.time(), "metrics": normalized_metrics, "files": files}
            manifest["manifest_hash"] = hashlib.sha256(self._json_bytes(manifest)).hexdigest()
            self._atomic_json(dest / "manifest.json", manifest)
            self._append_event("captured", {"release_id": release_id, "manifest_hash": manifest["manifest_hash"]})
            return manifest
        except Exception:
            shutil.rmtree(dest, ignore_errors=True)
            raise

    def verify(self, release_id: str) -> bool:
        manifest = self._manifest(release_id)
        expected = manifest.get("manifest_hash")
        body = {k: v for k, v in manifest.items() if k != "manifest_hash"}
        if not isinstance(expected, str) or hashlib.sha256(self._json_bytes(body)).hexdigest() != expected:
            return False
        root = self.releases / self._release_id(release_id) / "artifact"
        if not root.is_dir():
            return False
        actual_paths = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and not p.is_symlink()}
        if actual_paths != set(manifest["files"]):
            return False
        for rel, digest in manifest["files"].items():
            path = (root / rel).resolve()
            if root.resolve() not in path.parents:
                return False
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                return False
        return True

    def initialize_baseline(self, release_id: str) -> dict[str, Any]:
        """Set the first verified snapshot as current; never replaces a baseline."""
        release_id = self._release_id(release_id)
        if self._pointer("current") is not None:
            raise RollbackError("current baseline already exists")
        if not self.verify(release_id):
            raise RollbackError("baseline integrity verification failed")
        manifest = self._manifest(release_id)
        pointer = {"release_id": release_id, "manifest_hash": manifest["manifest_hash"]}
        self._atomic_json(self.root / "baseline.json", pointer)
        self._atomic_json(self.root / "current.json", pointer)
        self._append_event("baseline_initialized", pointer)
        return pointer

    def promote(self, release_id: str, gates: list[RegressionGate]) -> dict[str, Any]:
        """Promote only a verified snapshot passing every supplied regression gate."""
        release_id = self._release_id(release_id)
        current = self._pointer("current")
        if current is None:
            raise RollbackError("initialize a baseline before promotion")
        baseline = self._pointer("baseline")
        if baseline is None:
            raise RollbackError("immutable baseline pointer is missing")
        if (not self.verify(baseline["release_id"]) or not self.verify(current["release_id"])
                or not self.verify(release_id)):
            raise RollbackError("release integrity verification failed")
        base = self._manifest(baseline["release_id"])
        if base["manifest_hash"] != baseline.get("manifest_hash"):
            raise RollbackError("immutable baseline pointer does not match manifest")
        current_manifest = self._manifest(current["release_id"])
        if current_manifest["manifest_hash"] != current.get("manifest_hash"):
            raise RollbackError("current pointer does not match manifest")
        candidate = self._manifest(release_id)
        if not gates:
            raise RollbackError("at least one regression gate is required")
        results = []
        for gate in gates:
            if gate.metric not in base["metrics"] or gate.metric not in candidate["metrics"]:
                raise RollbackError(f"missing metric for gate {gate.name}: {gate.metric}")
            ok, allowance = gate.check(base["metrics"][gate.metric], candidate["metrics"][gate.metric])
            results.append({"gate": gate.name, "metric": gate.metric, "baseline": base["metrics"][gate.metric],
                            "candidate": candidate["metrics"][gate.metric], "allowance": allowance, "passed": ok})
        if not all(r["passed"] for r in results):
            raise RollbackError("regression gate failed: " + ", ".join(r["gate"] for r in results if not r["passed"]))
        previous = {"release_id": current["release_id"], "manifest_hash": current["manifest_hash"]}
        target = {"release_id": release_id, "manifest_hash": candidate["manifest_hash"]}
        self._atomic_json(self.root / "previous.json", previous)
        self._atomic_json(self.root / "current.json", target)
        self._append_event("promoted", {"from": previous, "to": target, "gates": results})
        return {"current": target, "previous": previous, "gates": results}

    def rollback(self) -> dict[str, Any]:
        """Atomically switch to the last promoted release after hash verification."""
        current, previous = self._pointer("current"), self._pointer("previous")
        if current is None or previous is None:
            raise RollbackError("no previous release is available")
        if not self.verify(current["release_id"]) or not self.verify(previous["release_id"]):
            raise RollbackError("release integrity verification failed")
        manifest = self._manifest(previous["release_id"])
        current_manifest = self._manifest(current["release_id"])
        if (manifest["manifest_hash"] != previous.get("manifest_hash")
                or current_manifest["manifest_hash"] != current.get("manifest_hash")):
            raise RollbackError("release manifest does not match pointer")
        self._atomic_json(self.root / "previous.json", current)
        self._atomic_json(self.root / "current.json", previous)
        self._append_event("rolled_back", {"from": current, "to": previous})
        return {"current": previous, "previous": current}
