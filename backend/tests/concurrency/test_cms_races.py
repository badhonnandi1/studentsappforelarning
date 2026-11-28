"""Workflow races on committed transactions (06 §F.1): two verifiers on one pooled
assignment, and two publishers on one version. Exactly one wins each; the other gets 409 or
403 and nothing is written twice."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.db import make_sessionmaker
from app.core.errors import AppError
from app.core.ids import uuid7
from app.modules.cms.internal.models import KeyVerification, WorkflowEvent
from app.modules.cms.internal.schemas.workflow import SubmitIn, VerifyIn
from app.modules.cms.internal.services import publish, questions, verify
from app.modules.qb.internal.models import QuestionVersion
from tests.modules.cms.conftest import AUTHOR, LEAD, VERIFY, actor
from tests.modules.qb.conftest import Tree, question
from tests.modules.tax.conftest import NOW, add, make_track, no_key
from tests.support.users import make_user

pytestmark = pytest.mark.concurrency
Sessions = async_sessionmaker[AsyncSession]


async def _user(sessions: Sessions) -> uuid.UUID:
    async with sessions() as session, session.begin():
        return (await make_user(session)).id


async def _in_review(sessions: Sessions) -> tuple[uuid.UUID, uuid.UUID]:
    """A question in review whose verify assignment is pooled (no reviewer grant rows)."""
    cur = actor(uuid7(), ("curriculum",))
    async with sessions() as session:
        built = await make_track(session, cur)
    async with sessions() as session:
        subject = await add(session, cur, built.version_id, "phy", "subject")
        chapter = await add(session, cur, built.version_id, "phy.motion", "chapter", subject)
    author = actor(await _user(sessions), AUTHOR)
    async with sessions() as session:
        out = await questions.create(session, author, question(Tree(built.version_id, subject,
                                     chapter)), NOW, no_key(session, author))  # fmt: skip
    qid, vid = uuid.UUID(out["question_id"]), uuid.UUID(out["question_version_id"])
    async with sessions() as session:
        await publish.submit(session, author, qid, SubmitIn(question_version_id=vid), NOW,
                             no_key(session, author))  # fmt: skip
    return qid, vid


async def _race(sessions: Sessions, *calls: Callable[[AsyncSession], Awaitable[Any]]) -> list[int]:
    async def one(call: Callable[[AsyncSession], Awaitable[Any]]) -> int:
        async with sessions() as session:
            try:
                await call(session)
            except AppError as exc:
                return exc.status_code
            return 200

    return sorted(await asyncio.gather(*(one(c) for c in calls)))


async def _count(sessions: Sessions, stmt: Any) -> int:
    async with sessions() as session:
        return int((await session.execute(stmt)).scalar_one())


async def test_two_verifiers_one_wins(committed_engine: AsyncEngine, app_redis: Redis) -> None:
    del app_redis
    sessions = make_sessionmaker(committed_engine)
    qid, vid = await _in_review(sessions)
    a, b = [actor(await _user(sessions), VERIFY) for _ in range(2)]
    body = VerifyIn(entered_key={"correct": ["ga"]})
    codes = await _race(sessions, *(lambda s, w=w: verify.verify(s, w, vid, body, NOW,
                                                                 no_key(s, w))
                                    for w in (a, b)))  # fmt: skip
    assert codes[0] == 200
    assert codes[1] in (403, 409)
    rows = select(func.count()).select_from(KeyVerification).where(
        KeyVerification.question_version_id == vid)  # fmt: skip
    moves = select(func.count()).select_from(WorkflowEvent).where(
        WorkflowEvent.question_id == qid, WorkflowEvent.to_status == "verified")  # fmt: skip
    assert (await _count(sessions, rows), await _count(sessions, moves)) == (1, 1)
    status = select(QuestionVersion.status).where(QuestionVersion.id == vid)
    async with sessions() as session:
        assert (await session.execute(status)).scalar_one() == "verified"


async def test_two_publishers_one_wins(committed_engine: AsyncEngine, app_redis: Redis) -> None:
    del app_redis
    sessions = make_sessionmaker(committed_engine)
    qid, vid = await _in_review(sessions)
    checker = actor(await _user(sessions), VERIFY)
    async with sessions() as session:
        await verify.verify(session, checker, vid, VerifyIn(entered_key={"correct": ["ga"]}),
                            NOW, no_key(session, checker))  # fmt: skip
    leads = [actor(await _user(sessions), LEAD) for _ in range(2)]
    codes = await _race(sessions, *(lambda s, w=w: publish.publish(s, w, vid, NOW, no_key(s, w))
                                    for w in leads))  # fmt: skip
    assert codes == [200, 409]
    moves = select(func.count()).select_from(WorkflowEvent).where(
        WorkflowEvent.question_id == qid, WorkflowEvent.to_status == "published")  # fmt: skip
    assert await _count(sessions, moves) == 1
