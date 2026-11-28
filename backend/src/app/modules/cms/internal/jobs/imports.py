"""``qb.import.validate``, ``qb.import.commit`` and ``qb.import.tree`` on ``imports`` (06 §C.5).

- **Validate:** read the file from storage, check every row with the editor's models plus the
  node, board and scope checks, write ``import_rows`` and an xlsx report, then ``validated``.
  A file-level problem (too many rows, macros, unreadable) marks the job ``failed``.
- **Commit:** up to 200 valid rows per run, each in a savepoint, become drafts with a
  workflow event. A full batch enqueues the next run in the same transaction. Resumable: a
  retried run picks up the rows still ``valid``. A row that fails now (a node removed since)
  is marked ``invalid`` with its errors, never half-imported.
- **Tree:** TAX's all-or-nothing tree import, in the job's transaction.

The uploader's actor is rebuilt from the roles stored with the job and their current grants,
so a grant removed in between applies.
"""

from __future__ import annotations

import uuid
from typing import Any

from pydantic_core import to_jsonable_python

from app.core.errors import AppError, ValidationAppError
from app.core.ids import uuid7
from app.core.security.actor import Actor, load_grants
from app.core.settings import get_settings
from app.core.storage import get_storage
from app.modules import nfr, ops, qb, tax
from app.modules.cms.internal.repositories import workflow
from app.modules.cms.internal.services import scope, transitions
from app.modules.cms.internal.services.imports import COMMIT, QUEUE, TREE, VALIDATE
from app.modules.nfr.contracts.jobs import JobContext

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _actor(job: qb.ImportJobView, payload: dict[str, Any]) -> Actor:
    return Actor(user_id=job.uploaded_by, session_id=uuid7(), roles=frozenset(payload["roles"]),
                 audience="admin", sso=True, amr=("mfa",),
                 grants=await load_grants(job.uploaded_by))  # fmt: skip


async def _start(ctx: JobContext, payload: dict[str, Any], status: str) -> qb.ImportJobView | None:
    job = await qb.import_job(ctx.session, uuid.UUID(payload["import_id"]), lock=True)
    return job if job is not None and job.status == status else None


async def _fail(ctx: JobContext, job: qb.ImportJobView, exc: AppError) -> None:
    await qb.update_import(ctx.session, job.id, status="failed", finished_at=ctx.now,
                           totals={"error": exc.code, "message": exc.message,
                                   **(exc.details or {})})  # fmt: skip


async def _report(ctx: JobContext, job: qb.ImportJobView) -> str:
    storage = get_storage()
    key = f"import_report/{job.created_at:%Y/%m}/{job.uploaded_by}/{job.id}.xlsx"
    body = await qb.import_report(ctx.session, job.id)
    await storage.put_object(storage.settings.s3_bucket_uploads, key, body, XLSX)
    return key


async def _checked(ctx: JobContext, actor: Actor, row: qb.ParsedRow,
                   seen: dict[Any, list[dict[str, Any]]]) -> list[dict[str, Any]]:  # fmt: skip
    q = row.question
    if q is None:
        return row.errors
    memo = (tuple(q.node_ids), q.primary_node_id, q.version.source.board,
            q.version.concept_note_id)  # fmt: skip
    if memo not in seen:
        seen[memo] = await qb.check_question(ctx.session, q)
        if not seen[memo] and not await scope.holds(ctx.session, actor, "content.author",
                                                    q.primary_node_id):  # fmt: skip
            seen[memo] = [{"loc": ["primary_node_id"], "msg": "Outside your authoring scope"}]
    return seen[memo]


async def validate(ctx: JobContext, payload: dict[str, Any]) -> None:
    if (job := await _start(ctx, payload, "validating")) is None:
        return
    storage = get_storage()
    data = await storage.get_object(storage.settings.s3_bucket_uploads, job.storage_key)
    defaults = qb.ImportDefaults(source_rights=job.source_rights, rights_note=job.source_note,
                                 default_node_id=job.default_node_id,
                                 mapping=job.mapping_profile)  # fmt: skip
    try:
        parsed = qb.parse_import(job.kind, data, defaults)
    except ValidationAppError as exc:
        await _fail(ctx, job, exc)
        return
    actor = await _actor(job, payload)
    seen: dict[Any, list[dict[str, Any]]] = {}
    rows: list[tuple[int, str, list[dict[str, Any]], Any]] = []
    for row in parsed:
        errors = await _checked(ctx, actor, row, seen)
        body = row.raw if errors or row.question is None else row.question.model_dump(mode="json")
        rows.append((row.row_no, "invalid" if errors else "valid", errors,
                     to_jsonable_python(body)))  # fmt: skip
    await qb.add_import_rows(ctx.session, job.id, rows)
    valid = sum(1 for r in rows if r[1] == "valid")
    totals = {"rows": len(rows), "valid": valid, "invalid": len(rows) - valid}
    await qb.update_import(ctx.session, job.id, status="validated", totals=totals,
                           report_key=await _report(ctx, job))  # fmt: skip


async def _import_one(ctx: JobContext, actor: Actor, job: qb.ImportJobView,
                      row: qb.ImportRowView) -> None:  # fmt: skip
    try:
        async with ctx.session.begin_nested():
            body = qb.QuestionIn.model_validate(row.payload)
            await transitions.check(ctx.session, actor, None, "draft", body.primary_node_id)
            made = await qb.create_question(ctx.session, actor.user_id, body)
            await workflow.add_event(ctx.session, made.question_id, made.question_version_id,
                                     (None, "draft"), actor.user_id, now=ctx.now,
                                     note=f"import {job.id} row {row.row_no}")  # fmt: skip
            await qb.mark_import_row(ctx.session, row.id, "imported", question_id=made.question_id)
    except (AppError, ValueError) as exc:
        message = exc.message if isinstance(exc, AppError) else str(exc)
        await qb.mark_import_row(ctx.session, row.id, "invalid",
                                 errors=[{"loc": ["question"], "msg": message}])  # fmt: skip


async def commit(ctx: JobContext, payload: dict[str, Any]) -> None:
    if (job := await _start(ctx, payload, "committing")) is None:
        return
    actor = await _actor(job, payload)
    rows = await qb.import_rows(ctx.session, job.id, status="valid", limit=qb.COMMIT_BATCH,
                                lock=True)  # fmt: skip
    for row in rows:
        await _import_one(ctx, actor, job, row)
    if len(rows) == qb.COMMIT_BATCH:
        await nfr.enqueue(ctx.session, COMMIT, payload, now=ctx.now, queue=QUEUE)
        return
    counts = await qb.import_counts(ctx.session, job.id)
    totals = {**job.totals, "imported": counts.get("imported", 0),
              "invalid": counts.get("invalid", 0)}  # fmt: skip
    await qb.update_import(ctx.session, job.id, status="committed", totals=totals,
                           finished_at=ctx.now, report_key=await _report(ctx, job))  # fmt: skip
    target = ops.AuditTarget(type="import_job", id=str(job.id))
    async with ops.audited(ctx.session, actor, "cms.import.committed", target, now=ctx.now) as a:
        a.after = totals


async def tree(ctx: JobContext, payload: dict[str, Any]) -> None:
    if (job := await _start(ctx, payload, "validating")) is None:
        return
    storage = get_storage()
    data = await storage.get_object(storage.settings.s3_bucket_uploads, job.storage_key)
    fmt = job.storage_key.rsplit(".", 1)[-1].lower()
    try:
        raw = tax.parse_tree_rows(data, fmt)
        if len(raw) > get_settings().import_max_rows:
            raise ValidationAppError("The file has too many rows", code="too_many_rows")
        version_id = uuid.UUID(job.mapping_profile["syllabus_version_id"])
        result = await tax.import_tree_in(ctx.session, await _actor(job, payload), version_id,
                                          raw, ctx.now)  # fmt: skip
    except (ValueError, UnicodeDecodeError) as exc:
        await _fail(ctx, job, ValidationAppError(str(exc), code="unreadable_file"))
        return
    except AppError as exc:
        await _fail(ctx, job, exc)
        return
    shift = 1 if fmt == "csv" else 0  # a CSV's first line is its header
    await qb.add_import_rows(ctx.session, job.id, [
        (e["row"] + shift, "invalid", [{"loc": e.get("fields", ["row"]), "msg": e["error"]}],
         to_jsonable_python(raw[e["row"] - 1])) for e in result.errors])  # fmt: skip
    totals = {"rows": len(raw), "created": result.created, "updated": result.updated,
              "unchanged": result.unchanged, "invalid": len(result.errors)}  # fmt: skip
    await qb.update_import(ctx.session, job.id, totals=totals, finished_at=ctx.now,
                           status="failed" if result.errors else "committed",
                           report_key=await _report(ctx, job))  # fmt: skip


HANDLERS = {VALIDATE: validate, COMMIT: commit, TREE: tree}
