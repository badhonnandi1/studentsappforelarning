"""One replay end to end (07 §C.13): a bank of 20 questions on a free chapter, the learners,
partitions far enough ahead for the stream, then play, drain the boards and verify."""

from __future__ import annotations

from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules import pay, prac
from app.modules.auth.internal.models import TrackEnrolment
from app.shared.dhaka_date import dhaka_date
from tests.modules.prac.conftest import NOW, Bank, live, make_bank
from tests.regression import replay_rig as rig
from tests.regression.replay_gen import friday_evening, learner_events
from tests.support.users import make_user

QUESTIONS = 20
AHEAD_DAYS = 16  # the outbox keeps 7 days of partitions ahead; the stream runs up to ~12


async def unlimited(*_: Any, **__: Any) -> None:
    return None


async def make_learners(session: AsyncSession, bank: Bank, n: int) -> list[rig.Learner]:
    out = []
    async with session.begin():
        for _ in range(n):
            user = (await make_user(session)).id
            row = TrackEnrolment(id=uuid7(), user_id=user, track_id=bank.track_id,
                                 syllabus_version_id=bank.version_id, exam_year=NOW.year + 1,
                                 version_lang="bn")  # fmt: skip
            session.add(row)
            out.append((user, row.id))
    return out


async def run_replay(
    engine: AsyncEngine, redis: Redis, monkeypatch: pytest.MonkeyPatch, *, learners: int,
    per_learner: int, seed: int, concurrency: int,
) -> dict[str, int]:  # fmt: skip
    prac.startup()
    monkeypatch.setattr(pay, "consume_quota", unlimited)
    monkeypatch.setattr(pay, "refund_quota", unlimited)
    curator = Actor(user_id=uuid7(), session_id=uuid7(), roles=frozenset({"content_lead"}),
                    audience="admin", sso=True, amr=("mfa",))  # fmt: skip
    async with AsyncSession(engine, expire_on_commit=False) as session:
        bank = await make_bank(session, curator)
        for _ in range(QUESTIONS):
            await live(session, bank)
        await rig.extend_partitions(session, NOW.date(), AHEAD_DAYS)
        played = rig.Played(await make_learners(session, bank, learners))
    first = friday_evening(dhaka_date(NOW))
    await rig.play(engine, bank, played, QUESTIONS, concurrency,
                   lambda i: learner_events(i, per_learner, QUESTIONS, seed, first))  # fmt: skip
    async with AsyncSession(engine, expire_on_commit=False) as session:
        await rig.drain_boards(session)
    return await rig.verify(engine, redis, played, concurrency)


__all__ = ["run_replay"]
