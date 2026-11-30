"""Leaderboard reads for GAM (07 §C.3 ``auth.get_board_profiles``; NFR-07, C13).

A board shows only the first name and the profile's institution (self-reported at P0). A user
with no privacy row is visible (the B1 default). Nothing here returns a phone, a full name or a
photo.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.contracts.dto import BoardProfile, EnrolmentDTO
from app.modules.auth.internal.models import (
    Institution,
    PrivacySetting,
    Profile,
    TrackEnrolment,
    User,
)


async def get_board_profiles(
    session: AsyncSession, user_ids: Collection[uuid.UUID], *, lang: str = "bn"
) -> dict[uuid.UUID, BoardProfile]:
    """Users with no row are left out; ``institution_name`` follows ``lang``."""
    if not user_ids:
        return {}
    name = Institution.name_en if lang == "en" else Institution.name_bn
    stmt = (
        select(User.id, User.first_name, name, Profile.district_id, Profile.institution_id,
               PrivacySetting.leaderboard_visible)
        .outerjoin(Profile, Profile.user_id == User.id)
        .outerjoin(Institution, Institution.id == Profile.institution_id)
        .outerjoin(PrivacySetting, PrivacySetting.user_id == User.id)
        .where(User.id.in_(set(user_ids)))
    )  # fmt: skip
    return {
        uid: BoardProfile(user_id=uid, first_name=first, institution_name=inst,
                          district_id=district, institution_id=inst_id, visible=visible is not False)
        for uid, first, inst, district, inst_id, visible in await session.execute(stmt)
    }  # fmt: skip


async def get_board_opt_outs(session: AsyncSession) -> set[uuid.UUID]:
    """Every user who chose (or whose guardian chose) to leave the boards: the filter set the
    partial index ``ix_privacy_settings_hidden`` serves."""
    stmt = select(PrivacySetting.user_id).where(PrivacySetting.leaderboard_visible.is_(False))
    return set((await session.scalars(stmt)).all())


async def get_enrolments(
    session: AsyncSession, enrolment_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, EnrolmentDTO]:
    """Batch form of ``get_enrolment`` (any status)."""
    if not enrolment_ids:
        return {}
    rows = await session.scalars(
        select(TrackEnrolment).where(TrackEnrolment.id.in_(set(enrolment_ids)))
    )
    return {r.id: EnrolmentDTO.model_validate(r) for r in rows}
