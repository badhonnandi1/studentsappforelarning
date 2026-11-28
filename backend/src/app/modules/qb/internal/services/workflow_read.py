"""Reads the CMS workflow needs: the question summary, open versions, and the submit check."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.modules import tax
from app.modules.qb.contracts.workflow import QuestionSummary, VersionSummary
from app.modules.qb.internal.models import QuestionVersion
from app.modules.qb.internal.repositories import questions as repo
from app.modules.qb.internal.services import payload, validation


async def question_summary(session: AsyncSession, question_id: uuid.UUID) -> QuestionSummary | None:
    question = await repo.get(session, question_id)
    if question is None:
        return None
    nodes = await repo.node_map(session, question_id)
    versions = await repo.versions_of(session, question_id)
    return QuestionSummary(
        id=question.id, type=question.type, status=question.status, tenant_id=question.tenant_id,
        source_rights=question.source_rights, rights_note=question.rights_note,
        current_version_id=question.current_version_id, created_by=question.created_by,
        created_at=question.created_at,
        primary_node_id=next(n.node_id for n in nodes if n.is_primary),
        node_ids=tuple(n.node_id for n in nodes),
        versions=tuple(VersionSummary.model_validate(v) for v in versions),
    )  # fmt: skip


async def open_version_ids(
    session: AsyncSession, question_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID]:
    """Each question's open version (draft, in review or verified), where it has one."""
    if not question_ids:
        return {}
    stmt = select(QuestionVersion.question_id, QuestionVersion.id).where(
        QuestionVersion.question_id.in_(question_ids), QuestionVersion.status.in_(repo.OPEN)
    )
    return {row.question_id: row.id for row in (await session.execute(stmt)).all()}


async def _bilingual(session: AsyncSession, node_id: uuid.UUID) -> bool:
    node = await tax.get_node(session, node_id)
    syllabus = None if node is None else await tax.get_syllabus_version(
        session, node.syllabus_version_id)  # fmt: skip
    track = None if syllabus is None else await tax.get_track(session, syllabus.track_id)
    return track is not None and track.bilingual_required


async def check_submittable(
    session: AsyncSession, version_id: uuid.UUID, primary_node_id: uuid.UUID
) -> None:
    """The stricter submit rules (06 §C.4): rubric sums are errors, and a track with
    ``bilingual_required`` needs both languages. Raises 422 ``validation_error``."""
    version = await repo.get_version(session, version_id)
    question = None if version is None else await repo.get(session, version.question_id)
    if version is None or question is None:
        raise NotFoundError("Question version not found")
    body = await payload.of_version(session, version)
    bilingual = await _bilingual(session, primary_node_id)
    validation.check(question.type, body, for_submit=True, bilingual=bilingual).raise_if_errors()
