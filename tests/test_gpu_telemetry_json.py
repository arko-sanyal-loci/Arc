"""Read-only telemetry normalization; synthetic command/sysfs fixtures only."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from core import gpu_telemetry as telemetry


class GPUTelemetryJSONTests(unittest.TestCase):
    def test_nonfinite_and_missing_numbers_become_unknown(self):
        for value in ('NaN', 'nan', 'Infinity', '-inf', '+inf', '1e309', '', 'N/A', '[Not Supported]'):
            with self.subTest(value=value):
                self.assertIsNone(telemetry._number(value))
        self.assertEqual(telemetry._number('0'), 0)
        self.assertEqual(telemetry._number('12.5'), 12.5)

    def test_actual_collector_serializes_nonfinite_nvidia_sample_as_null(self):
        row = '0,Fixture GPU,NaN,inf,-Infinity,1e309,NaN,inf,NaN,inf,nan,P8'
        with patch.object(telemetry.subprocess, 'check_output', return_value=row), patch.object(telemetry, '_intel_devices', return_value=[]):
            result = telemetry.collect_gpu_telemetry()
        serialized = json.dumps(result, allow_nan=False)
        sample = json.loads(serialized)['devices'][0]
        for key in ('temperature_c', 'gpu_util_pct', 'memory_util_pct', 'memory_total_mb', 'memory_used_mb', 'power_draw_w', 'power_limit_w', 'sm_clock_mhz', 'memory_clock_mhz'):
            self.assertIsNone(sample[key])
        self.assertEqual(sample['alerts'], [])

    def test_finite_zero_and_saturation_readings_are_retained(self):
        row = '0,Fixture GPU,0,0,0,16000,15000,170,180,885,7001,P8'
        with patch.object(telemetry.subprocess, 'check_output', return_value=row):
            result = telemetry._nvidia()[0]
        self.assertEqual(result['temperature_c'], 0)
        self.assertEqual(result['gpu_util_pct'], 0)
        self.assertEqual(result['memory_used_mb'], 15000)
        self.assertIn('vram', {alert['kind'] for alert in result['alerts']})

    def test_connector_paths_are_not_counted_as_additional_intel_devices(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            for card in ('card0', 'card0-DP-1', 'card0-HDMI-A-1'):
                path = base / card / 'device'
                path.mkdir(parents=True)
                (path / 'vendor').write_text('0x8086')
            with patch.object(telemetry, 'Path', return_value=base):
                result = telemetry._intel_devices()
        self.assertEqual(len(result), 1)
        self.assertIsNone(result[0]['memory_total_mb'])
        self.assertIsNone(result[0]['gpu_util_pct'])
        json.dumps(result, allow_nan=False)
