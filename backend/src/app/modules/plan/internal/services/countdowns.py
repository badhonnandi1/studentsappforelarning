"""Exam countdowns (PLAN-01, 07 §D.5): one per active enrolment, from ``tax.get_exam_date``.

``days_left`` counts Dhaka days to the first exam day and never goes below 0. A track with no
date for that year yet has ``starts_on``/``days_left`` null and ``is_confirmed`` false.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import tax
from app.modules.plan.internal.services import sources
from app.shared.dhaka_date import dhaka_date


async def countdowns(
    session: AsyncSession, user_id: uuid.UUID, lang: str, now: datetime
) -> dict[str, Any]:
    today = dhaka_date(now)
    items: list[dict[str, Any]] = []
    async with session.begin():
        for enrolment in await sources.enrolments()(session, user_id):
            track = await tax.get_track(session, enrolment.track_id)
            exam = await tax.get_exam_date(session, enrolment.track_id, enrolment.exam_year)
            name = None if track is None else (track.name_en if lang == "en" else track.name_bn)
            items.append({
                "enrolment_id": enrolment.id, "exam_year": enrolment.exam_year,
                "track": {"id": enrolment.track_id, "code": track.code if track else None,
                          "name": name},
                "starts_on": exam.starts_on if exam else None,
                "days_left": max(0, (exam.starts_on - today).days) if exam else None,
                "is_confirmed": exam.is_confirmed if exam else False,
            })  # fmt: skip
    return {"items": items}
