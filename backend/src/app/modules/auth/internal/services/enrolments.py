"""Track enrolments (AUTH-05, 06 §D.1): several per account, one active per track and year.

Enrolling pins the track's *active* syllabus version for the exam year (read through TAX). A
track whose first level is ``group`` (SSC, HSC) needs a group that is an active top-level node of
that version; other tracks take none. Changing the group or language keeps the same enrolment,
since attempts store their own context. The user row is locked, so two concurrent enrolments of
one account serialise and the second gets ``409 already_enrolled``.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.security.actor import Actor
from app.modules import nfr, tax
from app.modules.auth.contracts.dto import EnrolmentDTO
from app.modules.auth.contracts.events import ENROLMENT_CREATED, EnrolmentCreated
from app.modules.auth.internal.models import TrackEnrolment
from app.modules.auth.internal.repositories import enrolments as repo
from app.modules.auth.internal.schemas.enrolments import (
    EnrolmentIn,
    EnrolmentOut,
    EnrolmentPatch,
    EnrolmentsOut,
    TrackRef,
    VersionRef,
)
from app.modules.auth.internal.services import summary

GROUP_LEVEL = "group"


def _invalid(field: str, message: str, code: str) -> ValidationAppError:
    return ValidationAppError(message, code=code, details={"field": field})


async def _out(session: AsyncSession, row: TrackEnrolment) -> EnrolmentOut:
    track = await tax.get_track(session, row.track_id)
    version = await tax.get_syllabus_version(session, row.syllabus_version_id)
    if track is None or version is None:  # pragma: no cover - FKs with ON DELETE RESTRICT
        raise NotFoundError("Track not found")
    return EnrolmentOut(
        id=row.id,
        track=TrackRef.model_validate(track, from_attributes=True),
        syllabus_version=VersionRef.model_validate(version, from_attributes=True),
        exam_year=row.exam_year,
        group_code=row.group_code,
        version_lang=row.version_lang,
        status=row.status,
        enrolled_at=row.enrolled_at,
    )


async def _check_group(
    session: AsyncSession, track_id: uuid.UUID, version_id: uuid.UUID, group: str | None
) -> None:
    levels = await tax.get_levels(session, track_id)
    if levels.get(1) != GROUP_LEVEL:
        if group is not None:
            raise _invalid("group_code", "This track has no groups", "group_not_applicable")
        return
    if group is None:
        raise _invalid("group_code", "Choose a group for this track", "group_required")
    if group not in await tax.get_top_level_keys(session, version_id):
        raise _invalid("group_code", "This syllabus has no such group", "unknown_group")


async def list_enrolments(session: AsyncSession, actor: Actor) -> EnrolmentsOut:
    rows = await repo.for_user(session, actor.user_id)
    out = EnrolmentsOut(items=[await _out(session, row) for row in rows])
    await session.commit()  # end the read-only transaction
    return out


async def enrol(
    session: AsyncSession, actor: Actor, body: EnrolmentIn, now: datetime, idem: nfr.Idem
) -> object:
    async with session.begin():
        user = await summary.signed_in_user(session, actor, lock=True)
        track = await tax.get_track(session, body.track_id)
        if track is None or not track.is_active:
            raise NotFoundError("Track not found", details={"field": "track_id"})
        version = await tax.get_version_for_year(session, track.id, body.exam_year)
        if version is None or version.status != "active":
            raise _invalid(
                "exam_year", "No syllabus is published for this exam year yet",
                "no_syllabus_version",
            )  # fmt: skip
        await _check_group(session, track.id, version.id, body.group_code)
        if await repo.has_active(session, user.id, track.id, body.exam_year):
            raise ConflictError("Already enrolled in this track and year", code="already_enrolled")
        row = TrackEnrolment(
            user_id=user.id, track_id=track.id, syllabus_version_id=version.id,
            exam_year=body.exam_year, group_code=body.group_code, version_lang=body.version_lang,
            status="active", enrolled_at=now, updated_at=now,
        )  # fmt: skip
        repo.add(session, row)
        await session.flush()
        payload = EnrolmentCreated(
            track_id=track.id, syllabus_version_id=version.id, exam_year=body.exam_year,
            group_code=body.group_code, version_lang=body.version_lang,
        )  # fmt: skip
        event = nfr.make_event(
            ENROLMENT_CREATED, aggregate_type="track_enrolment", aggregate_id=row.id,
            payload=payload.model_dump(mode="json"), now=now, user_id=user.id,
            track_enrolment_id=row.id,
        )  # fmt: skip
        await nfr.publish(session, event)
        return await idem.record(201, await _out(session, row), row.id)


async def update(
    session: AsyncSession,
    actor: Actor,
    enrolment_id: uuid.UUID,
    patch: EnrolmentPatch,
    now: datetime,
) -> EnrolmentOut:
    sent = patch.model_fields_set
    async with session.begin():
        await summary.signed_in_user(session, actor)
        row = await repo.lock_owned(session, actor.user_id, enrolment_id)
        if row is None:
            raise NotFoundError("Enrolment not found")
        if row.status != "active":
            raise _invalid("status", "This enrolment is closed", "enrolment_closed")
        if "group_code" in sent:
            await _check_group(session, row.track_id, row.syllabus_version_id, patch.group_code)
            row.group_code = patch.group_code
        if "version_lang" in sent:
            if patch.version_lang is None:
                raise _invalid("version_lang", "Choose bn or en", "validation_error")
            row.version_lang = patch.version_lang
        if patch.status == "closed":
            row.status, row.closed_at = "closed", now
        row.updated_at = now
        await session.flush()
        return await _out(session, row)


async def get_active_enrolments(
    session: AsyncSession, user_id: uuid.UUID
) -> Sequence[EnrolmentDTO]:
    """Public API (06 §C.1 step 2): the user's active enrolments, oldest first."""
    return [
        EnrolmentDTO.model_validate(row) for row in await repo.active_for_user(session, user_id)
    ]


async def get_enrolment(session: AsyncSession, enrolment_id: uuid.UUID) -> EnrolmentDTO | None:
    """Public API: one enrolment in any status (callers check the owner and ``status``)."""
    row = await session.get(TrackEnrolment, enrolment_id)
    return None if row is None else EnrolmentDTO.model_validate(row)
