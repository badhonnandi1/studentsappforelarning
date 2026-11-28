"""Import jobs and rows (06 §C.3, §B.4, QB-07). Everything runs in the caller's transaction.

CMS drives the workflow (routes, jobs, scope, drafts with workflow events), as with the
question routes. QB owns the tables, the parsing and the row checks.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.ids import uuid7
from app.modules.qb.contracts.authoring import QuestionIn
from app.modules.qb.contracts.imports import ImportDefaults, ImportJobView, ImportRowView, ParsedRow
from app.modules.qb.internal.importers import base, readers
from app.modules.qb.internal.importers.report import build
from app.modules.qb.internal.models import ImportJob, ImportRow
from app.modules.qb.internal.services import authoring

FIELDS = ("id", "kind", "status", "uploaded_by", "storage_key", "source_rights", "source_note",
          "default_node_id", "mapping_profile", "totals", "report_key", "created_at",
          "finished_at")  # fmt: skip


def _view(job: ImportJob) -> ImportJobView:
    return ImportJobView(**{name: getattr(job, name) for name in FIELDS})


async def create_import(
    session: AsyncSession, *, kind: str, uploaded_by: uuid.UUID, storage_key: str,
    source_rights: str, source_note: str | None, default_node_id: uuid.UUID | None,
    mapping_profile: dict[str, Any], status: str, now: datetime,
) -> uuid.UUID:  # fmt: skip
    job = ImportJob(id=uuid7(), kind=kind, uploaded_by=uploaded_by, storage_key=storage_key,
                    source_rights=source_rights, source_note=source_note,
                    default_node_id=default_node_id, mapping_profile=mapping_profile,
                    status=status, totals={}, created_at=now)  # fmt: skip
    session.add(job)
    await session.flush()
    return job.id


async def import_job(
    session: AsyncSession, job_id: uuid.UUID, *, lock: bool = False
) -> ImportJobView | None:
    stmt = select(ImportJob).where(ImportJob.id == job_id).execution_options(populate_existing=True)
    job = await session.scalar(stmt.with_for_update() if lock else stmt)
    return None if job is None else _view(job)


async def update_import(session: AsyncSession, job_id: uuid.UUID, **values: Any) -> None:
    job = await session.get(ImportJob, job_id)
    if job is None:
        raise LookupError(job_id)
    for name, value in values.items():
        setattr(job, name, value)
    await session.flush()


def parse_import(kind: str, data: bytes, defaults: ImportDefaults) -> list[ParsedRow]:
    """Read and check every row (no DB). File-level problems raise ``ValidationAppError``."""
    out = []
    for row_no, raw in readers.read(kind, data, defaults.mapping):
        payload = None
        if kind == "json" and "version" in raw:  # a full QuestionIn object
            payload = {"source_rights": defaults.source_rights,
                       "rights_note": defaults.rights_note, **raw}  # fmt: skip
            if "node_ids" not in raw and defaults.default_node_id is not None:
                payload["node_ids"] = [str(defaults.default_node_id)]
                payload.setdefault("primary_node_id", str(defaults.default_node_id))
        out.append(base.check(row_no, raw, payload, defaults))
    return out


async def check_question(session: AsyncSession, body: QuestionIn) -> list[dict[str, Any]]:
    """The DB-backed checks ``create_question`` makes (nodes, board, concept note)."""
    try:
        await authoring.check_nodes(session, body.node_ids, body.primary_node_id)
        await authoring.check_refs(session, body.version)
    except AppError as exc:
        field = (exc.details or {}).get("field", "question")
        return [{"loc": [str(field)], "msg": exc.message}]
    return []


async def add_import_rows(
    session: AsyncSession, job_id: uuid.UUID,
    rows: Iterable[tuple[int, str, list[dict[str, Any]], dict[str, Any]]],
) -> None:  # fmt: skip
    """``(row_no, status, errors, payload)`` in chunks (20,000 rows fit well under the limit)."""
    values = [{"id": uuid7(), "import_job_id": job_id, "row_no": n, "status": s, "errors": e,
               "payload": p} for n, s, e, p in rows]  # fmt: skip
    for start in range(0, len(values), 1000):
        await session.execute(insert(ImportRow), values[start : start + 1000])


def _row(r: ImportRow) -> ImportRowView:
    return ImportRowView(id=r.id, row_no=r.row_no, status=r.status, errors=list(r.errors),
                         payload=dict(r.payload), question_id=r.question_id)  # fmt: skip


async def import_rows(
    session: AsyncSession, job_id: uuid.UUID, *, after: int = 0, limit: int = 100,
    status: str | None = None, lock: bool = False,
) -> list[ImportRowView]:  # fmt: skip
    stmt = select(ImportRow).where(ImportRow.import_job_id == job_id, ImportRow.row_no > after)
    if status is not None:
        stmt = stmt.where(ImportRow.status == status)
    stmt = stmt.order_by(ImportRow.row_no).limit(limit)
    if lock:
        stmt = stmt.with_for_update(skip_locked=True)
    return [_row(r) for r in (await session.scalars(stmt)).all()]


async def mark_import_row(
    session: AsyncSession, row_id: uuid.UUID, status: str, *,
    question_id: uuid.UUID | None = None, errors: list[dict[str, Any]] | None = None,
) -> None:  # fmt: skip
    row = await session.get(ImportRow, row_id)
    if row is None:
        raise LookupError(row_id)
    row.status, row.question_id = status, question_id
    if errors is not None:
        row.errors = errors
    await session.flush()


async def import_counts(session: AsyncSession, job_id: uuid.UUID) -> dict[str, int]:
    stmt = select(ImportRow.status, func.count()).where(ImportRow.import_job_id == job_id) \
        .group_by(ImportRow.status)  # fmt: skip
    return {status: int(n) for status, n in (await session.execute(stmt)).all()}


async def import_report(session: AsyncSession, job_id: uuid.UUID) -> bytes:
    stmt = select(ImportRow.row_no, ImportRow.status, ImportRow.errors) \
        .where(ImportRow.import_job_id == job_id).order_by(ImportRow.row_no)  # fmt: skip
    return build((n, s, list(e)) for n, s, e in (await session.execute(stmt)).all())
