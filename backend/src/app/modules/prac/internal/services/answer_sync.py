"""Batch sync of offline answers (07 §C.4, §D.1): each answer is saved in its own transaction
by ``answer_save.save``, so one rejection never undoes another.

Answers are saved in effective-time order (the device time from the monotonic evidence, else
the receipt), then ``answered_at``. ``answered_at`` alone is the wall clock, which is audit
only (v2 §5.3); effective-time order means a late-synced day is counted before a later day
settles it lazily. Results come back in request order.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.security.actor import Actor
from app.modules.prac.internal.schemas.answers import SyncAnswer, SyncError, SyncItem
from app.modules.prac.internal.services import answer_save
from app.modules.prac.internal.services.effective_time import effective_time


async def sync(
    session: AsyncSession, actor: Actor, answers: list[SyncAnswer], now: datetime, *,
    window: timedelta,
) -> list[SyncItem]:  # fmt: skip
    order = sorted(range(len(answers)), key=lambda i: (
        effective_time(now, answers[i].client, window).at, answers[i].answered_at))  # fmt: skip
    results: dict[int, SyncItem] = {}
    for i in order:
        item = answers[i]
        try:
            saved = await answer_save.save(session, actor, item.session_id, item, now,
                                           window=window)  # fmt: skip
        except AppError as err:
            results[i] = SyncItem(answer_id=item.answer_id, status="rejected",
                                  error=SyncError(code=err.code))  # fmt: skip
            continue
        results[i] = SyncItem(answer_id=item.answer_id, result=saved,
                              status="duplicate" if saved.duplicate else "stored")  # fmt: skip
    return [results[i] for i in range(len(answers))]
