"""Start a practice session (07 §B.4, §C.5, §D.1) in one transaction.

The enrolment must be the actor's (404 otherwise) and active (409). A replay of the same
``client_session_id`` returns the stored session, including when two requests race: the loser
of the unique insert reads the winner's row. Quotas are counted per answer, not at start.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules import auth
from app.modules.prac.internal.models import PracticeSession
from app.modules.prac.internal.repositories import sessions as repo
from app.modules.prac.internal.schemas.sessions import StartSessionIn
from app.modules.prac.internal.services import candidates, compose_lesson, compose_other
from app.modules.prac.internal.services.candidates import Ctx
from app.modules.prac.internal.services.composed import Composed
from app.modules.prac.internal.services.session_view import view


async def _enrolment(
    session: AsyncSession, actor: Actor, body: StartSessionIn
) -> auth.EnrolmentDTO:
    enrolment = await auth.get_enrolment(session, body.enrolment_id)
    if enrolment is None or enrolment.user_id != actor.user_id:
        raise NotFoundError("Enrolment not found", code="enrolment_not_found")
    if enrolment.status != "active":
        raise ConflictError("The enrolment is not active", code="enrolment_inactive")
    return enrolment


def _given[T](value: T | None) -> T:
    """The kind's input, which the request schema has already required."""
    if value is None:
        raise ValidationAppError("A required input for this kind is missing", code="invalid")
    return value


async def _compose(session: AsyncSession, ctx: Ctx, body: StartSessionIn) -> Composed:
    node = await candidates.require_node(session, ctx, body.node_id) if body.node_id else None
    match body.kind:
        case "lesson":
            return await compose_lesson.lesson(session, ctx, _given(node))
        case "custom":
            return await compose_other.custom(session, ctx, _given(body.filters))
        case "chapter":
            return await compose_other.chapter(session, ctx, _given(node), body.count)
        case "weak_topic":
            weak = _given(node)
            return await compose_other.chapter(session, ctx, weak, body.count,
                                               {"weak_node_id": str(weak.id)})  # fmt: skip
        case "textbook":
            return await compose_other.textbook(session, ctx, _given(node))
        case "past_paper":
            return await compose_other.past_paper(session, ctx, _given(body.paper_id))
        case "mistakes":
            return await compose_other.mistakes(session, ctx, node, body.count)
        case "similar":
            return await compose_other.similar(session, ctx, _given(body.question_ids))


async def start(
    session: AsyncSession, actor: Actor, body: StartSessionIn, now: datetime, *, lite: bool
) -> dict[str, Any]:
    async with session.begin():
        found = await repo.by_client(session, actor.user_id, body.client_session_id)
        if found is not None:
            return await view(session, found, lite=lite)
        enrolment = await _enrolment(session, actor, body)
        ctx = Ctx(actor.user_id, enrolment, now, str(body.client_session_id))
        composed = await _compose(session, ctx, body)
        row = PracticeSession(
            id=uuid7(), user_id=actor.user_id, track_enrolment_id=enrolment.id,
            client_session_id=body.client_session_id, mode=body.mode or composed.mode,
            kind=body.kind, filters=composed.filters, node_id=composed.node_id,
            paper_id=composed.paper_id, time_limit_s=composed.time_limit_s,
            negative_marking=composed.negative_marking, status="open",
            item_count=len(composed.items), started_at=now, created_at=now,
        )  # fmt: skip
        if not await repo.insert_new(session, row, composed.items):
            winner = _given(await repo.by_client(session, actor.user_id, body.client_session_id))
            return await view(session, winner, lite=lite)
        return await view(session, row, lite=lite)
