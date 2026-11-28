"""``cms.rescoring`` consumes ``rescoring.progress`` and ``rescoring.completed`` from the PRAC
job and updates ``cms.corrections``. Counts are cumulative and only move forward. A ``done``
correction is never reopened, so redelivered or late events change nothing."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import nfr
from app.modules.cms.contracts.events import (
    RESCORING_COMPLETED,
    RESCORING_PROGRESS,
    RescoringCompleted,
    RescoringProgress,
)
from app.modules.cms.internal.models import Correction
from app.modules.nfr.contracts.events import EventEnvelope

CONSUMER = "cms.rescoring"


async def _progress(session: AsyncSession, body: RescoringProgress, now: datetime) -> None:
    c = Correction
    await session.execute(update(c).where(c.id == body.correction_id, c.rescoring_status != "done")
                          .values(rescoring_status="running",
                                  processed=func.greatest(c.processed, body.processed),
                                  changed=func.greatest(c.changed, body.changed),
                                  total_estimate=func.coalesce(body.total_estimate,
                                                               c.total_estimate),
                                  practice_cursor=body.cursor,
                                  started_at=func.coalesce(c.started_at, now), updated_at=now))  # fmt: skip


async def _completed(session: AsyncSession, body: RescoringCompleted, now: datetime) -> None:
    c = Correction
    await session.execute(update(c).where(c.id == body.correction_id, c.rescoring_status != "done")
                          .values(rescoring_status="done", processed=body.processed,
                                  changed=body.changed, affected_users=body.affected_users,
                                  practice_cursor=None, started_at=func.coalesce(c.started_at, now),
                                  finished_at=now, updated_at=now))  # fmt: skip


@nfr.consumer(CONSUMER, [RESCORING_PROGRESS, RESCORING_COMPLETED])
async def on_rescoring(session: AsyncSession, events: list[EventEnvelope]) -> None:
    now = datetime.now(UTC)
    for event in events:
        if event.type == RESCORING_PROGRESS:
            await _progress(session, RescoringProgress.model_validate(event.payload), now)
        else:
            await _completed(session, RescoringCompleted.model_validate(event.payload), now)
