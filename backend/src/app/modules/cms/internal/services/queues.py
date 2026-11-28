"""Assignment queues (06 §D.2 ``/v1/admin/assignments``, CMS-03).

- **My queue:** the caller's assignments, soonest due first, with the open version and subject.
- **Assign (lead):** ``content.lead`` over each question. The assignee must hold the kind's
  permission over the question's node and must not be the version's author (or, for verify and
  tie-break, someone who already entered a key); otherwise 422. ``verify`` and ``tiebreak``
  need a version in review. An open assignment of the same kind is cancelled and replaced.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic_core import to_jsonable_python
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationAppError
from app.core.pagination import time_id_after, time_id_cursor
from app.core.security.actor import Actor
from app.modules import auth, nfr, ops, qb, tax
from app.modules.cms.internal.repositories import assignments as repo
from app.modules.cms.internal.repositories import workflow
from app.modules.cms.internal.schemas.workflow import AssignIn
from app.modules.cms.internal.services import assign, scope
from app.modules.cms.internal.services.drafts import working_version


async def my_queue(
    session: AsyncSession, actor: Actor, *, kind: str | None, status: str, cursor: str | None,
    limit: int,
) -> dict[str, Any]:  # fmt: skip
    after = time_id_after(cursor)
    async with session.begin():
        rows = await repo.queue(session, actor.user_id, kind=kind, status=status, after=after,
                                limit=limit + 1)  # fmt: skip
        more, rows = len(rows) > limit, rows[:limit]
        versions = await qb.open_version_ids(session, [r.question_id for r in rows
                                                       if r.question_id is not None])  # fmt: skip
        nodes = {n.id: n for n in await tax.get_nodes(session, [r.subject_node_id for r in rows])}
    items = [
        {"id": r.id, "kind": r.kind, "status": r.status, "question_id": r.question_id,
         "version_id": None if r.question_id is None else versions.get(r.question_id),
         "subject": {"id": r.subject_node_id, "name_bn": nodes[r.subject_node_id].name_bn,
                     "name_en": nodes[r.subject_node_id].name_en},
         "due_at": r.due_at, "assigned_at": r.assigned_at}
        for r in rows
    ]  # fmt: skip
    last = rows[-1] if more else None
    page = {"items": items, "next_cursor": last and time_id_cursor(last.due_at, last.id)}
    return dict(to_jsonable_python(page))


def _reject(n: int, msg: str) -> ValidationAppError:
    return ValidationAppError(msg, details={"fields": [{"loc": ["body", "question_ids", n],
                                                        "msg": msg}]})  # fmt: skip


async def _check(
    session: AsyncSession, actor: Actor, body: AssignIn, n: int, question_id: uuid.UUID,
    scopes: list[tuple[str, uuid.UUID | None]],
) -> uuid.UUID:  # fmt: skip
    """The question's primary node, once the assignment is allowed."""
    summary = await qb.question_summary(session, question_id)
    if summary is None:
        raise _reject(n, "Unknown question")
    node = summary.primary_node_id
    await scope.require(session, actor, "content.lead", node)
    version = next((v for v in summary.versions if v.id == working_version(summary)), None)
    if version is not None and version.authored_by == body.assignee_id:
        raise _reject(n, "The assignee wrote this version")
    if body.kind != "review":
        if version is None or version.status != "in_review":
            raise _reject(n, "The question has no version in review")
        if any(v.verifier_id == body.assignee_id
               for v in await workflow.verifications_of(session, version.id)):  # fmt: skip
            raise _reject(n, "The assignee already entered a key for this version")
    if not [1 for s in scopes if await scope.covers(session, *s, node)]:
        raise _reject(n, "The assignee's grant does not cover this question")
    return node


async def assign_many(
    session: AsyncSession, actor: Actor, body: AssignIn, now: datetime, idem: nfr.Idem
) -> Any:
    async with session.begin():
        grants = await auth.list_users_with_permission(session, assign.PERMISSION[body.kind])
        scopes = [(g.scope_type, g.scope_id) for g in grants if g.user_id == body.assignee_id]
        question_ids = list(dict.fromkeys(body.question_ids))
        for n, question_id in enumerate(question_ids):
            node = await _check(session, actor, body, n, question_id, scopes)
            old = await repo.open_for(session, question_id, [body.kind], lock=True)
            await repo.finish(session, [a.id for a in old], "cancelled", now=now)
            await session.flush()
            await assign.create(session, question_id=question_id, kind=body.kind, node_id=node,
                                now=now, assignee_id=body.assignee_id)  # fmt: skip
        out = {"created": len(question_ids)}
        async with ops.audited(session, actor, "cms.assignment.create",
                               ops.AuditTarget(type="user", id=str(body.assignee_id)),
                               now=now) as audit:  # fmt: skip
            audit.after = {**out, "kind": body.kind,
                           "question_ids": [str(q) for q in question_ids]}  # fmt: skip
        return await idem.record(201, out, None)
