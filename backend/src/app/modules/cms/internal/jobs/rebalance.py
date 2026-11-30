"""``cms.assignments.rebalance`` (every 15 minutes, ``maintenance``; 06 §C.5).

Open review, verify and tie-break assignments untouched for 72 hours move to the least-loaded
other eligible person, and pooled ones get an assignee once someone eligible exists (a grant
added since). The author, the current assignee and anyone who already entered a key are
excluded. With nobody else eligible, the assignment stays as it is. An assignment whose
question has no open version any more is cancelled.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Final

import structlog

from app.modules import nfr, qb
from app.modules.cms.internal.repositories import assignments as repo
from app.modules.cms.internal.repositories import workflow
from app.modules.cms.internal.services import assign
from app.modules.nfr.contracts.jobs import JobContext

log = structlog.get_logger(__name__)
KIND: Final = "cms.assignments.rebalance"
STALE: Final = timedelta(hours=72)
BATCH: Final = 500
KINDS: Final = ("review", "verify", "tiebreak")
PERIODIC = nfr.Periodic(KIND, "maintenance", nfr.every_minutes(15, "cms-rebalance"))


async def handle(ctx: JobContext, payload: dict[str, Any]) -> None:
    del payload
    session, moved, cancelled = ctx.session, 0, 0
    rows = await repo.stale(session, ctx.now - STALE, KINDS, BATCH)
    versions = await qb.open_version_ids(session, [r.question_id for r in rows if r.question_id])
    for row in rows:
        version_id = None if row.question_id is None else versions.get(row.question_id)
        state = None if version_id is None else await qb.version_state(session, version_id)
        if state is None:
            await repo.finish(session, [row.id], "cancelled", now=ctx.now)
            cancelled += 1
            continue
        exclude = {state.authored_by, *(v.verifier_id for v in await workflow.verifications_of(
            session, state.id))}  # fmt: skip
        if row.assignee_id is not None:
            exclude.add(row.assignee_id)
        new = await assign.pick(session, await assign.eligible(
            session, row.kind, state.primary_node_id, exclude))  # fmt: skip
        if new is None:
            continue
        row.assignee_id, row.assigned_at, row.due_at = new, ctx.now, ctx.now + assign.SLA
        moved += 1
    await session.flush()
    log.info("cms_assignments_rebalanced", moved=moved, cancelled=cancelled)
