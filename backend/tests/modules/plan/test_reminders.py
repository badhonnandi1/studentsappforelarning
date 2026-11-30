"""Streak-at-risk reminders (07 §E: test_reminders): scheduled once a day at the usual study
hour, none if the day already counted, and checked again when they are due."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gam.internal.models import StreakState
from app.modules.gam.internal.services import reminders
from app.modules.nfr.contracts.jobs import JobContext
from app.modules.plan.internal.models import Notification, Preference
from app.modules.plan.internal.push.fake import FakePushProvider
from app.shared.dhaka_date import dhaka_date
from tests.modules.plan.inbox_rig import dhaka, person, queued_at, run_jobs, token

pytestmark = [pytest.mark.db]
TOKEN = "fcm-token-remind-" + "r" * 20


async def learner(session: AsyncSession, *, hour: int | None, counted: date | None,
                  length: int = 4) -> uuid.UUID:  # fmt: skip
    user = await person(session, locale="en")
    today = dhaka_date(dhaka(12))
    async with session.begin():
        session.add(StreakState(user_id=user, current_length=length, longest=length,
                                started_on=today - timedelta(days=length) if length else None,
                                last_counted_date=counted,
                                last_settled_date=today - timedelta(days=1)))  # fmt: skip
        if hour is not None:
            session.add(Preference(user_id=user, usual_study_hour=hour, quiet_start=dhaka(0).time(),
                                   quiet_end=dhaka(0).time()))  # fmt: skip
    return user


async def schedule_at(session: AsyncSession, hour: int) -> None:
    now = dhaka(hour)
    async with session.begin():
        await reminders.schedule(JobContext(uuid.uuid4(), reminders.SCHEDULE_KIND, "gam", 1,
                                            session, now), {})  # fmt: skip


async def notices(session: AsyncSession, user: uuid.UUID) -> list[str]:
    async with session.begin():
        rows = await session.scalars(select(Notification.title_en)
                                     .where(Notification.user_id == user))  # fmt: skip
        return list(rows.all())


async def test_once_a_day_at_the_usual_hour(
    session: AsyncSession, fake_push: FakePushProvider
) -> None:
    yesterday = dhaka_date(dhaka(12)) - timedelta(days=1)
    due = await learner(session, hour=19, counted=yesterday)
    done = await learner(session, hour=19, counted=dhaka_date(dhaka(12)))
    later = await learner(session, hour=20, counted=yesterday)
    unknown = await learner(session, hour=None, counted=yesterday)
    broken = await learner(session, hour=19, counted=None, length=0)
    await token(session, due, TOKEN, dhaka(12))
    await schedule_at(session, 18)
    await schedule_at(session, 18)  # a rerun of the same hour schedules nothing new
    assert await queued_at(session, reminders.SEND_KIND) == [dhaka(19)]
    assert await run_jobs(session, dhaka(18, 59), reminders.SEND_KIND) == 0  # not due yet
    assert await run_jobs(session, dhaka(19), reminders.SEND_KIND) == 1
    await run_jobs(session, dhaka(19))
    assert await notices(session, due) == ["Your 4-day streak is at risk"]
    assert [m.token for m in fake_push.sent] == [TOKEN]
    for user in (done, later, unknown, broken):
        assert await notices(session, user) == []
    await schedule_at(session, 18)  # the day's key is kept: still one reminder
    assert await queued_at(session, reminders.SEND_KIND) == []


async def test_studying_before_the_hour_cancels_it(
    session: AsyncSession, fake_push: FakePushProvider
) -> None:
    del fake_push
    yesterday = dhaka_date(dhaka(12)) - timedelta(days=1)
    user = await learner(session, hour=21, counted=yesterday)
    await schedule_at(session, 20)
    async with session.begin():
        row = await session.get(StreakState, user)
        assert row is not None
        row.last_counted_date, row.current_length, row.longest = dhaka_date(dhaka(12)), 5, 5
    await run_jobs(session, dhaka(21), reminders.SEND_KIND)
    assert await notices(session, user) == []
