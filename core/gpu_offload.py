"""
Read-only memory observations and a legacy layer-ledger simulation.

NVIDIA counters are measured in MiB; *_mb names remain for compatibility.
Unavailable counters stay None. There is no verified Intel free-memory adapter
here, no pooled VRAM, physical layer transfer, private dispatcher or 70B admission.
The separate deployment planner requires fresh device/profile evidence.
"""

from __future__ import annotations

import json
import math
import subprocess
import time
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import Optional


# ── Constants ──────────────────────────────────────────────────────────────────

LANE_ARC = 1   # legacy Intel lane label
LANE_RTX = 0   # legacy NVIDIA lane label

ARC_TOTAL_MB    = 32_768   # 32 GB
RTX_TOTAL_MB    = 16_384   # 16 GB

# Thresholds
RTX_LOW_WATER_MB  = 2_048   # pull from Arc when RTX free < 2 GB
RTX_HIGH_WATER_MB = 4_096   # spill to Arc when RTX free > 4 GB (can reclaim)
ARC_LOW_WATER_MB  = 4_096   # never spill to Arc if Arc free < 4 GB

# NOTE: arc_offload_ring is a raw 4 MiB file pre-allocated by start.sh for the
#       future zero-copy DMA ring.  SHMStager uses a *separate* directory for
#       its JSON/blob manifest files so the two never conflict.
SHM_OFFLOAD_RING  = "/dev/shm/arc_offload_ring"   # raw ring file (DMA, future)
SHM_OFFLOAD_PATH  = "/dev/shm/arc_offload_stage"  # SHMStager blob directory
OFFLOAD_STATE_PATH = "/dev/shm/arc_offload_state.json"


class OffloadDir(Enum):
    NONE      = auto()
    RTX_TO_ARC = auto()   # spill: hot → cold storage
    ARC_TO_RTX = auto()   # pull: cold → hot inference


@dataclass
class VRAMStats:
    lane:       int
    total_mb:   Optional[int]
    used_mb:    Optional[int]
    free_mb:    Optional[int]
    timestamp:  float = field(default_factory=time.time)
    measurement_source: Optional[str] = None

    @property
    def available(self) -> bool:
        values = (self.total_mb, self.used_mb, self.free_mb)
        return (all(type(v) is int and 0 <= v <= 1048576 for v in values)
                and self.total_mb > 0 and self.used_mb + self.free_mb <= self.total_mb)

    @property
    def utilisation(self) -> Optional[float]:
        return self.used_mb / self.total_mb if self.available else None

    def public_metrics(self) -> dict:
        return {'available': self.available, 'unit': 'MiB',
                'measurement_source': self.measurement_source if self.available else None,
                'total_mb': self.total_mb if self.available else None,
                'used_mb': self.used_mb if self.available else None,
                'free_mb': self.free_mb if self.available else None,
                'util': round(self.utilisation, 3) if self.available else None,
                'util_pct': round(self.utilisation * 100, 1) if self.available else None,
                'util_kind': 'memory_occupancy', 'admission_authority': False}


@dataclass
class OffloadDecision:
    direction:    OffloadDir
    layer_ids:    list[str]        # model layer identifiers to move
    size_mb:      float
    reason:       str
    timestamp:    float = field(default_factory=time.time)


# ── VRAM query ─────────────────────────────────────────────────────────────────

def _nvidia_smi_stats(gpu_index: int = 0) -> Optional[tuple[int, int, int]]:
    """One read-only sample; reserved driver memory may leave a sum gap."""
    try:
        out = subprocess.check_output(
            ["nvidia-smi",
             f"--id={gpu_index}",
             "--query-gpu=memory.total,memory.used,memory.free",
             "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL,
            timeout=3,
        ).decode().strip()
        if len(out) > 4096 or len(out.splitlines()) != 1:
            return None
        values = tuple(int(value.strip()) for value in out.split(','))
        if len(values) != 3 or not VRAMStats(LANE_RTX, *values).available:
            return None
        return values
    except (subprocess.CalledProcessError, OSError, ValueError, subprocess.TimeoutExpired):
        return None


def _intel_gpu_free_mb() -> Optional[int]:
    """Unknown until a driver/device-specific memory counter is verified.

    GPU activity percentage cannot determine memory occupancy. Never substitute
    design capacity, Ollama residency, a default or another card's counter.
    """
    return None


def query_vram(lane: int) -> VRAMStats:
    """Return observed memory or explicit unknown, never assumed capacity."""
    if type(lane) is not int:
        raise ValueError('integer GPU lane required')
    if lane == LANE_RTX:
        values = _nvidia_smi_stats(gpu_index=0)
        return (VRAMStats(lane, *values, measurement_source='nvidia-smi') if values
                else VRAMStats(lane, None, None, None))
    if lane == LANE_ARC:
        return VRAMStats(lane, None, None, None)
    raise ValueError('unknown GPU lane')


# ── Offload policy ─────────────────────────────────────────────────────────────

def decide_offload(
    rtx: VRAMStats,
    arc: VRAMStats,
    pending_layers: list[str],
    layer_size_mb: float = 512.0,
    sovereignty_locked: bool = False,
) -> OffloadDecision:
    """
    Pure policy function — no I/O.

    Rules:
      1. If RTX free < LOW_WATER and Arc has room → pull from Arc (ARC_TO_RTX)
      2. If RTX free > HIGH_WATER and Arc free > LOW_WATER → spill (RTX_TO_ARC)
      3. If sovereignty_locked → never move weights off Arc
      4. No pending layers → NONE
    """
    if (not rtx.available or not arc.available or rtx.lane != LANE_RTX or arc.lane != LANE_ARC
            or any(type(v.timestamp) not in (int, float) or not math.isfinite(v.timestamp)
                   or not 0 <= time.time()-v.timestamp <= 5 for v in (rtx, arc))):
        return OffloadDecision(OffloadDir.NONE, [], 0., 'GPU memory unavailable or stale; no movement')
    if not pending_layers:
        return OffloadDecision(
            direction=OffloadDir.NONE,
            layer_ids=[],
            size_mb=0.0,
            reason="no pending layers",
        )

    if sovereignty_locked:
        return OffloadDecision(
            direction=OffloadDir.NONE,
            layer_ids=[],
            size_mb=0.0,
            reason="sovereignty lock — weights pinned to Arc",
        )

    # Pull: RTX needs more headroom
    if rtx.free_mb < RTX_LOW_WATER_MB:
        slots = max(1, int(arc.free_mb / layer_size_mb) - 1)
        batch = pending_layers[:slots]
        return OffloadDecision(
            direction=OffloadDir.ARC_TO_RTX,
            layer_ids=batch,
            size_mb=len(batch) * layer_size_mb,
            reason=f"RTX free {rtx.free_mb} MB < low-water {RTX_LOW_WATER_MB} MB",
        )

    # Spill: RTX has lots of room, Arc has room too
    if rtx.free_mb > RTX_HIGH_WATER_MB and arc.free_mb > ARC_LOW_WATER_MB:
        slots = max(1, int((rtx.free_mb - RTX_HIGH_WATER_MB) / layer_size_mb))
        batch = pending_layers[:slots]
        return OffloadDecision(
            direction=OffloadDir.RTX_TO_ARC,
            layer_ids=batch,
            size_mb=len(batch) * layer_size_mb,
            reason=f"RTX free {rtx.free_mb} MB > high-water {RTX_HIGH_WATER_MB} MB; spilling to Arc",
        )

    return OffloadDecision(
        direction=OffloadDir.NONE,
        layer_ids=[],
        size_mb=0.0,
        reason="VRAM within normal bounds",
    )


# ── SHM staging ───────────────────────────────────────────────────────────────

class SHMStager:
    """
    Stages model layer blobs in /dev/shm for cross-GPU transfer.
    Real implementation would use mmap + zero-copy DMA hints.
    This version writes JSON manifests; production would write raw tensors.
    """

    def __init__(self, path: str = SHM_OFFLOAD_PATH) -> None:
        self._path = Path(path)
        self._path.mkdir(exist_ok=True)

    def stage(self, layer_id: str, blob: bytes) -> Path:
        dest = self._path / f"{layer_id}.bin"
        dest.write_bytes(blob)
        return dest

    def unstage(self, layer_id: str) -> Optional[bytes]:
        src = self._path / f"{layer_id}.bin"
        if src.exists():
            data = src.read_bytes()
            src.unlink()
            return data
        return None

    def manifest(self) -> list[str]:
        return [p.stem for p in self._path.glob("*.bin")]


# ── GPUOffloadManager ─────────────────────────────────────────────────────────

class GPUOffloadManager:
    """
    Simulates layer bookkeeping; _apply does not transfer weights or run models.
    Unknown telemetry blocks movement. This is not runtime resource admission.
    """

    def __init__(self, shm_path: str = SHM_OFFLOAD_PATH) -> None:
        self._stager     = SHMStager(shm_path)
        self._arc_layers: list[str] = []   # layers currently on Arc
        self._rtx_layers: list[str] = []   # layers currently on RTX
        self._sovereignty_locked = False

    # ── External setters ──────────────────────────────────────────────────────

    def set_model_layers(self, layers: list[str]) -> None:
        """Register all layer IDs for the loaded model."""
        self._rtx_layers = list(layers)
        self._arc_layers = []

    def set_sovereignty_lock(self, locked: bool) -> None:
        """Prevent movement in the simulated layer ledger."""
        self._sovereignty_locked = locked

    # ── Main tick ─────────────────────────────────────────────────────────────

    def tick(self) -> OffloadDecision:
        """Query VRAM, decide, execute, publish state."""
        rtx_stats = query_vram(LANE_RTX)
        arc_stats  = query_vram(LANE_ARC)

        # Unknown observations cannot enter arithmetic or move the layer ledger.
        pending = self._arc_layers if rtx_stats.available and rtx_stats.free_mb < RTX_LOW_WATER_MB \
                  else self._rtx_layers

        decision = decide_offload(
            rtx=rtx_stats,
            arc=arc_stats,
            pending_layers=pending,
            sovereignty_locked=self._sovereignty_locked,
        )

        self._apply(decision)
        self._publish_state(rtx_stats, arc_stats, decision)
        return decision

    # ── Apply ─────────────────────────────────────────────────────────────────

    def _apply(self, decision: OffloadDecision) -> None:
        if decision.direction == OffloadDir.NONE:
            return

        if decision.direction == OffloadDir.RTX_TO_ARC:
            for lid in decision.layer_ids:
                if lid in self._rtx_layers:
                    self._rtx_layers.remove(lid)
                    self._arc_layers.append(lid)
                    # Production: DMA transfer via /dev/shm ring
                    # self._stager.stage(lid, model_state_dict[lid])

        elif decision.direction == OffloadDir.ARC_TO_RTX:
            for lid in decision.layer_ids:
                if lid in self._arc_layers:
                    self._arc_layers.remove(lid)
                    self._rtx_layers.append(lid)
                    # Production: pull blob from /dev/shm ring
                    # blob = self._stager.unstage(lid)
                    # model_state_dict[lid] = blob

    # ── State publish ─────────────────────────────────────────────────────────

    def _publish_state(
        self,
        rtx: VRAMStats,
        arc: VRAMStats,
        decision: OffloadDecision,
    ) -> None:
        state = {
            "timestamp":           time.time(),
            "rtx": rtx.public_metrics(),
            "arc": arc.public_metrics(),
            "layer_counts_kind": "simulation_only",
            "physical_transfer_implemented": False,
            "layers_on_rtx":       len(self._rtx_layers),
            "layers_on_arc":       len(self._arc_layers),
            "sovereignty_locked":  self._sovereignty_locked,
            "last_decision": {
                "direction": decision.direction.name,
                "layers":    decision.layer_ids,
                "size_mb":   decision.size_mb,
                "reason":    decision.reason,
            },
        }
        try:
            Path(OFFLOAD_STATE_PATH).write_text(json.dumps(state, indent=2))
        except OSError:
            pass

    @property
    def rtx_layer_count(self) -> int:
        return len(self._rtx_layers)

    @property
    def arc_layer_count(self) -> int:
        return len(self._arc_layers)


# ── Standalone test ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    mgr = GPUOffloadManager()
    # Pretend we have 40 model layers
    mgr.set_model_layers([f"layer_{i}" for i in range(40)])

    for _ in range(3):
        decision = mgr.tick()
        print(
            f"[gpu_offload] dir={decision.direction.name}"
            f"  rtx_layers={mgr.rtx_layer_count}"
            f"  arc_layers={mgr.arc_layer_count}"
            f"  reason={decision.reason}"
        )
        time.sleep(0.2)
