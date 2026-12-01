"""Deterministic, server-owned task routing for an installed Ollama inventory.

Grade is a policy decision, not a model's self-report or a quality guarantee.
Never download models or silently substitute a lower grade.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from enum import IntEnum
from typing import Mapping, Collection


class TaskGrade(IntEnum):
    LIGHT = 1
    STANDARD = 2
    DEEP = 3


@dataclass(frozen=True)
class RoutingPlan:
    grade: TaskGrade
    model: str
    per_attempt_tokens: int
    total_output_tokens: int
    max_attempts: int
    max_steps: int
    deadline_seconds: float
    max_tool_calls: int


_LIMITS = {
    TaskGrade.LIGHT: (256, 512, 2, 2, 45.0, 2),
    TaskGrade.STANDARD: (768, 2304, 4, 3, 120.0, 8),
    TaskGrade.DEEP: (1536, 6144, 6, 4, 180.0, 16),
}


def plan_task(*, models_by_grade: Mapping[TaskGrade, str],
              installed_models: Collection[str],
              minimum_grade: TaskGrade = TaskGrade.STANDARD,
              requires_tools: bool = False, cross_system: bool = False,
              uncertain: bool = False, critical: bool = False,
              end_to_end: bool = False) -> RoutingPlan:
    """Caller must be the trusted scheduler; flags come from the task graph.

    Unknown tasks start at STANDARD. End-to-end, uncertain, critical and
    cross-system work must use DEEP; no silent downgrade on missing weights.
    """
    grade = TaskGrade(minimum_grade)
    if requires_tools:
        grade = max(grade, TaskGrade.STANDARD)
    if cross_system or uncertain or critical or end_to_end:
        grade = TaskGrade.DEEP
    model = models_by_grade.get(grade)
    if not isinstance(model, str) or not model or model not in installed_models:
        raise LookupError(f"No verified installed model configured for {grade.name}")
    return RoutingPlan(grade, model, *_LIMITS[grade])


class RequestBudget:
    """Reserve requested completion tokens before every attempt, including failures.

    Counts output-token reservations, not actual prompt or billable tokens.
    A monotonic deadline bounds inference awaits; synchronous tools require
    their own deadlines. No new attempt starts after deadline/attempt/token cap.
    """
    def __init__(self, *, total_output_tokens: int, max_attempts: int,
                 deadline_seconds: float, clock=time.monotonic):
        if (type(total_output_tokens) is not int or total_output_tokens < 1
                or type(max_attempts) is not int or max_attempts < 1
                or not math.isfinite(deadline_seconds) or deadline_seconds <= 0):
            raise ValueError("invalid request budget")
        self.total_output_tokens = total_output_tokens
        self.max_attempts = max_attempts
        self._clock = clock
        self._deadline = clock() + deadline_seconds
        self.attempts = 0
        self.reserved_tokens = 0

    def remaining_seconds(self) -> float:
        return max(0.0, self._deadline - self._clock())

    def reserve(self, requested: int) -> int:
        if type(requested) is not int or requested < 1:
            raise ValueError("requested output tokens must be positive integer")
        remaining = self.total_output_tokens - self.reserved_tokens
        if self.remaining_seconds() <= 0 or self.attempts >= self.max_attempts or remaining <= 0:
            return 0
        granted = min(requested, remaining)
        self.attempts += 1
        self.reserved_tokens += granted
        return granted
