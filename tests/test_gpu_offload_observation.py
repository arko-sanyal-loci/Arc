"""CPU-only observation contracts; no real commands, devices or application startup."""
import asyncio
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from core import gpu_offload as gpu


class GPUObservationTests(unittest.TestCase):
    def test_unavailable_commands_are_unknown(self):
        errors=[FileNotFoundError(),PermissionError(),subprocess.TimeoutExpired('mock',3),
                subprocess.CalledProcessError(1,'mock')]
        for error in errors:
            with self.subTest(error=type(error).__name__), patch.object(gpu.subprocess,'check_output',side_effect=error):
                observed=gpu.query_vram(gpu.LANE_RTX)
                self.assertFalse(observed.available)
                self.assertIsNone(observed.free_mb)

    def test_malformed_and_invalid_counters_are_unknown(self):
        for raw in [b'',b'N/A, N/A, N/A',b'10, -1, 9',b'10.5, 2, 8',b'10, nan, 8',
                    b'10, 8, 8',b'0, 0, 0',b'10, 1',b'10, 1, 9, 0',
                    b'10, 1, 9\n10, 1, 9',b'1048577, 1, 1',b'\xff']:
            with self.subTest(raw=raw),patch.object(gpu.subprocess,'check_output',return_value=raw):
                self.assertFalse(gpu.query_vram(gpu.LANE_RTX).available)

    def test_zero_free_and_reserved_gap_are_measured_not_defaults(self):
        for raw,expected in [(b'16000, 16000, 0',(16000,16000,0)),(b'16000, 4000, 11500',(16000,4000,11500))]:
            with patch.object(gpu.subprocess,'check_output',return_value=raw) as command:
                observed=gpu.query_vram(gpu.LANE_RTX)
            self.assertTrue(observed.available)
            self.assertEqual((observed.total_mb,observed.used_mb,observed.free_mb),expected)
            self.assertEqual(command.call_args.kwargs['timeout'],3)
            metrics=observed.public_metrics()
            self.assertEqual(metrics['free_mb'],expected[2])
            self.assertEqual(metrics['util_kind'],'memory_occupancy')
            self.assertFalse(metrics['admission_authority'])
            self.assertEqual(metrics['util_pct'],round(expected[1]/expected[0]*100,1))

    def test_intel_never_derives_free_memory_from_busy_or_reads_sysfs(self):
        with patch.object(Path,'glob',side_effect=AssertionError('no device glob')), \
             patch.object(Path,'read_text',side_effect=AssertionError('no mem_busy reads')), \
             patch.object(gpu.subprocess,'check_output',side_effect=AssertionError('no commands')):
            self.assertIsNone(gpu._intel_gpu_free_mb())
            observed=gpu.query_vram(gpu.LANE_ARC)
        metrics=observed.public_metrics()
        self.assertFalse(metrics['available'])
        for key in ('total_mb','used_mb','free_mb','util','util_pct','measurement_source'):
            self.assertIsNone(metrics[key])
        self.assertIn('null',json.dumps(metrics))

    def test_planner_unknown_stale_future_and_wrong_lane_noop(self):
        fresh=lambda lane:gpu.VRAMStats(lane,16000,1000,15000,timestamp=100)
        variants=[gpu.VRAMStats(0,None,None,None,timestamp=100),
                  gpu.VRAMStats(0,16000,1000,15000,timestamp=94),
                  gpu.VRAMStats(0,16000,1000,15000,timestamp=101),
                  gpu.VRAMStats(1,16000,1000,15000,timestamp=100),
                  gpu.VRAMStats(0,16000,1000,15000,timestamp=float('nan'))]
        with patch.object(gpu.time,'time',return_value=100):
            for rtx in variants:
                result=gpu.decide_offload(rtx,fresh(1),['synthetic-layer'])
                self.assertEqual(result.direction,gpu.OffloadDir.NONE)
                self.assertEqual(result.layer_ids,[])
            for arc in [gpu.VRAMStats(1,None,None,None,timestamp=100),fresh(0),
                        gpu.VRAMStats(1,16000,1000,15000,timestamp=90)]:
                self.assertEqual(gpu.decide_offload(fresh(0),arc,['x']).direction,gpu.OffloadDir.NONE)

    def test_unknown_tick_preserves_simulated_layer_allocations(self):
        with tempfile.TemporaryDirectory() as root:
            manager=gpu.GPUOffloadManager(str(Path(root)/'synthetic-shm'))
            manager.set_model_layers(['one','two'])
            manager._arc_layers=['three']
            state=Path(root)/'state.json'
            with patch.object(gpu,'OFFLOAD_STATE_PATH',str(state)), \
                 patch.object(gpu,'query_vram',side_effect=lambda lane:gpu.VRAMStats(lane,None,None,None)):
                result=manager.tick()
            self.assertEqual(result.direction,gpu.OffloadDir.NONE)
            self.assertEqual(manager._rtx_layers,['one','two'])
            self.assertEqual(manager._arc_layers,['three'])
            output=json.loads(state.read_text())
            self.assertFalse(output['physical_transfer_implemented'])
            self.assertEqual(output['layer_counts_kind'],'simulation_only')
            self.assertFalse(output['arc']['admission_authority'])
            self.assertIsNone(output['arc']['free_mb'])

    def test_actual_status_function_unknown_json_without_startup(self):
        from app import server
        def observed(lane):return gpu.VRAMStats(lane,None,None,None)
        with patch.object(server,'query_vram',side_effect=observed), \
             patch.object(server.Path,'read_text',return_value='{}'), \
             patch.object(server,'engine_sync',None),patch.object(server,'tier_stream',None):
            payload=asyncio.run(server.status())
        decoded=json.loads(json.dumps(payload))
        for lane in ('rtx','arc'):
            self.assertFalse(decoded['gpu'][lane]['available'])
            self.assertIsNone(decoded['gpu'][lane]['free_mb'])
            self.assertIsNone(decoded['gpu'][lane]['util_pct'])
            self.assertFalse(decoded['gpu'][lane]['admission_authority'])


if __name__=='__main__':unittest.main()
