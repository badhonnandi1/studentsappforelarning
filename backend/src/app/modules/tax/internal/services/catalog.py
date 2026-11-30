"""Admin writes for tracks, syllabus versions and exam dates (06 §D.1). All audited."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules import nfr, ops
from app.modules.tax.contracts.dto import ExamDateDTO, SyllabusVersionDTO, TrackDTO
from app.modules.tax.internal.models import SyllabusVersion, Track, TrackLevel
from app.modules.tax.internal.repositories import tracks
from app.modules.tax.internal.schemas.admin import (
    ExamDateIn,
    LevelIn,
    TrackIn,
    TrackPatch,
    VersionIn,
    VersionPatch,
)
from app.modules.tax.internal.services import copy_forward
from app.modules.tax.internal.services.tree import bump

TRACK_FIELDS = ("name_bn", "name_en", "icon", "sort", "is_active", "bilingual_required")


def _target(kind: str, row_id: uuid.UUID | str) -> ops.AuditTarget:
    return ops.AuditTarget(type=kind, id=str(row_id))


def _levels(track_id: uuid.UUID, levels: list[LevelIn]) -> list[TrackLevel]:
    return [TrackLevel(track_id=track_id, **level.model_dump()) for level in levels]


def track_out(track: Track, levels: list[TrackLevel] | list[LevelIn]) -> dict[str, Any]:
    out = TrackDTO.model_validate(track).model_dump(mode="json")
    out["levels"] = [
        {k: getattr(level, k) for k in ("depth", "level_code", "name_bn", "name_en")}
        for level in levels
    ]
    return out


async def _track(session: AsyncSession, track_id: uuid.UUID, *, lock: bool = False) -> Track:
    track = await (tracks.lock_track if lock else tracks.get_track)(session, track_id)
    if track is None:
        raise NotFoundError("Track not found")
    return track


async def create_track(
    session: AsyncSession, actor: Actor, body: TrackIn, now: datetime, idem: nfr.Idem
) -> Any:
    async with session.begin():
        if await tracks.track_by_code(session, body.code) is not None:
            raise ConflictError("A track with this code exists", code="duplicate_code")
        track = Track(id=uuid7(), **body.model_dump(exclude={"levels"}))
        session.add(track)
        await session.flush()
        session.add_all(_levels(track.id, body.levels))
        async with ops.audited(
            session, actor, "tax.track.create", _target("track", track.id), now=now
        ) as audit:
            audit.after = body.model_dump(mode="json")
        await session.flush()
        return await idem.record(201, track_out(track, body.levels), track.id)


async def update_track(
    session: AsyncSession, actor: Actor, track_id: uuid.UUID, patch: TrackPatch, now: datetime
) -> dict[str, Any]:
    """Levels change only while no version is active and no node uses a changed level."""
    async with session.begin():
        track = await _track(session, track_id, lock=True)
        given = patch.model_fields_set
        async with ops.audited(
            session, actor, "tax.track.update", _target("track", track_id), now=now
        ) as audit:
            audit.before = TrackDTO.model_validate(track).model_dump(mode="json")
            for name in TRACK_FIELDS:
                value = getattr(patch, name)
                if name in given and (value is not None or name == "icon"):
                    setattr(track, name, value)
            audit.after = TrackDTO.model_validate(track).model_dump(mode="json")
            if "levels" in given and patch.levels is not None:
                await _replace_levels(session, track_id, patch.levels)
                audit.after = {**audit.after, "levels": [lv.model_dump() for lv in patch.levels]}
        levels = list(await tracks.levels(session, track_id))
        return track_out(track, levels)


async def _replace_levels(session: AsyncSession, track_id: uuid.UUID, new: list[LevelIn]) -> None:
    if await tracks.has_active_version(session, track_id):
        raise ConflictError("Levels are fixed while a version is active", code="levels_locked")
    wanted = {(level.depth, level.level_code) for level in new}
    if not await tracks.levels_in_use(session, track_id) <= wanted:
        raise ConflictError("Nodes use a level this change removes", code="levels_in_use")
    await tracks.replace_levels(session, track_id, _levels(track_id, new))


async def create_version(
    session: AsyncSession, actor: Actor, body: VersionIn, now: datetime, idem: nfr.Idem
) -> Any:
    async with session.begin():
        await _track(session, body.track_id, lock=True)  # serialises (track, year) creation
        if await tracks.version_for_year(session, body.track_id, body.year) is not None:
            raise ConflictError("This track already has a version for the year", code="duplicate")
        version = SyllabusVersion(
            id=uuid7(),
            track_id=body.track_id,
            year=body.year,
            status="draft",
            copied_from_id=body.copy_from_version_id,
            updated_at=now,
        )
        source = None
        if body.copy_from_version_id is not None:
            source = await tracks.get_version(session, body.copy_from_version_id)
            if source is None:
                raise NotFoundError("copy_from version not found")
        session.add(version)
        await session.flush()
        copied = (
            0 if source is None else await copy_forward.copy_into(session, source, version, now)
        )
        target = _target("syllabus_version", version.id)
        async with ops.audited(session, actor, "tax.syllabus_version.create", target, now=now) as a:
            a.after = {**body.model_dump(mode="json"), "nodes_copied": copied}
        out = SyllabusVersionDTO.model_validate(version).model_dump(mode="json")
        return await idem.record(201, out, version.id)


async def update_version(
    session: AsyncSession, actor: Actor, version_id: uuid.UUID, patch: VersionPatch, now: datetime
) -> dict[str, Any]:
    async with session.begin():
        version = await tracks.get_version(session, version_id, for_update=True)
        if version is None:
            raise NotFoundError("Syllabus version not found")
        before = version.status
        if patch.status == "active" and not await tracks.version_has_nodes(session, version_id):
            raise ConflictError("A version needs at least one node", code="version_empty")
        version.status = patch.status
        if patch.status == "active" and version.published_at is None:
            version.published_at = now
        version.updated_at = bump(version.updated_at, now)
        target = _target("syllabus_version", version_id)
        async with ops.audited(session, actor, "tax.syllabus_version.update", target, now=now) as a:
            a.before, a.after = {"status": before}, {"status": patch.status}
        await session.flush()
        return SyllabusVersionDTO.model_validate(version).model_dump(mode="json")


async def put_exam_date(
    session: AsyncSession, actor: Actor, track_id: uuid.UUID, year: int, body: ExamDateIn,
    now: datetime,
) -> dict[str, Any]:  # fmt: skip
    async with session.begin():
        await _track(session, track_id)
        old = await tracks.exam_date(session, track_id, year)
        before = None if old is None else ExamDateDTO.model_validate(old).model_dump(mode="json")
        url = None if body.source_url is None else str(body.source_url)
        row = await tracks.upsert_exam_date(
            session, row_id=uuid7(), track_id=track_id, year=year, starts_on=body.starts_on,
            is_confirmed=body.is_confirmed, source_url=url, now=now,
        )  # fmt: skip
        after = ExamDateDTO.model_validate(row).model_dump(mode="json")
        target = _target("track_exam_date", f"{track_id}:{year}")
        async with ops.audited(session, actor, "tax.exam_date.update", target, now=now) as a:
            a.before, a.after = before, after
        return after
