"""ANL fixtures: subject → two chapters → topics, an enrolled student, and fact builders."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules import anl
from app.modules.auth.internal.models import TrackEnrolment
from app.shared.dhaka_date import dhaka_date
from tests.modules.tax.conftest import NOW, add, make_track
from tests.support.users import make_user

__all__ = ["NOW", "Syllabus", "fact", "record"]


@dataclass
class Syllabus:
    version_id: uuid.UUID
    subject: uuid.UUID
    ch_a: uuid.UUID
    ch_b: uuid.UUID
    a1: uuid.UUID
    a2: uuid.UUID
    b1: uuid.UUID
    user: uuid.UUID
    enrolment: uuid.UUID


@pytest.fixture
async def syllabus(session: AsyncSession) -> Syllabus:
    cur = Actor(user_id=uuid7(), session_id=uuid7(), roles=frozenset({"content_lead"}),
                audience="admin", sso=True, amr=("mfa",))  # fmt: skip
    built = await make_track(session, cur)
    v = built.version_id
    subject = await add(session, cur, v, "phy", "subject")
    ch_a = await add(session, cur, v, "phy.a", "chapter", subject)
    ch_b = await add(session, cur, v, "phy.b", "chapter", subject, sort=1)
    a1 = await add(session, cur, v, "phy.a.1", "topic", ch_a)
    a2 = await add(session, cur, v, "phy.a.2", "topic", ch_a, sort=1)
    b1 = await add(session, cur, v, "phy.b.1", "topic", ch_b)
    async with session.begin():
        user = (await make_user(session)).id
        row = TrackEnrolment(id=uuid7(), user_id=user, track_id=built.track_id,
                             syllabus_version_id=v, exam_year=NOW.year + 1, version_lang="bn")  # fmt: skip
        session.add(row)
    return Syllabus(v, subject, ch_a, ch_b, a1, a2, b1, user, row.id)


def fact(s: Syllabus, node: uuid.UUID, outcome: str = "correct", *, at: datetime = NOW,
         **over: Any) -> anl.AnswerFact:  # fmt: skip
    values: dict[str, Any] = {"user_id": s.user, "track_enrolment_id": s.enrolment,
                              "node_id": node, "outcome": outcome, "time_spent_ms": 1000,
                              "effective_at": at, "effective_dhaka_date": dhaka_date(at),
                              "new_session": False, **over}  # fmt: skip
    return anl.AnswerFact(**values)


async def record(session: AsyncSession, *facts: anl.AnswerFact) -> None:
    async with session.begin():
        for f in facts:
            await anl.record_answer(session, f)


def days_ago(n: int) -> datetime:
    return NOW - timedelta(days=n)


def today() -> date:
    return dhaka_date(NOW)
