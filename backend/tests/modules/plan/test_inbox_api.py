"""PLAN routes (07 §D.5): the inbox page and mark-read, push tokens, preferences."""

from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.modules import plan
from app.modules.plan.internal.push.fake import FakePushProvider
from tests.modules.plan.inbox_rig import token_row
from tests.support.full_app import OTHER_STUDENT, STUDENT, student_session

pytestmark = [pytest.mark.db]
TOKEN = "fcm-token-api-" + "z" * 30


async def note(session: AsyncSession, user: uuid.UUID, clock: FrozenClock, key: str) -> None:
    async with session.begin():
        await plan.notify(session, user, "result", "plan.generic", {"title": f"T{key}", "body": "B"},
                          key, now=clock.now())  # fmt: skip


async def test_inbox_page_and_mark_read(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock, fake_push: FakePushProvider
) -> None:
    me = (await student_session(session, STUDENT, clock.now()))[0]
    for k in ("1", "2", "3"):
        await note(session, STUDENT, clock, k)
    await note(session, OTHER_STUDENT, clock, "x")
    first = (await api.get("/v1/notifications", params={"limit": 2},
                           headers=me | {"Accept-Language": "en"})).json()  # fmt: skip
    assert [i["title"] for i in first["items"]] == ["T3", "T2"]
    assert first["unread_count"] == 3
    rest = (await api.get("/v1/notifications", params={"cursor": first["next_cursor"]},
                          headers=me)).json()  # fmt: skip
    assert ([i["title"] for i in rest["items"]], rest["next_cursor"]) == (["T1"], None)
    one = first["items"][0]["id"]
    bad = await api.post("/v1/notifications:mark-read", json={}, headers=me)
    assert bad.status_code == 422
    marked = await api.post("/v1/notifications:mark-read", json={"ids": [one]}, headers=me)
    assert marked.status_code == 204
    unread = (await api.get("/v1/notifications", params={"unread_only": "true"},
                            headers=me)).json()  # fmt: skip
    assert (len(unread["items"]), unread["unread_count"]) == (2, 2)
    await api.post("/v1/notifications:mark-read", json={"all": True}, headers=me)
    assert (await api.get("/v1/notifications", headers=me)).json()["unread_count"] == 0
    other = (await student_session(session, OTHER_STUDENT, clock.now()))[0]
    assert (await api.get("/v1/notifications", headers=other)).json()["unread_count"] == 1


async def test_push_tokens_move_between_users_and_stay_owned(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock
) -> None:
    me = (await student_session(session, STUDENT, clock.now()))[0]
    other = (await student_session(session, OTHER_STUDENT, clock.now()))[0]
    body = {"token": TOKEN, "platform": "android"}
    mine = await api.post("/v1/push-tokens", json=body, headers=me)
    assert mine.status_code == 201
    moved = await api.post("/v1/push-tokens", json=body | {"platform": "web"}, headers=other)
    token_id = mine.json()["id"]
    assert moved.json()["id"] == token_id  # one device token, reassigned
    row = await token_row(session, uuid.UUID(token_id))
    assert (row.user_id, row.platform) == (OTHER_STUDENT, "fcm")
    assert TOKEN.encode() not in row.token_enc
    assert (await api.delete(f"/v1/push-tokens/{token_id}", headers=me)).status_code == 404
    assert (await api.delete(f"/v1/push-tokens/{token_id}", headers=other)).status_code == 204


async def test_preferences(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock
) -> None:
    me = (await student_session(session, STUDENT, clock.now()))[0]
    default = (await api.get("/v1/notification-preferences", headers=me)).json()
    assert default == {"push_enabled": True, "quiet_start": "22:00", "quiet_end": "07:00",
                       "categories": {"streak": True, "exam": True, "results": True,
                                      "content": True, "payment": True}}  # fmt: skip
    changed = default | {"quiet_start": None, "quiet_end": None,
                         "categories": default["categories"] | {"content": False}}  # fmt: skip
    put = await api.put("/v1/notification-preferences", json=changed, headers=me)
    assert put.json() == changed
    assert (await api.get("/v1/notification-preferences", headers=me)).json() == changed
    payment = changed | {"categories": changed["categories"] | {"payment": False}}
    refused = await api.put("/v1/notification-preferences", json=payment, headers=me)
    assert (refused.status_code, refused.json()["error"]["code"]) == (422, "category_always_on")
    half = await api.put("/v1/notification-preferences", json=default | {"quiet_end": None},
                         headers=me)  # fmt: skip
    assert half.status_code == 422
