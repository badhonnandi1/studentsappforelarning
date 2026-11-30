"""The typed rule set parsed from ``reward_rules.rules`` (07 §C.6) and the loader.

``rules_for(at)`` is the version in force at an effective time. Versions are few and never
change once written, so the process caches them for a minute.
"""

from __future__ import annotations

import time
from datetime import datetime

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gam.internal.models import RewardRule

TTL_S = 60.0


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class XpRules(_Strict):
    answer_attempted: int
    answer_correct: int
    mistake_cleared: int
    session_completed: int
    session_min_answers: int
    daily_goal: int
    mock_submitted: int
    live_exam_submitted: int
    key_correction: int


class Limits(_Strict):
    answer_xp_daily_cap: int
    repeat_window_hours: int


class RapidGuess(_Strict):
    fraction_of_estimate: float
    min_seconds: float


class StreakRules(_Strict):
    min_answers: int
    min_exams: int
    freeze_every_days: int
    max_freezes: int
    settle_hour_dhaka: int
    effective_window_hours: int


class Levels(_Strict):
    formula: str


class Boards(_Strict):
    week_start: str
    top_n: int
    neighbours: int
    auto_hide_flags_7d: int


class RuleSet(_Strict):
    version: int
    effective_from: datetime
    xp: XpRules
    limits: Limits
    rapid_guess: RapidGuess
    daily_goal_options: tuple[int, ...]
    daily_goal_default: int
    streak: StreakRules
    levels: Levels
    boards: Boards


_cache: tuple[float, list[RuleSet]] | None = None


def clear_cache() -> None:
    global _cache
    _cache = None


async def _all(session: AsyncSession) -> list[RuleSet]:
    global _cache
    if _cache is not None and time.monotonic() - _cache[0] < TTL_S:
        return _cache[1]
    rows = (await session.scalars(select(RewardRule).order_by(RewardRule.effective_from))).all()
    found = [RuleSet.model_validate({**r.rules, "version": r.version,
                                     "effective_from": r.effective_from}) for r in rows]  # fmt: skip
    _cache = (time.monotonic(), found)
    return found


async def rules_for(session: AsyncSession, at: datetime) -> RuleSet:
    """The latest version whose ``effective_from`` is at or before ``at``."""
    found = [r for r in await _all(session) if r.effective_from <= at]
    if not found:
        raise LookupError(f"no reward rules in force at {at.isoformat()}")
    return found[-1]


async def rules_version(session: AsyncSession, version: int) -> RuleSet:
    for rules in await _all(session):
        if rules.version == version:
            return rules
    raise LookupError(f"reward rules version {version} not found")
