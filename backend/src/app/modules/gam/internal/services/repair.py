"""``gam.repair_from_answer`` (queue ``gam``; 07 §C.4 step 6, §C.7): when the answer
transaction's GAM savepoint rolled back, rerun ``record_answer_rewards`` for that answer.

GAM cannot import PRAC (PRAC already calls GAM, and edges may not cycle), so PRAC registers the
loader that rebuilds the reward context from the stored answer at startup. Ledger keys make a
retry award nothing twice; the job is enqueued once per answer (dedupe key).
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import nfr
from app.modules.gam.contracts.rewards import AnswerRewardContext
from app.modules.gam.internal.services.answer_rewards import record_answer_rewards
from app.modules.nfr.contracts.jobs import JobContext

KIND = "gam.repair_from_answer"
log = structlog.get_logger(__name__)
AnswerLoader = Callable[
    [AsyncSession, uuid.UUID, uuid.UUID, datetime], Awaitable[AnswerRewardContext | None]
]
_LOADER: list[AnswerLoader] = []


def register_answer_loader(fn: AnswerLoader) -> None:
    _LOADER[:] = [fn]


async def enqueue(session: AsyncSession, user_id: uuid.UUID, answer_id: uuid.UUID,
                  now: datetime) -> None:  # fmt: skip
    await nfr.enqueue(session, KIND, {"user_id": str(user_id), "answer_id": str(answer_id)},
                      now=now, queue="gam", dedupe_key=f"repair:{user_id}:{answer_id}")  # fmt: skip


async def handle(ctx: JobContext, payload: dict[str, Any]) -> None:
    if not _LOADER:
        raise RuntimeError("no answer loader is registered (PRAC startup)")
    user, answer = uuid.UUID(payload["user_id"]), uuid.UUID(payload["answer_id"])
    context = await _LOADER[0](ctx.session, user, answer, ctx.now)
    if context is None:
        log.warning("reward_repair_answer_missing", answer_id=str(answer))
        return
    await record_answer_rewards(ctx.session, context)
