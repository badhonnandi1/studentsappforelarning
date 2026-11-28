"""Board rebuild and rollover (07 §C.3, §C.7, F.1 #8): the rebuild equals the incremental
state, including after a Redis flush; the closed week is frozen once."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules.auth.internal.models import PrivacySetting
from app.modules.gam.internal.boards import keys, rebuild, rollover
from app.modules.gam.internal.models import BoardFlag
from app.modules.gam.internal.repositories import social
from app.modules.nfr.contracts.jobs import JobContext
from tests.modules.gam.boards_rig import (
    YEAR,
    World,
    all_boards,
    apply,
    board,
    earn,
    make_world,
    pupil,
    view,
)
from tests.modules.gam.conftest import NOON

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]


@pytest.fixture
async def world(session: AsyncSession) -> World:
    return await make_world(session)


def current(boards: dict[str, dict[str, int]]) -> dict[str, dict[str, int]]:
    live = [keys.period_of(p, NOON) for p in keys.PERIODS]
    return {k: v for k, v in boards.items() if any(f":{p.name}:{p.key}:" in k for p in live)}


async def rebuild_all(session: AsyncSession) -> None:
    async with session.begin():
        for name in keys.PERIODS:
            await rebuild.rebuild(session, keys.period_of(name, NOON), None, NOON)


async def test_rebuild_equals_the_incremental_state(
    session: AsyncSession, world: World, app_redis: Redis
) -> None:
    kids = [await pupil(session, world, "Ana"), await pupil(session, world, "Bob", district=2),
            await pupil(session, world, "Cai", school=False)]  # fmt: skip
    hidden = await pupil(session, world, "Dev", district=2, school=False)
    for offset in (timedelta(days=40), timedelta(days=8), timedelta(hours=1), timedelta(0)):
        at = NOON - offset
        last = [await earn(session, k, 3 + i, at) for i, k in enumerate(kids)]
        await apply(session, *last, now=at)
    incremental = current(await all_boards(app_redis))
    assert incremental[board(world, "all_time", "national", "all")][str(kids[0].user)] == 12
    await rebuild_all(session)  # over the live keys
    assert current(await all_boards(app_redis)) == incremental
    await app_redis.flushdb()
    await rebuild_all(session)  # from nothing
    assert current(await all_boards(app_redis)) == incremental
    assert await apply(session, *last) == 0  # redelivered after the rebuild: counted once
    await apply(session, await earn(session, hidden, 50))
    async with session.begin():
        session.add(BoardFlag(user_id=hidden.user, flag_count=25, hidden_from_boards=True))
    await rebuild_all(session)
    after = current(await all_boards(app_redis))
    assert str(hidden.user) not in after[board(world, "weekly", "national", "all")]
    assert board(world, "weekly", "district", "2") in after  # Bob is still there


async def test_rollover_freezes_the_closed_week_once(
    session: AsyncSession, world: World, app_redis: Redis
) -> None:
    week = keys.period_of("weekly", NOON - timedelta(days=7))
    assert week.starts is not None
    at = week.starts + timedelta(hours=10)
    a, b = await pupil(session, world, "Ana"), await pupil(session, world, "Bob", district=2)
    await apply(session, await earn(session, a, 30, at), await earn(session, b, 20, at), now=at)
    await earn(session, b, 15, at + timedelta(hours=1))  # recorded but never delivered
    payload = {"period": "weekly", "period_key": week.key}
    async with session.begin():
        await rollover.handle(JobContext(uuid7(), rollover.KIND, "gam", 1, session, NOON), payload)
    track = keys.track_part(world.track, YEAR)
    async with session.begin():
        national = await social.snapshot(
            session, keys.board_name(week, track, "national", "all"), week.key
        )
        district = await social.snapshot(
            session, keys.board_name(week, track, "district", "2"), week.key
        )
        school = await social.snapshot(session, keys.board_name(week, track, "institution",
                                                                str(world.school)), week.key)  # fmt: skip
    assert national == [{"user_id": str(b.user), "xp": 35}, {"user_id": str(a.user), "xp": 30}]
    assert (district, school) == ([{"user_id": str(b.user), "xp": 35}], None)
    closed = await view(session, world, a, period_key=week.key)
    assert ([r["xp"] for r in closed["top"]], closed["me"]["rank"]) == ([35, 30], 2)
    assert closed["board"]["closes_at"] is None
    assert (await view(session, world, a, period_key=week.key, audience="institution"))["top"] == []
    await earn(session, a, 100, at)
    async with session.begin():
        await rollover.handle(JobContext(uuid7(), rollover.KIND, "gam", 1, session, NOON), payload)
        again = await social.snapshot(
            session, keys.board_name(week, track, "national", "all"), week.key
        )
        session.add(PrivacySetting(user_id=b.user, leaderboard_visible=False, opt_out_by="self"))
    assert again == national  # immutable once written
    later = await view(session, world, a, period_key=week.key)
    assert [(r["first_name"], r["rank"]) for r in later["top"]] == [("Ana", 1)]


def test_which_periods_close() -> None:
    names = {d: [p.name for p in rollover.closed_on(d)] for d in
             (date(2026, 8, 1), date(2026, 11, 28), date(2026, 12, 1), date(2026, 11, 30))}  # fmt: skip
    assert names == {date(2026, 8, 1): ["weekly", "monthly"], date(2026, 11, 28): ["weekly"],
                     date(2026, 12, 1): ["monthly"], date(2026, 11, 30): []}  # fmt: skip
    last = rollover.closed_on(date(2026, 12, 1))[0]
    assert last.key == "2026-11"
