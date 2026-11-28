"""PRAC session routes (07 §D.1): start with replay, the owner-only read, abandon, and errors
in the standard envelope."""

from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.ids import uuid7
from app.modules.auth.internal.models import TrackEnrolment
from tests.modules.prac.conftest import NOW, Bank, live
from tests.support.full_app import OTHER_STUDENT, STUDENT, student_session

pytestmark = [pytest.mark.db]


@pytest.fixture
async def mine(session: AsyncSession, bank: Bank) -> uuid.UUID:
    async with session.begin():
        row = TrackEnrolment(id=uuid7(), user_id=STUDENT, track_id=bank.track_id,
                             syllabus_version_id=bank.version_id, exam_year=NOW.year + 1,
                             version_lang="bn")  # fmt: skip
        session.add(row)
    for _ in range(6):
        await live(session, bank)
    return row.id


async def _headers(session: AsyncSession, clock: FrozenClock, user: uuid.UUID) -> dict[str, str]:
    return (await student_session(session, user, clock.now()))[0]


async def test_start_replay_read_and_abandon(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock, bank: Bank, mine: uuid.UUID
) -> None:
    me = await _headers(session, clock, STUDENT)
    body = {"client_session_id": str(uuid.uuid4()), "enrolment_id": str(mine), "kind": "chapter",
            "node_id": str(bank.free)}  # fmt: skip
    first = await api.post("/v1/practice/sessions", json=body, headers=me)
    assert first.status_code == 201, first.text
    again = await api.post("/v1/practice/sessions", json=body, headers=me)
    assert again.status_code == 201
    sid = first.json()["session_id"]
    assert again.json()["session_id"] == sid
    got = await api.get(f"/v1/practice/sessions/{sid}", headers={**me, "X-Lite-Mode": "1"})
    assert got.status_code == 200
    assert len(got.json()["items"]) == 6
    other = await _headers(session, clock, OTHER_STUDENT)
    hidden = await api.get(f"/v1/practice/sessions/{sid}", headers=other)
    assert hidden.status_code == 404
    assert hidden.json()["error"]["code"] == "session_not_found"
    gone = await api.post(f"/v1/practice/sessions/{sid}:abandon", headers=me)
    assert gone.status_code == 204
    assert (await api.get(f"/v1/practice/sessions/{sid}", headers=me)).json()[
        "status"
    ] == "abandoned"


async def test_kind_inputs_are_required(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock, mine: uuid.UUID
) -> None:
    me = await _headers(session, clock, STUDENT)
    body = {"client_session_id": str(uuid.uuid4()), "enrolment_id": str(mine), "kind": "lesson"}
    got = await api.post("/v1/practice/sessions", json=body, headers=me)
    assert got.status_code == 422
    custom = {**body, "kind": "custom", "filters": {"node_ids": [str(uuid.uuid4())], "count": 4}}
    assert (await api.post("/v1/practice/sessions", json=custom, headers=me)).status_code == 422


async def test_answer_route_new_replay_and_key_check(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock, bank: Bank, mine: uuid.UUID
) -> None:
    me = await _headers(session, clock, STUDENT)
    start = {"client_session_id": str(uuid.uuid4()), "enrolment_id": str(mine), "kind": "chapter",
             "node_id": str(bank.free)}  # fmt: skip
    out = (await api.post("/v1/practice/sessions", json=start, headers=me)).json()
    vid = out["items"][0]["question_version_id"]
    answer = {"answer_id": str(uuid7()), "question_version_id": vid, "lang": "bn",
              "response": {"selected": ["ga"]}, "time_spent_ms": 9000,
              "answered_at": clock.now().isoformat()}  # fmt: skip
    url = f"/v1/practice/sessions/{out['session_id']}/answers"
    first = await api.post(url, json=answer, headers={**me, "Idempotency-Key": answer["answer_id"]})
    assert first.status_code == 201, first.text
    got = first.json()
    assert (got["is_correct"], got["xp_awarded"], got["reward_pending"]) == (True, 5, False)
    assert (got["streak"]["length"], got["goal"]["xp"]) == (0, 5)
    again = await api.post(url, json=answer, headers=me)
    assert (again.status_code, again.json()["duplicate"]) == (200, True)
    assert again.json()["xp_awarded"] == 5
    wrong_key = await api.post(url, json={**answer, "answer_id": str(uuid7())},
                               headers={**me, "Idempotency-Key": str(uuid7())})  # fmt: skip
    assert wrong_key.json()["error"]["code"] == "idempotency_mismatch"


async def test_sync_saves_each_answer_on_its_own(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock, bank: Bank, mine: uuid.UUID
) -> None:
    me = await _headers(session, clock, STUDENT)
    start = {"client_session_id": str(uuid.uuid4()), "enrolment_id": str(mine), "kind": "chapter",
             "node_id": str(bank.free)}  # fmt: skip
    out = (await api.post("/v1/practice/sessions", json=start, headers=me)).json()
    sid, vids = out["session_id"], [i["question_version_id"] for i in out["items"]]

    def item(vid: str, selected: str = "ga", **over: object) -> dict[str, object]:
        return {"answer_id": str(uuid7()), "session_id": sid, "question_version_id": vid,
                "lang": "bn", "response": {"selected": [selected]}, "time_spent_ms": 9000,
                "answered_at": clock.now().isoformat(), **over}  # fmt: skip

    first = item(vids[0])
    batch = [first, item(vids[1], "ka"), first, item(vids[2], session_id=str(uuid.uuid4()))]
    got = await api.post("/v1/practice/answers:sync", json={"answers": batch}, headers=me)
    assert got.status_code == 200, got.text
    results = got.json()["results"]
    assert [r["answer_id"] for r in results] == [b["answer_id"] for b in batch]
    assert [r["status"] for r in results] == ["stored", "stored", "duplicate", "rejected"]
    assert (results[0]["result"]["xp_awarded"], results[1]["result"]["is_correct"]) == (5, False)
    assert results[3] == {"answer_id": batch[3]["answer_id"], "status": "rejected",
                          "error": {"code": "session_not_found"}}  # fmt: skip
    too_many = {"answers": [item(vids[0]) for _ in range(51)]}
    assert (
        await api.post("/v1/practice/answers:sync", json=too_many, headers=me)
    ).status_code == 422


async def test_complete_returns_the_stored_summary(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock, bank: Bank, mine: uuid.UUID
) -> None:
    me = await _headers(session, clock, STUDENT)
    start = {"client_session_id": str(uuid.uuid4()), "enrolment_id": str(mine), "kind": "chapter",
             "node_id": str(bank.free)}  # fmt: skip
    sid = (await api.post("/v1/practice/sessions", json=start, headers=me)).json()["session_id"]
    first = await api.post(f"/v1/practice/sessions/{sid}:complete", headers=me)
    assert first.status_code == 200, first.text
    assert (first.json()["skipped"], first.json()["xp_earned"]) == (6, 0)
    again = await api.post(f"/v1/practice/sessions/{sid}:complete", headers=me)
    assert (again.status_code, again.json()) == (200, first.json())
    other = await _headers(session, clock, OTHER_STUDENT)
    assert (
        await api.post(f"/v1/practice/sessions/{sid}:complete", headers=other)
    ).status_code == 404
    gone = await api.post(f"/v1/practice/sessions/{sid}:abandon", headers=me)
    assert (gone.status_code, gone.json()["error"]["code"]) == (409, "session_completed")


async def test_home_papers_and_notes_over_http(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock, bank: Bank, mine: uuid.UUID
) -> None:
    me = await _headers(session, clock, STUDENT)
    got = await api.get("/v1/home", params={"enrolment_id": str(mine)}, headers=me)
    assert got.status_code == 200, got.text
    assert [s["state"] for s in got.json()["path"]] == ["current", "locked"]
    assert got.json()["tomorrow"]["kind"] == "next_topic"
    other = await _headers(session, clock, OTHER_STUDENT)
    lost = await api.get("/v1/home", params={"enrolment_id": str(mine)}, headers=other)
    assert (lost.status_code, lost.json()["error"]["code"]) == (404, "enrolment_not_found")
    english = {**me, "Accept-Language": "en-GB"}
    listed = await api.get("/v1/papers", params={"limit": 5}, headers=english)
    assert (listed.status_code, listed.json()) == (200, {"items": [], "next_cursor": None})
    bad = await api.get("/v1/papers", params={"cursor": "not-a-cursor"}, headers=me)
    assert bad.status_code == 422
    for path in (f"/v1/papers/{uuid7()}", f"/v1/concept-notes/{uuid7()}"):
        assert (await api.get(path, headers=me)).status_code == 404
