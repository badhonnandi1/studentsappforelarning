"""07 §E: a GAM failure inside the answer transaction rolls back only its savepoint. The answer
commits with ``reward_pending: true``, the repair job is enqueued, and running it awards the
answer's XP exactly once."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules import gam, prac
from app.modules.gam.internal.models import RewardTransaction, UserTotals
from app.modules.gam.internal.services import repair
from app.modules.nfr.contracts.jobs import JobContext
from app.modules.nfr.internal.models import Job, OutboxEvent
from app.modules.prac.internal.models import AttemptAnswer, MistakeEntry
from tests.modules.prac.conftest import NOW, Bank, answer, bank, body, curator, live, start

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]
__all__ = ["bank", "curator"]  # PRAC's fixtures, used here by name


async def test_a_failed_reward_commits_the_answer_and_repairs_once(
    session: AsyncSession, bank: Bank, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = [await live(session, bank) for _ in range(5)]
    out = await start(session, bank, "chapter", node_id=str(bank.free))

    async def broken(*_: object) -> gam.RewardOutcome:
        raise RuntimeError("injected")

    with monkeypatch.context() as patch:
        patch.setattr(gam, "record_answer_rewards", broken)
        got = await answer(session, out["session_id"], body(made[0][1], "ka"), user=bank.student)
    assert (got.reward_pending, got.xp_awarded, got.streak) == (True, 0, None)
    async with session.begin():
        stored = await session.scalar(select(AttemptAnswer.id).where(
            AttemptAnswer.user_id == bank.student, AttemptAnswer.id == got.answer_id))  # fmt: skip
        entry = await session.scalar(select(MistakeEntry.status).where(
            MistakeEntry.user_id == bank.student, MistakeEntry.question_id == made[0][0]))  # fmt: skip
        jobs = (await session.scalars(select(Job).where(Job.kind == repair.KIND))).all()
        rows = (await session.scalars(select(RewardTransaction).where(
            RewardTransaction.user_id == bank.student))).all()  # fmt: skip
        recorded = await session.scalar(select(OutboxEvent.event_type).where(
            OutboxEvent.aggregate_id == got.answer_id))  # fmt: skip
    assert stored is not None
    assert entry == "open"
    assert (len(rows), recorded) == (0, "answer.recorded")
    assert [j.payload for j in jobs] == [{"user_id": str(bank.student),
                                          "answer_id": str(got.answer_id)}]  # fmt: skip
    prac.startup()
    for _ in range(2):  # a retried job awards nothing more
        async with session.begin():
            await repair.handle(JobContext(uuid7(), repair.KIND, "gam", 1, session, NOW),
                                jobs[0].payload)  # fmt: skip
    async with session.begin():
        keys = (await session.scalars(select(RewardTransaction.idempotency_key).where(
            RewardTransaction.user_id == bank.student))).all()  # fmt: skip
        totals = await session.get(UserTotals, bank.student, populate_existing=True)
    assert keys == [gam.reward_keys.answer_attempted(got.answer_id)]
    assert totals is not None
    assert totals.xp_total == 2
