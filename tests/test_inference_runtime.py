"""In-memory runtime contracts. No network, processes, models, or GPU."""
import asyncio
from dataclasses import replace
from functools import wraps

import pytest

from core.inference_runtime import (
    Busy, CapacityError, CleanupError, InferenceRuntimeAdapter, ModelKey,
    NotReady, Observation, RuntimeTimeout, StagedInference,
)
from core.model_stager import ModelSpec, ModelStager, PageCacheMover, Phase
from core.tier_stream import MB, Tier, TierStream


DRAFT = ModelKey("draft", "digest-draft", "gpu-a")
TARGET = ModelKey("target", "digest-target", "gpu-a")
OTHER = ModelKey("independent", "digest-other", "gpu-b")
BUDGET = 8 * MB
WAIT = 1.0
SHORT = 0.05


class Gate:
    def __init__(self, *, suppress_cancel=False):
        self.entered = asyncio.Event()
        self.open = asyncio.Event()
        self.cancelled = asyncio.Event()
        self.settled = asyncio.Event()
        self.suppress_cancel = suppress_cancel

    async def wait(self):
        self.entered.set()
        try:
            await self.open.wait()
        except asyncio.CancelledError:
            self.cancelled.set()
            if not self.suppress_cancel:
                raise
            await self.open.wait()
        finally:
            self.settled.set()


class FakeBackend:
    def __init__(self):
        self.calls = []
        self.owned = {}
        self.gates = {}
        self.overrides = {}
        self.load_error = None
        self.generate_error = None
        self.release_error = None
        self.release_ok = True

    async def _enter(self, action, lease):
        self.calls.append((action, lease.key, lease.id))
        if (gate := self.gates.get((action, lease.key))) is not None:
            await gate.wait()

    async def load(self, lease):
        self.owned[lease.id] = lease.key  # partial allocation before readiness
        await self._enter("load", lease)
        if self.load_error:
            raise self.load_error

    async def observe(self, lease):
        await self._enter("observe", lease)
        result = Observation(self.owned[lease.id], lease.id, True, True, MB, 2 * MB)
        return replace(result, **self.overrides.get(lease.key, {}))

    async def generate(self, target, request, *, draft):
        await self._enter("generate", target)
        assert self.owned[target.id] == target.key
        if draft:
            assert self.owned[draft.id] == draft.key
        if self.generate_error:
            raise self.generate_error
        return request, draft.key if draft else None

    async def release(self, lease):
        await self._enter("release", lease)
        if self.release_error:
            raise self.release_error
        if self.release_ok:
            self.owned.pop(lease.id, None)
        return self.release_ok


def setup(capacity=2 * BUDGET, *, cleanup_timeout=WAIT):
    backend = FakeBackend()
    return backend, InferenceRuntimeAdapter(
        backend, {"gpu-a": capacity, "gpu-b": BUDGET}, cleanup_timeout=cleanup_timeout)


def run(test):
    """Use pytest with stdlib asyncio, without an async pytest plugin."""
    # Tests bound their waits. The outer deadline catches a broken test/mock.
    @wraps(test)
    def sync(*args, **kwargs):
        return asyncio.run(asyncio.wait_for(test(*args, **kwargs), 4))

    return sync


def actions(backend):
    return [(action, key) for action, key, _ in backend.calls]


def make_staged(adapter, *, overlap=True):
    stager = ModelStager(
        TierStream(capacity_bytes={Tier.VRAM: (20 if overlap else 6) * MB,
                                   Tier.DDR5: 40 * MB}),
        ModelSpec.uniform("draft", 4 * MB, 2),
        ModelSpec.uniform("target", 4 * MB, 2),
    )
    facade = StagedInference(stager, adapter, draft=DRAFT, target=TARGET)
    stager.begin()
    return stager, facade


def advance(stager, expected):
    assert stager.scaffold_done() is expected
    for _ in range(4):
        stager.tick(0.14)
    assert stager.target_can_load()


@run
async def test_predicted_full_residency_and_successful_prefetch_cannot_generate(monkeypatch, tmp_path):
    # Simulate a successful advisory syscall for a disposable, non-model file.
    monkeypatch.setattr("core.model_stager.os.posix_fadvise", lambda *_: None, raising=False)
    monkeypatch.setattr("core.model_stager.os.POSIX_FADV_WILLNEED", 3, raising=False)
    backend, adapter = setup()
    stager, facade = make_staged(adapter)
    path = tmp_path / "fixture"
    path.touch()
    stager.target.path = str(path)
    mover = PageCacheMover([stager.target])
    stager.stream.mover = mover
    try:
        with pytest.raises(NotReady):
            await facade.generate_draft("prompt", timeout=WAIT)
        advance(stager, Phase.OVERLAP)
        assert mover.calls and stager.speculative_ready()
        assert facade.status()["predicted"]["residency_source"] == "prediction"
        assert facade.status()["runtime"]["target"]["observed"] is None
        with pytest.raises(NotReady):
            await facade.generate_target("prompt", timeout=WAIT, speculative=True)
        assert backend.calls == []
    finally:
        mover.close()


@run
async def test_verified_draft_and_target_and_fresh_pair_probe():
    backend, adapter = setup()
    stager, facade = make_staged(adapter)
    observed = await facade.prepare_draft(BUDGET, timeout=WAIT)
    assert observed.resident_weight_bytes == MB  # not derived from GGUF bytes
    assert facade.status()["runtime"]["draft"]["observed"]["key"]["artifact"] == DRAFT.artifact
    assert await facade.generate_draft("draft request", timeout=WAIT) == ("draft request", None)
    with pytest.raises(NotReady):
        await facade.prepare_target(BUDGET, timeout=WAIT)
    advance(stager, Phase.OVERLAP)
    await facade.prepare_target(BUDGET, timeout=WAIT)
    assert await facade.generate_target("pair", timeout=WAIT, speculative=True) == ("pair", DRAFT)
    assert actions(backend)[-3:] == [("observe", TARGET), ("observe", DRAFT), ("generate", TARGET)]
    await adapter.unload(TARGET, timeout=WAIT)
    await adapter.unload(DRAFT, timeout=WAIT)


@pytest.mark.parametrize("change", [
    {"key": replace(TARGET, name="wrong-model")},
    {"key": replace(TARGET, artifact="old-artifact")},
    {"key": replace(TARGET, device="wrong-gpu")},
    {"lease_id": "old-lease"},
    {"ready": False},
    {"weights_fully_resident": False},
    {"resident_weight_bytes": 0},
    {"committed_vram_bytes": BUDGET + 1},
    {"committed_vram_bytes": 1},
])
@run
async def test_rejects_invalid_backend_attestation(change):
    backend, adapter = setup()
    backend.overrides[TARGET] = change
    with pytest.raises(NotReady):
        await adapter.load(TARGET, BUDGET, timeout=WAIT)
    assert adapter.status(TARGET)["observed"] is None
    with pytest.raises(NotReady):
        await adapter.generate(TARGET, "", timeout=WAIT)
    await adapter.unload(TARGET, timeout=WAIT)
    assert [action for action, _ in actions(backend)] == ["load", "observe", "release"]
    assert adapter.status(TARGET)["reserved_vram_bytes"] == 0


@run
async def test_stale_readiness_rechecked_and_never_calls_generation():
    backend, adapter = setup()
    await adapter.load(TARGET, BUDGET, timeout=WAIT)
    backend.overrides[TARGET] = {"ready": False}
    with pytest.raises(NotReady):
        await adapter.generate(TARGET, "", timeout=WAIT)
    await adapter.unload(TARGET, timeout=WAIT)
    assert actions(backend) == [
        ("load", TARGET), ("observe", TARGET), ("observe", TARGET), ("release", TARGET)]


@run
async def test_speculation_requires_both_fresh_leases():
    backend, adapter = setup()
    await adapter.load(TARGET, BUDGET, timeout=WAIT)
    with pytest.raises(NotReady):
        await adapter.generate(TARGET, "", timeout=WAIT, draft=DRAFT)
    await adapter.load(DRAFT, BUDGET, timeout=WAIT)
    backend.overrides[DRAFT] = {"ready": False}
    with pytest.raises(NotReady):
        await adapter.generate(TARGET, "", timeout=WAIT, draft=DRAFT)
    await adapter.unload(TARGET, timeout=WAIT)
    await adapter.unload(DRAFT, timeout=WAIT)
    assert not any(action == "generate" for action, _ in actions(backend))


@run
async def test_atomic_reservations_duplicate_load_and_per_device_isolation():
    backend, adapter = setup(capacity=BUDGET)
    gate = backend.gates["load", TARGET] = Gate()
    first = asyncio.create_task(adapter.load(TARGET, BUDGET, timeout=WAIT))
    await asyncio.wait_for(gate.entered.wait(), WAIT)
    with pytest.raises(CapacityError):
        await adapter.load(DRAFT, 1, timeout=WAIT)
    with pytest.raises(Busy):
        await adapter.load(TARGET, BUDGET, timeout=WAIT)
    with pytest.raises(NotReady):
        await adapter.generate(TARGET, "", timeout=WAIT)
    await adapter.load(OTHER, BUDGET, timeout=WAIT)
    gate.open.set()
    await first
    assert [key for action, key in actions(backend) if action == "load"] == [TARGET, OTHER]
    await adapter.unload(TARGET, timeout=WAIT)
    await adapter.unload(OTHER, timeout=WAIT)


@pytest.mark.parametrize("interrupt", ["cancel", "timeout"])
@run
async def test_noncooperative_load_is_bounded_and_late_success_rolls_back(interrupt):
    backend, adapter = setup()
    gate = backend.gates["load", TARGET] = Gate(suppress_cancel=True)
    attempt = asyncio.create_task(adapter.load(
        TARGET, BUDGET, timeout=SHORT if interrupt == "timeout" else WAIT))
    await asyncio.wait_for(gate.entered.wait(), WAIT)
    if interrupt == "cancel":
        attempt.cancel()
    done, _ = await asyncio.wait({attempt}, timeout=0.5)
    assert attempt in done and not gate.settled.is_set()
    with pytest.raises(RuntimeTimeout if interrupt == "timeout" else asyncio.CancelledError):
        attempt.result()
    assert adapter.status(TARGET)["device_fenced"]
    assert adapter.status(TARGET)["reserved_vram_bytes"] == BUDGET
    assert actions(backend) == [("load", TARGET)]
    with pytest.raises(CapacityError):
        await adapter.load(DRAFT, 1, timeout=WAIT)
    await adapter.load(OTHER, BUDGET, timeout=WAIT)
    gate.open.set()
    await adapter.unload(TARGET, timeout=WAIT)
    assert adapter.status(TARGET)["state"] == "absent"
    assert actions(backend) == [
        ("load", TARGET), ("load", OTHER), ("observe", OTHER), ("release", TARGET)]
    await adapter.unload(OTHER, timeout=WAIT)


@run
async def test_probe_ignoring_timeout_cannot_dispatch_late_generation():
    backend, adapter = setup()
    await adapter.load(TARGET, BUDGET, timeout=WAIT)
    gate = backend.gates["observe", TARGET] = Gate(suppress_cancel=True)
    with pytest.raises(RuntimeTimeout):
        await adapter.generate(TARGET, "", timeout=SHORT)
    await asyncio.wait_for(gate.cancelled.wait(), WAIT)
    assert ("generate", TARGET) not in actions(backend)
    gate.open.set()
    await adapter.unload(TARGET, timeout=WAIT)
    assert ("generate", TARGET) not in actions(backend)


@run
async def test_partial_load_rollback_and_reuse_gets_new_epoch():
    backend, adapter = setup()
    backend.load_error = OSError("failed after allocating")
    with pytest.raises(OSError):
        await adapter.load(TARGET, BUDGET, timeout=WAIT)
    await adapter.unload(TARGET, timeout=WAIT)
    assert not backend.owned
    failed_id = backend.calls[0][2]
    backend.load_error = None
    observation = await adapter.load(TARGET, BUDGET, timeout=WAIT)
    assert observation.lease_id != failed_id
    await adapter.unload(TARGET, timeout=WAIT)


@pytest.mark.parametrize("raise_error", [False, True])
@run
async def test_unconfirmed_rollback_quarantines_until_successful_retry(raise_error):
    backend, adapter = setup()
    backend.load_error = OSError("allocation failed")
    backend.release_ok = False
    if raise_error:
        backend.release_error = OSError("release failed")
    with pytest.raises(OSError):
        await adapter.load(TARGET, BUDGET, timeout=WAIT)
    with pytest.raises(CleanupError):
        await adapter.unload(TARGET, timeout=WAIT)
    status = adapter.status(TARGET)
    assert status["state"] == "quarantined" and status["reserved_vram_bytes"] == BUDGET
    assert status["observed"] is None and status["cleanup_error"]
    with pytest.raises(CapacityError):
        await adapter.load(DRAFT, 1, timeout=WAIT)
    backend.load_error = backend.release_error = None
    backend.release_ok = True
    await adapter.unload(TARGET, timeout=WAIT)
    await adapter.unload(TARGET, timeout=WAIT)
    assert actions(backend).count(("release", TARGET)) == 2
    assert not backend.owned
    await adapter.load(DRAFT, BUDGET, timeout=WAIT)
    await adapter.unload(DRAFT, timeout=WAIT)


@run
async def test_noncooperative_release_times_out_and_never_releases_twice_concurrently():
    backend, adapter = setup(cleanup_timeout=SHORT)
    await adapter.load(TARGET, BUDGET, timeout=WAIT)
    gate = backend.gates["release", TARGET] = Gate(suppress_cancel=True)
    with pytest.raises(CleanupError):
        await adapter.unload(TARGET, timeout=WAIT)
    await asyncio.wait_for(gate.cancelled.wait(), WAIT)
    assert adapter.status(TARGET)["cleanup_error"] == "RuntimeTimeout"
    with pytest.raises(CleanupError, match="still running"):
        await adapter.unload(TARGET, timeout=WAIT)
    assert actions(backend).count(("release", TARGET)) == 1
    gate.open.set()
    await asyncio.wait_for(gate.settled.wait(), WAIT)
    assert adapter.status(TARGET)["device_fenced"]  # late success is not published
    await adapter.unload(TARGET, timeout=WAIT)
    assert adapter.status(TARGET)["state"] == "absent"


@run
async def test_generate_failure_and_concurrent_unload():
    backend, adapter = setup()
    await adapter.load(TARGET, BUDGET, timeout=WAIT)
    gate = backend.gates["generate", TARGET] = Gate()
    backend.generate_error = OSError("backend disconnected")
    generating = asyncio.create_task(adapter.generate(TARGET, "", timeout=WAIT))
    await asyncio.wait_for(gate.entered.wait(), WAIT)
    with pytest.raises(Busy):
        await adapter.unload(TARGET, timeout=WAIT)
    with pytest.raises(Busy):
        await adapter.generate(TARGET, "", timeout=WAIT)
    gate.open.set()
    with pytest.raises(OSError):
        await generating
    with pytest.raises(NotReady):
        await adapter.generate(TARGET, "", timeout=WAIT)
    await adapter.unload(TARGET, timeout=WAIT)


@run
async def test_generation_cancellation_fences_until_backend_settles():
    backend, adapter = setup()
    await adapter.load(TARGET, BUDGET, timeout=WAIT)
    gate = backend.gates["generate", TARGET] = Gate(suppress_cancel=True)
    generating = asyncio.create_task(adapter.generate(TARGET, "", timeout=WAIT))
    await asyncio.wait_for(gate.entered.wait(), WAIT)
    generating.cancel()
    with pytest.raises(asyncio.CancelledError):
        await generating
    assert adapter.status(TARGET)["device_fenced"]
    assert ("release", TARGET) not in actions(backend)
    gate.open.set()
    await adapter.unload(TARGET, timeout=WAIT)
    assert not backend.owned


@run
async def test_handoff_waits_for_confirmed_draft_release_then_new_target_readiness():
    backend, adapter = setup(capacity=BUDGET)
    stager, facade = make_staged(adapter, overlap=False)
    await facade.prepare_draft(BUDGET, timeout=WAIT)
    advance(stager, Phase.HANDOFF)
    draft_gate = backend.gates["release", DRAFT] = Gate()
    target_gate = backend.gates["observe", TARGET] = Gate()
    switch = asyncio.create_task(facade.prepare_target(BUDGET, timeout=WAIT))
    await asyncio.wait_for(draft_gate.entered.wait(), WAIT)
    assert ("load", TARGET) not in actions(backend)
    with pytest.raises(NotReady):
        await facade.generate_target("", timeout=WAIT)
    draft_gate.open.set()
    await asyncio.wait_for(target_gate.entered.wait(), WAIT)
    with pytest.raises(NotReady):
        await facade.generate_target("", timeout=WAIT)
    target_gate.open.set()
    await switch
    with pytest.raises(NotReady):
        await facade.generate_target("", timeout=WAIT, speculative=True)
    assert await facade.generate_target("handoff", timeout=WAIT) == ("handoff", None)
    await adapter.unload(TARGET, timeout=WAIT)


@run
async def test_handoff_release_failure_or_deadline_never_starts_target_load():
    backend, adapter = setup(capacity=BUDGET)
    stager, facade = make_staged(adapter, overlap=False)
    await facade.prepare_draft(BUDGET, timeout=WAIT)
    advance(stager, Phase.HANDOFF)
    gate = backend.gates["release", DRAFT] = Gate()
    backend.release_ok = False
    with pytest.raises(RuntimeTimeout):
        await facade.prepare_target(BUDGET, timeout=SHORT)
    assert ("load", TARGET) not in actions(backend)
    assert adapter.status(DRAFT)["device_fenced"]
    gate.open.set()
    with pytest.raises(CleanupError):
        await adapter.unload(DRAFT, timeout=WAIT)
    with pytest.raises(CleanupError):
        await facade.prepare_target(BUDGET, timeout=WAIT)
    assert ("load", TARGET) not in actions(backend)
    backend.release_ok = True
    await adapter.unload(DRAFT, timeout=WAIT)


@pytest.mark.parametrize("invalid", [0, -1, float("nan"), float("inf")])
@run
async def test_invalid_timeout_has_no_side_effects(invalid):
    backend, adapter = setup()
    with pytest.raises(ValueError):
        await adapter.load(TARGET, BUDGET, timeout=invalid)
    assert not backend.calls


@run
async def test_runtime_capacity_can_reject_predicted_overlap_without_evicting_draft():
    backend, adapter = setup(capacity=BUDGET)
    stager, facade = make_staged(adapter)
    await facade.prepare_draft(BUDGET, timeout=WAIT)
    advance(stager, Phase.OVERLAP)
    assert stager.speculative_ready()
    with pytest.raises(CapacityError):
        await facade.prepare_target(BUDGET, timeout=WAIT)
    assert ("load", TARGET) not in actions(backend)
    assert adapter.status(DRAFT)["state"] == "ready"
    await adapter.unload(DRAFT, timeout=WAIT)


@run
async def test_impossible_target_budget_does_not_unload_draft():
    backend, adapter = setup(capacity=BUDGET)
    stager, facade = make_staged(adapter, overlap=False)
    await facade.prepare_draft(BUDGET, timeout=WAIT)
    advance(stager, Phase.HANDOFF)
    with pytest.raises(CapacityError):
        await facade.prepare_target(BUDGET + 1, timeout=WAIT)
    assert ("release", DRAFT) not in actions(backend)
    await adapter.unload(DRAFT, timeout=WAIT)


@run
async def test_cancelled_unload_does_not_cancel_cleanup_or_publish_readiness():
    backend, adapter = setup()
    await adapter.load(TARGET, BUDGET, timeout=WAIT)
    gate = backend.gates["release", TARGET] = Gate()
    unload = asyncio.create_task(adapter.unload(TARGET, timeout=WAIT))
    await asyncio.wait_for(gate.entered.wait(), WAIT)
    unload.cancel()
    with pytest.raises(asyncio.CancelledError):
        await unload
    assert adapter.status(TARGET)["device_fenced"]
    assert not gate.cancelled.is_set()
    gate.open.set()
    await adapter.unload(TARGET, timeout=WAIT)
    assert adapter.status(TARGET)["state"] == "absent"
    assert actions(backend).count(("release", TARGET)) == 1
