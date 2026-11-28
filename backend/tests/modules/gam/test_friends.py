"""Friends (07 §D.3, step 8): add by code (mutual, ordered pair), self 422, duplicate 409,
remove, rotation invalidates the old code, the daily attempt cap and the 200 cap."""

from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.modules.gam.internal.models import FriendLink
from app.modules.gam.internal.services import friends as service
from tests.support.full_app import OTHER_STUDENT, STUDENT, student_session
from tests.support.users import make_user

pytestmark = [pytest.mark.db]
Headers = dict[str, str]


async def heads(session: AsyncSession, clock: FrozenClock, *users: uuid.UUID) -> list[Headers]:
    return [(await student_session(session, u, clock.now()))[0] for u in users]


async def code(api: httpx.AsyncClient, h: Headers) -> str:
    got = await api.get("/v1/friends/code", headers=h)
    assert got.status_code == 200
    return str(got.json()["code"])


async def add(api: httpx.AsyncClient, h: Headers, value: str, **extra: str) -> httpx.Response:
    return await api.post("/v1/friends", json={"code": value}, headers=h | extra)


async def test_add_by_code_is_mutual_and_checked(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock
) -> None:
    a, b = await heads(session, clock, STUDENT, OTHER_STUDENT)
    mine = await code(api, a)
    assert service.CODE.match(mine)
    assert (await api.get("/v1/friends/code", headers=a)).json() == {
        "code": mine, "qr_payload": f"app://friends/add?code={mine}",
        "rotated_at": (await api.get("/v1/friends/code", headers=a)).json()["rotated_at"]}  # fmt: skip
    made = await add(api, b, f" {mine.lower()} ")
    assert (made.status_code, made.json()["user_id"]) == (201, str(STUDENT))
    assert [f["user_id"] for f in (await api.get("/v1/friends", headers=a)).json()["items"]] == [
        str(OTHER_STUDENT)
    ]
    assert [f["user_id"] for f in (await api.get("/v1/friends", headers=b)).json()["items"]] == [
        str(STUDENT)
    ]
    async with session.begin():
        rows = (await session.execute(select(FriendLink.user_a_id, FriendLink.user_b_id))).all()
    assert rows == [(STUDENT, OTHER_STUDENT)]  # one row, user_a < user_b
    again = await add(api, a, await code(api, b))
    assert (again.status_code, again.json()["error"]["code"]) == (409, "already_friends")
    own = await add(api, a, mine)
    assert (own.status_code, own.json()["error"]["code"]) == (422, "self_friend")
    for bad in ("ZZZZZZZZ", "not-a-code"):
        missing = await add(api, a, bad)
        assert (missing.status_code, missing.json()["error"]["code"]) == (
            404,
            "friend_code_not_found",
        )


async def test_remove_rotate_and_replay(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock
) -> None:
    a, b = await heads(session, clock, STUDENT, OTHER_STUDENT)
    old = await code(api, a)
    key = {"Idempotency-Key": str(uuid.uuid4())}
    first, replay = await add(api, b, old, **key), await add(api, b, old, **key)
    assert (first.status_code, replay.status_code, replay.json()) == (201, 201, first.json())
    assert (await api.delete(f"/v1/friends/{STUDENT}", headers=b)).status_code == 204
    assert (await api.delete(f"/v1/friends/{STUDENT}", headers=b)).status_code == 204
    assert (await api.get("/v1/friends", headers=a)).json()["items"] == []
    rotated = await api.post("/v1/friends/code:rotate", headers=a)
    new = rotated.json()["code"]
    assert rotated.status_code == 200
    assert new != old
    assert await code(api, a) == new
    assert (await add(api, b, old)).status_code == 404
    assert (await add(api, b, new)).status_code == 201  # the removed link revives
    async with session.begin():
        rows = (await session.execute(select(FriendLink.removed_at))).scalars().all()
    assert rows == [None]


async def test_daily_attempts_and_the_friend_cap(
    api: httpx.AsyncClient,
    session: AsyncSession,
    clock: FrozenClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with session.begin():
        third = (await make_user(session, first_name="Cai")).id
    a, b, c = await heads(session, clock, STUDENT, OTHER_STUDENT, third)
    assert (await add(api, b, await code(api, a))).status_code == 201
    monkeypatch.setattr(service, "MAX_FRIENDS", 1)
    full = await add(api, c, await code(api, a))
    assert (full.status_code, full.json()["error"]["code"]) == (409, "friend_limit")
    monkeypatch.setattr(service, "DAILY_ADDS", 2)
    assert (await add(api, c, "ZZZZZZZZ")).status_code == 404  # the 2nd attempt today
    capped = await add(api, c, "ZZZZZZZZ")  # failures count too
    assert (capped.status_code, capped.json()["error"]["code"]) == (429, "friend_add_limit")
    assert int(capped.headers["Retry-After"]) > 0
