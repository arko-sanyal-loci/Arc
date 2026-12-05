"""Synthetic metadata fixtures only; no actual personal folder inventory."""
import importlib.util
import json
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location(
    "arc_orientation", Path(__file__).parents[1] / "scripts" / "arc_orientation.py")
orientation = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(orientation)


class OrientationTests(unittest.TestCase):
    def test_depth_exclusions_and_no_content_reads(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("safe/child/too-deep", "private-data", "personal", "old-backup",
                         "node_modules", ".git", "__pycache__", "memory", "memory-export",
                         "saved-credentials", "project-secrets", "MEMORY_EXPORTS",
                         "exported-memory", "secret", "credentials.saved"):
                (root / name).mkdir(parents=True)
            (root / "safe" / "memory.json").write_text("must never be read")
            (root / "linked").symlink_to(root / "safe", target_is_directory=True)
            with patch("builtins.open", side_effect=AssertionError("content read")):
                result = orientation.folder_map([root])
            relative = [str(Path(row["path"]).relative_to(root)) for row in result["directories"]]
            self.assertEqual(relative, [".", "safe", "safe/child"])
            self.assertFalse(result["truncated"])

    def test_global_directory_and_entry_limits(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for number in range(12):
                (root / f"dir-{number:02}").mkdir()
            with patch.object(orientation, "MAX_DIRS", 4), patch.object(orientation, "MAX_ENTRIES", 6):
                result = orientation.folder_map([root])
            self.assertEqual(len(result["directories"]), 4)
            self.assertTrue(result["truncated"])
            self.assertEqual(result["notices"][0]["reason"], "entry limit reached")

    def test_missing_tool_and_bounded_subprocess(self):
        with patch.object(orientation.shutil, "which", return_value=None):
            self.assertEqual(orientation.command(["absent"])["status"], "unknown")
        result = orientation.command([sys.executable, "-c", "print('x' * 40000)"])
        self.assertEqual(result, {"status": "unknown", "reason": "output limit exceeded"})
        result = orientation.command([sys.executable, "-c", "print('ok')"])
        self.assertEqual(result, {"status": "observed", "output": "ok"})

    def test_receipts_are_unique_and_private(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(orientation.tempfile, "tempdir", directory):
                first = orientation.write_receipt({"synthetic": True})
                second = orientation.write_receipt({"synthetic": True})
            self.assertNotEqual(first, second)
            self.assertEqual(stat.S_IMODE(first.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(first.parent.stat().st_mode), 0o700)
            self.assertEqual(json.loads(first.read_text()), {"synthetic": True})

    def test_git_reads_references_only_without_status_or_remotes(self):
        calls = []

        def fake_command(argv):
            calls.append(argv)
            self.assertNotIn("status", argv)
            self.assertNotIn("diff", argv)
            self.assertNotIn("remote", argv)
            return {"status": "observed", "output": "fixture"}

        with patch.object(orientation, "command", side_effect=fake_command):
            result = orientation.git_metadata(Path("/workspace/synthetic"))
        self.assertEqual(result["dirty"], "not_inspected")
        self.assertEqual(result["scope"], "selected_git_checkout_only")
        self.assertIn("unknown", result["installed_source_revision"])
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][-3:], ["rev-parse", "--verify", "HEAD"])
        self.assertEqual(calls[1][-4:], ["symbolic-ref", "--quiet", "--short", "HEAD"])
        self.assertTrue(all("--no-optional-locks" in call for call in calls))
        self.assertTrue(all("core.fsmonitor=false" in call for call in calls))
        self.assertTrue(all("core.hooksPath=/dev/null" in call for call in calls))

    def test_sensitive_name_variants_preserve_memory_engine_code(self):
        for name in ("memory-export", "memory_exports", "exported-memory", "memory-store",
                     "saved-credentials", "saved.credentials", "SECRETS", "project-secret"):
            self.assertTrue(orientation.excluded(name), name)
        for name in ("Loci-MemoryEngine", "loci-memory-engine", "arc-review", "source"):
            self.assertFalse(orientation.excluded(name), name)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "Loci-MemoryEngine" / "memory-export").mkdir(parents=True)
            (root / "Loci-MemoryEngine" / "core").mkdir()
            paths = [Path(row["path"]).relative_to(root).as_posix()
                     for row in orientation.folder_map([root])["directories"]]
            self.assertEqual(paths, [".", "Loci-MemoryEngine", "Loci-MemoryEngine/core"])

    def test_authorized_roots_include_only_selected_code_locations(self):
        with patch.object(orientation.Path, "home", return_value=Path("/synthetic-user")):
            self.assertEqual(orientation.allowed_roots(), [
                Path("/workspace"), Path("/synthetic-user/Desktop/GitHub"),
                Path("/synthetic-user/LOCI-Workspace/repos")])

    def test_ancestor_symlink_is_rejected_without_scanning_target(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "target" / "repo").mkdir(parents=True)
            (root / "link").symlink_to(root / "target", target_is_directory=True)
            selected = root / "link" / "repo"
            self.assertFalse(orientation.safe_ancestors(selected))
            self.assertTrue(orientation.safe_ancestors(root / "target" / "repo"))
            with patch.object(orientation.os, "scandir", side_effect=AssertionError("linked target scanned")):
                result = orientation.folder_map([selected])
            self.assertEqual(result["directories"], [])
            self.assertEqual(result["notices"][0]["status"], "unknown")

    def test_cli_rejects_linked_root_and_repo_before_collection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "target" / "repo").mkdir(parents=True)
            (root / "link").symlink_to(root / "target", target_is_directory=True)
            linked_root = root / "link" / "repo"
            for argv in (["orientation", "--root", str(linked_root)],
                         ["orientation", "--repo", str(linked_root)]):
                with self.subTest(argv=argv), \
                     patch.object(orientation, "allowed_roots", return_value=[linked_root]), \
                     patch.object(sys, "argv", argv), \
                     patch.object(orientation, "collect", side_effect=AssertionError("unsafe collection")), \
                     patch("sys.stderr"):
                    with self.assertRaises(SystemExit) as error:
                        orientation.main()
                    self.assertEqual(error.exception.code, 2)

    def test_collect_uses_only_local_metadata_commands(self):
        calls = []
        with patch.object(orientation, "system_file", return_value={"status": "unknown"}), \
             patch.object(orientation, "folder_map", return_value={"directories": []}), \
             patch.object(orientation, "command", side_effect=lambda argv: calls.append(argv) or {"status": "unknown"}):
            result = orientation.collect([])
        self.assertEqual(calls, [["ip", "-o", "address", "show"],
                                 ["ip", "-4", "route", "show", "default"],
                                 ["ip", "-6", "route", "show", "default"]])
        self.assertEqual(result["host_fingerprint_sha256"], "unknown")
        self.assertIn("time_utc", result)
        self.assertIn("time_dhaka", result)


if __name__ == "__main__":
    unittest.main()
