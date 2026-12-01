import asyncio
import unittest

from core.inference_runtime import (
    BackendContractError, InferenceRuntimeAdapter, ModelKey, Observation,
)


class SyntheticBackend:
    def __init__(self):
        self.release_entered = asyncio.Event()
        self.allow_release = asyncio.Event()
        self.lazy_entered = False

    async def load(self, lease):
        pass

    async def observe(self, lease):
        return Observation(lease.key, lease.id, True, True, 4, 8)

    async def generate(self, target, mode, *, draft):
        if mode == 'sync':
            def stream():
                self.lazy_entered = True
                yield 'unexpected'
            return stream()
        if mode == 'async':
            async def stream():
                self.lazy_entered = True
                yield 'unexpected'
            return stream()
        if mode == 'awaitable':
            async def deferred():
                self.lazy_entered = True
                return 'unexpected'
            return deferred()
        return {'text': 'complete'}

    async def release(self, lease):
        self.release_entered.set()
        await self.allow_release.wait()
        return True


class MaterializedRuntimeTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.backend = SyntheticBackend()
        self.key = ModelKey('model', 'sha', 'fixture-gpu')
        self.runtime = InferenceRuntimeAdapter(self.backend, {'fixture-gpu': 8})
        await self.runtime.load(self.key, 8, timeout=1)

    async def assert_rejected(self, mode):
        with self.assertRaises(BackendContractError):
            await self.runtime.generate(self.key, mode, timeout=1)
        await asyncio.wait_for(self.backend.release_entered.wait(), 1)
        status = self.runtime.status(self.key)
        self.assertFalse(self.backend.lazy_entered)
        self.assertTrue(status['device_fenced'])
        self.assertEqual(status['state'], 'quarantined')
        self.backend.allow_release.set()
        await self.runtime.unload(self.key, timeout=1)
        self.assertEqual(self.runtime.status(self.key)['state'], 'absent')

    async def test_deferred_coroutine_rejected(self):
        await self.assert_rejected('awaitable')

    async def test_generator_rejected(self):
        await self.assert_rejected('sync')

    async def test_async_generator_rejected(self):
        await self.assert_rejected('async')

    async def test_completed_result_releases_generation_gate(self):
        self.assertEqual(await self.runtime.generate(self.key, 'value', timeout=1), {'text': 'complete'})
        self.assertEqual(self.runtime.status(self.key)['state'], 'ready')
        self.backend.allow_release.set()
        await self.runtime.unload(self.key, timeout=1)


class BlockingBackend(SyntheticBackend):
    def __init__(self):
        super().__init__()
        self.generating = asyncio.Event()
        self.cancelled = asyncio.Event()
        self.finish = asyncio.Event()
        self.finished = asyncio.Event()

    async def generate(self, target, mode, *, draft):
        self.generating.set()
        try:
            try:
                await self.finish.wait()
            except asyncio.CancelledError:
                self.cancelled.set()
                await self.finish.wait()
            return {'text': 'too late'}
        finally:
            self.finished.set()

    async def release(self, lease):
        assert self.finished.is_set(), 'cleanup overlapped live generation'
        return await super().release(lease)


class InterruptedRuntimeTest(unittest.IsolatedAsyncioTestCase):
    async def assert_fenced_until_worker_and_cleanup_exit(self, interrupt):
        from core.inference_runtime import CapacityError, RuntimeTimeout
        backend = BlockingBackend()
        target = ModelKey('model', 'sha', 'fixture-gpu')
        replacement = ModelKey('other', 'other-sha', 'fixture-gpu')
        runtime = InferenceRuntimeAdapter(backend, {'fixture-gpu': 16})
        await runtime.load(target, 8, timeout=1)
        task = asyncio.create_task(
            runtime.generate(target, 'block', timeout=0.1 if interrupt == 'timeout' else 1)
        )
        await asyncio.wait_for(backend.generating.wait(), 1)
        try:
            if interrupt == 'cancel':
                task.cancel()
            error = asyncio.CancelledError if interrupt == 'cancel' else RuntimeTimeout
            with self.assertRaises(error):
                await task
            await asyncio.wait_for(backend.cancelled.wait(), 1)
            self.assertFalse(backend.release_entered.is_set())
            self.assertTrue(runtime.status(target)['device_fenced'])
            with self.assertRaises(CapacityError):
                await runtime.load(replacement, 8, timeout=1)
            backend.finish.set()
            await asyncio.wait_for(backend.release_entered.wait(), 1)
            self.assertTrue(runtime.status(target)['device_fenced'])
        finally:
            backend.finish.set()
            backend.allow_release.set()
            await runtime.unload(target, timeout=1)
        self.assertFalse(runtime.status(target)['device_fenced'])
        await runtime.load(replacement, 8, timeout=1)
        await runtime.unload(replacement, timeout=1)

    async def test_request_timeout_keeps_budget_fenced(self):
        await self.assert_fenced_until_worker_and_cleanup_exit('timeout')

    async def test_client_cancel_keeps_budget_fenced(self):
        await self.assert_fenced_until_worker_and_cleanup_exit('cancel')
