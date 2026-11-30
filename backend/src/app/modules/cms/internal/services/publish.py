"""Submit for review, publish and retire (06 §B.4, §D.2). Each is one audited transaction under
``FOR UPDATE`` on the question and version rows; ``qb.set_status`` applies the move.

- **Submit:** ``draft → in_review`` with ``content.author`` over the node. Unknown rights are
  422 ``rights_unknown``; the stricter submit validation runs; a ``verify`` assignment opens.
- **Publish:** ``verified → published`` with ``content.publish``. Not the author's own version
  (403 ``own_version``); unknown rights 422 (the database CHECK backs it); ``supersedes_id``
  must be the question's published version now (409 ``supersede_mismatch``, R8).
- **Retire:** ``published → retired`` with ``content.publish`` and a reason.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.core.security.actor import Actor
from app.modules import nfr, ops, qb
from app.modules.cms.internal.repositories import workflow
from app.modules.cms.internal.schemas.workflow import SubmitIn
from app.modules.cms.internal.services import assign, transitions


async def _locked(session: AsyncSession, version_id: uuid.UUID) -> qb.VersionState:
    state = await qb.version_state(session, version_id, lock=True)
    if state is None:
        raise NotFoundError("Question version not found")
    return state


def _rights(state: qb.VersionState) -> None:
    if state.source_rights == "unknown":
        raise ValidationAppError("Set the source rights before this step", code="rights_unknown")


async def _audit(
    session: AsyncSession, actor: Actor, action: str, version_id: uuid.UUID, now: datetime,
    before: dict[str, Any], after: dict[str, Any],
) -> None:  # fmt: skip
    async with ops.audited(session, actor, action,
                           ops.AuditTarget(type="question_version", id=str(version_id)),
                           now=now) as audit:  # fmt: skip
        audit.before, audit.after = before, after


async def submit(
    session: AsyncSession, actor: Actor, question_id: uuid.UUID, body: SubmitIn,
    now: datetime, idem: nfr.Idem,
) -> Any:  # fmt: skip
    async with session.begin():
        state = await _locked(session, body.question_version_id)
        if state.question_id != question_id:
            raise NotFoundError("Question version not found")
        await transitions.check(session, actor, state.status, "in_review", state.primary_node_id)
        _rights(state)
        await qb.check_submittable(session, state.id, state.primary_node_id)
        await qb.set_status(session, state.id, "in_review", now=now)
        await workflow.add_event(session, question_id, state.id, ("draft", "in_review"),
                                 actor.user_id, now=now, note=body.note)  # fmt: skip
        row = await assign.create(session, question_id=question_id, kind="verify",
                                  node_id=state.primary_node_id, now=now,
                                  exclude={state.authored_by}, tenant_id=state.tenant_id)  # fmt: skip
        out = {"status": "in_review", "assignment_id": str(row.id)}
        await _audit(session, actor, "cms.question.submit", state.id, now,
                     {"status": "draft"}, out)  # fmt: skip
        return await idem.record(200, out, None)


async def publish(
    session: AsyncSession, actor: Actor, version_id: uuid.UUID, now: datetime, idem: nfr.Idem
) -> Any:
    async with session.begin():
        state = await _locked(session, version_id)
        await transitions.check(session, actor, state.status, "published", state.primary_node_id)
        if actor.user_id == state.authored_by:
            raise ForbiddenError("You cannot publish your own version", code="own_version")
        _rights(state)
        if state.supersedes_id != state.published_id:
            raise ConflictError(
                "Another version was published since this one was written",
                code="supersede_mismatch",
                details={"supersedes_id": state.supersedes_id, "published_id": state.published_id},
            )
        await qb.set_status(session, version_id, "published", now=now)
        await workflow.add_event(session, state.question_id, version_id,
                                 ("verified", "published"), actor.user_id, now=now)  # fmt: skip
        out = {"status": "published", "selectable": False}
        await _audit(session, actor, "cms.question.publish", version_id, now,
                     {"status": "verified", "replaces": str(state.published_id or "") or None}, out)  # fmt: skip
        return await idem.record(200, out, None)


async def retire_in(
    session: AsyncSession, actor: Actor, version_id: uuid.UUID, reason: str, now: datetime
) -> dict[str, str]:
    """Retire a published version in the caller's transaction (the route and bulk retire)."""
    state = await _locked(session, version_id)
    await transitions.check(session, actor, state.status, "retired", state.primary_node_id)
    await qb.set_status(session, version_id, "retired", now=now)
    await workflow.add_event(session, state.question_id, version_id, ("published", "retired"),
                             actor.user_id, now=now, note=reason)  # fmt: skip
    out = {"status": "retired"}
    await _audit(session, actor, "cms.question.retire", version_id, now,
                 {"status": "published"}, {**out, "reason": reason})  # fmt: skip
    return out


async def retire(
    session: AsyncSession, actor: Actor, version_id: uuid.UUID, reason: str, now: datetime,
    idem: nfr.Idem,
) -> Any:  # fmt: skip
    async with session.begin():
        out = await retire_in(session, actor, version_id, reason, now)
        return await idem.record(200, out, None)
