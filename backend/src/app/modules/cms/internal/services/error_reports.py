"""Error reports (06 §C.1 step 9, §C.4, CMS-04): create, the triage queue and triage.

- **Create** (``cms.create_error_report``; the student route is B3) runs in the caller's
  transaction. The text is moderated (context ``error_report``). A reporter files at most
  20 reports in 24 hours. A report on a question that already has an open or triaged report
  is stored merged into it, so the queue shows one row per question with its count.
- **SLA:** ``triage_due_at = created + CMS_TRIAGE_SLA_H`` (24) and ``resolve_due_at = created
  + CMS_RESOLVE_SLA_H`` (72). The hourly job (``jobs/sla_check.py``) announces breaches.
- **Triage** needs ``content.triage`` covering the report's subject.
  - ``accept``: open → triaged.
  - ``reject``: open or triaged → rejected (resolution ``no_change``).
  - ``merge``: into another open or triaged report on the same question; reports merged
    into this one follow it.
  - Anything else is 409 ``invalid_state``. Audited.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, TooManyRequestsError, ValidationAppError
from app.core.pagination import time_id_after, time_id_cursor
from app.core.security.actor import Actor
from app.core.settings import get_settings
from app.modules import com, nfr, ops, qb, tax
from app.modules.cms.internal.models import ErrorReport
from app.modules.cms.internal.models.error_report import ACTIVE, KINDS
from app.modules.cms.internal.repositories import error_reports as repo
from app.modules.cms.internal.schemas.error_reports import QueueParams, TriageIn
from app.modules.cms.internal.services import scope

PERMISSION = "content.triage"
DAILY_LIMIT = 20
REPORTABLE = ("published", "retired")


def view(row: ErrorReport) -> dict[str, Any]:
    return {"id": str(row.id), "question_id": str(row.question_id), "status": row.status,
            "merged_into_id": None if row.merged_into_id is None else str(row.merged_into_id),
            "resolution": row.resolution}  # fmt: skip


async def create_error_report(
    session: AsyncSession, *, reporter_user_id: uuid.UUID, question_version_id: uuid.UUID,
    kind: str, text: str | None, now: datetime,
) -> dict[str, Any]:  # fmt: skip
    """Run inside the caller's transaction; returns ``{id, question_id, status, ...}``."""
    text = (text or "").strip() or None
    if kind not in KINDS or (text is not None and len(text) > 1000):
        raise ValidationAppError("Check the report kind and text (at most 1,000 characters)")
    if await repo.count_since(session, reporter_user_id, now - timedelta(hours=24)) >= DAILY_LIMIT:
        raise TooManyRequestsError("You have sent the most reports allowed today",
                                   retry_after=3600, code="report_limit")  # fmt: skip
    state = await qb.version_state(session, question_version_id)
    summary = None if state is None else await qb.question_summary(session, state.question_id)
    if state is None or summary is None or state.status not in REPORTABLE:
        raise NotFoundError("Question not found")
    if text is not None:
        await com.ensure_allowed(session, text, "error_report", f"question:{state.question_id}",
                                 user_id=reporter_user_id)  # fmt: skip
    into = await repo.active_for(session, state.question_id, lock=True)
    settings = get_settings()
    row = await repo.add(session, ErrorReport(
        question_id=state.question_id, question_version_id=question_version_id,
        reporter_user_id=reporter_user_id, kind=kind, text=text, created_at=now,
        subject_node_id=await scope.subject_of(session, summary.primary_node_id),
        status="open" if into is None else "merged",
        merged_into_id=None if into is None else into.id,
        triage_due_at=now + timedelta(hours=settings.cms_triage_sla_h),
        resolve_due_at=now + timedelta(hours=settings.cms_resolve_sla_h)))  # fmt: skip
    return view(row)


async def _subjects(session: AsyncSession, actor: Actor, wanted: uuid.UUID | None) -> Any:
    roots = await scope.roots(session, actor, PERMISSION)
    allowed = None if roots is None else await tax.get_subtree_ids(session, roots)
    if wanted is None:
        return allowed
    return {wanted} if allowed is None or wanted in allowed else set()


async def queue(
    session: AsyncSession, actor: Actor, p: QueueParams, now: datetime
) -> dict[str, Any]:
    async with session.begin():
        f = repo.QueueFilter(
            statuses=ACTIVE if p.status is None else (p.status,), kind=p.kind,
            subjects=await _subjects(session, actor, p.subject_node_id),
            overdue_at=now if p.overdue else None, after=time_id_after(p.cursor),
            limit=p.limit + 1)  # fmt: skip
        rows = await repo.queue(session, f)
    page = rows[: p.limit]
    items = [{"id": str(r.id), "question_id": str(r.question_id), "kind": r.kind, "text": r.text,
              "count": n, "status": r.status, "subject_node_id": str(r.subject_node_id),
              "triage_due_at": r.triage_due_at.isoformat(),
              "resolve_due_at": r.resolve_due_at.isoformat(),
              "age_h": int((now - r.created_at).total_seconds() // 3600)}
             for r, n in page]  # fmt: skip
    last = page[-1][0] if len(rows) > p.limit else None
    return {"items": items,
            "next_cursor": None if last is None else time_id_cursor(last.triage_due_at, last.id)}  # fmt: skip


async def _locked(
    session: AsyncSession, report_id: uuid.UUID, other: uuid.UUID | None
) -> tuple[ErrorReport, ErrorReport | None]:
    """Lock both rows in id order so two merges the other way round cannot deadlock."""
    found: dict[uuid.UUID, ErrorReport] = {}
    for rid in sorted({report_id, *([other] if other else [])}):
        if (row := await repo.get(session, rid, lock=True)) is not None:
            found[rid] = row
    if report_id not in found or (other is not None and other not in found):
        raise NotFoundError("Error report not found")
    return found[report_id], None if other is None else found[other]


async def triage(session: AsyncSession, actor: Actor, report_id: uuid.UUID, body: TriageIn,
                 now: datetime, idem: nfr.Idem) -> Any:  # fmt: skip
    async with session.begin():
        row, into = await _locked(session, report_id, body.merge_into_id)
        await scope.require(session, actor, PERMISSION, row.subject_node_id)
        allowed = ("open",) if body.action == "accept" else ACTIVE
        if row.status not in allowed:
            raise ConflictError(f"The report is {row.status}", code="invalid_state")
        before = view(row)
        if into is not None:
            if into.id == row.id or into.question_id != row.question_id or (
                    into.status not in ACTIVE):  # fmt: skip
                raise ConflictError("Merge into an open report on the same question",
                                    code="invalid_merge_target")  # fmt: skip
            row.status, row.merged_into_id = "merged", into.id
            await repo.repoint(session, row.id, into.id)
        elif body.action == "accept":
            row.status = "triaged"
        else:
            row.status, row.resolution = "rejected", "no_change"
            row.resolved_by, row.resolved_at = actor.user_id, now
        await session.flush()
        target = ops.AuditTarget(type="error_report", id=str(row.id))
        async with ops.audited(session, actor, "cms.error_report.triage", target, now=now) as a:
            a.before, a.after = before, {**view(row), "action": body.action, "note": body.note}
        return await idem.record(200, view(row), row.id)
