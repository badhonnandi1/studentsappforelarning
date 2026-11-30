"""The answer transaction (07 §C.4 steps 4–7): one answer writes the notebook, ANL progress, the
ledger and the ``answer.recorded`` event together; a repeat within 24 h earns nothing and is
flagged on the answer."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.anl.internal.models import TopicProgress
from app.modules.gam.internal.models import RewardTransaction
from app.modules.nfr.internal.models import OutboxEvent
from app.modules.prac.internal.models import AttemptAnswer, MistakeEntry
from app.modules.prac.internal.models.attempt import REPEAT_SUPPRESSED
from tests.modules.prac.conftest import NOW, Bank, answer, body, live, start

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]
RECORDED_FIELDS = {"answer_id", "context", "session_id", "question_id", "question_version_id",
                   "topic_node_ids", "is_correct", "marks_awarded", "time_spent_ms",
                   "effective_dhaka_date", "rapid_guess"}  # fmt: skip


async def _session_with(session: AsyncSession, bank: Bank) -> str:
    out = await start(session, bank, "chapter", node_id=str(bank.free), count=5)
    return str(out["session_id"])


async def test_a_wrong_answer_writes_every_projection_and_event(
    session: AsyncSession, bank: Bank
) -> None:
    made = [await live(session, bank) for _ in range(5)]
    sid = await _session_with(session, bank)
    question, version = made[0]
    got = await answer(session, sid, body(version, "ka"), user=bank.student)
    assert (got.is_correct, got.xp_awarded, got.reward_pending) == (False, 2, False)
    assert got.goal == {"dhaka_date": NOW.date().isoformat(), "xp": 2, "goal_xp": 50,
                        "reached": False}  # fmt: skip
    async with session.begin():
        entry = await session.get(MistakeEntry, (bank.student, question))
        progress = {r.node_id: (r.attempts, r.wrong) for r in (await session.scalars(
            select(TopicProgress).where(TopicProgress.user_id == bank.student))).all()}  # fmt: skip
        ledger = (await session.scalars(select(RewardTransaction).where(
            RewardTransaction.user_id == bank.student))).all()  # fmt: skip
        events = (await session.scalars(select(OutboxEvent).where(
            OutboxEvent.user_id == bank.student))).all()  # fmt: skip
    assert entry is not None
    assert entry.status == "open"
    assert progress == {bank.free: (1, 1), bank.subject: (1, 1)}
    assert [(r.reason_code, r.amount) for r in ledger] == [("answer_attempted", 2)]
    recorded = next(e for e in events if e.event_type == "answer.recorded")
    assert set(recorded.payload) == RECORDED_FIELDS
    assert recorded.payload["topic_node_ids"] == [str(bank.free), str(bank.subject)]
    assert recorded.occurred_at == got.effective_at
    assert sorted(e.event_type for e in events) == ["answer.recorded", "reward.granted"]


async def test_a_repeat_within_a_day_earns_nothing_and_is_flagged(
    session: AsyncSession, bank: Bank
) -> None:
    made = [await live(session, bank) for _ in range(5)]
    _, version = made[0]
    first = await answer(session, await _session_with(session, bank), body(version),
                         user=bank.student)  # fmt: skip
    later = NOW + timedelta(hours=3)
    again = await answer(session, await _session_with(session, bank),
                         body(version, answered_at=later.isoformat()), user=bank.student,
                         now=later)  # fmt: skip
    assert (first.xp_awarded, again.xp_awarded) == (5, 0)
    async with session.begin():
        flags = await session.scalar(select(AttemptAnswer.flags).where(
            AttemptAnswer.user_id == bank.student, AttemptAnswer.id == again.answer_id))  # fmt: skip
    assert flags is not None
    assert flags & REPEAT_SUPPRESSED
