"""Import requests (06 §D.1 ``nodes:import``, §D.2 ``imports``; QB-07). Audited, idempotent.

The work runs in jobs (``cms/internal/jobs/imports.py``). An upload key must be the caller's
own (``<purpose>/<yyyy>/<mm>/<user>/<uuid>.<ext>``) with the extension the kind names. A job
is visible to the person who uploaded it and to super admins.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.security.actor import Actor
from app.core.storage import Storage
from app.modules import nfr, ops, qb, tax
from app.modules.cms.internal.schemas.imports import ImportIn, TreeImportIn
from app.modules.cms.internal.services import scope

VALIDATE, COMMIT, TREE = "qb.import.validate", "qb.import.commit", "qb.import.tree"
QUEUE = "imports"
TREE_EXT = ("csv", "json")


def check_key(actor: Actor, key: str, purpose: str, exts: tuple[str, ...]) -> str:
    parts = key.split("/")
    ext = key.rsplit(".", 1)[-1].lower()
    if len(parts) != 5 or parts[0] != purpose or parts[3] != str(actor.user_id) or ext not in exts:
        raise ValidationAppError("The upload key is not one of your uploads",
                                 details={"field": "upload_key"})  # fmt: skip
    return ext


async def _start(session: AsyncSession, actor: Actor, job_id: uuid.UUID, kind: str, now: datetime,
                 action: str) -> None:  # fmt: skip
    await nfr.enqueue(session, kind, {"import_id": str(job_id), "roles": sorted(actor.roles)},
                      now=now, queue=QUEUE)  # fmt: skip
    target = ops.AuditTarget(type="import_job", id=str(job_id))
    async with ops.audited(session, actor, action, target, now=now) as audit:
        audit.after = {"job": kind}


async def create(
    session: AsyncSession, actor: Actor, body: ImportIn, now: datetime, idem: nfr.Idem
) -> Any:
    check_key(actor, body.upload_key, "import_file", (body.kind,))
    async with session.begin():
        if body.default_node_id is not None:
            await scope.require(session, actor, "content.author", body.default_node_id)
        job_id = await qb.create_import(
            session, kind=body.kind, uploaded_by=actor.user_id, storage_key=body.upload_key,
            source_rights=body.source_rights, source_note=body.rights_note,
            default_node_id=body.default_node_id, status="validating", now=now,
            mapping_profile=body.mapping_profile.model_dump(exclude_none=True))  # fmt: skip
        await _start(session, actor, job_id, VALIDATE, now, "cms.import.create")
        return await idem.record(202, {"import_id": str(job_id), "status": "validating"}, job_id)


async def create_tree(
    session: AsyncSession, actor: Actor, body: TreeImportIn, now: datetime, idem: nfr.Idem
) -> Any:
    check_key(actor, body.upload_key, "tree_import", TREE_EXT)
    async with session.begin():
        if await tax.get_syllabus_version(session, body.syllabus_version_id) is None:
            raise NotFoundError("Syllabus version not found")
        job_id = await qb.create_import(
            session, kind="tree", uploaded_by=actor.user_id, storage_key=body.upload_key,
            source_rights="own", source_note=None, default_node_id=None, status="validating",
            mapping_profile={"syllabus_version_id": str(body.syllabus_version_id)}, now=now)  # fmt: skip
        await _start(session, actor, job_id, TREE, now, "cms.tree_import.create")
        return await idem.record(202, {"job_id": str(job_id)}, job_id)


async def _own(
    session: AsyncSession, actor: Actor, job_id: uuid.UUID, lock: bool
) -> qb.ImportJobView:
    job = await qb.import_job(session, job_id, lock=lock)
    if job is None or (job.uploaded_by != actor.user_id and not actor.is_super_admin):
        raise NotFoundError("Import not found")
    return job


async def detail(session: AsyncSession, actor: Actor, job_id: uuid.UUID, storage: Storage,
                 cursor: str | None, limit: int) -> dict[str, Any]:  # fmt: skip
    after = int(cursor) if cursor and cursor.isdigit() else 0
    async with session.begin():
        job = await _own(session, actor, job_id, lock=False)
        rows = await qb.import_rows(session, job_id, after=after, limit=limit + 1)
    page = rows[:limit]
    report = None if job.report_key is None else await storage.presign_get(
        storage.settings.s3_bucket_uploads, job.report_key)  # fmt: skip
    return {"id": str(job.id), "kind": job.kind, "status": job.status,
            "totals": {"rows": 0, "valid": 0, "invalid": 0, **job.totals}, "report_url": report,
            "rows": {"items": [{"row_no": r.row_no, "status": r.status, "errors": r.errors}
                               for r in page],
                     "next_cursor": str(page[-1].row_no) if len(rows) > limit else None}}  # fmt: skip


async def commit(
    session: AsyncSession, actor: Actor, job_id: uuid.UUID, now: datetime, idem: nfr.Idem
) -> Any:
    async with session.begin():
        job = await _own(session, actor, job_id, lock=True)
        if job.kind not in qb.QUESTION_KINDS or job.status != "validated":
            code = "already_committed" if job.status in ("committing", "committed") else (
                "not_validated")  # fmt: skip
            raise ConflictError("The import cannot be committed now", code=code)
        await qb.update_import(session, job_id, status="committing")
        await _start(session, actor, job_id, COMMIT, now, "cms.import.commit")
        return await idem.record(202, {"status": "committing"}, job_id)
