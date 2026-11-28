"""Bulk edit, tag, move and retire (06 §D.2 ``POST /v1/admin/questions:bulk``, CMS-05).

Each question runs in its own savepoint inside one transaction: a failure (scope, state,
validation) rolls back that question only and is reported in its result. One summary audit row
covers the call; node-map changes and retires also write their own audit rows.

- ``add_tags``, ``remove_tags``, ``set_difficulty``: on the draft (``qb.edit_metadata``), a new
  one copied forward when there is none. Needs ``content.author`` over the question.
- ``map_nodes``, ``unmap_nodes``: the question-level node map (``qb.set_node_map``), needs
  ``content.author`` over the question and over the new primary node. Removing the primary
  needs ``params.primary_node_id`` among the nodes left.
- ``retire``: the published version, as ``:retire`` does (``content.publish``).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ConflictError, ValidationAppError
from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules import nfr, ops, qb
from app.modules.cms.internal.repositories import workflow
from app.modules.cms.internal.schemas.search import BulkIn, BulkParams
from app.modules.cms.internal.services import publish, scope
from app.modules.cms.internal.services.drafts import question

AUTHOR = "content.author"


def _nodes(summary: qb.QuestionSummary, action: str, p: BulkParams) -> tuple[list[uuid.UUID],
                                                                            uuid.UUID]:  # fmt: skip
    current = list(summary.node_ids)
    if action == "map_nodes":
        return list(dict.fromkeys([*current, *p.node_ids])), p.primary_node_id or \
            summary.primary_node_id  # fmt: skip
    left = [n for n in current if n not in set(p.node_ids)]
    primary = p.primary_node_id or summary.primary_node_id
    if not left or primary not in left:
        raise ValidationAppError("Unmapping would leave no primary node",
                                 code="primary_node_required")  # fmt: skip
    return left, primary


async def _move(
    session: AsyncSession, actor: Actor, summary: qb.QuestionSummary, body: BulkIn, now: datetime
) -> None:
    nodes, primary = _nodes(summary, body.action, body.params)
    await scope.require(session, actor, AUTHOR, primary)
    old = await qb.set_node_map(session, summary.id, nodes, primary, now=now)
    target = ops.AuditTarget(type="question", id=str(summary.id))
    async with ops.audited(session, actor, "cms.question.nodes_update", target, now=now) as audit:
        audit.before = {"node_ids": [str(n) for n in old[0]], "primary_node_id": str(old[1])}
        audit.after = {"node_ids": [str(n) for n in nodes], "primary_node_id": str(primary)}


async def _apply(
    session: AsyncSession, actor: Actor, question_id: uuid.UUID, body: BulkIn, now: datetime
) -> None:
    summary = await question(session, question_id)
    if body.action in ("map_nodes", "unmap_nodes"):
        await scope.require(session, actor, AUTHOR, summary.primary_node_id)
        await _move(session, actor, summary, body, now)
        return
    if body.action == "retire":
        live = next((v.id for v in summary.versions if v.status == "published"), None)
        if live is None:
            raise ConflictError("The question has no published version", code="not_published")
        await publish.retire_in(session, actor, live, body.params.reason or "", now)
        return
    await scope.require(session, actor, AUTHOR, summary.primary_node_id)
    p = body.params
    made = await qb.edit_metadata(
        session, question_id, actor.user_id,
        add_tags=p.tags if body.action == "add_tags" else (),
        remove_tags=p.tags if body.action == "remove_tags" else (),
        difficulty=p.difficulty, set_difficulty=body.action == "set_difficulty",
    )  # fmt: skip
    if made["created"]:
        await workflow.add_event(session, question_id, made["question_version_id"],
                                 (None, "draft"), actor.user_id, now=now)  # fmt: skip


async def run(
    session: AsyncSession, actor: Actor, body: BulkIn, now: datetime, idem: nfr.Idem
) -> Any:
    results: list[dict[str, Any]] = []
    async with session.begin():
        for question_id in dict.fromkeys(body.question_ids):
            try:
                async with session.begin_nested():
                    await _apply(session, actor, question_id, body, now)
            except AppError as exc:
                results.append({"question_id": str(question_id), "ok": False,
                                "error": {"code": exc.code, "message": exc.message}})  # fmt: skip
                continue
            results.append({"question_id": str(question_id), "ok": True})
        ok = sum(r["ok"] for r in results)
        target = ops.AuditTarget(type="question_bulk", id=str(uuid7()))
        async with ops.audited(session, actor, "cms.question.bulk", target, now=now) as audit:
            audit.after = {"action": body.action, "params": body.params.model_dump(mode="json",
                           exclude_defaults=True), "ok": ok, "failed": len(results) - ok,
                           "question_ids": [r["question_id"] for r in results]}  # fmt: skip
        return await idem.record(200, {"results": results}, None)
