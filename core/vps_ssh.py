"""
core/vps_ssh.py — opt-in, allow-listed SSH to the Arc VPS via OpenSSH.

Disabled unless ARC_VPS_SSH_ENABLE=1 and ARC_VPS_HOST/ARC_VPS_USER are set
(ARC_VPS_USER=CHANGE_ME counts as unset). Key auth only (BatchMode), strict
host-key checking, no shell: the command is one allow-listed entry run as an
argument array. Optional: ARC_VPS_PORT (22), ARC_VPS_KEY (identity file).
"""
from __future__ import annotations

import json
import os
import subprocess
from typing import Any, Dict

ALLOWED_COMMANDS = {
    "uptime": "uptime",
    "disk": "df -h /",
    "memory": "free -m",
    "gpu": "nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv",
    "arc_service": "systemctl is-active arc",
}


def _config() -> Dict[str, str] | None:
    if os.environ.get("ARC_VPS_SSH_ENABLE", "").strip().lower() not in ("1", "true", "yes"):
        return None
    host, user = os.environ.get("ARC_VPS_HOST", ""), os.environ.get("ARC_VPS_USER", "")
    if not host or not user or user == "CHANGE_ME":
        return None
    return {"host": host, "user": user, "port": os.environ.get("ARC_VPS_PORT", "22"),
            "key": os.environ.get("ARC_VPS_KEY", "")}


def build_argv(cfg: Dict[str, str], name: str) -> list[str]:
    argv = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "ConnectTimeout=10", "-p", cfg["port"]]
    if cfg["key"]:
        argv += ["-i", cfg["key"]]
    return argv + [f'{cfg["user"]}@{cfg["host"]}', "--", ALLOWED_COMMANDS[name]]


def run(args: Dict[str, Any]) -> str:
    name = str(args.get("command", ""))
    if name not in ALLOWED_COMMANDS:
        return json.dumps({"error": f"command not allow-listed; choose one of {sorted(ALLOWED_COMMANDS)}"})
    cfg = _config()
    if cfg is None:
        return json.dumps({"error": "VPS SSH disabled or not configured "
                           "(ARC_VPS_SSH_ENABLE, ARC_VPS_HOST, ARC_VPS_USER)"})
    try:
        p = subprocess.run(build_argv(cfg, name), capture_output=True, text=True, timeout=30)
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"error": f"{type(exc).__name__}: {exc}"})
    return json.dumps({"exit": p.returncode, "stdout": p.stdout[-4000:], "stderr": p.stderr[-1000:]})


def register(dispatcher) -> None:
    dispatcher.register(
        "vps_exec", "Run one allow-listed read-only command on the Arc VPS over SSH.",
        {"type": "object", "properties": {"command": {"type": "string", "enum": sorted(ALLOWED_COMMANDS)}},
         "required": ["command"]},
        run, tags=["vps"], overwrite=True)
