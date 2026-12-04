"""Run with python -m tests.bench_runtime_endurance --seconds 60.

Reuses the unit mock and the same adapter and stagers for the entire run.
No services, GPUs, weights, network or external fixture.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import platform
import statistics
import time
from collections import Counter

from core.inference_runtime import CapacityError, CleanupError, ModelKey, NotReady, RuntimeTimeout
from core.model_stager import Phase
from tests.test_inference_runtime import (
    BUDGET, DRAFT, OTHER, TARGET, WAIT, Gate, advance, make_staged, setup,
)


EXTRA = ModelKey("pressure", "digest-pressure", TARGET.device)


async def expect(error, operation):
    try:
        await operation
    except error:
        return
    raise AssertionError(f"expected {error.__name__}")


async def soak(seconds: float, minimum_rounds: int) -> dict:
    backend, adapter = setup()
    overlap, overlap_api = make_staged(adapter)
    handoff, handoff_api = make_staged(adapter, overlap=False)
    counts = Counter()
    latencies = []
    max_owned = 0
    start = time.monotonic()
    rounds = 0
    while rounds < minimum_rounds or time.monotonic() - start < seconds:
        began = time.monotonic()
        for stager, api, phase in (
            (overlap, overlap_api, Phase.OVERLAP), (handoff, handoff_api, Phase.HANDOFF),
        ):
            stager.begin()
            await expect(NotReady, api.generate_draft("draft", timeout=WAIT))
            await api.prepare_draft(BUDGET, timeout=WAIT)
            assert await api.generate_draft("draft", timeout=WAIT) == ("draft", None)
            advance(stager, phase)
            await expect(NotReady, api.generate_target("target", timeout=WAIT))
            await api.prepare_target(BUDGET, timeout=WAIT)
            paired = phase is Phase.OVERLAP
            assert adapter.status(DRAFT)["state"] == ("ready" if paired else "absent")
            assert await api.generate_target("target", timeout=WAIT, speculative=paired) == (
                "target", DRAFT if paired else None)
            max_owned = max(max_owned, len(backend.owned))
            if paired:
                await expect(CapacityError, adapter.load(EXTRA, BUDGET, timeout=WAIT))
                counts["capacity_refusals"] += 1
            await adapter.unload(TARGET, timeout=WAIT)
            await adapter.unload(DRAFT, timeout=WAIT)
            counts["overlap" if paired else "handoff"] += 1

        gate = backend.gates["load", TARGET] = Gate(suppress_cancel=True)
        task = asyncio.create_task(adapter.load(TARGET, BUDGET, timeout=WAIT))
        await asyncio.wait_for(gate.entered.wait(), WAIT)
        task.cancel()
        await expect(asyncio.CancelledError, task)
        assert adapter.status(TARGET)["device_fenced"]
        assert adapter.status(TARGET)["reserved_vram_bytes"] == BUDGET
        # This device is independent of the quarantined target.
        await adapter.load(OTHER, BUDGET, timeout=WAIT)
        await expect(CapacityError, adapter.load(EXTRA, BUDGET, timeout=WAIT))
        gate.open.set()
        await adapter.unload(TARGET, timeout=WAIT)
        await adapter.unload(OTHER, timeout=WAIT)
        del backend.gates["load", TARGET]
        counts["cancelled_load_recoveries"] += 1
        counts["capacity_refusals"] += 1

        await adapter.load(TARGET, BUDGET, timeout=WAIT)
        backend.overrides[TARGET] = {"lease_id": "retired-epoch"}
        generate_count = sum(call[0] == "generate" for call in backend.calls)
        await expect(NotReady, adapter.generate(TARGET, "stale", timeout=WAIT))
        assert generate_count == sum(call[0] == "generate" for call in backend.calls)
        del backend.overrides[TARGET]
        await adapter.unload(TARGET, timeout=WAIT)
        counts["stale_lease_refusals"] += 1

        await adapter.load(TARGET, BUDGET, timeout=WAIT)
        backend.release_ok = False
        await expect(CleanupError, adapter.unload(TARGET, timeout=WAIT))
        assert adapter.status(TARGET)["device_fenced"]
        await expect(NotReady, adapter.generate(TARGET, "fenced", timeout=WAIT))
        backend.release_ok = True
        await adapter.unload(TARGET, timeout=WAIT)
        counts["quarantine_recoveries"] += 1

        if rounds % 64 == 0:
            gate = backend.gates["observe", TARGET] = Gate(suppress_cancel=True)
            await expect(RuntimeTimeout, adapter.load(TARGET, BUDGET, timeout=0.02))
            assert adapter.status(TARGET)["device_fenced"]
            gate.open.set()
            await adapter.unload(TARGET, timeout=WAIT)
            del backend.gates["observe", TARGET]
            counts["probe_timeout_recoveries"] += 1

        assert not backend.owned
        for key in (DRAFT, TARGET, EXTRA, OTHER):
            status = adapter.status(key)
            assert status["state"] == "absent" and status["reserved_vram_bytes"] == 0
            assert status["observed"] is None and not status["device_fenced"]
        assert asyncio.all_tasks() == {asyncio.current_task()}
        counts["mock_dispatches"] += sum(call[0] == "generate" for call in backend.calls)
        backend.calls.clear()
        rounds += 1
        latencies.append((time.monotonic() - began) * 1000)

    return {
        "python": platform.python_version(),
        "elapsed_seconds": round(time.monotonic() - start, 3),
        "rounds": rounds,
        "counts": dict(counts),
        "mock_round_p50_ms": round(statistics.median(latencies), 3),
        "mock_round_p95_ms": round(sorted(latencies)[int(0.95 * (len(latencies) - 1))], 3),
        "peak_concurrent_owned_models_observed": max_owned,
        "leaked_mock_allocations": len(backend.owned),
        "pending_worker_tasks": len(asyncio.all_tasks()) - 1,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--minimum-rounds", type=int, default=1000)
    args = parser.parse_args()
    if not 0 < args.seconds <= 3600 or args.minimum_rounds < 1:
        parser.error("choose 0 < seconds <= 3600 and at least one round")
    print(json.dumps(asyncio.run(soak(args.seconds, args.minimum_rounds)), indent=2))


if __name__ == "__main__":
    main()
