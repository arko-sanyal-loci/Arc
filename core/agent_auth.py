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
from typing import Any


class AgentAuthenticationError(Exception):
    pass


def authenticate_agent(*, authorization: str | None, agent_id: str,
                       project_id: str, locus_id: str, provider: str) -> None:
    """Bind the caller's bearer secret to one agent and its allowed scope."""
    try:
        registry: Any = json.loads(os.environ.get("ARC_AGENT_CREDENTIALS_JSON", "{}"))
    except json.JSONDecodeError as exc:
        raise AgentAuthenticationError("agent credential registry is invalid") from exc
    if not isinstance(registry, dict):
        raise AgentAuthenticationError("agent credential registry is invalid")
    entry = registry.get(agent_id)
    if not isinstance(entry, dict):
        raise AgentAuthenticationError("agent credentials rejected")
    expected = entry.get("token")
    scheme, _, supplied = (authorization or "").partition(" ")
    if (not isinstance(expected, str) or len(expected) < 32 or
            scheme.lower() != "bearer" or not supplied or
            not hmac.compare_digest(supplied, expected)):
        raise AgentAuthenticationError("agent credentials rejected")
    projects = entry.get("projects", {})
    loci = projects.get(project_id) if isinstance(projects, dict) else None
    providers = entry.get("providers", ["LOCAL"])
    if (not isinstance(loci, list) or locus_id not in loci or
            not isinstance(providers, list) or provider not in providers):
        raise AgentAuthenticationError("agent scope rejected")
