"""PRAC personal (07 §D.2): mistakes, bookmark folders, bookmarks, notes and student error
reports, with the seen rule and per-user scoping (BOLA)."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.ids import uuid7
from app.modules.prac.internal.models import BookmarkFolder
from tests.modules.prac.conftest import NOW, Bank, answer, body, live, start
from tests.support.full_app import student_session
from tests.support.users import make_user

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]


async def _served(session: AsyncSession, bank: Bank) -> dict[str, Any]:
    for _ in range(5):
        await live(session, bank)
    out = await start(session, bank, "chapter", node_id=str(bank.free))
    items = [{k: str(v) if isinstance(v, uuid.UUID) else v for k, v in i.items()}
             for i in out["items"]]  # fmt: skip
    return {**out, "session_id": str(out["session_id"]), "items": items}


async def _heads(session: AsyncSession, clock: FrozenClock, user: uuid.UUID) -> dict[str, str]:
    return (await student_session(session, user, clock.now()))[0]


async def _stranger(session: AsyncSession, clock: FrozenClock) -> dict[str, str]:
    async with session.begin():
        other = (await make_user(session)).id
    return await _heads(session, clock, other)


async def test_folders_crud_names_limit_and_scope(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock, bank: Bank
) -> None:
    me = await _heads(session, clock, bank.student)
    made = await api.post("/v1/practice/bookmark-folders", json={"name": "Physics"}, headers=me)
    assert made.status_code == 201, made.text
    fid = made.json()["id"]
    dup = await api.post("/v1/practice/bookmark-folders", json={"name": "Physics"}, headers=me)
    assert (dup.status_code, dup.json()["error"]["code"]) == (409, "folder_exists")
    long = await api.post("/v1/practice/bookmark-folders", json={"name": "x" * 41}, headers=me)
    assert long.status_code == 422
    edit = await api.patch(f"/v1/practice/bookmark-folders/{fid}", json={"name": "Phy", "sort": 3},
                           headers=me)  # fmt: skip
    assert (edit.json()["name"], edit.json()["sort"]) == ("Phy", 3)
    empty = await api.patch(f"/v1/practice/bookmark-folders/{fid}", json={}, headers=me)
    assert empty.status_code == 422
    other = await _stranger(session, clock)
    hidden = await api.patch(f"/v1/practice/bookmark-folders/{fid}", json={"sort": 1},
                             headers=other)  # fmt: skip
    assert (hidden.status_code, hidden.json()["error"]["code"]) == (404, "folder_not_found")
    assert (
        await api.delete(f"/v1/practice/bookmark-folders/{fid}", headers=other)
    ).status_code == 404
    assert (await api.get("/v1/practice/bookmark-folders", headers=other)).json()["items"] == []
    listed = (await api.get("/v1/practice/bookmark-folders", headers=me)).json()["items"]
    assert [f["name"] for f in listed] == ["Phy"]
    async with session.begin():
        session.add_all(BookmarkFolder(id=uuid7(), user_id=bank.student, name=f"f{i}",
                                       created_at=NOW) for i in range(49))  # fmt: skip
    full = await api.post("/v1/practice/bookmark-folders", json={"name": "one more"}, headers=me)
    assert (full.status_code, full.json()["error"]["code"]) == (422, "folder_limit")


async def test_bookmarks_seen_rule_folders_paging_and_cascade(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock, bank: Bank
) -> None:
    me = await _heads(session, clock, bank.student)
    out = await _served(session, bank)
    unseen, _ = await live(session, bank)  # published after the session was built
    q1, q2 = (i["question_id"] for i in out["items"][:2])
    no = await api.put(f"/v1/practice/bookmarks/{unseen}", json={}, headers=me)
    assert (no.status_code, no.json()["error"]["code"]) == (404, "question_not_found")
    put = await api.put(f"/v1/practice/bookmarks/{q1}", json={}, headers=me)
    assert put.status_code == 200, put.text
    assert put.json()["folder_id"] is None
    assert put.json()["snippet"]
    again = await api.put(f"/v1/practice/bookmarks/{q1}", json={}, headers=me)
    assert again.json()["created_at"] == put.json()["created_at"]
    fid = (await api.post("/v1/practice/bookmark-folders", json={"name": "Hard"},
                          headers=me)).json()["id"]  # fmt: skip
    for q in (q1, q2):
        filed = await api.put(f"/v1/practice/bookmarks/{q}", json={"folder_id": fid}, headers=me)
        assert filed.json()["folder_id"] == fid
    page = (await api.get("/v1/practice/bookmarks?limit=2", headers=me)).json()
    rest = (await api.get(f"/v1/practice/bookmarks?limit=2&cursor={page['next_cursor']}",
                          headers=me)).json()  # fmt: skip
    assert (len(page["items"]), len(rest["items"]), rest["next_cursor"]) == (2, 1, None)
    in_folder = (await api.get(f"/v1/practice/bookmarks?folder_id={fid}", headers=me)).json()
    assert {b["question_id"] for b in in_folder["items"]} == {q1, q2}
    other = await _stranger(session, clock)
    assert (
        await api.get(f"/v1/practice/bookmarks?folder_id={fid}", headers=other)
    ).status_code == 404
    theirs = await api.put(f"/v1/practice/bookmarks/{q1}", json={"folder_id": fid}, headers=other)
    assert theirs.status_code == 404
    assert (await api.get("/v1/practice/bookmarks", headers=other)).json()["items"] == []
    gone = await api.delete(f"/v1/practice/bookmarks/{q2}?folder_id={fid}", headers=me)
    assert gone.status_code == 204
    assert (await api.delete(f"/v1/practice/bookmark-folders/{fid}", headers=me)).status_code == 204
    left = (await api.get("/v1/practice/bookmarks", headers=me)).json()["items"]
    assert [(b["question_id"], b["folder_id"]) for b in left] == [(q1, None)]


async def test_notes_ride_on_the_session_payload(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock, bank: Bank
) -> None:
    me = await _heads(session, clock, bank.student)
    out = await _served(session, bank)
    sid, q1 = out["session_id"], out["items"][0]["question_id"]
    long = await api.put(f"/v1/practice/notes/{q1}", json={"body": "x" * 2001}, headers=me)
    assert long.status_code == 422
    put = await api.put(f"/v1/practice/notes/{q1}", json={"body": "সূত্র মনে রাখো"}, headers=me)
    assert (put.status_code, put.json()["body"]) == (200, "সূত্র মনে রাখো")
    edited = await api.put(f"/v1/practice/notes/{q1}", json={"body": "F = ma"}, headers=me)
    assert edited.json()["body"] == "F = ma"
    items = (await api.get(f"/v1/practice/sessions/{sid}", headers=me)).json()["items"]
    assert {i["question_id"]: i["note"] for i in items}[q1] == "F = ma"
    assert sum(i["note"] is not None for i in items) == 1
    other = await _stranger(session, clock)
    assert (await api.put(f"/v1/practice/notes/{q1}", json={"body": "x"},
                          headers=other)).status_code == 404  # fmt: skip
    assert (await api.delete(f"/v1/practice/notes/{q1}", headers=me)).status_code == 204
    items = (await api.get(f"/v1/practice/sessions/{sid}", headers=me)).json()["items"]
    assert all(i["note"] is None for i in items)


async def test_mistakes_list_with_subject_counts(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock, bank: Bank
) -> None:
    me = await _heads(session, clock, bank.student)
    out = await _served(session, bank)
    for item in out["items"][:2]:
        await answer(session, out["session_id"], body(item["question_version_id"], "ka"),
                     user=bank.student)  # fmt: skip
    page = (await api.get("/v1/practice/mistakes?limit=1", headers=me)).json()
    assert len(page["items"]) == 1
    assert page["next_cursor"]
    assert page["items"][0]["subject"]["id"] == str(bank.subject)
    assert page["items"][0]["subject"]["name"]
    assert page["counts_by_subject"][0]["count"] == 2
    rest = (await api.get(f"/v1/practice/mistakes?cursor={page['next_cursor']}",
                          headers=me)).json()  # fmt: skip
    assert (len(rest["items"]), rest["next_cursor"]) == (1, None)
    none = await api.get(f"/v1/practice/mistakes?subject_node_id={uuid.uuid4()}", headers=me)
    assert none.json()["items"] == []
    other = await _stranger(session, clock)
    assert (await api.get("/v1/practice/mistakes", headers=other)).json()["items"] == []


async def test_error_report_checks_the_version_and_replays(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock, bank: Bank
) -> None:
    me = await _heads(session, clock, bank.student)
    out = await _served(session, bank)
    first, second = out["items"][:2]
    wrong = {"question_version_id": second["question_version_id"], "kind": "typo"}
    miss = await api.post(f"/v1/questions/{first['question_id']}/error-reports", json=wrong,
                          headers=me)  # fmt: skip
    assert (miss.status_code, miss.json()["error"]["code"]) == (404, "question_not_found")
    good = {"question_version_id": first["question_version_id"], "kind": "wrong_key",
            "text": "উত্তর ভুল"}  # fmt: skip
    keyed = {**me, "Idempotency-Key": str(uuid.uuid4())}
    url = f"/v1/questions/{first['question_id']}/error-reports"
    made = await api.post(url, json=good, headers=keyed)
    assert made.status_code == 201, made.text
    assert made.json()["status"] == "open"
    replay = await api.post(url, json=good, headers=keyed)
    assert replay.json() == made.json()
    long = await api.post(url, json={**good, "text": "x" * 501}, headers=me)
    assert long.status_code == 422
