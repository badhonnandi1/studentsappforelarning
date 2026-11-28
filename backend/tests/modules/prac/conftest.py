"""PRAC fixtures: a curriculum with a free and a paid chapter, an enrolled student, and
builders for live questions and published papers."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules.auth.internal.models import TrackEnrolment
from app.modules.prac.contracts.answers import AnswerResult, SaveAnswerRequest
from app.modules.prac.internal.schemas.sessions import StartSessionIn
from app.modules.prac.internal.services import answer_save, session_start
from app.modules.qb.internal.models import Paper, PaperItem, PaperTrack
from app.modules.tax.internal.models import TaxonomyNode
from tests.modules.qb.conftest import Tree as QbTree
from tests.modules.qb.conftest import create, release, version
from tests.modules.tax.conftest import NOW, add, make_track
from tests.support.users import make_user

__all__ = ["NOW", "Bank", "answer", "body", "live", "make_bank", "make_paper", "start"]


@dataclass
class Bank:
    track_id: uuid.UUID
    version_id: uuid.UUID
    subject: uuid.UUID
    free: uuid.UUID  # a free chapter
    paid: uuid.UUID  # a chapter that needs a product
    author: uuid.UUID
    student: uuid.UUID
    enrolment: uuid.UUID


@pytest.fixture
def curator() -> Actor:
    return Actor(user_id=uuid7(), session_id=uuid7(), roles=frozenset({"content_lead"}),
                 audience="admin", sso=True, amr=("mfa",))  # fmt: skip


@pytest.fixture
async def bank(session: AsyncSession, curator: Actor) -> Bank:
    return await make_bank(session, curator)


async def make_bank(session: AsyncSession, curator: Actor) -> Bank:
    built = await make_track(session, curator)
    v = built.version_id
    subject = await add(session, curator, v, "phy", "subject")
    free = await add(session, curator, v, "phy.intro", "chapter", subject)
    paid = await add(session, curator, v, "phy.motion", "chapter", subject, sort=1)
    async with session.begin():
        await session.execute(update(TaxonomyNode).where(TaxonomyNode.id == free)
                              .values(is_free=True))  # fmt: skip
        author = (await make_user(session)).id
        student = (await make_user(session)).id
        enrolment = TrackEnrolment(id=uuid7(), user_id=student, track_id=built.track_id,
                                   syllabus_version_id=v, exam_year=NOW.year + 1,
                                   version_lang="bn")  # fmt: skip
        session.add(enrolment)
    return Bank(built.track_id, v, subject, free, paid, author, student, enrolment.id)


async def live(session: AsyncSession, bank: Bank, node: uuid.UUID | None = None,
               qtype: str = "mcq_single", **fields: Any) -> tuple[uuid.UUID, uuid.UUID]:  # fmt: skip
    """A published, rendered and indexed MCQ on ``node`` (the free chapter by default):
    ``(question_id, question_version_id)``."""
    where = node or bank.free
    tree = QbTree(bank.version_id, bank.subject, where)
    made = await create(session, bank.author, tree, qtype, version=version(qtype, **fields))
    await release(session, made.question_version_id)
    return made.question_id, made.question_version_id


async def make_paper(
    session: AsyncSession, bank: Bank, version_ids: list[uuid.UUID], **fields: Any
) -> uuid.UUID:
    values: dict[str, Any] = {"kind": "board", "year": 2024, "title_bn": "বোর্ড", "title_en": "Board",
                              "total_marks": Decimal(len(version_ids)), "duration_min": 25,
                              "status": "published", **fields}  # fmt: skip
    async with session.begin():
        paper = Paper(id=uuid7(), **values)
        session.add(paper)
        await session.flush()
        session.add(PaperTrack(paper_id=paper.id, track_id=bank.track_id))
        session.add_all(PaperItem(paper_id=paper.id, position=i, question_version_id=v)
                        for i, v in enumerate(version_ids, start=1))  # fmt: skip
    return paper.id


def actor_for(user_id: uuid.UUID) -> Actor:
    return Actor(user_id=user_id, session_id=uuid7(), roles=frozenset({"student"}), audience="api")


async def start(session: AsyncSession, bank: Bank, kind: str, *, user: uuid.UUID | None = None,
                lite: bool = False, **fields: Any) -> dict[str, Any]:  # fmt: skip
    body = StartSessionIn.model_validate({"client_session_id": str(uuid.uuid4()),
                                          "enrolment_id": str(bank.enrolment), "kind": kind,
                                          **fields})  # fmt: skip
    return await session_start.start(session, actor_for(user or bank.student), body, NOW, lite=lite)


def body(version_id: uuid.UUID, selected: str | None = "ga", **over: Any) -> SaveAnswerRequest:
    """An MCQ answer (``ga`` is the fixture key; ``None`` is a skip)."""
    data = {"answer_id": str(uuid7()), "question_version_id": str(version_id), "lang": "bn",
            "response": {"selected": [selected] if selected else []}, "time_spent_ms": 20_000,
            "answered_at": NOW.isoformat(), **over}  # fmt: skip
    return SaveAnswerRequest.model_validate(data)


async def answer(session: AsyncSession, sid: Any, request: SaveAnswerRequest, *,
                 user: uuid.UUID, now: datetime = NOW) -> AnswerResult:  # fmt: skip
    return await answer_save.save(session, actor_for(user), uuid.UUID(str(sid)), request, now,
                                  window=timedelta(hours=6))  # fmt: skip
