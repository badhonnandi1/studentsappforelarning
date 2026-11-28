"""Queues under ``/v1/admin`` (06 §D.2): my assignments, leads assigning work, and the
error-report queue with triage (``content.triage``; the service checks the subject scope)."""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.pagination import DEFAULT_LIMIT, Limit
from app.core.security.actor import Actor
from app.core.security.deps import staff_permission
from app.modules import nfr
from app.modules.cms.internal.schemas.error_reports import Kind as ReportKind
from app.modules.cms.internal.schemas.error_reports import QueueParams, TriageIn
from app.modules.cms.internal.schemas.error_reports import Status as ReportStatus
from app.modules.cms.internal.schemas.workflow import AssignIn
from app.modules.cms.internal.services import error_reports, queues

router = APIRouter(prefix="/v1/admin", tags=["admin"])
Reader = Annotated[Actor, Depends(staff_permission("content.read", any_scope=True))]
Lead = Annotated[Actor, Depends(staff_permission("content.lead", any_scope=True))]
Triager = Annotated[Actor, Depends(staff_permission("content.triage", any_scope=True))]
Now = Annotated[Clock, Depends(get_clock)]
Session = Annotated[AsyncSession, Depends(get_session)]
Kind = Literal["review", "verify", "tiebreak", "error_triage", "ai_review"]
Status = Literal["open", "in_progress", "done", "escalated", "cancelled"]


async def _lead(actor: Lead) -> uuid.UUID:
    return actor.user_id


async def _triager(actor: Triager) -> uuid.UUID:
    return actor.user_id


AssignIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("cms.assignment.create", user=_lead))]
TriageIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("cms.error_report.triage",
                                                        user=_triager))]  # fmt: skip


@router.get("/assignments")
async def my_assignments(
    actor: Reader, session: Session, kind: Kind | None = None, status: Status = "open",
    cursor: str | None = None, limit: Limit = DEFAULT_LIMIT,
) -> dict[str, Any]:  # fmt: skip
    return await queues.my_queue(session, actor, kind=kind, status=status, cursor=cursor,
                                 limit=limit)  # fmt: skip


@router.post("/assignments", status_code=201)
async def assign(
    body: AssignIn, actor: Lead, session: Session,
    clock: Now, idem: AssignIdem,
) -> Response:  # fmt: skip
    if idem.replay is not None:
        return idem.replay
    return JSONResponse(await queues.assign_many(session, actor, body, clock.now(), idem), 201)


@router.get("/error-reports")
async def error_report_queue(
    actor: Triager, session: Session, clock: Now, status: ReportStatus | None = None,
    kind: ReportKind | None = None, subject_node_id: uuid.UUID | None = None,
    overdue: bool = False, cursor: str | None = None, limit: Limit = DEFAULT_LIMIT,
) -> dict[str, Any]:  # fmt: skip
    params = QueueParams(status=status, kind=kind, subject_node_id=subject_node_id,
                         overdue=overdue, cursor=cursor, limit=limit)  # fmt: skip
    return await error_reports.queue(session, actor, params, clock.now())


@router.post("/error-reports/{report_id}:triage")
async def triage_error_report(
    report_id: uuid.UUID, body: TriageIn, actor: Triager, session: Session, clock: Now,
    idem: TriageIdem,
) -> Response:  # fmt: skip
    if idem.replay is not None:
        return idem.replay
    return JSONResponse(await error_reports.triage(session, actor, report_id, body, clock.now(),
                                                   idem))  # fmt: skip
