"""Profile-scoped semantic ranking with LOCI heat decay.

The vector store supplies cosine similarities; this module does not read a
database, infer interests from private media, or authorize access. Callers
must authenticate the profile and filter their source catalog before ranking.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Mapping

from core.heat import ALPHA_FLOOR, decay


@dataclass(frozen=True)
class RelevanceCandidate:
    source_db_id: str
    source_record_id: str
    profile_id: str
    original_observed_at: float
    restored_at: float | None
    semantic_similarity: float
    heat_at_observation: float
    topics: tuple[str, ...] = ()


@dataclass(frozen=True)
class RankedCandidate:
    candidate: RelevanceCandidate
    score: float
    semantic_component: float
    interest_component: float
    decayed_heat_component: float


def _finite(value: float, field: str) -> float:
    if type(value) not in (int, float):
        raise ValueError(f"{field} must be a finite number")
    try:
        number = float(value)
    except OverflowError as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not math.isfinite(number):
        raise ValueError(f"{field} must be a finite number")
    return number


def _unit(value: float, field: str) -> float:
    number = _finite(value, field)
    if not 0 <= number <= 1:
        raise ValueError(f"{field} must be finite and in [0, 1]")
    return number


def rank_for_profile(
    candidates: Iterable[RelevanceCandidate], *, profile_id: str,
    interest_weights: Mapping[str, float], now: float, limit: int = 10,
    tau_days: float = 20.0,
) -> list[RankedCandidate]:
    """Rank authorized candidates; never use import time as event recency.

    The transparent weights are a starting policy, not a learned social-media
    recommender: 0.55 semantic similarity, 0.25 explicit profile interest,
    0.20 decayed LOCI heat. No engagement or biometric signals are inferred.
    """
    if not profile_id or not isinstance(profile_id, str):
        raise ValueError("an authenticated profile ID is required")
    now = _finite(now, "ranking time")
    tau_days = _finite(tau_days, "decay days")
    if not 0 < tau_days <= 3650 or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("invalid ranking time, decay, or limit")
    interests = {topic: _unit(weight, "interest weight")
                 for topic, weight in interest_weights.items()}
    scored: list[RankedCandidate] = []
    seen: set[tuple[str, str]] = set()
    for item in candidates:
        # Scope is checked before any scoring, so another profile's metadata
        # cannot affect ranking, tie breaks, or returned explanations.
        if item.profile_id != profile_id:
            continue
        key = (item.source_db_id, item.source_record_id)
        if not all(key) or key in seen:
            continue
        seen.add(key)
        semantic = _unit(item.semantic_similarity, "semantic similarity")
        heat = _unit(item.heat_at_observation, "heat")
        observed = _finite(item.original_observed_at, "original observation time")
        if observed > now + 300:
            raise ValueError("original observation time is invalid or in the future")
        age = _finite(max(0.0, now - observed), "observation age")
        decayed = max(ALPHA_FLOOR, decay(heat, age, tau_days))
        interest = max((interests.get(topic, 0.0) for topic in item.topics), default=0.0)
        score = 0.55 * semantic + 0.25 * interest + 0.20 * decayed
        scored.append(RankedCandidate(item, score, semantic, interest, decayed))
    scored.sort(key=lambda row: (-row.score, row.candidate.source_db_id,
                                 row.candidate.source_record_id))
    return scored[:limit]
