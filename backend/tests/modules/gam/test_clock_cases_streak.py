"""The clock cases of 07 §E, part 2: freezes, milestones, resets and the daily goal change,
each through the answer transaction on the fixed calendar of ``clock_rig``."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules.gam.internal.models import RewardTransaction, StreakDay
from app.modules.gam.internal.services import summary
from tests.modules.gam.clock_rig import FRI, SAT, THU, WED, Rig, rig
from tests.modules.gam.conftest import dhaka, seed
from tests.modules.prac.conftest import bank, curator

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]
__all__ = ["bank", "curator", "rig"]  # fixtures, used by name
Case = Callable[[Rig], Awaitable[None]]
NOV = (date(2026, 11, d) for d in range(1, 31))


async def _days(rig: Rig) -> dict[date, str]:
    async with rig.session.begin():
        rows = (await rig.session.scalars(select(StreakDay).where(
            StreakDay.user_id == rig.bank.student))).all()  # fmt: skip
    return {r.dhaka_date: r.status for r in rows}


async def _freeze_keys(rig: Rig) -> list[tuple[str, int]]:
    async with rig.session.begin():
        rows = (await rig.session.scalars(select(RewardTransaction).where(
            RewardTransaction.user_id == rig.bank.student, RewardTransaction.kind == "freeze"))).all()  # fmt: skip
    return sorted((r.idempotency_key, r.amount) for r in rows)


async def freeze_consumed(rig: Rig) -> None:
    await seed(rig.session, rig.bank.student, length=5, settled=WED, freezes=1)
    last = (await rig.day(await rig.open(), FRI))[-1].streak
    assert last == {"length": 6, "longest": 6, "freezes_held": 0, "today_counted": True}
    assert (await _days(rig))[THU] == "frozen"
    assert await _freeze_keys(rig) == [(f"freeze:consume:{THU}", -1)]


async def streak_reset_without_freezes(rig: Rig) -> None:
    await seed(rig.session, rig.bank.student, length=4, settled=WED)
    last = (await rig.day(await rig.open(), FRI))[-1].streak
    assert last is not None
    assert (last["length"], last["longest"]) == (1, 4)
    assert (await _days(rig))[THU] == "missed"


async def milestones_at_7_and_14(rig: Rig) -> None:
    started, nov = date(2026, 11, 14), list(NOV)
    await seed(rig.session, rig.bank.student, length=6, settled=date(2026, 11, 19),
               started=started, counted=tuple(nov[19:27]))  # fmt: skip
    last = (await rig.day(await rig.open(), SAT))[-1].streak
    assert last is not None
    assert (last["length"], last["freezes_held"]) == (15, 2)
    assert await _freeze_keys(rig) == [(f"freeze:grant:{started}:14", 1),
                                       (f"freeze:grant:{started}:7", 1)]  # fmt: skip


async def two_freezes_at_most(rig: Rig) -> None:
    await seed(rig.session, rig.bank.student, length=13, settled=THU, freezes=2,
               started=date(2026, 11, 14), counted=(FRI,))  # fmt: skip
    last = (await rig.day(await rig.open(), SAT))[-1].streak
    assert last is not None
    assert (last["length"], last["freezes_held"]) == (15, 2)
    assert await _freeze_keys(rig) == []


async def daily_goal_change_applies_tomorrow(rig: Rig) -> None:
    sid = await rig.open()
    first = await rig.send(sid, 0, received=dhaka(THU, 20, 0))
    me = Actor(user_id=rig.bank.student, session_id=uuid7(), roles=frozenset({"student"}),
               audience="api")  # fmt: skip
    changed = await summary.set_daily_goal(rig.session, me, 100, dhaka(THU, 20, 1))
    same_day = await rig.send(sid, 1, received=dhaka(THU, 20, 2))
    next_day = await rig.send(sid, 2, received=dhaka(FRI, 10, 0))
    goals = [r.goal["goal_xp"] for r in (first, same_day, next_day) if r.goal is not None]
    assert (goals, changed["effective_from"]) == ([50, 50, 100], (THU + timedelta(days=1)))


CASES: list[Case] = [freeze_consumed, streak_reset_without_freezes, milestones_at_7_and_14,
                     two_freezes_at_most, daily_goal_change_applies_tomorrow]  # fmt: skip


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.__name__)
async def test_clock_case(case: Case, rig: Rig) -> None:
    await case(rig)
