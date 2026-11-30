"""The clock cases of 07 §E, part 1: when an answer counts. Each runs through the answer
transaction on a fixed November 2026 calendar. Part 2 (``test_clock_cases_streak``) has the
streak and goal cases; session XP (step 7), board periods (step 8) and key corrections
(step 11) join the table with their features."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.ids import uuid7
from app.modules.auth.internal.models import TrackEnrolment
from app.modules.gam.internal.models import RewardTransaction, StreakDay
from app.modules.gam.internal.services import settle_job
from app.modules.nfr.contracts.jobs import JobContext
from app.modules.prac.internal.models.attempt import LATE_SYNC, RAPID_GUESS
from tests.modules.gam.clock_rig import FRI, MON, SAT, THU, TUE, WED, Rig, rig
from tests.modules.gam.conftest import dhaka, seed
from tests.modules.prac.conftest import bank, curator, live
from tests.support.users import make_user

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]
__all__ = ["bank", "curator", "rig"]  # fixtures, used by name
Case = Callable[[Rig], Awaitable[None]]


async def _one_offline(rig: Rig, device: datetime, received: datetime) -> tuple[object, str]:
    got = await rig.send(await rig.open(), 0, device=device, received=received)
    row = await rig.stored(got.answer_id)
    return row.effective_dhaka_date, row.effective_source


async def midnight_crossing(rig: Rig) -> None:
    assert await _one_offline(rig, dhaka(THU, 23, 58), dhaka(FRI, 0, 5)) == (THU, "device")


async def saturday_rollover(rig: Rig) -> None:
    """Fri 23:58 answer synced Sat 00:05: goal and streak on Friday, ledger recorded Saturday
    (the board week follows ``recorded_at``; boards arrive in step 8)."""
    got = await rig.send(await rig.open(), 0, device=dhaka(FRI, 23, 58), received=dhaka(SAT, 0, 5))
    assert got.goal is not None
    assert got.goal["dhaka_date"] == FRI.isoformat()
    async with rig.session.begin():
        rows = (await rig.session.scalars(select(RewardTransaction))).all()
    assert {(r.effective_dhaka_date, r.recorded_at) for r in rows} == {(FRI, dhaka(SAT, 0, 5))}


async def month_end(rig: Rig) -> None:
    assert await _one_offline(rig, dhaka(MON, 23, 59), dhaka(TUE, 0, 3)) == (MON, "device")


async def dhaka_vs_utc_boundary(rig: Rig) -> None:
    sid = await rig.open()
    dates = []
    for i, at in enumerate((datetime(2026, 11, 26, 17, 59, tzinfo=UTC),
                            datetime(2026, 11, 26, 18, 0, tzinfo=UTC))):  # fmt: skip
        got = await rig.send(sid, i, received=at)
        dates.append((await rig.stored(got.answer_id)).effective_dhaka_date)
    assert dates == [THU, FRI]


async def reboot_without_monotonic(rig: Rig) -> None:
    sync = {"last_server_sync": dhaka(THU, 22, 0).isoformat(), "monotonic_since_sync_ms": None}
    got = await rig.send(await rig.open(), 0, client=sync, received=dhaka(FRI, 0, 5))
    row = await rig.stored(got.answer_id)
    assert (row.effective_at, row.effective_source) == (dhaka(FRI, 0, 5), "receipt")


async def wall_clock_set_back_two_days(rig: Rig) -> None:
    device, wall = dhaka(THU, 23, 58), dhaka(THU, 23, 58) - timedelta(days=2)
    got = await rig.send(await rig.open(), 0, device=device, wall=wall, received=dhaka(FRI, 0, 5))
    row = await rig.stored(got.answer_id)
    assert (row.effective_at, row.answered_at) == (device, wall)


async def window_edge_six_hours(rig: Rig) -> None:
    sid, received = await rig.open(), dhaka(FRI, 6, 0)
    edge = await rig.send(sid, 0, device=received - timedelta(hours=6), received=received)
    past = await rig.send(
        sid, 1, device=received - timedelta(hours=6, seconds=1), received=received
    )
    a, b = await rig.stored(edge.answer_id), await rig.stored(past.answer_id)
    assert (a.effective_source, a.flags & LATE_SYNC) == ("device", 0)
    assert (b.effective_source, b.effective_at, bool(b.flags & LATE_SYNC)) == (
        "receipt",
        received,
        True,
    )


async def fifth_answer_arriving_late(rig: Rig) -> None:
    sid = await rig.open()
    four = await rig.day(sid, THU, n=4)
    assert four[-1].streak == {"length": 0, "longest": 0, "freezes_held": 0, "today_counted": False}
    late = await rig.send(sid, 4, device=dhaka(THU, 23, 58), received=dhaka(FRI, 0, 5))
    assert late.streak is not None
    assert (late.streak["length"], late.streak["today_counted"]) == (1, False)


async def sync_after_the_0600_settlement(rig: Rig) -> None:
    """A 72 h window lets a Thursday answer sync after Friday's 06:00 run: XP yes, day unchanged."""
    await seed(rig.session, rig.bank.student, length=3, settled=WED, counted=(WED,))
    sid = await rig.open()
    await rig.day(sid, THU, n=4)
    async with rig.session.begin():
        await settle_job.handle(JobContext(uuid7(), settle_job.KIND, "gam", 1, rig.session,
                                           dhaka(FRI, 6, 0)), {})  # fmt: skip
    late = await rig.send(sid, 4, device=dhaka(THU, 23, 58), received=dhaka(FRI, 6, 30),
                          window=timedelta(hours=72))  # fmt: skip
    assert ((await rig.stored(late.answer_id)).effective_dhaka_date, late.xp_awarded) == (THU, 5)
    async with rig.session.begin():
        day = await rig.session.get(StreakDay, (rig.bank.student, THU), populate_existing=True)
    assert day is not None
    assert day.status == "missed"


async def duplicate_with_another_user(rig: Rig) -> None:
    async with rig.session.begin():
        other = (await make_user(rig.session)).id
        enrolment = TrackEnrolment(id=uuid7(), user_id=other, track_id=rig.bank.track_id,
                                   syllabus_version_id=rig.bank.version_id, exam_year=2027,
                                   version_lang="bn")  # fmt: skip
        rig.session.add(enrolment)
    shared, at = uuid7(), dhaka(THU, 20, 0)
    mine = await rig.send(await rig.open(), 0, received=at, answer_id=shared)
    theirs = await rig.send(await rig.open(user=other, enrolment=enrolment.id), 0, received=at,
                            answer_id=shared, user=other)  # fmt: skip
    assert (mine.duplicate, theirs.duplicate, mine.xp_awarded, theirs.xp_awarded) == (
        False,
        False,
        5,
        5,
    )


async def rapid_guess_near_the_3s_floor(rig: Rig) -> None:
    rig.versions += [(await live(rig.session, rig.bank, time_estimate_s=10))[1] for _ in range(2)]
    sid = await rig.open()
    fast = await rig.send(sid, 6, received=dhaka(THU, 20, 0), time_ms=2_999)
    ok = await rig.send(sid, 7, received=dhaka(THU, 20, 1), time_ms=3_000)
    flags = [(await rig.stored(a.answer_id)).flags & RAPID_GUESS for a in (fast, ok)]
    assert (flags, fast.xp_awarded, ok.xp_awarded) == ([RAPID_GUESS, 0], 5, 5)


async def web_client_without_monotonic(rig: Rig) -> None:
    got = await rig.send(await rig.open(), 0, received=dhaka(THU, 20, 0))
    assert (await rig.stored(got.answer_id)).effective_source == "receipt"


CASES: list[Case] = [midnight_crossing, saturday_rollover, month_end, dhaka_vs_utc_boundary,
                     reboot_without_monotonic, wall_clock_set_back_two_days,
                     window_edge_six_hours, fifth_answer_arriving_late,
                     sync_after_the_0600_settlement, duplicate_with_another_user,
                     rapid_guess_near_the_3s_floor, web_client_without_monotonic]  # fmt: skip


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.__name__)
async def test_clock_case(case: Case, rig: Rig) -> None:
    await case(rig)
