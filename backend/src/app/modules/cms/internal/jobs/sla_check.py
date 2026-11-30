"""``cms.error_reports.sla_check`` (hourly, ``maintenance``; 06 §C.5).

An open report past ``triage_due_at``, or an open or triaged one past ``resolve_due_at``,
publishes ``cms.sla_breached`` once per deadline: the ``*_breached_at`` column records it.
Rows are taken ``FOR UPDATE SKIP LOCKED`` in batches, so overlapping runs do not double up
and a backlog drains over several batches.
"""

from __future__ import annotations

from typing import Any, Final

import structlog

from app.modules import nfr
from app.modules.cms.contracts import events
from app.modules.cms.internal.models import ErrorReport
from app.modules.cms.internal.repositories import error_reports as repo
from app.modules.nfr.contracts.jobs import JobContext

log = structlog.get_logger(__name__)
KIND: Final = "cms.error_reports.sla_check"
BATCH: Final = 500
MAX_BATCHES: Final = 20
PERIODIC = nfr.Periodic(KIND, "maintenance", nfr.hourly("cms-sla-check"))


async def _announce(ctx: JobContext, row: ErrorReport, sla: str) -> None:
    due = row.triage_due_at if sla == "triage" else row.resolve_due_at
    body = events.SlaBreached(question_id=row.question_id, subject_node_id=row.subject_node_id,
                              sla=sla, due_at=due)  # type: ignore[arg-type]  # fmt: skip
    await nfr.publish(ctx.session, nfr.make_event(
        events.SLA_BREACHED, aggregate_type="error_report", aggregate_id=row.id,
        payload=body.model_dump(mode="json"), now=ctx.now))  # fmt: skip


async def handle(ctx: JobContext, payload: dict[str, Any]) -> None:
    del payload
    sent = 0
    for _ in range(MAX_BATCHES):
        rows = await repo.breaches(ctx.session, ctx.now, BATCH)
        for row in rows:
            if row.status == "open" and row.triage_due_at <= ctx.now and (
                    row.triage_breached_at is None):  # fmt: skip
                await _announce(ctx, row, "triage")
                row.triage_breached_at, sent = ctx.now, sent + 1
            if row.resolve_due_at <= ctx.now and row.resolve_breached_at is None:
                await _announce(ctx, row, "resolve")
                row.resolve_breached_at, sent = ctx.now, sent + 1
        await ctx.session.flush()
        if len(rows) < BATCH:
            break
    log.info("cms_sla_breaches_announced", sent=sent)
