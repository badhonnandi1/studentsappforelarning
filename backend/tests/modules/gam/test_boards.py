"""Leaderboards (07 §C.3, §C.11, step 8): the week by ``recorded_at`` from Saturday (clock
case 2), the audiences a reward lands on, exactly-once apply, the read with neighbours, and
privacy (opt-out, hidden, friends)."""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.errors import ValidationAppError
from app.modules.gam.internal.boards import keys, read
from app.modules.nfr.internal.models import Job
from app.shared.dhaka_date import DHAKA
from tests.modules.gam.boards_rig import (
    World,
    all_boards,
    apply,
    befriend,
    board,
    earn,
    make_world,
    pupil,
    scores,
    view,
)
from tests.modules.gam.conftest import NOON
from tests.support.full_app import STUDENT, student_session

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]


@pytest.fixture
async def world(session: AsyncSession) -> World:
    return await make_world(session)


async def test_the_week_starts_on_saturday_by_recorded_at(
    session: AsyncSession, world: World, app_redis: Redis
) -> None:
    week = keys.period_of("weekly", NOON)
    saturday = week.ends
    assert saturday is not None
    assert saturday.astimezone(DHAKA).weekday() == keys.SATURDAY
    assert saturday.astimezone(DHAKA).time().isoformat() == "00:00:00"
    # clock case 2: answered Fri 23:58, recorded Sat 00:05 -> the new week's board
    fri, sat = saturday - timedelta(minutes=2), saturday + timedelta(minutes=5)
    assert keys.period_of("weekly", fri).key == week.key != keys.period_of("weekly", sat).key
    a = await pupil(session, world, "Rafi")
    await apply(session, await earn(session, a, 5, sat), now=sat)
    assert await scores(app_redis, board(world, "weekly", "national", "all", sat)) == {
        str(a.user): 5
    }
    assert await scores(app_redis, board(world, "weekly", "national", "all", fri)) == {}


async def test_a_reward_lands_on_every_audience_of_its_profile(
    session: AsyncSession, world: World, app_redis: Redis
) -> None:
    a = await pupil(session, world, "Rafi")
    b = await pupil(session, world, "Mitu", district=2, school=False)
    await apply(session, await earn(session, a, 10), await earn(session, a, 5),
                await earn(session, b, 7))  # fmt: skip
    ua, ub = str(a.user), str(b.user)
    for period in keys.PERIODS:
        assert await scores(app_redis, board(world, period, "national", "all")) == {ua: 15, ub: 7}
        assert await scores(app_redis, board(world, period, "district", "1")) == {ua: 15}
        assert await scores(app_redis, board(world, period, "district", "2")) == {ub: 7}
        assert await scores(app_redis, board(world, period, "institution", str(world.school))) == {
            ua: 15
        }
    assert len(await all_boards(app_redis)) == 12
    assert await app_redis.ttl(board(world, "weekly", "national", "all")) > 30 * 86400
    assert await app_redis.ttl(board(world, "all_time", "national", "all")) == -1


async def test_a_retry_or_a_late_batch_counts_once(
    session: AsyncSession, world: World, app_redis: Redis
) -> None:
    a = await pupil(session, world, "Rafi")
    first = await earn(session, a, 10)
    earlier = await earn(session, a, 3, NOON - timedelta(minutes=20))
    assert await apply(session, first) == 9
    assert await apply(session, first) == 0  # redelivered
    assert await apply(session, earlier, first) == 9  # out of order, inside the window
    stale = await earn(session, a, 4, NOON - timedelta(hours=2))
    assert await apply(session, stale) == 0  # older than the window: the rebuild's job
    assert await scores(app_redis, board(world, "monthly", "national", "all")) == {str(a.user): 13}


async def test_lost_boards_enqueue_a_rebuild(
    session: AsyncSession, world: World, app_redis: Redis
) -> None:
    a = await pupil(session, world, "Rafi")
    await apply(session, await earn(session, a, 10, NOON - timedelta(minutes=5)))
    await app_redis.flushdb()
    await apply(session, await earn(session, a, 4))
    async with session.begin():
        jobs = (await session.scalars(select(Job).where(Job.kind == "gam.board.rebuild"))).all()
    assert sorted(j.payload["period"] for j in jobs) == sorted(keys.PERIODS)


async def test_top_and_neighbours(
    session: AsyncSession, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    kids = [await pupil(session, world, f"P{i:02d}") for i in range(1, 15)]
    await apply(session, *[await earn(session, k, 10 * i) for i, k in enumerate(kids, start=1)])
    me = kids[7]  # 80 XP: 6 above
    out = await view(session, world, me)
    assert [r["xp"] for r in out["top"]] == [140 - 10 * i for i in range(14)]
    assert out["top"][0] == {"rank": 1, "first_name": "P14", "institution_name": "Dhaka College",
                             "xp": 140, "is_self": False}  # fmt: skip
    assert (out["me"]["rank"], out["me"]["xp"], out["me"]["visible"]) == (7, 80, True)
    near = out["me"]["neighbours"]
    assert [r["rank"] for r in near] == list(range(2, 13))
    assert [r["is_self"] for r in near].index(True) == 5
    assert out["board"] | {"closes_at": None} == {"period": "weekly", "audience": "national",
        "period_key": keys.period_of("weekly", NOON).key, "label": None, "closes_at": None}  # fmt: skip
    monkeypatch.setattr(read, "TOP", 5)
    assert len((await view(session, world, me))["top"]) == 5
    school = await view(session, world, me, audience="institution", lang="bn")
    assert (school["board"]["label"], school["top"][0]["institution_name"]) == (
        "self_reported",
        "ঢাকা কলেজ",
    )


async def test_opted_out_and_hidden_learners(session: AsyncSession, world: World) -> None:
    a = await pupil(session, world, "Ana")
    b = await pupil(session, world, "Bob", visible=False)
    c = await pupil(session, world, "Cai")
    d = await pupil(session, world, "Dev", hidden=True)
    e = await pupil(session, world, "Eva")
    await apply(session, *[await earn(session, p, xp) for p, xp in
                           ((a, 100), (b, 90), (c, 80), (d, 70), (e, 60))])  # fmt: skip
    seen = await view(session, world, c)
    assert [(r["first_name"], r["rank"]) for r in seen["top"]] == [
        ("Ana", 1),
        ("Cai", 2),
        ("Eva", 3),
    ]
    assert [r["first_name"] for r in seen["me"]["neighbours"]] == ["Ana", "Cai", "Eva"]
    own = await view(session, world, b)  # an opted-out learner still sees their own place
    assert (own["me"]["rank"], own["me"]["xp"], own["me"]["visible"]) == (2, 90, False)
    assert [r["first_name"] for r in own["top"]] == ["Ana", "Bob", "Cai", "Eva"]
    gone = await view(session, world, d)
    assert (gone["me"]["rank"], gone["me"]["xp"], gone["me"]["visible"]) == (None, 0, False)
    assert (await view(session, world, e))["me"]["rank"] == 3


async def test_friends_board_and_profile_checks(session: AsyncSession, world: World) -> None:
    a = await pupil(session, world, "Ana")
    b = await pupil(session, world, "Bob")
    c = await pupil(session, world, "Cai", visible=False)
    d = await pupil(session, world, "Dev")
    lone = await pupil(session, world, "Lin", district=None, school=False)
    await befriend(session, a, b)
    await befriend(session, c, a)
    await apply(
        session, *[await earn(session, p, xp) for p, xp in ((a, 50), (b, 60), (c, 70), (d, 99))]
    )
    out = await view(session, world, a, audience="friends")
    assert [(r["first_name"], r["rank"]) for r in out["top"]] == [("Bob", 1), ("Ana", 2)]
    assert out["me"]["rank"] == 2
    for audience in ("district", "institution"):
        with pytest.raises(ValidationAppError) as err:
            await view(session, world, lone, audience=audience)
        assert err.value.code == "profile_incomplete"
    with pytest.raises(ValidationAppError) as err:
        await view(session, world, a, period_key="2999-W01")
    assert err.value.code == "invalid_period_key"


async def test_leaderboard_over_http(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock, world: World
) -> None:
    headers = (await student_session(session, STUDENT, clock.now()))[0]
    params: dict[str, str | int] = {"track_id": str(world.track), "exam_year": 2028}
    got = await api.get("/v1/leaderboards", params=params, headers=headers)
    assert got.status_code == 200
    assert (got.json()["top"], got.json()["me"]["rank"]) == ([], None)
    bad = await api.get(
        "/v1/leaderboards", params=params | {"audience": "district"}, headers=headers
    )
    assert (bad.status_code, bad.json()["error"]["code"]) == (422, "profile_incomplete")
