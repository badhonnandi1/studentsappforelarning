"""``GET /v1/home`` (07 §D.1, PRAC-01): the path, the "tomorrow" card, open mistakes, the
countdown and the rewards card, read in one transaction.

- Without ``enrolment_id`` the learner's oldest active enrolment is used; another user's
  enrolment, or none at all, is 404 ``enrolment_not_found``.
- ``mistakes_open`` counts open entries in the enrolment's subjects.
- The countdown is the track's exam date for the enrolment's year (``days`` never below 0),
  ``null`` when TAX has no date; ``exam_name`` is the track's name. Banners come in B6.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.core.security.actor import Actor
from app.modules import auth, gam, tax
from app.modules.prac.internal.services import tomorrow
from app.shared.dhaka_date import dhaka_date


async def _enrolment(
    session: AsyncSession, actor: Actor, enrolment_id: uuid.UUID | None
) -> auth.EnrolmentDTO:
    if enrolment_id is None:
        active = await auth.get_active_enrolments(session, actor.user_id)
        found = active[0] if active else None
    else:
        found = await auth.get_enrolment(session, enrolment_id)
    if found is None or found.user_id != actor.user_id:
        raise NotFoundError("Enrolment not found", code="enrolment_not_found")
    return found


def _name(lang: str, bn: str, en: str | None) -> str:
    return en if lang == "en" and en else bn


async def _countdown(
    session: AsyncSession, enrolment: auth.EnrolmentDTO, track: tax.TrackDTO | None, now: datetime
) -> dict[str, Any] | None:
    exam = await tax.get_exam_date(session, enrolment.track_id, enrolment.exam_year)
    if exam is None or track is None:
        return None
    return {"exam_name": _name(enrolment.version_lang, track.name_bn, track.name_en),
            "days": max(0, (exam.starts_on - dhaka_date(now)).days)}  # fmt: skip


async def home(
    session: AsyncSession, actor: Actor, enrolment_id: uuid.UUID | None, now: datetime
) -> dict[str, Any]:
    async with session.begin():
        enrolment = await _enrolment(session, actor, enrolment_id)
        learner = await tomorrow.gather(session, actor.user_id, enrolment, now)
        track = await tax.get_track(session, enrolment.track_id)
        countdown = await _countdown(session, enrolment, track, now)
        rewards = gam.summary_small(await gam.get_summary(session, actor.user_id, now))
    lang, mine = enrolment.version_lang, {n.id for n in learner.nodes}
    return {
        "enrolment": {"enrolment_id": enrolment.id, "track_id": enrolment.track_id,
                      "track_name": _name(lang, track.name_bn, track.name_en) if track else None,
                      "exam_year": enrolment.exam_year},
        "path": [{"node_id": s.node.id, "name": _name(lang, s.node.name_bn, s.node.name_en),
                  "state": s.state, "progress_pct": s.progress_pct} for s in learner.path],
        "tomorrow": tomorrow.card(learner),
        "mistakes_open": sum(n for s, n in learner.open_by_subject.items() if s in mine),
        "countdown": countdown, "rewards": rewards, "banners": [],
    }  # fmt: skip
