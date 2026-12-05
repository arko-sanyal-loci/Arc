"""Local user-service inventory and narrowly allowlisted recovery actions.

This module intentionally talks only to the current user's systemd instance.
It never accepts an arbitrary command, unit name, environment, or memory path
from a browser client.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass


UNIT_NAME = re.compile(r"^[A-Za-z0-9_.@:-]+\.service$")


@dataclass(frozen=True)
class ServicePolicy:
    reason: str
    recovery: str


# Only these units may be changed through the UI. Other discovered services
# remain visible but are deliberately read-only.
SERVICE_POLICIES = {
    "ascent-control-center.service": ServicePolicy(
        "Ascent local service console and recovery UI.", "restart"
    ),
    "loci-ollama-nvidia.service": ServicePolicy(
        "LOCI local-only NVIDIA inference lane on loopback port 11434.", "restart"
    ),
    "loci-ollama-intel.service": ServicePolicy(
        "LOCI local-only Intel inference lane on loopback port 11435.", "restart"
    ),
    "loci-mcp.service": ServicePolicy(
        "LOCI Memory Engine MCP daemon for local agent access.", "restart"
    ),
    "loci-sync.service": ServicePolicy(
        "LOCI synchronization daemon; follows the MCP service.", "restart"
    ),
    "arc-workstation-tunnel.service": ServicePolicy(
        "Arc workstation reverse SSH tunnel used by the local workstation integration.", "restart"
    ),
}


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["systemctl", "--user", *args],
        text=True,
        capture_output=True,
        timeout=5,
        check=False,
    )


def _value(output: str, key: str) -> str:
    prefix = f"{key}="
    for line in output.splitlines():
        if line.startswith(prefix):
            return line[len(prefix) :]
    return ""


def _unit_names() -> list[str]:
    result = _run("list-units", "--type=service", "--all", "--no-legend", "--no-pager")
    names: list[str] = []
    for line in result.stdout.splitlines():
        fields = line.split(None, 4)
        if fields and UNIT_NAME.fullmatch(fields[0]):
            names.append(fields[0])
    return sorted(set(names))


def inventory() -> dict:
    """Return current user-service state, including why each unit is known."""
    services = []
    for unit in _unit_names():
        result = _run(
            "show",
            unit,
            "--no-page",
            "--property=Id,Description,ActiveState,SubState,UnitFileState,MainPID,ExecMainStartTimestamp,ExecStart",
        )
        if result.returncode != 0:
            continue
        policy = SERVICE_POLICIES.get(unit)
        services.append(
            {
                "unit": unit,
                "description": _value(result.stdout, "Description") or unit,
                "active_state": _value(result.stdout, "ActiveState") or "unknown",
                "sub_state": _value(result.stdout, "SubState") or "unknown",
                "unit_file_state": _value(result.stdout, "UnitFileState") or "unknown",
                "main_pid": int(_value(result.stdout, "MainPID") or 0),
                "started_at": _value(result.stdout, "ExecMainStartTimestamp"),
                "exec_start": _value(result.stdout, "ExecStart"),
                "reason": policy.reason if policy else "Discovered in the current user's systemd service manager.",
                "can_recover": policy is not None,
                "recovery": policy.recovery if policy else None,
            }
        )
    return {"manager": "systemd --user", "services": services}


def recover(unit: str) -> dict:
    """Restart an explicitly allowlisted service and return its resulting state."""
    if unit not in SERVICE_POLICIES or not UNIT_NAME.fullmatch(unit):
        raise ValueError("service is not allowlisted for UI recovery")
    result = _run("restart", unit)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip() or "systemd restart failed"
        raise RuntimeError(detail)
    return {"unit": unit, "action": "restart", "inventory": inventory()}
