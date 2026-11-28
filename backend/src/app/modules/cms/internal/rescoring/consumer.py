"""``cms.corrections`` consumes ``question.corrected``: a published version whose key differs
from the version it replaced opens a correction and emits ``correction.created``.

``open_correction`` is shared with the error-report resolve route. The unique
``(old_version_id, new_version_id)`` makes it run once, whichever of the two comes first. Only
the insert that creates the row emits the event, so rescoring starts once.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules import nfr
from app.modules.cms.contracts.events import CORRECTION_CREATED, CorrectionCreated
from app.modules.cms.internal.models import Correction
from app.modules.nfr.contracts.events import EventEnvelope
from app.modules.qb.contracts import events as qb_events

CONSUMER = "cms.corrections"


async def open_correction(
    session: AsyncSession, question_id: uuid.UUID, old_version_id: uuid.UUID,
    new_version_id: uuid.UUID, now: datetime, error_report_id: uuid.UUID | None = None,
) -> uuid.UUID:  # fmt: skip
    """The correction's id, new or existing; inside the caller's transaction."""
    stmt = insert(Correction).values(
        id=uuid7(), question_id=question_id, old_version_id=old_version_id,
        new_version_id=new_version_id, error_report_id=error_report_id, created_at=now,
        updated_at=now,
    ).on_conflict_do_nothing().returning(Correction.id)  # fmt: skip
    new_id = await session.scalar(stmt)
    if new_id is not None:
        payload = CorrectionCreated(correction_id=new_id, question_id=question_id,
                                    old_version_id=old_version_id, new_version_id=new_version_id)  # fmt: skip
        await nfr.publish(session, nfr.make_event(
            CORRECTION_CREATED, aggregate_type="correction", aggregate_id=new_id,
            payload=payload.model_dump(mode="json"), now=now))  # fmt: skip
        return new_id
    c = Correction
    pair = (c.old_version_id == old_version_id) & (c.new_version_id == new_version_id)
    if error_report_id is not None:
        await session.execute(update(c).where(pair, c.error_report_id.is_(None))
                              .values(error_report_id=error_report_id, updated_at=now))  # fmt: skip
    found = await session.scalar(select(c.id).where(pair))
    if found is None:  # pragma: no cover - the conflict implies the row
        raise RuntimeError("correction row missing after a conflict")
    return found


@nfr.consumer(CONSUMER, [qb_events.CORRECTED])
async def on_corrected(session: AsyncSession, events: list[EventEnvelope]) -> None:
    now = datetime.now(UTC)
    for event in events:
        body = qb_events.QuestionCorrected.model_validate(event.payload)
        if body.key_changed:
            await open_correction(session, body.question_id, body.old_version_id,
                                  body.new_version_id, now)  # fmt: skip
