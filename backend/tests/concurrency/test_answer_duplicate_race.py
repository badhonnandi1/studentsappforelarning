"""R1 (07 §E): ten parallel posts of one ``answer_id`` store one row, return one new result and
nine replays, and take one quota unit."""

from __future__ import annotations

import asyncio

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.db import make_sessionmaker
from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules import pay
from app.modules.prac.internal.models import AttemptAnswer
from tests.modules.prac.conftest import NOW, answer, body, live, make_bank, start

pytestmark = pytest.mark.concurrency


async def test_ten_posts_of_one_answer_store_one_row(
    committed_engine: AsyncEngine, app_redis: Redis
) -> None:
    del app_redis
    sessions = make_sessionmaker(committed_engine)
    curator = Actor(user_id=uuid7(), session_id=uuid7(), roles=frozenset({"content_lead"}),
                    audience="admin", sso=True, amr=("mfa",))  # fmt: skip
    async with sessions() as session:
        bank = await make_bank(session, curator)
        made = [(await live(session, bank))[1] for _ in range(5)]
        out = await start(session, bank, "chapter", node_id=str(bank.free))
    request = body(made[0], "ka")

    async def post() -> bool:
        async with sessions() as session:
            return (await answer(session, out["session_id"], request, user=bank.student)).duplicate

    duplicates = await asyncio.gather(*(post() for _ in range(10)))
    assert sorted(duplicates) == [False] + [True] * 9
    async with sessions() as session:
        rows = await session.scalar(select(func.count()).select_from(AttemptAnswer).where(
            AttemptAnswer.user_id == bank.student))  # fmt: skip
        used = (await pay.quota_status(session, bank.student, pay.QuotaFeature.QUESTIONS, NOW)).used
    assert (rows, used) == (1, 1)
