"""GAM fixtures: the v1 rule set, answer contexts and an enrolled learner."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules import gam
from app.modules.gam.internal.engine import rules as rules_mod
from app.modules.gam.internal.engine.rules import RuleSet
from app.modules.gam.internal.models import StreakDay, StreakState
from app.shared.dhaka_date import DHAKA, dhaka_date
from tests.support.users import make_user

RULES_V1: dict[str, Any] = {
    "xp": {"answer_attempted": 2, "answer_correct": 3, "mistake_cleared": 5,
           "session_completed": 10, "session_min_answers": 5, "daily_goal": 10,
           "mock_submitted": 20, "live_exam_submitted": 30, "key_correction": 3},
    "limits": {"answer_xp_daily_cap": 300, "repeat_window_hours": 24},
    "rapid_guess": {"fraction_of_estimate": 0.15, "min_seconds": 3},
    "daily_goal_options": [20, 50, 100, 150], "daily_goal_default": 50,
    "streak": {"min_answers": 5, "min_exams": 1, "freeze_every_days": 7, "max_freezes": 2,
               "settle_hour_dhaka": 6, "effective_window_hours": 6},
    "levels": {"formula": "50*n*(n-1)"},
    "boards": {"week_start": "saturday", "top_n": 100, "neighbours": 5, "auto_hide_flags_7d": 20},
}  # fmt: skip


def dhaka(day: date, hour: int = 12, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=DHAKA).astimezone(UTC)


DAY = dhaka_date(datetime.now(UTC))  # outbox partitions start today
NOON = dhaka(DAY)


@pytest.fixture
def rules() -> RuleSet:
    return RuleSet.model_validate({**RULES_V1, "version": 1,
                                   "effective_from": datetime(2000, 1, 1, tzinfo=UTC)})  # fmt: skip


@pytest.fixture(autouse=True)
def _fresh_rule_cache() -> None:
    rules_mod.clear_cache()


def ctx(*, user: uuid.UUID | None = None, enrolment: uuid.UUID | None = None,
        at: datetime = NOON, recorded: datetime | None = None, **over: Any) -> gam.AnswerRewardContext:  # fmt: skip
    values: dict[str, Any] = {
        "user_id": user or uuid7(), "track_enrolment_id": enrolment or uuid7(),
        "answer_id": uuid7(), "question_id": uuid7(), "question_version_id": uuid7(),
        "is_correct": True, "notebook_transition": "none", "time_spent_ms": 20_000,
        "time_estimate_s": 60, "effective_at": at, "effective_dhaka_date": dhaka_date(at),
        "recorded_at": recorded or at, "context": "practice_learn", "scoring_source": "auto",
        **over}  # fmt: skip
    return gam.AnswerRewardContext(**values)


@dataclass
class Learner:
    user: uuid.UUID
    enrolment: uuid.UUID

    def answer(self, at: datetime = NOON, **over: Any) -> gam.AnswerRewardContext:
        return ctx(user=self.user, enrolment=self.enrolment, at=at, **over)


@pytest.fixture
async def learner(session: AsyncSession) -> Learner:
    async with session.begin():
        user = (await make_user(session)).id
    return Learner(user, uuid7())


async def reward(
    session: AsyncSession, *contexts: gam.AnswerRewardContext
) -> list[gam.RewardOutcome]:
    out = []
    async with session.begin():
        for c in contexts:
            out.append(await gam.record_answer_rewards(session, c))
    return out


def days(n: int, start: date = DAY) -> list[date]:
    return [start + timedelta(days=i) for i in range(n)]


async def seed(session: AsyncSession, user: uuid.UUID, *, length: int, settled: date,
               freezes: int = 0, started: date | None = None, counted: tuple[date, ...] = ()) -> None:  # fmt: skip
    async with session.begin():
        session.add(StreakState(user_id=user, current_length=length, longest=length,
                                started_on=started or (settled - timedelta(days=length - 1) if length else None),
                                last_settled_date=settled, freezes_held=freezes,
                                last_counted_date=max(counted) if counted else None))  # fmt: skip
        session.add_all(StreakDay(user_id=user, dhaka_date=d, status="counted") for d in counted)
