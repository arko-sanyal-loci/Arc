# Arc release rollback controller

This controller is a filesystem-only release simulator. It snapshots caller-supplied build artifacts into immutable, hash-checked release directories, compares candidate metrics with the immutable baseline captured at initialization, and atomically updates `current.json` / `previous.json` pointers while preserving `baseline.json` unchanged. Promotion fails closed if files changed, gate metrics are missing, metrics are non-finite, or any regression gate fails. Rollback verifies the previous snapshot before switching pointers. Release snapshots are never pruned.

The module does not run deployment commands, touch system packages, start or stop services, or read the workstation. A real Arc runtime must separately consume the pointer after a human-reviewed integration; this PR only builds and tests the controller in isolation.

## Minimal use

```python
from core.rollback_controller import RegressionGate, RollbackController

controller = RollbackController("./rollback-state")
controller.capture("build-001", "./build", {"p95_latency_ms": 950, "quality": 0.91})
controller.initialize_baseline("build-001")
controller.capture("build-002", "./build-candidate", {"p95_latency_ms": 920, "quality": 0.90})
controller.promote("build-002", [
    RegressionGate("latency", "p95_latency_ms", "lower", 0.05),
    RegressionGate("quality", "quality", "higher", 0.02),
])
# One call restores the verified previous release pointer:
controller.rollback()
```

Run focused tests from the repository root with `python -m unittest discover -s tests` after placing these files into `core/` and `tests/`.
