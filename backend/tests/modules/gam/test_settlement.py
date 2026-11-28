"""Streak settlement (07 §C.6.4, §E): frozen and missed days, lazy settlement before counting,
final settled days, freeze grants in the ledger, and the 06:00 job."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules import gam
from app.modules.gam.internal.models import RewardTransaction, StreakDay, StreakState
from app.modules.gam.internal.services import settle_job
from app.modules.nfr.contracts.jobs import JobContext
from tests.modules.gam.conftest import DAY, NOON, Learner, dhaka, reward
from tests.support.users import make_user

pytestmark = [pytest.mark.db]


def ago(n: int) -> date:
    return DAY - timedelta(days=n)


async def seed(session: AsyncSession, user: uuid.UUID, *, length: int, settled: date,
               freezes: int = 0, started: date | None = None, counted: tuple[date, ...] = ()) -> None:  # fmt: skip
    async with session.begin():
        session.add(StreakState(user_id=user, current_length=length, longest=length,
                                started_on=started or (ago(length + 1) if length else None),
                                last_settled_date=settled, freezes_held=freezes,
                                last_counted_date=max(counted) if counted else None))  # fmt: skip
        session.add_all(StreakDay(user_id=user, dhaka_date=d, status="counted") for d in counted)


async def five(session: AsyncSession, learner: Learner, at: datetime) -> list[gam.RewardOutcome]:
    return list(await reward(session, *[learner.answer(at, recorded=NOON) for _ in range(5)]))


async def _days(session: AsyncSession, user: uuid.UUID) -> dict[date, str]:
    async with session.begin():
        rows = (await session.scalars(select(StreakDay).where(StreakDay.user_id == user))).all()
    return {r.dhaka_date: r.status for r in rows}


async def _freezes(session: AsyncSession, user: uuid.UUID) -> list[tuple[str, int]]:
    async with session.begin():
        rows = (await session.scalars(select(RewardTransaction).where(
            RewardTransaction.user_id == user, RewardTransaction.kind == "freeze"))).all()  # fmt: skip
    return sorted((r.idempotency_key, r.amount) for r in rows)


async def test_a_freeze_covers_one_missed_day_then_the_run_resets(
    session: AsyncSession, learner: Learner
) -> None:
    await seed(session, learner.user, length=6, settled=ago(3), freezes=1)
    outs = await five(session, learner, NOON)
    assert (outs[-1].streak.length, outs[-1].streak.freezes_held) == (1, 0)
    assert await _days(session, learner.user) == {
        ago(2): "frozen",
        ago(1): "missed",
        DAY: "counted",
    }
    assert await _freezes(session, learner.user) == [(f"freeze:consume:{ago(2)}", -1)]


async def test_lazy_settlement_spends_the_freeze_before_counting_today(
    session: AsyncSession, learner: Learner
) -> None:
    await seed(session, learner.user, length=6, settled=ago(2), freezes=1)
    outs = await five(session, learner, dhaka(DAY, 0, 30))
    streak = outs[-1].streak
    assert (streak.length, streak.today_counted, streak.freezes_held) == (7, True, 0)
    assert [o.streak.length for o in outs[:4]] == [6, 6, 6, 6]


async def test_a_late_answer_for_a_settled_day_earns_xp_only(
    session: AsyncSession, learner: Learner
) -> None:
    await seed(session, learner.user, length=3, settled=ago(1))
    outs = await five(session, learner, dhaka(ago(1), 23, 58))
    assert [o.xp_awarded for o in outs] == [5, 5, 5, 5, 5]
    assert outs[-1].streak.length == 3
    assert await _days(session, learner.user) == {}


async def test_the_seventh_day_grants_a_freeze_in_the_ledger(
    session: AsyncSession, learner: Learner
) -> None:
    await seed(session, learner.user, length=6, settled=ago(2), started=ago(8), counted=(ago(1),))
    outs = await five(session, learner, NOON)
    assert (outs[-1].streak.length, outs[-1].streak.freezes_held) == (8, 1)
    assert await _freezes(session, learner.user) == [(f"freeze:grant:{ago(8)}:7", 1)]


async def test_the_0600_job_settles_only_users_left_unsettled(session: AsyncSession) -> None:
    async with session.begin():
        a, b, c = [(await make_user(session)).id for _ in range(3)]
    await seed(session, a, length=4, settled=ago(3), counted=(ago(2),))
    await seed(session, b, length=2, settled=ago(1))  # settled lazily by today's answers
    await seed(session, c, length=0, settled=ago(30))
    job = JobContext(job_id=uuid7(), kind=settle_job.KIND, queue="gam", attempt=1,
                     session=session, now=NOON)  # fmt: skip
    for _ in range(2):  # a rerun changes nothing
        async with session.begin():
            await settle_job.handle(job, {})
        async with session.begin():
            rows = {r.user_id: r for r in (await session.scalars(
                select(StreakState).execution_options(populate_existing=True))).all()}  # fmt: skip
        assert (rows[a].current_length, rows[a].longest, rows[a].last_settled_date) == (
            0,
            5,
            ago(1),
        )
        assert (rows[b].current_length, rows[b].last_settled_date) == (2, ago(1))
        assert rows[c].last_settled_date == ago(30)
    assert await _days(session, a) == {ago(2): "counted", ago(1): "missed"}
