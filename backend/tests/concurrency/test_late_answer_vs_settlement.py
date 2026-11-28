"""R5 (07 §E): a late fifth answer for yesterday races the 06:00 settlement of yesterday. The
streak row lock orders them, so either the day counts and is settled into the run, or it is
settled missed and the answer earns XP only; never a counted day with a reset run."""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.db import make_sessionmaker
from app.core.ids import uuid7
from app.modules import gam
from app.modules.gam.internal.models import DailyActivity, StreakDay, StreakState
from app.modules.gam.internal.repositories import state as repo
from app.modules.gam.internal.services import settle_job
from app.modules.nfr.contracts.jobs import JobContext
from tests.modules.gam.conftest import DAY, NOON, ctx, dhaka
from tests.support.users import make_user

pytestmark = pytest.mark.concurrency
YESTERDAY = DAY - timedelta(days=1)


def _hold_after_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """Both sides pause after reading the counted days, so without the row lock they would
    each act on the state before the other's write."""
    barrier = asyncio.Barrier(2)
    real = repo.counted_days

    async def held(session: object, user_id: uuid.UUID, after: date) -> set[date]:
        got = await real(session, user_id, after)  # type: ignore[arg-type]
        with contextlib.suppress(TimeoutError):  # the lock keeps the other side out: go on
            await asyncio.wait_for(barrier.wait(), 0.5)
        return got

    monkeypatch.setattr(repo, "counted_days", held)


async def test_late_answer_and_settlement_agree(
    committed_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    sessions = make_sessionmaker(committed_engine)
    for _ in range(3):
        async with sessions() as session, session.begin():
            user = (await make_user(session)).id
            session.add(StreakState(user_id=user, current_length=3, longest=3,
                                    started_on=DAY - timedelta(days=4),
                                    last_settled_date=DAY - timedelta(days=2)))  # fmt: skip
            session.add(DailyActivity(user_id=user, dhaka_date=YESTERDAY, answers_count=4,
                                      goal_xp=50, rule_version=1))  # fmt: skip
        late = ctx(user=user, at=dhaka(YESTERDAY, 23, 58), recorded=NOON)

        async def answer() -> gam.RewardOutcome:
            async with sessions() as session, session.begin():
                return await gam.record_answer_rewards(session, late)  # noqa: B023 - awaited now

        async def settle() -> None:
            async with sessions() as session, session.begin():
                await settle_job.handle(JobContext(uuid7(), settle_job.KIND, "gam", 1, session,
                                                   NOON), {})  # fmt: skip

        _hold_after_read(monkeypatch)
        outcome, _ = await asyncio.gather(answer(), settle())
        monkeypatch.undo()
        async with sessions() as session, session.begin():
            row = await session.get(StreakState, user)
            day = await session.scalar(select(StreakDay.status).where(
                StreakDay.user_id == user, StreakDay.dhaka_date == YESTERDAY))  # fmt: skip
        assert row is not None
        assert outcome.xp_awarded == 5
        assert row.last_settled_date == YESTERDAY
        assert (day, row.current_length) in {("counted", 4), ("missed", 0)}
