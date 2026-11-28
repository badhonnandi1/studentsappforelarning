"""Tracks, their levels, syllabus versions and exam dates."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date, datetime

from sqlalchemy import delete, exists, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.tax.internal.models import (
    Board,
    SyllabusVersion,
    TaxonomyNode,
    Track,
    TrackExamDate,
    TrackLevel,
)


async def list_tracks(
    session: AsyncSession, kind: str | None, *, include_inactive: bool = False
) -> Sequence[Track]:
    stmt = select(Track).order_by(Track.sort, Track.code)
    if not include_inactive:
        stmt = stmt.where(Track.is_active.is_(True))
    if kind is not None:
        stmt = stmt.where(Track.kind == kind)
    return (await session.scalars(stmt)).all()


async def board_exists(session: AsyncSession, code: str) -> bool:
    return bool(await session.scalar(select(exists().where(Board.code == code))))


async def get_track(session: AsyncSession, track_id: uuid.UUID) -> Track | None:
    return await session.get(Track, track_id)


async def track_by_code(session: AsyncSession, code: str) -> Track | None:
    return await session.scalar(select(Track).where(Track.code == code))


async def lock_track(session: AsyncSession, track_id: uuid.UUID) -> Track | None:
    return await session.get(Track, track_id, with_for_update=True)


async def levels(session: AsyncSession, track_id: uuid.UUID) -> Sequence[TrackLevel]:
    stmt = select(TrackLevel).where(TrackLevel.track_id == track_id).order_by(TrackLevel.depth)
    return (await session.scalars(stmt)).all()


async def replace_levels(
    session: AsyncSession, track_id: uuid.UUID, rows: Sequence[TrackLevel]
) -> None:
    await session.execute(delete(TrackLevel).where(TrackLevel.track_id == track_id))
    await session.flush()
    session.add_all(rows)


async def has_active_version(session: AsyncSession, track_id: uuid.UUID) -> bool:
    stmt = select(
        exists().where(SyllabusVersion.track_id == track_id, SyllabusVersion.status == "active")
    )
    return bool(await session.scalar(stmt))


async def versions(session: AsyncSession, track_id: uuid.UUID) -> Sequence[SyllabusVersion]:
    stmt = select(SyllabusVersion).where(SyllabusVersion.track_id == track_id)
    return (await session.scalars(stmt.order_by(SyllabusVersion.year.desc()))).all()


async def get_version(
    session: AsyncSession, version_id: uuid.UUID, *, for_update: bool = False
) -> SyllabusVersion | None:
    return await session.get(SyllabusVersion, version_id, with_for_update=for_update)


async def version_for_year(
    session: AsyncSession, track_id: uuid.UUID, year: int
) -> SyllabusVersion | None:
    stmt = select(SyllabusVersion).where(
        SyllabusVersion.track_id == track_id, SyllabusVersion.year == year
    )
    return await session.scalar(stmt)


async def version_has_nodes(session: AsyncSession, version_id: uuid.UUID) -> bool:
    stmt = select(exists().where(TaxonomyNode.syllabus_version_id == version_id))
    return bool(await session.scalar(stmt))


async def levels_in_use(session: AsyncSession, track_id: uuid.UUID) -> set[tuple[int, str]]:
    """``(depth, level_code)`` pairs used by nodes in any version of the track."""
    stmt = (
        select(TaxonomyNode.depth, TaxonomyNode.level_code)
        .join(SyllabusVersion, SyllabusVersion.id == TaxonomyNode.syllabus_version_id)
        .where(SyllabusVersion.track_id == track_id)
        .distinct()
    )
    return {(int(d), str(c)) for d, c in (await session.execute(stmt)).all()}


async def exam_dates(session: AsyncSession, track_id: uuid.UUID) -> Sequence[TrackExamDate]:
    stmt = select(TrackExamDate).where(TrackExamDate.track_id == track_id)
    return (await session.scalars(stmt.order_by(TrackExamDate.exam_year))).all()


async def exam_date(session: AsyncSession, track_id: uuid.UUID, year: int) -> TrackExamDate | None:
    stmt = select(TrackExamDate).where(
        TrackExamDate.track_id == track_id, TrackExamDate.exam_year == year
    )
    return await session.scalar(stmt)


async def upsert_exam_date(
    session: AsyncSession,
    *,
    row_id: uuid.UUID,
    track_id: uuid.UUID,
    year: int,
    starts_on: date,
    is_confirmed: bool,
    source_url: str | None,
    now: datetime,
) -> TrackExamDate:
    values = {"starts_on": starts_on, "is_confirmed": is_confirmed, "source_url": source_url}
    stmt = insert(TrackExamDate).values(
        id=row_id, track_id=track_id, exam_year=year, updated_at=now, **values
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["track_id", "exam_year"], set_={**values, "updated_at": now}
    )
    returning = stmt.returning(TrackExamDate)
    options = {"populate_existing": True}
    return (await session.scalars(returning, execution_options=options)).one()
