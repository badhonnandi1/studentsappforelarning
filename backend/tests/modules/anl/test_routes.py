"""Progress routes (07 §D.1): the owner's dashboard and weak areas; another user's enrolment
is 404 in the standard envelope."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.modules.auth.internal.models import TrackEnrolment
from tests.modules.anl.conftest import Syllabus, fact, record
from tests.support.full_app import OTHER_STUDENT, STUDENT, student_session

pytestmark = [pytest.mark.db]


async def test_dashboard_and_weak_areas(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock, syllabus: Syllabus
) -> None:
    async with session.begin():
        await session.execute(update(TrackEnrolment).where(TrackEnrolment.id == syllabus.enrolment)
                              .values(user_id=STUDENT))  # fmt: skip
    syllabus.user = STUDENT
    await record(session, *[fact(syllabus, syllabus.a1, "wrong") for _ in range(10)])
    me = (await student_session(session, STUDENT, clock.now()))[0]
    query = {"enrolment_id": str(syllabus.enrolment)}
    board = await api.get("/v1/progress/dashboard", params=query, headers=me)
    assert board.status_code == 200, board.text
    assert board.json()["totals"]["attempts"] == 10
    weak = await api.get("/v1/progress/weak-areas", params={**query, "limit": 3}, headers=me)
    assert [i["node_id"] for i in weak.json()["items"]] == [str(syllabus.a1)]
    other = (await student_session(session, OTHER_STUDENT, clock.now()))[0]
    hidden = await api.get("/v1/progress/dashboard", params=query, headers=other)
    assert (hidden.status_code, hidden.json()["error"]["code"]) == (404, "enrolment_not_found")
