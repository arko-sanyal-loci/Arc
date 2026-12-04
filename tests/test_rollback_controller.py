import tempfile
import unittest
from pathlib import Path
from core.rollback_controller import RegressionGate, RollbackController, RollbackError

class RollbackControllerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.state = self.root / "state"
        self.controller = RollbackController(self.state)
    def tearDown(self): self.tmp.cleanup()
    def release(self, name, content, metrics):
        (self.source / "app.txt").write_text(content)
        return self.controller.capture(name, self.source, metrics)
    def test_promote_and_rollback_are_atomic_pointer_changes(self):
        self.release("baseline", "v1", {"latency_ms": 100, "quality": .90})
        self.controller.initialize_baseline("baseline")
        self.release("candidate", "v2", {"latency_ms": 103, "quality": .89})
        self.controller.promote("candidate", [
            RegressionGate("latency", "latency_ms", "lower", .05),
            RegressionGate("quality", "quality", "higher", .02),
        ])
        self.assertEqual(self.controller._pointer("current")["release_id"], "candidate")
        result = self.controller.rollback()
        self.assertEqual(result["current"]["release_id"], "baseline")
        self.assertTrue(self.controller.verify("baseline"))
    def test_failed_gate_does_not_change_current_or_previous(self):
        self.release("base", "v1", {"latency": 100})
        self.controller.initialize_baseline("base")
        self.release("bad", "v2", {"latency": 130})
        with self.assertRaises(RollbackError):
            self.controller.promote("bad", [RegressionGate("latency", "latency", "lower", .05)])
        self.assertEqual(self.controller._pointer("current")["release_id"], "base")
        self.assertIsNone(self.controller._pointer("previous"))
    def test_mutated_snapshot_fails_verification_and_blocks_rollback(self):
        self.release("base", "v1", {"metric": 1})
        self.controller.initialize_baseline("base")
        self.release("next", "v2", {"metric": 1})
        self.controller.promote("next", [RegressionGate("metric", "metric", "lower", 0)])
        (self.state / "releases" / "base" / "artifact" / "app.txt").write_text("tampered")
        self.assertFalse(self.controller.verify("base"))
        with self.assertRaises(RollbackError): self.controller.rollback()
        self.assertEqual(self.controller._pointer("current")["release_id"], "next")
    def test_rejects_symlinks_empty_artifacts_and_overwrite(self):
        target = self.root / "outside.txt"; target.write_text("x")
        (self.source / "link").symlink_to(target)
        with self.assertRaises(RollbackError): self.release("linked", "v1", {"m": 1})
        (self.source / "link").unlink()
        self.release("safe", "v1", {"m": 1})
        with self.assertRaises(FileExistsError): self.controller.capture("safe", self.source, {"m": 1})
    def test_immutable_baseline_prevents_cumulative_regression_drift(self):
        self.release("base", "v1", {"latency": 100})
        self.controller.initialize_baseline("base")
        self.release("v2", "v2", {"latency": 104})
        gate = [RegressionGate("latency", "latency", "lower", .05)]
        self.controller.promote("v2", gate)
        self.release("v3", "v3", {"latency": 108})
        with self.assertRaises(RollbackError): self.controller.promote("v3", gate)
        self.assertEqual(self.controller._pointer("current")["release_id"], "v2")
        self.assertEqual(self.controller._pointer("baseline")["release_id"], "base")
    def test_gate_rejects_nonfinite_metrics(self):
        with self.assertRaises(ValueError): RegressionGate("x", "x", "lower").check(float("nan"), 1)

if __name__ == "__main__": unittest.main()
