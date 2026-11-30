"""``apply.lua`` against real Redis (07 §E): a batch applied twice counts once (the marker), and
a consumer that dies after the scripts of 3 of its 9 boards ran is redelivered and completes the
other 6 without counting the first 3 again. Each board's script is atomic; the pipeline that
sends them is not, which is the partial state a crash leaves."""

from __future__ import annotations

import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gam.internal.boards import apply
from tests.modules.gam.boards_rig import all_boards, earn, make_world, pupil

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]


async def test_twice_counts_once_and_a_partial_batch_completes(
    session: AsyncSession, app_redis: Redis
) -> None:
    world = await make_world(session)
    rafi = await pupil(session, world, "Rafi")
    first = await earn(session, rafi, 5)
    async with session.begin():
        assert await apply.apply_entries(session, [first], first.recorded_at) == 9
        assert await apply.apply_entries(session, [first], first.recorded_at) == 0
    assert {s[str(rafi.user)] for s in (await all_boards(app_redis)).values()} == {5}

    second = await earn(session, rafi, 7)
    async with session.begin():
        boards = await apply.plan(session, [second])
    assert len(boards) == 9
    done = await apply.push(app_redis, dict(list(boards.items())[:3]))  # then the crash
    assert [applied for applied, _ in done.values()] == [1, 1, 1]
    async with session.begin():  # the batch is redelivered whole
        assert await apply.apply_entries(session, [second], second.recorded_at) == 6
    after = await all_boards(app_redis)
    assert len(after) == 9
    assert {s[str(rafi.user)] for s in after.values()} == {12}
