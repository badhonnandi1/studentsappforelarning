"""R2 (07 §E): two devices answer one question at once in two sessions. The notebook recompute
for one (user, question) is serialised, so the second sees the first's answer: after a wrong
and a right answer, two more right ones at once leave three in a row, not two. A barrier after
the read makes the overlap certain: without the lock both reads happen before either write."""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from datetime import timedelta
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.db import make_sessionmaker
from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules.prac.internal.models import MistakeEntry
from app.modules.prac.internal.repositories import attempts
from app.modules.prac.internal.repositories.attempts import Scored
from tests.modules.prac.conftest import NOW, Bank, answer, body, live, make_bank, start

pytestmark = pytest.mark.concurrency
Sessions = async_sessionmaker[AsyncSession]


async def _session_for(sessions: Sessions, bank: Bank, qid: uuid.UUID) -> str:
    async with sessions() as session:
        out = await start(session, bank, "similar", question_ids=[str(qid)])
    return str(out["session_id"])


def _hold_after_read(monkeypatch: pytest.MonkeyPatch) -> None:
    barrier = asyncio.Barrier(2)
    real = attempts.scored_for_question

    async def held(*args: Any) -> list[Scored]:
        got = await real(*args)
        with contextlib.suppress(TimeoutError):  # the lock keeps the other device out: go on
            await asyncio.wait_for(barrier.wait(), 0.5)
        return got

    monkeypatch.setattr(attempts, "scored_for_question", held)


async def test_two_devices_keep_the_notebook_consistent(
    committed_engine: AsyncEngine, app_redis: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    del app_redis
    sessions = make_sessionmaker(committed_engine)
    curator = Actor(user_id=uuid7(), session_id=uuid7(), roles=frozenset({"content_lead"}),
                    audience="admin", sso=True, amr=("mfa",))  # fmt: skip
    async with sessions() as session:
        bank = await make_bank(session, curator)
        qid, vid = await live(session, bank)
    for minute, selected in ((0, "ka"), (1, "ga")):
        sid = await _session_for(sessions, bank, qid)
        async with sessions() as session:
            await answer(session, sid, body(vid, selected), user=bank.student,
                         now=NOW + timedelta(minutes=minute))  # fmt: skip
    devices = [await _session_for(sessions, bank, qid) for _ in range(2)]

    _hold_after_read(monkeypatch)

    async def device(sid: str, minute: int) -> None:
        async with sessions() as session:
            await answer(session, sid, body(vid), user=bank.student,
                         now=NOW + timedelta(minutes=minute))  # fmt: skip

    await asyncio.gather(device(devices[0], 5), device(devices[1], 6))
    async with sessions() as session:
        entry = await session.scalar(select(MistakeEntry).where(
            MistakeEntry.user_id == bank.student))  # fmt: skip
    assert entry is not None
    assert (entry.status, entry.consecutive_correct) == ("cleared", 3)
    assert entry.last_answer_at == NOW + timedelta(minutes=6)
    assert entry.cleared_at == NOW + timedelta(minutes=5)


async def test_first_answers_race_before_any_row_exists(
    committed_engine: AsyncEngine, app_redis: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A right answer writes no row, so only the (user, question) advisory lock orders it after
    a concurrent wrong one: wrong at minute 5 then right at 6 is open with one in a row."""
    del app_redis
    sessions = make_sessionmaker(committed_engine)
    curator = Actor(user_id=uuid7(), session_id=uuid7(), roles=frozenset({"content_lead"}),
                    audience="admin", sso=True, amr=("mfa",))  # fmt: skip
    async with sessions() as session:
        bank = await make_bank(session, curator)
        qid, vid = await live(session, bank)
    devices = [await _session_for(sessions, bank, qid) for _ in range(2)]
    _hold_after_read(monkeypatch)

    async def device(sid: str, minute: int, selected: str) -> None:
        async with sessions() as session:
            await answer(session, sid, body(vid, selected), user=bank.student,
                         now=NOW + timedelta(minutes=minute))  # fmt: skip

    await asyncio.gather(device(devices[0], 5, "ka"), device(devices[1], 6, "ga"))
    async with sessions() as session:
        entry = await session.scalar(select(MistakeEntry).where(
            MistakeEntry.user_id == bank.student))  # fmt: skip
    assert entry is not None
    assert (entry.status, entry.consecutive_correct) == ("open", 1)
