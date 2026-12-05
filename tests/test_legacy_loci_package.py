"""PR6 package/codec recovery: no providers, models, service or private fixtures."""
import importlib
import os
from pathlib import Path
import pkgutil
import subprocess
import sys
import tempfile
import unittest


class LegacyLociPackageTests(unittest.TestCase):
    def test_all_loci_modules_import_as_package(self):
        package = importlib.import_module('loci')
        names = [module.name for module in pkgutil.walk_packages(package.__path__, prefix='loci.')]
        self.assertGreaterEqual(len(names), 8)
        for name in names:
            with self.subTest(module=name):
                importlib.import_module(name)

    def test_package_ignores_conflicting_top_level_sibling_names(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ('slp_encoding', 'cas_router', 'overlap', 'dual_write'):
                (Path(folder)/(name+'.py')).write_text("raise RuntimeError('foreign sibling imported')\n")
            repo_root = Path(__file__).resolve().parents[1]
            env = {**os.environ, 'PYTHONPATH': os.pathsep.join((folder, str(repo_root))),
                   'PYTHONDONTWRITEBYTECODE': '1'}
            imports = ';'.join('import loci.'+name for name in
                ('car_front', 'card_stream', 'cas_router', 'crystallize', 'dual_write',
                 'glassbox_ingest', 'hybrid_compose', 'playground'))
            result = subprocess.run([sys.executable, '-c', imports], cwd=folder,
                                    capture_output=True, text=True, timeout=10, env=env)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_heat_codec_quantization(self):
        from loci.slp_encoding import ALPHA, H_MAX, UINT16_MAX, heat_to_u16, u16_to_heat
        step = (H_MAX-ALPHA)/UINT16_MAX
        for heat in (ALPHA, .35, .70, .80, H_MAX):
            with self.subTest(heat=heat):
                self.assertLessEqual(abs(u16_to_heat(heat_to_u16(heat))-heat), step)
        self.assertAlmostEqual(u16_to_heat(heat_to_u16(0.)), ALPHA)
        self.assertAlmostEqual(u16_to_heat(heat_to_u16(2.)), H_MAX)

    def test_register_cache_line_round_trip(self):
        from loci.slp_encoding import (ALPHA, H_MAX, UINT16_MAX, CACHE_LINE_BYTES,
            ClassFlags, RoutingHint, SLPRegister, pack_cache_line, unpack_cache_line)
        registers = [SLPRegister(node_id=i, category_id=7, timestamp_s=1700000000+i,
            heat=.5+i/10, class_flags=ClassFlags(0), routing_hint=RoutingHint(0),
            content_sha_lo32=0xABCD+i) for i in range(3)]
        line = pack_cache_line(registers, seq=42)
        self.assertEqual(len(line), CACHE_LINE_BYTES)
        sequence, decoded = unpack_cache_line(line)
        self.assertEqual(sequence, 42)
        self.assertEqual([r.node_id for r in decoded], [0, 1, 2])
        for original, recovered in zip(registers, decoded):
            self.assertLessEqual(abs(original.heat-recovered.heat), (H_MAX-ALPHA)/UINT16_MAX)
            self.assertEqual(original.content_sha_lo32, recovered.content_sha_lo32)


if __name__ == '__main__':
    unittest.main()
