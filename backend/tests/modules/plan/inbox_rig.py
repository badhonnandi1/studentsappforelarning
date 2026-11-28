"""Helpers for the PLAN inbox tests: users, tokens and a job runner for ``plan.*`` jobs."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules import nfr
from app.modules.nfr.contracts.jobs import JobContext
from app.modules.nfr.internal.models import Job
from app.modules.plan import job_handlers
from app.modules.plan.internal.models import Delivery, PushToken
from app.modules.plan.internal.services import tokens
from app.modules.plan.internal.services.notify import DELIVER_KIND
from app.shared.dhaka_date import DHAKA, dhaka_date
from tests.support.users import make_user

ADULT, MINOR = date(2000, 1, 1), date(2012, 1, 1)


def dhaka(hour: int, minute: int = 0, *, days: int = 0) -> datetime:
    """Today (Dhaka) at ``hour``: inside the partitions the migration made."""
    from datetime import UTC, timedelta

    today = dhaka_date(datetime.now(UTC)) + timedelta(days=days)
    return datetime.combine(today, time(hour, minute), DHAKA)


async def person(session: AsyncSession, *, born: date = ADULT, locale: str = "bn") -> uuid.UUID:
    async with session.begin():
        return (await make_user(session, date_of_birth=born, locale=locale)).id


async def token(session: AsyncSession, user_id: uuid.UUID, value: str, now: datetime) -> uuid.UUID:
    idem = nfr.Idem(session, user_id, None, "POST", "test", b"")
    out = await tokens.register(session, user_id, value, None, now, idem)
    assert isinstance(out, dict)
    return uuid.UUID(out["id"])


async def run_jobs(session: AsyncSession, now: datetime, kind: str = DELIVER_KIND) -> int:
    """Run the queued jobs of ``kind`` that are due at ``now``; how many ran."""
    handler = job_handlers()[kind]
    async with session.begin():
        due = (await session.scalars(select(Job).where(Job.kind == kind, Job.status == "queued",
                                                       Job.run_at <= now))).all()  # fmt: skip
        for job in due:
            await handler(JobContext(job.id, kind, job.queue, 1, session, now), job.payload)
            job.status = "done"
    return len(due)


async def queued_at(session: AsyncSession, kind: str = DELIVER_KIND) -> list[datetime]:
    async with session.begin():
        jobs = await session.scalars(select(Job.run_at).where(Job.kind == kind,
                                                              Job.status == "queued"))  # fmt: skip
        return sorted(jobs.all())


async def deliveries(session: AsyncSession) -> list[tuple[str, int]]:
    async with session.begin():
        rows = await session.scalars(select(Delivery).order_by(Delivery.created_at))
        return [(d.status, d.attempts) for d in rows]


async def token_row(session: AsyncSession, token_id: uuid.UUID) -> PushToken:
    async with session.begin():
        row = await session.get(PushToken, token_id, populate_existing=True)
    assert row is not None
    return row


__all__ = ["uuid7"]
