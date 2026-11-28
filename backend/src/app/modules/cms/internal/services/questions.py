"""The CMS question routes' services: create, read, new version and preview (06 §D.2).

**Blind read.** A verifier who may still enter the key (an open ``verify``/``tiebreak``
assignment that is theirs, or a pooled one their grant covers, and no entry of theirs on the
version yet) gets the version without ``answer_key``, and without the explanation, which
usually states the answer. CQ, short and essay have no auto key: the verifier must see the
model answers and rubric to confirm them, so nothing is hidden for those types.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import ValidationError
from pydantic_core import to_jsonable_python
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, ValidationAppError
from app.core.security.actor import Actor
from app.modules import nfr, ops, qb
from app.modules.cms.internal.repositories import assignments as assignments_repo
from app.modules.cms.internal.repositories import drafts as drafts_repo
from app.modules.cms.internal.repositories import workflow
from app.modules.cms.internal.schemas.workflow import PreviewIn
from app.modules.cms.internal.services import media, scope, transitions
from app.modules.cms.internal.services.drafts import question, working_version

EVENT_FIELDS = ("question_version_id", "from_status", "to_status", "actor_id", "note",
                "created_at")  # fmt: skip


def parse_version(payload: dict[str, Any]) -> qb.VersionIn:
    try:
        return qb.VersionIn.model_validate(payload)
    except ValidationError as exc:
        fields = [{"loc": ["body", "payload", *e["loc"]], "msg": e["msg"]} for e in exc.errors()]
        raise ValidationAppError("The version is not valid", details={"fields": fields}) from exc


async def _audit(
    session: AsyncSession, actor: Actor, action: str, target: tuple[str, uuid.UUID],
    now: datetime, after: dict[str, Any],
) -> None:  # fmt: skip
    async with ops.audited(session, actor, action, ops.AuditTarget(type=target[0],
                           id=str(target[1])), now=now) as audit:  # fmt: skip
        audit.after = after


async def create(
    session: AsyncSession, actor: Actor, body: qb.QuestionIn, now: datetime, idem: nfr.Idem
) -> Any:
    async with session.begin():
        await transitions.check(session, actor, None, "draft", body.primary_node_id)
        made = await qb.create_question(session, actor.user_id, body)
        await workflow.add_event(session, made.question_id, made.question_version_id,
                                 (None, "draft"), actor.user_id, now=now)  # fmt: skip
        out = {"question_id": str(made.question_id),
               "question_version_id": str(made.question_version_id), "status": "draft"}  # fmt: skip
        await _audit(session, actor, "cms.question.create", ("question", made.question_id), now,
                     {**out, "type": body.type})  # fmt: skip
        return await idem.record(201, out, made.question_id)


async def new_version(
    session: AsyncSession, actor: Actor, question_id: uuid.UUID,
    payload: dict[str, Any] | None, now: datetime, idem: nfr.Idem,
) -> Any:  # fmt: skip
    async with session.begin():
        summary = await question(session, question_id)
        await transitions.check(session, actor, None, "draft", summary.primary_node_id)
        draft = None if payload is not None else await drafts_repo.get(
            session, question_id, actor.user_id)  # fmt: skip
        source = payload if payload is not None else (None if draft is None else draft.payload)
        body = None if source is None else parse_version(source)
        made = await qb.new_version(session, question_id, actor.user_id, body)
        if draft is not None:
            await drafts_repo.remove(session, question_id, actor.user_id)
        await workflow.add_event(session, question_id, made.question_version_id, (None, "draft"),
                                 actor.user_id, now=now)  # fmt: skip
        out = {"question_version_id": str(made.question_version_id),
               "version_no": made.version_no}  # fmt: skip
        await _audit(session, actor, "cms.question.version_create", ("question", question_id),
                     now, out)  # fmt: skip
        return await idem.record(201, out, made.question_version_id)


async def blind(
    session: AsyncSession, actor: Actor, summary: qb.QuestionSummary, version_id: uuid.UUID
) -> bool:
    if summary.type in qb.WRITTEN_TYPES:
        return False
    if any(v.verifier_id == actor.user_id for v in await workflow.verifications_of(
            session, version_id)):  # fmt: skip
        return False
    rows = await assignments_repo.open_for(session, summary.id, ("verify", "tiebreak"))
    if any(a.assignee_id == actor.user_id for a in rows):
        return True
    return any(a.assignee_id is None for a in rows) and await scope.holds(
        session, actor, "content.verify", summary.primary_node_id)  # fmt: skip


def _hide(version: dict[str, Any]) -> dict[str, Any]:
    content = [{**c, "explanation": None, "rendered_explanation": None}
               for c in version["content"]]  # fmt: skip
    return {**version, "answer_key": None, "content": content}


async def detail(session: AsyncSession, actor: Actor, question_id: uuid.UUID) -> dict[str, Any]:
    async with session.begin():
        summary = await question(session, question_id)
        await scope.require(session, actor, "content.read", summary.primary_node_id)
        working = working_version(summary)
        current = None
        if working is not None:
            hidden = await blind(session, actor, summary, working)
            dto = (await qb.get_versions(session, [working], include_key=True))[0]
            current = dto.model_dump(mode="json")
            current = _hide(current) if hidden else current
        events = [{f: getattr(e, f) for f in EVENT_FIELDS}
                  for e in await workflow.events_of(session, question_id)]  # fmt: skip
        draft = await drafts_repo.get(session, question_id, actor.user_id)
        out = {
            "question": summary.model_dump(exclude={"versions"}),
            "versions": [v.model_dump() for v in summary.versions],
            "current": current, "workflow": events,
            "media": await media.listing(session, question_id),
            "draft": None if draft is None else {"payload": draft.payload,
                                                 "updated_at": draft.updated_at},
        }  # fmt: skip
        return dict(to_jsonable_python(out))


async def preview(
    session: AsyncSession, actor: Actor, question_id: uuid.UUID, body: PreviewIn
) -> dict[str, Any]:
    if (body.payload is None) == (body.question_version_id is None):
        raise ValidationAppError("Send a payload or a question_version_id", details={
            "fields": [{"loc": ["body"], "msg": "exactly one of payload, question_version_id"}]})  # fmt: skip
    async with session.begin():
        summary = await question(session, question_id)
        await scope.require(session, actor, "content.read", summary.primary_node_id)
        if body.payload is not None:
            return await qb.preview(session, body.lang, payload=parse_version(body.payload))
        version_id = body.question_version_id
        if version_id is None or version_id not in {v.id for v in summary.versions}:
            raise NotFoundError("Question version not found")
        out = await qb.preview(session, body.lang, version_id=version_id)
        if await blind(session, actor, summary, version_id):
            out["html"]["explanation"] = None
        return out
