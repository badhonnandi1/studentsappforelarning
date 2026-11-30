"""``version_state`` and ``set_status``: the QB half of the CMS workflow (06 §B.4).

CMS checks every transition (permission, author, rights, supersede); QB applies it in the
caller's transaction and emits what follows from it:

- ``in_review``: a render request, so reviewers see the drawn question.
- ``published``: the previous published version is retired, ``current_version_id`` moves, and
  the outbox gets ``question.published`` (plus ``question.corrected`` with ``key_changed`` when
  a published version was replaced) and a render request. The version is selectable only once
  the render and index jobs both finish.
- ``retired``: ``question.retired``; cached DTOs of the version are dropped.

Lock order is always the question row, then the version row, so the workflow cannot deadlock.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.modules import nfr
from app.modules.qb.contracts import events
from app.modules.qb.contracts.workflow import VersionState
from app.modules.qb.internal.models import Question, QuestionVersion
from app.modules.qb.internal.repositories import questions as repo
from app.modules.qb.internal.services.key_compare import keys_equal
from app.modules.qb.internal.services.media import check_media_refs
from app.modules.qb.internal.services.read import forget_versions
from app.modules.qb.internal.services.render_requests import request_render

STATUSES = ("draft", "in_review", "verified", "published", "retired")


async def version_state(
    session: AsyncSession, version_id: uuid.UUID, *, lock: bool = False
) -> VersionState | None:
    """With ``lock``, takes ``FOR UPDATE`` on the question and then the version."""
    version = await repo.get_version(session, version_id)
    if version is None:
        return None
    if lock:
        question = await repo.lock(session, version.question_id)
        version = await repo.lock_version(session, version_id)
    else:
        question = await repo.get(session, version.question_id)
    if question is None or version is None:  # pragma: no cover - FKs keep both
        return None
    published = await repo.version_in(session, question.id, ("published",))
    nodes = await repo.node_map(session, question.id)
    return VersionState(
        id=version.id, question_id=question.id, type=question.type,
        version_no=version.version_no, status=version.status, authored_by=version.authored_by,
        answer_key=version.answer_key, supersedes_id=version.supersedes_id,
        tenant_id=question.tenant_id, source_rights=question.source_rights,
        question_status=question.status, current_version_id=question.current_version_id,
        published_id=None if published is None else published.id,
        primary_node_id=next(n.node_id for n in nodes if n.is_primary),
        node_ids=tuple(n.node_id for n in nodes),
    )  # fmt: skip


async def _event(
    session: AsyncSession, kind: str, question: Question, payload: BaseModel, now: datetime
) -> None:
    await nfr.publish(session, nfr.make_event(
        kind, aggregate_type="question", aggregate_id=question.id,
        payload=payload.model_dump(mode="json"), now=now, tenant_id=question.tenant_id,
    ))  # fmt: skip


async def _publish(
    session: AsyncSession, question: Question, version: QuestionVersion, now: datetime
) -> None:
    await check_media_refs(session, question.id, version.id)
    old = await repo.version_in(session, question.id, ("published",))
    if old is not None:
        old.status, old.retired_at = "retired", now
        await session.flush()  # one published version per question (unique partial index)
    version.status, version.published_at = "published", now
    question.current_version_id, question.status = version.id, "published"
    await session.flush()
    nodes = [n.node_id for n in await repo.node_map(session, question.id)]
    await _event(session, events.PUBLISHED, question, events.QuestionPublished(
        question_id=question.id, question_version_id=version.id,
        supersedes_id=version.supersedes_id, node_ids=nodes, tenant_id=question.tenant_id,
    ), now)  # fmt: skip
    if old is not None:
        changed = not keys_equal(question.type, old.answer_key, version.answer_key)
        await _event(session, events.CORRECTED, question, events.QuestionCorrected(
            question_id=question.id, old_version_id=old.id, new_version_id=version.id,
            key_changed=changed,
        ), now)  # fmt: skip
        await forget_versions([old.id])
    await request_render(session, question.id, version.id, now=now, tenant_id=question.tenant_id)


async def set_status(
    session: AsyncSession, version_id: uuid.UUID, to: str, *, now: datetime
) -> None:
    """Apply a checked transition. The caller holds the locks from ``version_state``."""
    if to not in STATUSES:
        raise ValueError(f"unknown status {to!r}")
    version = await repo.get_version(session, version_id)
    question = None if version is None else await repo.get(session, version.question_id)
    if version is None or question is None:
        raise NotFoundError("Question version not found")
    question.updated_at = now
    if to == "published":
        await _publish(session, question, version, now)
        return
    version.status = to
    if to == "verified":
        version.verified_at = now
    if to == "retired":
        version.retired_at = now
    if question.current_version_id == version.id:
        question.status = to
    await session.flush()
    if to == "in_review":
        await request_render(session, question.id, version.id, now=now,
                             tenant_id=question.tenant_id)  # fmt: skip
    elif to == "retired":
        await _event(session, events.RETIRED, question, events.QuestionRetired(
            question_id=question.id, question_version_id=version.id), now)  # fmt: skip
        await forget_versions([version.id])
