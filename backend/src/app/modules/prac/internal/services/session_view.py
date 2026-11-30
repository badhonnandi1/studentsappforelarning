"""A session as the owner sees it, and abandoning one (07 §D.1).

Another user's session is "not found", never "forbidden", so ids do not leak. The answers so
far are listed so a client can resume; a Test session hides their scores until it completes.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.core.security.actor import Actor
from app.modules import auth, qb
from app.modules.prac.internal.models import PracticeSession
from app.modules.prac.internal.repositories import attempts, personal
from app.modules.prac.internal.repositories import sessions as repo
from app.modules.prac.internal.services import payload


async def _lang(session: AsyncSession, row: PracticeSession) -> str:
    enrolment = await auth.get_enrolment(session, row.track_enrolment_id)
    return enrolment.version_lang if enrolment is not None else "bn"


async def _concept_card(session: AsyncSession, row: PracticeSession, lang: str) -> Any:
    if row.kind != "lesson" or row.node_id is None:
        return None
    note = await qb.concept_note_for(session, row.node_id)
    if note is None:
        return None
    return {"note_id": note.id, "title": (note.title_en if lang == "en" else None) or note.title_bn}


async def _answers(session: AsyncSession, row: PracticeSession) -> list[dict[str, Any]]:
    scored = row.mode == "learn" or row.status == "completed"
    return [
        {"answer_id": a.id, "question_version_id": a.question_version_id,
         **({"is_correct": a.is_correct, "marks_awarded": str(a.marks_awarded)} if scored else {})}
        for a in await attempts.in_session(session, row.user_id, row.id)
    ]  # fmt: skip


async def view(session: AsyncSession, row: PracticeSession, *, lite: bool) -> dict[str, Any]:
    lang = await _lang(session, row)
    items = await payload.build(session, await repo.items_of(session, row.id), lang=lang, lite=lite)
    notes = await personal.notes_of(session, row.user_id, {i["question_id"] for i in items})
    items = [{**i, "note": notes.get(i["question_id"])} for i in items]
    return {
        "session_id": row.id, "mode": row.mode, "kind": row.kind, "status": row.status,
        "items": items, "time_limit_s": row.time_limit_s,
        "negative_marking": row.negative_marking,
        "concept_card": await _concept_card(session, row, lang), "started_at": row.started_at,
        "answers": await _answers(session, row),
    }  # fmt: skip


async def owned(
    session: AsyncSession, actor: Actor, session_id: uuid.UUID, *, lock: bool = False
) -> PracticeSession:
    row = await repo.get(session, session_id, lock=lock)
    if row is None or row.user_id != actor.user_id:
        raise NotFoundError("Session not found", code="session_not_found")
    return row


async def get(
    session: AsyncSession, actor: Actor, session_id: uuid.UUID, *, lite: bool
) -> dict[str, Any]:
    async with session.begin():
        return await view(session, await owned(session, actor, session_id), lite=lite)


async def abandon(
    session: AsyncSession, actor: Actor, session_id: uuid.UUID, now: datetime
) -> None:
    """Idempotent for an abandoned session; a completed one cannot be abandoned (409)."""
    del now
    async with session.begin():
        row = await owned(session, actor, session_id, lock=True)
        if row.status == "completed":
            raise ConflictError("The session is already completed", code="session_completed")
        row.status = "abandoned"
        await session.flush()
