import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import shader_fixture as s

CLI = [sys.executable, str(Path(s.__file__))]


class FixtureTests(unittest.TestCase):
    def test_rgb_corners_and_ppm(self):
        expected = bytes([0, 0, 0, 255, 0, 127, 0, 255, 127, 255, 255, 255])
        self.assertEqual(s.render(s.CpuGradient(), 2, 2), expected)
        self.assertEqual(s.ppm(expected, 2, 2), b"P6\n2 2\n255\n" + expected)

    def test_invalid_input_and_total_work(self):
        for w,h in [(0,2),(2,1025),(True,5)]:
            with self.subTest(w=w,h=h), self.assertRaises(ValueError):
                s.render(s.CpuGradient(), w,h)
        with self.assertRaises(ValueError):
            s.benchmark(s.CpuGradient(),1024,1024,30,5)

    def test_provider_malformed_content_fails_without_fallback(self):
        class Bad:
            label = "deliberately malformed"
            def rgb(self, width, height):
                return b""
        with self.assertRaises(ValueError):
            s.render(Bad(),2,2)

    def test_cli_render_never_overwrites(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"image.ppm"
            args = CLI+["render",str(path),"--width","2","--height","2"]
            self.assertEqual(subprocess.run(args,capture_output=True).returncode,0)
            original = path.read_bytes()
            self.assertEqual(subprocess.run(args,capture_output=True).returncode,2)
            self.assertEqual(path.read_bytes(),original)

    def test_cli_caps_and_benchmark_are_distinct(self):
        caps = json.loads(subprocess.check_output(CLI+["capabilities"]))
        self.assertEqual(caps["hardware_probe"],"not attempted")
        self.assertFalse(caps["accelerator_supported"])
        trial = json.loads(subprocess.check_output(CLI+["benchmark","--width","2","--height","2","--runs","3"]))
        self.assertEqual(trial["backend"],"python-cpu")
        self.assertEqual(len(trial["samples_ms"]),3)
        self.assertGreaterEqual(trial["p95_ms"],trial["median_ms"])
        self.assertRegex(trial["rgb_sha256"],r"^[0-9a-f]{64}$")
