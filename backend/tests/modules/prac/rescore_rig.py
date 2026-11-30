"""Helpers for the rescoring tests: a key-correcting successor version, extra students, and a
runner that plays the relay (outbox → consumers) and the worker (queued jobs) in turn."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules.auth.internal.models import TrackEnrolment
from app.modules.cms.internal.rescoring import consumer as cms_consumer
from app.modules.cms.internal.rescoring import progress as cms_progress
from app.modules.gam.internal.models import RewardTransaction
from app.modules.nfr.contracts.jobs import JobContext
from app.modules.nfr.internal.models import Job, OutboxEvent
from app.modules.nfr.internal.repositories.outbox import to_envelope
from app.modules.prac.internal.jobs import rescore_correction as job
from app.modules.prac.internal.schemas.sessions import StartSessionIn
from app.modules.prac.internal.services import session_start
from app.modules.qb.internal.models import Question, QuestionVersion
from tests.modules.prac.conftest import NOW, Bank, actor_for
from tests.support.users import make_user

CONSUMERS = {"question.corrected": cms_consumer.on_corrected,
             "correction.created": job.on_correction,
             "rescoring.progress": cms_progress.on_rescoring,
             "rescoring.completed": cms_progress.on_rescoring}  # fmt: skip
KINDS = (job.KIND, job.NOTIFY_KIND)


async def student(
    session: AsyncSession, bank: Bank, user_id: uuid.UUID | None = None
) -> tuple[uuid.UUID, uuid.UUID]:
    async with session.begin():
        user = (await make_user(session, user_id)).id
        row = TrackEnrolment(id=uuid7(), user_id=user, track_id=bank.track_id,
                             syllabus_version_id=bank.version_id, exam_year=NOW.year + 1,
                             version_lang="bn")  # fmt: skip
        session.add(row)
    return user, row.id


async def chapter(session: AsyncSession, bank: Bank, user: uuid.UUID, enrolment: uuid.UUID) -> Any:
    body = StartSessionIn.model_validate({"client_session_id": str(uuid.uuid4()),
                                          "enrolment_id": str(enrolment), "kind": "chapter",
                                          "node_id": str(bank.free), "mode": "learn"})  # fmt: skip
    return (await session_start.start(session, actor_for(user), body, NOW, lite=False))[
        "session_id"
    ]


async def successor(session: AsyncSession, old_id: uuid.UUID, key: dict[str, Any]) -> uuid.UUID:
    """Publish a copy of ``old_id`` with ``key`` through QB's own publish path, so
    ``question.corrected`` is emitted as in production."""
    from app.modules.qb.internal.services.status import _publish

    async with session.begin():
        old = await session.get(QuestionVersion, old_id)
        if old is None:
            raise RuntimeError("missing version")
        values = {c.key: getattr(old, c.key) for c in QuestionVersion.__table__.columns}
        last = await session.scalar(select(func.max(QuestionVersion.version_no))
                                    .where(QuestionVersion.question_id == old.question_id))  # fmt: skip
        values.update(id=uuid7(), version_no=(last or 0) + 1, answer_key=key,
                      supersedes_id=old_id, status="verified", published_at=None,
                      retired_at=None)  # fmt: skip
        new = QuestionVersion(**values)
        session.add(new)
        await session.flush()
        question = await session.get(Question, old.question_id)
        if question is None:
            raise RuntimeError("missing question")
        await _publish(session, question, new, NOW)
    return new.id


async def run(session: AsyncSession, *, rounds: int = 500) -> None:
    """Deliver unseen outbox events to their consumers and run the queued jobs, until quiet."""
    seen: set[uuid.UUID] = set()
    for _ in range(rounds):
        busy = False
        async with session.begin():
            rows = (await session.scalars(select(OutboxEvent)
                    .where(OutboxEvent.event_type.in_(CONSUMERS))
                    .order_by(OutboxEvent.recorded_at, OutboxEvent.id))).all()  # fmt: skip
            for row in (r for r in rows if r.id not in seen):
                seen.add(row.id)
                busy = True
                await CONSUMERS[row.event_type](session, [to_envelope(row)])
        async with session.begin():
            queued = (await session.scalars(select(Job).where(Job.kind.in_(KINDS),
                      Job.status == "queued").order_by(Job.created_at, Job.id)
                      .limit(1))).first()  # fmt: skip
            if queued is not None:
                busy = True
                handler = job.handle if queued.kind == job.KIND else job.notify
                await handler(JobContext(queued.id, queued.kind, queued.queue, 1, session,
                                         datetime.now(UTC)), queued.payload)  # fmt: skip
                queued.status = "done"
        if not busy:
            return
    raise RuntimeError("rescoring did not settle")


async def xp(session: AsyncSession, user: uuid.UUID, reason: str | None = None) -> int:
    t = RewardTransaction
    stmt = select(func.coalesce(func.sum(t.amount), 0)).where(t.user_id == user, t.kind == "xp")
    if reason is not None:
        stmt = stmt.where(t.reason_code == reason)
    async with session.begin():
        return int(await session.scalar(stmt) or 0)
