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
