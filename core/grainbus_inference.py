"""Bound reference-only GrainBus traffic through the existing LOCI signed bus.

An application-payload budget, not a network shaper or proof of remote delivery.
The host scheduler supplies authenticated, correlated delivery observations.
No raw text, tensors, weights, shell commands, or authority in these packets.
"""
from __future__ import annotations

import json
import math
import re
import time
from dataclasses import dataclass
from threading import RLock

MAX_PAYLOAD = 8192
MAX_CONTROL = 1024
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
KINDS = frozenset({"heartbeat", "task_ref", "result_ref"})


def _digest(value):
    if not isinstance(value, str) or not DIGEST.fullmatch(value):
        raise ValueError("expected SHA-256 digest")
    return value


def packet(kind, task_sha256, *, result_sha256=None, evidence_sha256s=()):
    if kind not in KINDS:
        raise ValueError("unknown packet kind")
    if not isinstance(evidence_sha256s, tuple) or len(evidence_sha256s) > 32:
        raise ValueError("invalid evidence references")
    if kind == "heartbeat" and (result_sha256 is not None or evidence_sha256s):
        raise ValueError("heartbeat must contain only task identity")
    if (kind == "result_ref") != (result_sha256 is not None):
        raise ValueError("result reference required only for result packets")
    return {"schema": "arc.inference.ref.v1", "kind": kind,
            "task_sha256": _digest(task_sha256),
            "result_sha256": _digest(result_sha256) if result_sha256 is not None else None,
            "evidence_sha256s": sorted(set(_digest(x) for x in evidence_sha256s))}


def validate(value):
    if not isinstance(value, dict) or set(value) != {
        "schema", "kind", "task_sha256", "result_sha256", "evidence_sha256s"
    } or not isinstance(value["evidence_sha256s"], list):
        raise ValueError("unexpected packet fields")
    expected = packet(value["kind"], value["task_sha256"],
                      result_sha256=value["result_sha256"],
                      evidence_sha256s=tuple(value["evidence_sha256s"]))
    if value != expected:
        raise ValueError("noncanonical packet")
    size = len(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())
    if size > (MAX_CONTROL if value["kind"] == "heartbeat" else MAX_PAYLOAD):
        raise ValueError("packet exceeds byte limit")
    return size


@dataclass
class _Bucket:
    rate: float
    burst: int
    credit: float

    def refill(self, elapsed):
        self.credit = min(self.burst, self.credit + self.rate * elapsed)


class BandwidthGovernor:
    """One governor per direction/link, shared by the link's publishers.

    Measured delivered application bytes/sec are a conservative observed rate,
    not theoretical link capacity. Back off immediately, ramp increases by at
    most 10% per fresh sample. Stale/unknown delivery pauses non-control data.
    Independent control credits reserve heartbeat headroom in this application.
    The authenticated transport must deduplicate and correlate ACKs upstream.
    """
    def __init__(self, *, max_data_bps=65536, control_bps=1024,
                 stale_seconds=15, clock=time.monotonic):
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                   and math.isfinite(v) and v > 0
                   for v in (max_data_bps, control_bps, stale_seconds)):
            raise ValueError("invalid bandwidth policy")
        self._clock, self._stale = clock, stale_seconds
        self._max_data = max_data_bps
        self._data = _Bucket(0, MAX_PAYLOAD, 0)
        self._control = _Bucket(control_bps, MAX_CONTROL, MAX_CONTROL)
        self._last = clock()
        self._sample = None
        self._lock = RLock()

    def _advance(self):
        now = self._clock()
        if now < self._last:
            raise RuntimeError("monotonic clock reversed")
        self._control.refill(now - self._last)
        if self._sample is None or now - self._sample >= self._stale:
            self._data.rate = self._data.credit = 0
        else:
            self._data.refill(now - self._last)
        self._last = now
        return now

    def observe_delivery(self, *, acknowledged_bytes, elapsed_seconds):
        if (type(acknowledged_bytes) is not int or acknowledged_bytes < 0
                or not isinstance(elapsed_seconds, (int, float))
                or isinstance(elapsed_seconds, bool) or not math.isfinite(elapsed_seconds)
                or elapsed_seconds <= 0):
            raise ValueError("invalid delivery sample")
        try:
            target = min(self._max_data, 0.5 * acknowledged_bytes / elapsed_seconds)
        except OverflowError as exc:
            raise ValueError("delivery sample out of range") from exc
        with self._lock:
            now = self._advance()
            old = self._data.rate
            self._data.rate = min(target, old * 1.1) if old else target
            # A reduction cannot leave accumulated large data bursts behind.
            if self._data.rate < old:
                self._data.credit = 0
            self._sample = now
            return self._data.rate

    def admit(self, value):
        size = validate(value)
        with self._lock:
            self._advance()
            bucket = self._control if value["kind"] == "heartbeat" else self._data
            if bucket.rate <= 0 or bucket.credit < size:
                return False
            bucket.credit -= size
            return True

    def snapshot(self):
        with self._lock:
            self._advance()
            return {"data_bytes_per_second": self._data.rate,
                    "control_bytes_per_second": self._control.rate,
                    "delivery_sample_fresh": self._sample is not None
                    and self._last - self._sample < self._stale}


class ReferencePublisher:
    """Server-bound adapter; use SecureEventBus from the canonical LOCI engine.

    A published event is local acceptance, not remote receipt or authorization.
    No task_id envelope field is relied on; task identity is inside signed payload.
    """
    def __init__(self, bus, governor, *, agent, project, allowed_peers):
        if not agent or not project or not allowed_peers:
            raise ValueError("operator-bound identity and peer scope required")
        self._bus, self._governor = bus, governor
        self._agent, self._project = agent, project
        self._peers = frozenset(allowed_peers)

    def publish(self, peer, value):
        if peer == self._agent or peer not in self._peers:
            raise PermissionError("peer outside server-owned scope")
        # Freeze the admitted object before passing it to the bus.
        validate(value)
        value = json.loads(json.dumps(value, separators=(",", ":")))
        if not self._governor.admit(value):
            return None  # backpressure: caller may retain bounded reference or defer
        return self._bus.publish(sender_agent=self._agent, project_id=self._project,
                                 event_type="agent.message", operation="send_message",
                                 recipient_agent=peer, payload=dict(value), expires_in=30)
