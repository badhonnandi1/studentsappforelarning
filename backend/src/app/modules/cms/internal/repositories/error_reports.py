"""Error reports: the SLA queue, locks, merges, per-user counts and SLA breaches."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import ColumnElement, and_, func, or_, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.modules.cms.internal.models import ErrorReport
from app.modules.cms.internal.models.error_report import ACTIVE

R = ErrorReport


@dataclass(frozen=True)
class QueueFilter:
    statuses: Collection[str]
    kind: str | None = None
    subjects: Collection[uuid.UUID] | None = None  # None: every subject
    overdue_at: datetime | None = None
    after: tuple[datetime, uuid.UUID] | None = None
    limit: int = 20


async def add(session: AsyncSession, row: ErrorReport) -> ErrorReport:
    session.add(row)
    await session.flush()
    return row


async def get(session: AsyncSession, report_id: uuid.UUID, *, lock: bool = False) -> R | None:
    stmt = select(R).where(R.id == report_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return (await session.scalars(stmt)).first()


async def active_for(
    session: AsyncSession, question_id: uuid.UUID, *, lock: bool = False
) -> R | None:
    """The oldest open or triaged report on the question: where new reports merge."""
    stmt = select(R).where(R.question_id == question_id, R.status.in_(ACTIVE)) \
        .order_by(R.created_at, R.id).limit(1)  # fmt: skip
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return (await session.scalars(stmt)).first()


async def count_since(session: AsyncSession, user_id: uuid.UUID, since: datetime) -> int:
    stmt = select(func.count()).select_from(R).where(R.reporter_user_id == user_id,
                                                     R.created_at >= since)  # fmt: skip
    return int(await session.scalar(stmt) or 0)


async def repoint(session: AsyncSession, old: uuid.UUID, new: uuid.UUID) -> None:
    """Reports merged into ``old`` follow it into ``new`` (no merge chains)."""
    await session.execute(update(R).where(R.merged_into_id == old).values(merged_into_id=new))


def _overdue(now: datetime) -> ColumnElement[bool]:
    return or_(and_(R.status == "open", R.triage_due_at < now),
               and_(R.status.in_(ACTIVE), R.resolve_due_at < now))  # fmt: skip


async def queue(session: AsyncSession, f: QueueFilter) -> list[tuple[R, int]]:
    """Soonest triage deadline first; each row with its report count (itself plus merged)."""
    child = aliased(R)
    merged = select(func.count()).where(child.merged_into_id == R.id).scalar_subquery()
    stmt = select(R, (merged + 1).label("count")).where(R.status.in_(f.statuses))
    if f.kind is not None:
        stmt = stmt.where(R.kind == f.kind)
    if f.subjects is not None:
        stmt = stmt.where(R.subject_node_id.in_(f.subjects))
    if f.overdue_at is not None:
        stmt = stmt.where(_overdue(f.overdue_at))
    if f.after is not None:
        stmt = stmt.where(tuple_(R.triage_due_at, R.id) > tuple_(*f.after))
    stmt = stmt.order_by(R.triage_due_at, R.id).limit(f.limit)
    return [(row, int(count)) for row, count in (await session.execute(stmt)).all()]


async def breaches(session: AsyncSession, now: datetime, limit: int) -> Sequence[R]:
    """Reports past a deadline that was not announced yet, locked and skipped by others."""
    due = or_(and_(R.status == "open", R.triage_due_at <= now, R.triage_breached_at.is_(None)),
              and_(R.status.in_(ACTIVE), R.resolve_due_at <= now,
                   R.resolve_breached_at.is_(None)))  # fmt: skip
    stmt = select(R).where(due).order_by(R.triage_due_at, R.id).limit(limit) \
        .with_for_update(skip_locked=True)  # fmt: skip
    return (await session.scalars(stmt)).all()
