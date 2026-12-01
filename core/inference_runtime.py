"""Opt-in runtime boundary for staged inference. No live backend is selected here."""
from __future__ import annotations

import asyncio
import inspect
import math
from collections.abc import AsyncIterator, Iterator
import uuid
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any, Protocol

from core.model_stager import ModelStager, Phase


class RuntimeAdapterError(RuntimeError):
    pass


class NotReady(RuntimeAdapterError):
    pass


class Busy(RuntimeAdapterError):
    pass


class CapacityError(RuntimeAdapterError):
    pass


class CleanupError(RuntimeAdapterError):
    pass


class BackendContractError(RuntimeAdapterError):
    pass


class RuntimeTimeout(RuntimeAdapterError, TimeoutError):
    pass


class State(str, Enum):
    LOADING = "loading"
    READY = "ready"
    GENERATING = "generating"
    UNLOADING = "unloading"
    QUARANTINED = "quarantined"


@dataclass(frozen=True)
class ModelKey:
    name: str
    artifact: str  # immutable backend-verifiable identity, e.g. weights digest
    device: str    # stable GPU identity, not a mutable ordinal

    def __post_init__(self) -> None:
        if not all(isinstance(v, str) and v for v in (self.name, self.artifact, self.device)):
            raise ValueError("name, artifact and device must be nonempty strings")


@dataclass(frozen=True)
class Lease:
    key: ModelKey
    id: str
    budget_bytes: int


@dataclass(frozen=True)
class Observation:
    key: ModelKey
    lease_id: str
    ready: bool
    weights_fully_resident: bool
    resident_weight_bytes: int
    committed_vram_bytes: int  # includes KV/workspace reservations, not just weights


class RuntimeBackend(Protocol):
    """Trusted, nonblocking backend. All resources must be scoped to a lease.

    Enforce its VRAM ceiling throughout load and inference, including transient
    allocations and any KV/workspace. A successful load is not readiness proof.
    Observe must attest the actual artifact, GPU, health and full residency.
    Generate must atomically reject stale/unready leases at dispatch, including
    the optional draft, and may not reroute or silently offload to CPU.
    Return a completed response, not a stream, iterator or deferred awaitable.
    The adapter only owns generation until the response is materialized.
    Release is idempotent, including partial loads. Return True only after
    confirming no owned work or allocations remain and none can appear later.
    """

    async def load(self, lease: Lease) -> None: ...
    async def observe(self, lease: Lease) -> Observation: ...
    async def generate(self, target: Lease, request: Any, *, draft: Lease | None) -> Any: ...
    async def release(self, lease: Lease) -> bool: ...


@dataclass
class _Entry:
    lease: Lease
    state: State = State.LOADING
    observed: Observation | None = None
    observed_at: float | None = None
    cleanup: asyncio.Task | None = None
    release_task: asyncio.Task | None = None
    cleanup_error: str | None = None


def _deadline(timeout: float) -> float:
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")
    return asyncio.get_running_loop().time() + timeout


def _remaining(deadline: float) -> float:
    remaining = deadline - asyncio.get_running_loop().time()
    if remaining <= 0:
        raise RuntimeTimeout("runtime operation deadline exceeded")
    return remaining


def _task(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    # A caller may time out before a backend that suppresses cancellation settles.
    task.add_done_callback(lambda done: None if done.cancelled() else done.exception())
    return task


async def _wait(task: asyncio.Task, deadline: float):
    done, _ = await asyncio.wait({task}, timeout=_remaining(deadline))
    if not done:
        raise RuntimeTimeout("runtime operation deadline exceeded")
    _remaining(deadline)
    return task.result()


class InferenceRuntimeAdapter:
    """One event loop and one owner per device budget, without a staging scheduler."""

    def __init__(self, backend: RuntimeBackend, capacity_bytes: dict[str, int],
                 *, cleanup_timeout: float = 5.0) -> None:
        if not math.isfinite(cleanup_timeout) or cleanup_timeout <= 0:
            raise ValueError("cleanup_timeout must be finite and positive")
        if not capacity_bytes or any(not dev or type(n) is not int or n <= 0
                                     for dev, n in capacity_bytes.items()):
            raise ValueError("each device needs a positive integer byte budget")
        self._backend = backend
        self._capacity = dict(capacity_bytes)
        self._cleanup_timeout = cleanup_timeout
        self._entries: dict[ModelKey, _Entry] = {}
        self._loop: asyncio.AbstractEventLoop | None = None

    def _bind(self) -> None:
        loop = asyncio.get_running_loop()
        if self._loop is None:
            self._loop = loop
        elif self._loop is not loop:
            raise RuntimeError("runtime adapter belongs to a different event loop")

    def _used(self, device: str) -> int:
        return sum(e.lease.budget_bytes for e in self._entries.values()
                   if e.lease.key.device == device)

    def _fenced(self, device: str) -> bool:
        return any(e.state is State.QUARANTINED and e.lease.key.device == device
                   for e in self._entries.values())

    def status(self, key: ModelKey) -> dict:
        """Diagnostic snapshot, never a permission to generate."""
        self._bind()
        e = self._entries.get(key)
        return {
            "state": e.state.value if e else "absent",
            "reserved_vram_bytes": e.lease.budget_bytes if e else 0,
            "observed": asdict(e.observed) if e and e.observed else None,
            "observed_at_monotonic": e.observed_at if e else None,
            "device_fenced": self._fenced(key.device),
            "cleanup_error": e.cleanup_error if e else None,
        }

    async def _confirm(self, entry: _Entry, state: State,
                       deadline: float) -> tuple[Observation, float]:
        self._guard(entry, state, deadline)
        observed = await self._backend.observe(entry.lease)
        self._guard(entry, state, deadline)
        lease = entry.lease
        if not (isinstance(observed, Observation) and observed.key == lease.key
                and observed.lease_id == lease.id and observed.ready is True
                and observed.weights_fully_resident is True
                and type(observed.resident_weight_bytes) is int
                and type(observed.committed_vram_bytes) is int
                and 0 < observed.resident_weight_bytes <= observed.committed_vram_bytes
                <= lease.budget_bytes):
            raise NotReady("backend did not attest identity, GPU readiness and budget")
        return observed, asyncio.get_running_loop().time()

    def _guard(self, entry: _Entry, state: State, deadline: float) -> None:
        _remaining(deadline)
        if entry.state is not state or self._fenced(entry.lease.key.device):
            raise NotReady("runtime lease is no longer eligible")

    def _check_load_request(self, key: ModelKey, budget_bytes: int) -> None:
        if type(budget_bytes) is not int or budget_bytes <= 0:
            raise ValueError("budget_bytes must be a positive integer")
        if key in self._entries:
            raise Busy("model already owns a lease; unload before reloading")
        if budget_bytes > self._capacity.get(key.device, 0):
            raise CapacityError("request exceeds the device budget")

    async def load(self, key: ModelKey, budget_bytes: int, *, timeout: float) -> Observation:
        self._bind()
        deadline = _deadline(timeout)
        self._check_load_request(key, budget_bytes)
        if (self._fenced(key.device) or
                self._used(key.device) + budget_bytes > self._capacity[key.device]):
            raise CapacityError("device budget unavailable")
        # No suspension between the capacity check and reservation.
        entry = _Entry(Lease(key, uuid.uuid4().hex, budget_bytes))
        self._entries[key] = entry

        async def work():
            self._guard(entry, State.LOADING, deadline)
            await self._backend.load(entry.lease)
            return await self._confirm(entry, State.LOADING, deadline)

        worker = _task(work())
        try:
            observed, observed_at = await _wait(worker, deadline)
            self._guard(entry, State.LOADING, deadline)
        except (Exception, asyncio.CancelledError):
            self._rollback((entry,), worker)
            raise
        self._publish(entry, observed, observed_at)
        return observed

    @staticmethod
    def _publish(entry: _Entry, observed: Observation, observed_at: float) -> None:
        entry.observed = observed
        entry.observed_at = observed_at
        entry.state = State.READY

    async def generate(self, target: ModelKey, request: Any, *, timeout: float,
                       draft: ModelKey | None = None) -> Any:
        self._bind()
        deadline = _deadline(timeout)
        if draft == target:
            raise ValueError("draft and target must be distinct")
        keys = (target,) if draft is None else (target, draft)
        entries = []
        for key in keys:
            entry = self._entries.get(key)
            if entry is not None and entry.state is State.GENERATING:
                raise Busy("model has an in-flight generation")
            if entry is None or entry.state is not State.READY or self._fenced(key.device):
                raise NotReady("model has no eligible runtime lease")
            entries.append(entry)
        # Pin both leases before the first await. Unload cannot race a generation.
        for entry in entries:
            entry.state = State.GENERATING
            entry.observed = entry.observed_at = None

        async def work():
            observations = [await self._confirm(e, State.GENERATING, deadline) for e in entries]
            for e in entries:
                self._guard(e, State.GENERATING, deadline)
            result = await self._backend.generate(
                entries[0].lease, request, draft=entries[1].lease if draft else None)
            if isinstance(result, (AsyncIterator, Iterator)) or inspect.isawaitable(result):
                # Reject deferred work before republishing READY. Native generators can
                # be closed while this lease is still pinned; release owns any resources.
                if inspect.isasyncgen(result):
                    await result.aclose()
                elif inspect.isgenerator(result) or inspect.iscoroutine(result):
                    result.close()
                raise BackendContractError("backend returned a deferred generation result")
            return result, observations

        worker = _task(work())
        try:
            result, observations = await _wait(worker, deadline)
            for entry in entries:
                self._guard(entry, State.GENERATING, deadline)
        except (Exception, asyncio.CancelledError):
            self._rollback(entries, worker)
            raise
        for entry, (observed, observed_at) in zip(entries, observations):
            self._publish(entry, observed, observed_at)
        return result

    def _rollback(self, entries, worker: asyncio.Task) -> None:
        if not worker.done():
            worker.cancel()
        for entry in entries:
            entry.observed = entry.observed_at = None
            entry.state = State.QUARANTINED
            entry.cleanup = _task(self._release(entry, after=worker))

    async def _release(self, entry: _Entry, *, after: asyncio.Task | None = None) -> None:
        # Never unload against a load/generation that might still allocate or run.
        # This wait is in the background and does not extend a caller's deadline.
        if after is not None:
            await asyncio.wait({after})
        deadline = _deadline(self._cleanup_timeout)
        entry.release_task = _task(self._backend.release(entry.lease))
        try:
            if await _wait(entry.release_task, deadline) is not True:
                raise CleanupError("backend did not confirm release")
        except (Exception, asyncio.CancelledError) as error:
            if not entry.release_task.done():
                entry.release_task.cancel()
            entry.cleanup_error = type(error).__name__
            entry.state = State.QUARANTINED
        else:
            del self._entries[entry.lease.key]

    async def unload(self, key: ModelKey, *, timeout: float) -> None:
        """Release or retry cleanup. An absent lease is already released."""
        self._bind()
        deadline = _deadline(timeout)
        entry = self._entries.get(key)
        if entry is None:
            return
        if entry.state in (State.LOADING, State.GENERATING):
            raise Busy("cancel or await the owner operation before unloading")
        if entry.cleanup is None or entry.cleanup.done():
            if entry.release_task is not None and not entry.release_task.done():
                raise CleanupError("previous release still running; device remains fenced")
            if entry.state is not State.QUARANTINED:
                entry.state = State.UNLOADING
            entry.observed = entry.observed_at = None
            entry.cleanup_error = None
            entry.cleanup = _task(self._release(entry))
        try:
            await _wait(entry.cleanup, deadline)
        except (RuntimeTimeout, asyncio.CancelledError):
            if self._entries.get(key) is entry:
                entry.state = State.QUARANTINED
            raise
        if self._entries.get(key) is entry:
            raise CleanupError("release unconfirmed; device remains fenced")


class StagedInference:
    """Opt-in bridge. The stager still owns phase, heat, prefetch and tier policy.

    The caller drives one staging cycle on the adapter's event loop and unloads
    unused leases when done. The bridge never starts a backend on its own.
    """

    def __init__(self, stager: ModelStager, runtime: InferenceRuntimeAdapter,
                 *, draft: ModelKey, target: ModelKey) -> None:
        if (draft.name != stager.draft.name or target.name != stager.target.name
                or draft.name == target.name or draft.device != target.device):
            raise ValueError("stager requires distinct matching models on one device")
        self.stager, self.runtime = stager, runtime
        self.draft, self.target = draft, target

    def status(self) -> dict:
        predicted = self.stager.status() if self.stager.phase is not Phase.IDLE else {
            "phase": Phase.IDLE.value}
        return {
            "predicted": predicted,
            "runtime": {"draft": self.runtime.status(self.draft),
                        "target": self.runtime.status(self.target)},
        }

    async def prepare_draft(self, budget_bytes: int, *, timeout: float) -> Observation:
        if self.stager.phase is not Phase.SCAFFOLD:
            raise NotReady("stager is not scaffolding")
        return await self.runtime.load(self.draft, budget_bytes, timeout=timeout)

    async def prepare_target(self, budget_bytes: int, *, timeout: float) -> Observation:
        deadline = _deadline(timeout)
        phase = self.stager.phase
        if phase not in (Phase.OVERLAP, Phase.HANDOFF, Phase.TARGET):
            raise NotReady("wait for the scaffold decision")
        if not self.stager.target_can_load():
            raise NotReady("stager has not reached the target prefetch hint")
        self.runtime._bind()
        self.runtime._check_load_request(self.target, budget_bytes)
        if phase in (Phase.HANDOFF, Phase.TARGET):
            # A simulated warm demotion never frees the actual draft allocation.
            await self.runtime.unload(self.draft, timeout=_remaining(deadline))
        return await self.runtime.load(self.target, budget_bytes, timeout=_remaining(deadline))

    async def generate_draft(self, request: Any, *, timeout: float) -> Any:
        if self.stager.phase is not Phase.SCAFFOLD:
            raise NotReady("stager is not scaffolding")
        return await self.runtime.generate(self.draft, request, timeout=timeout)

    async def generate_target(self, request: Any, *, timeout: float,
                              speculative: bool = False) -> Any:
        phase = self.stager.phase
        if phase not in (Phase.OVERLAP, Phase.HANDOFF, Phase.TARGET):
            raise NotReady("wait for the scaffold decision")
        if speculative and phase is not Phase.OVERLAP:
            raise NotReady("speculation requires overlap")
        if phase is not Phase.OVERLAP and self.runtime.status(self.draft)["state"] != "absent":
            raise NotReady("handoff requires confirmed draft release")
        return await self.runtime.generate(
            self.target, request, timeout=timeout, draft=self.draft if speculative else None)
