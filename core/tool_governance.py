"""Durable staged governance records for Arc tool execution."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Optional


class ToolState(str, Enum):
    PROPOSED = "PROPOSED"
    FORECASTED = "FORECASTED"
    REFLECTED = "REFLECTED"
    AUTHORIZED = "AUTHORIZED"
    EXECUTING = "EXECUTING"
    VERIFIED = "VERIFIED"
    REVISE = "REVISE"
    DENIED = "DENIED"
    FAILED = "FAILED"
    ROLLED_BACK = "ROLLED_BACK"


@dataclass(frozen=True)
class ToolMetadata:
    capability: str = "general"
    side_effects: str = "unknown"
    externality: str = "unknown"
    reversible: bool = False
    approval_class: str = "explicit"

    @property
    def auto_authorizable(self) -> bool:
        return self.approval_class == "local_ephemeral" or (
            self.approval_class == "read_only"
            and self.side_effects == "none"
            and self.externality in {"none", "read"}
        )


@dataclass
class ToolProposal:
    proposal_id: str
    tool_call_id: str
    tool_name: str
    arguments_hash: str
    purpose: str
    expected_output: str
    affected_entities: list[str]
    dependencies: list[str]
    authorization_scope: str
    reversible: bool
    rollback_plan: str
    forecast_score: int
    forecast_rationale: str
    reflection: str = ""
    revision: str = ""
    required_approval_class: str = "read_only"
    execution_result_hash: str = ""
    observed_outcome: str = ""
    verification_evidence: list[str] = field(default_factory=list)
    state: ToolState = ToolState.PROPOSED
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)


def stable_hash(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class ProposalStore:
    """SQLite-backed proposal audit store; argument values are never stored."""

    def __init__(self, path: str | Path = "data/tool_proposals.db") -> None:
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS tool_proposals ("
                "proposal_id TEXT PRIMARY KEY, state TEXT NOT NULL, "
                "record_json TEXT NOT NULL, updated_at REAL NOT NULL)"
            )

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def save(self, proposal: ToolProposal) -> None:
        proposal.updated_at = time.time()
        record = asdict(proposal)
        record["state"] = proposal.state.value
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO tool_proposals VALUES (?, ?, ?, ?) "
                "ON CONFLICT(proposal_id) DO UPDATE SET "
                "state=excluded.state, record_json=excluded.record_json, "
                "updated_at=excluded.updated_at",
                (proposal.proposal_id, proposal.state.value,
                 json.dumps(record, sort_keys=True), proposal.updated_at),
            )

    def load(self, proposal_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT record_json FROM tool_proposals WHERE proposal_id=?",
                (proposal_id,),
            ).fetchone()
        return json.loads(row[0]) if row else None


def new_proposal(tool_call_id: str, tool_name: str, arguments: Dict[str, Any],
                 metadata: ToolMetadata) -> ToolProposal:
    return ToolProposal(
        proposal_id=str(uuid.uuid4()), tool_call_id=tool_call_id,
        tool_name=tool_name, arguments_hash=stable_hash(arguments),
        purpose=str(arguments.get("purpose", f"Use {tool_name}")),
        expected_output=str(arguments.get("expected_output", "Validated tool result")),
        affected_entities=list(arguments.get("affected_entities", [])),
        dependencies=list(arguments.get("dependencies", [])),
        authorization_scope=str(arguments.get("authorization_scope", "")),
        reversible=metadata.reversible,
        rollback_plan=str(arguments.get("rollback_plan", "No mutation" if metadata.auto_authorizable else "Required before execution")),
        forecast_score=int(arguments.get("forecast_score", 4)),
        forecast_rationale=str(arguments.get("forecast_rationale", "Default neutral forecast; caller may override")),
        required_approval_class=metadata.approval_class,
    )
