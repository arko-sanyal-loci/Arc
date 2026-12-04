import os
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def test_existing_workspace_is_preserved_and_dirty_push_is_rejected(tmp_path):
    workspace = tmp_path / "console with spaces"
    repo = workspace / "repos" / "arc-review"
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-b", "codex/local-test", str(repo)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.test",
                    "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-m", "fixture"],
                   check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin",
                    "https://github.com/arko-sanyal-loci/arc.git"], check=True)
    (repo / "scripts").mkdir()
    shutil.copy(ROOT / "scripts/goal_loop.py", repo / "scripts/goal_loop.py")
    skill = repo / "skills/arc-goal-loop"
    skill.mkdir(parents=True)
    shutil.copy(ROOT / "skills/arc-goal-loop/SKILL.md", skill / "SKILL.md")
    marker = repo / "local-work.txt"
    marker.write_text("preserve my uncommitted changes")
    tools = tmp_path / "bin"
    tools.mkdir()
    # This is a hermetic workstation simulation: no auth or push calls leave it.
    (tools / "id").write_text("#!/bin/sh\n[ \"$1\" = -u ] && echo 1000\n")
    (tools / "gh").write_text("#!/bin/sh\n[ \"$1 $2\" = 'auth status' ]\n")
    for tool in tools.iterdir():
        tool.chmod(0o700)
    env = {**os.environ, "PATH": str(tools) + os.pathsep + os.environ["PATH"]}
    command = ["bash", str(ROOT / "scripts/goal_workspace.sh"), "--workspace", str(workspace)]
    first = subprocess.run(command, env=env, capture_output=True, text=True)
    assert first.returncode == 0, first.stderr
    handoff = workspace / "HANDOFF.md"
    handoff.write_text("existing session's revised handoff")
    second = subprocess.run(command + ["--goal", "different incoming goal"], env=env, capture_output=True, text=True)
    assert second.returncode == 0, second.stderr
    assert handoff.read_text() == "existing session's revised handoff"
    assert marker.read_text() == "preserve my uncommitted changes"
    pushed = subprocess.run(command + ["--push"], env=env, capture_output=True, text=True)
    assert pushed.returncode != 0
    assert "commit selected files" in pushed.stderr
