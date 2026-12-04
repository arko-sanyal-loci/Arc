import json
from pathlib import Path
import subprocess
import sys


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "goal_loop.py"


def call(root, *args, ok=True):
    result = subprocess.run([sys.executable, str(SCRIPT), "--state-dir", str(root), *args],
                            capture_output=True, text=True)
    assert (result.returncode == 0) == ok, result.stderr
    return json.loads(result.stdout) if ok else result.stderr


def test_claim_scope_checkpoint_and_learning_survive_restart(tmp_path):
    root = tmp_path / "state"
    first = call(root, "init", "--goal", "Stage memory on CPU", "--acceptance", "Idempotent imports")
    assert call(root, "init", "--goal", "Do not replace existing intent")["head_hash"] == first["head_hash"]
    call(root, "claim", "--agent", "codex", "--locus", "cpu")
    assert "another agent" in call(root, "claim", "--agent", "arc", "--locus", "cpu", ok=False)
    assert "matching" in call(root, "release", "--agent", "codex", "--locus", "other", ok=False)
    result = call(root, "checkpoint", "--agent", "codex", "--locus", "cpu", "--status", "progress",
                  "--evidence", "fixture import passed, revision abc", "--learning", "source has original_at",
                  "--next-action", "Test import idempotence on snapshot")
    assert result["lease"]["until"] == 0
    assert call(root, "status")["next_action"] == "Test import idempotence on snapshot"
    call(root, "claim", "--agent", "arc", "--locus", "cpu")


def test_tampered_chain_and_symlink_are_rejected(tmp_path):
    root = tmp_path / "state"
    call(root, "init", "--goal", "Test")
    path = root / "goal.json"
    state = json.loads(path.read_text())
    state["events"][0]["details"]["goal"] = "changed"
    path.write_text(json.dumps(state))
    assert "does not verify" in call(root, "status", ok=False)
    link = tmp_path / "link"
    link.symlink_to(root, target_is_directory=True)
    assert "not a symlink" in call(link, "status", ok=False)


def test_context_is_bounded_and_keeps_latest_evidence(tmp_path):
    root = tmp_path / "state"
    args = ["init", "--goal", "g" * 1500]
    for _ in range(8):
        args += ["--acceptance", "a" * 400]
    call(root, *args)
    for _ in range(4):
        call(root, "claim", "--agent", "codex", "--locus", "cpu")
        result = call(root, "checkpoint", "--agent", "codex", "--locus", "cpu", "--status", "progress",
                      "--evidence", "e" * 700, "--learning", "l" * 500, "--next-action", "n" * 500)
    assert len(json.dumps(result, ensure_ascii=False, separators=(",", ":"))) <= 8000
    assert result["recent_checkpoints"][-1]["details"]["evidence"] == "e" * 700
