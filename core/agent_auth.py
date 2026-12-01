"""Server-side credential binding for the loopback agent inference route.

Credential configuration stays in the process environment, never in a chat
payload or cache key. Example::

    ARC_AGENT_CREDENTIALS_JSON='{"agent-a":{"token":"<32+ random chars>",
      "projects":{"project-a":["locus-1"]},"providers":["LOCAL"]}}'
"""

from __future__ import annotations

import hmac
import json
import os
import stat
from typing import Any


class AgentAuthenticationError(Exception):
    pass


def _registry_json() -> str:
    path = os.environ.get("ARC_AGENT_CREDENTIALS_FILE")
    if not path:
        return os.environ.get("ARC_AGENT_CREDENTIALS_JSON", "{}")
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
                    info.st_mode & 0o077 or info.st_size > 65_536):
                raise AgentAuthenticationError("agent credential file must be private")
            return os.read(fd, 65_537).decode("utf-8")
        finally:
            os.close(fd)
    except (OSError, UnicodeError) as exc:
        raise AgentAuthenticationError("agent credential file cannot be read") from exc


def authenticate_agent(*, authorization: str | None, agent_id: str,
                       project_id: str, locus_id: str, provider: str,
                       require_unique_token: bool = False) -> None:
    """Bind the caller's bearer secret to one agent and its allowed scope."""
    try:
        registry: Any = json.loads(_registry_json())
    except json.JSONDecodeError as exc:
        raise AgentAuthenticationError("agent credential registry is invalid") from exc
    if not isinstance(registry, dict):
        raise AgentAuthenticationError("agent credential registry is invalid")
    entry = registry.get(agent_id)
    if not isinstance(entry, dict):
        raise AgentAuthenticationError("agent credentials rejected")
    expected = entry.get("token")
    scheme, _, supplied = (authorization or "").partition(" ")
    if (not isinstance(expected, str) or not expected.isascii() or len(expected) < 32 or
            scheme.lower() != "bearer" or not supplied or
            not hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))):
        raise AgentAuthenticationError("agent credentials rejected")
    if require_unique_token and any(
        name != agent_id and isinstance(other, dict) and other.get("token") == expected
        for name, other in registry.items()
    ):
        raise AgentAuthenticationError("project memory requires an unshared agent credential")
    projects = entry.get("projects", {})
    loci = projects.get(project_id) if isinstance(projects, dict) else None
    providers = entry.get("providers", ["LOCAL"])
    if (not isinstance(loci, list) or locus_id not in loci or
            not isinstance(providers, list) or provider not in providers):
        raise AgentAuthenticationError("agent scope rejected")
