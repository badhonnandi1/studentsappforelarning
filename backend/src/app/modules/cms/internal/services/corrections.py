"""Resolve an error report and read a correction's rescoring status (07 §D.6, CMS-04a).

- **Resolve** needs ``content.triage`` covering the report's subject, and an open or
  triaged report (otherwise 409 ``invalid_state``).
  - ``key_corrected`` needs ``new_question_version_id``: a published version that directly
    supersedes the reported one (422 ``invalid_correction``), with a different key
    (422 ``key_unchanged``).
  - It opens the correction, or links the report to the one that the ``question.corrected``
    consumer already opened, so rescoring runs once.
  - The API's resolutions map to the B2 column: ``fixed_typo`` and ``explanation_fixed`` →
    ``content_fixed``, ``not_an_error`` → ``no_change``, and ``key_corrected`` as it is.
  - Audited as ``cms.error_report.resolve``.
- **Read** needs ``content.read`` covering the question's subject.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.security.actor import Actor
from app.modules import nfr, ops, qb
from app.modules.cms.internal.models import Correction
from app.modules.cms.internal.models.error_report import ACTIVE
from app.modules.cms.internal.repositories import error_reports as repo
from app.modules.cms.internal.rescoring.consumer import open_correction
from app.modules.cms.internal.schemas.corrections import ResolveIn
from app.modules.cms.internal.services import scope
from app.modules.cms.internal.services.error_reports import view

RESOLUTIONS = {"fixed_typo": "content_fixed", "explanation_fixed": "content_fixed",
               "not_an_error": "no_change", "key_corrected": "key_corrected"}  # fmt: skip


async def _check_successor(
    session: AsyncSession, reported: uuid.UUID, new_version_id: uuid.UUID
) -> qb.VersionState:
    old = await qb.version_state(session, reported)
    new = await qb.version_state(session, new_version_id)
    if old is None or new is None or new.status != "published" or new.supersedes_id != reported:
        raise ValidationAppError("Choose the published version that replaced the reported one",
                                 code="invalid_correction")  # fmt: skip
    if qb.keys_equal(new.type, old.answer_key, new.answer_key):
        raise ValidationAppError("The new version has the same answer key", code="key_unchanged")
    return new


async def resolve(session: AsyncSession, actor: Actor, report_id: uuid.UUID, body: ResolveIn,
                  now: datetime, idem: nfr.Idem) -> Any:  # fmt: skip
    async with session.begin():
        row = await repo.get(session, report_id, lock=True)
        if row is None:
            raise NotFoundError("Error report not found")
        await scope.require(session, actor, "content.triage", row.subject_node_id)
        if row.status not in ACTIVE:
            raise ConflictError(f"The report is {row.status}", code="invalid_state")
        before = view(row)
        correction_id = None
        if body.resolution == "key_corrected" and body.new_question_version_id is not None:
            new = await _check_successor(session, row.question_version_id,
                                         body.new_question_version_id)  # fmt: skip
            correction_id = await open_correction(session, row.question_id, row.question_version_id,
                                                  new.id, now, error_report_id=row.id)  # fmt: skip
        row.status, row.resolution = "resolved", RESOLUTIONS[body.resolution]
        row.resolved_by, row.resolved_at = actor.user_id, now
        await session.flush()
        out = {**view(row), "correction_id": None if correction_id is None else str(correction_id)}
        target = ops.AuditTarget(type="error_report", id=str(row.id))
        async with ops.audited(session, actor, "cms.error_report.resolve", target, now=now) as a:
            a.before, a.after = before, {**out, "api_resolution": body.resolution,
                                         "note": body.note}  # fmt: skip
        return await idem.record(200, out, row.id)


def correction_view(row: Correction) -> dict[str, Any]:
    return {"id": row.id, "question_id": row.question_id, "status": row.rescoring_status,
            "old_version_id": row.old_version_id, "new_version_id": row.new_version_id,
            "error_report_id": row.error_report_id, "processed": row.processed,
            "changed": row.changed, "total_estimate": row.total_estimate,
            "affected_users": row.affected_users, "started_at": row.started_at,
            "finished_at": row.finished_at}  # fmt: skip


async def get(session: AsyncSession, actor: Actor, correction_id: uuid.UUID) -> dict[str, Any]:
    async with session.begin():
        row = await session.get(Correction, correction_id)
        if row is None:
            raise NotFoundError("Correction not found", code="correction_not_found")
        node = (await qb.get_primary_nodes(session, [row.question_id]))[row.question_id]
        await scope.require(session, actor, "content.read", node)
        return correction_view(row)
