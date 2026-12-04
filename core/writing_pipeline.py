"""Fact-locked composition pipeline for concise letters and messages."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Callable


class WritingState(str, Enum):
    INTENT = "INTENT"
    FACT_PACKET = "FACT_PACKET"
    DRAFT = "DRAFT"
    SOURCE_CHECK = "SOURCE_CHECK"
    REFLECTION = "REFLECTION"
    REVISION = "REVISION"
    FINAL = "FINAL"


@dataclass(frozen=True)
class FactPacket:
    audience: str
    purpose: str
    requested_action: str
    verified_facts: tuple[str, ...] = ()
    citations: tuple[str, ...] = ()
    user_facts: tuple[str, ...] = ()
    tone: str = "clear"
    length: str = "concise"
    sensitive_fields: tuple[str, ...] = ()
    uncertainties: tuple[str, ...] = ()


@dataclass
class WritingResult:
    text: str
    state: WritingState
    issues: list[str] = field(default_factory=list)


class WritingPipeline:
    def compose(self, packet: FactPacket, drafter: Callable[[FactPacket], str],
                reviser: Callable[[str, FactPacket, list[str]], str]) -> WritingResult:
        draft = drafter(packet)
        issues = self._check(draft, packet)
        final = reviser(draft, packet, issues) if issues else draft
        remaining = self._check(final, packet)
        return WritingResult(final, WritingState.FINAL if not remaining else WritingState.REVISION, remaining)

    @staticmethod
    def _check(text: str, packet: FactPacket) -> list[str]:
        issues: list[str] = []
        for fact in packet.verified_facts + packet.user_facts:
            if fact and fact not in text:
                issues.append(f"omitted fact: {fact}")
        if packet.requested_action and packet.requested_action not in text:
            issues.append("requested action omitted")
        for secret in packet.sensitive_fields:
            if secret and secret in text:
                issues.append("sensitive field exposed")
        if len(text.split()) > 500 and packet.length == "concise":
            issues.append("verbosity exceeds concise contract")
        return issues


def final_output(text: str, *, blocker: str = "", next_action: str = "") -> str:
    """Return user-facing output only; never serialise scratchpad or tool traces."""
    if blocker:
        return f"Blocked: {blocker}\nNext: {next_action}".strip()
    return text.strip()
