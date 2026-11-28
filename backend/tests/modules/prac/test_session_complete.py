"""Session completion (07 §B.4, §D.1 ``:complete``): the stored summary, the +10 in a savepoint,
``session.completed``, Test-mode results, and the errors."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.core.ids import uuid7
from app.modules import gam
from app.modules.gam.internal.models import RewardTransaction
from app.modules.gam.internal.services import session_rewards
from app.modules.nfr.contracts.jobs import JobContext
from app.modules.nfr.internal.models import Job, OutboxEvent
from app.modules.prac.internal.services import session_complete, session_view
from tests.modules.prac.conftest import NOW, Bank, actor_for, answer, body, live, start
from tests.support.users import make_user

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]
LATER = NOW + timedelta(minutes=5)
COMPLETED_FIELDS = {"session_id", "kind", "mode", "item_count", "answered", "correct", "wrong",
                    "skipped", "score", "xp_earned", "completed_dhaka_date"}  # fmt: skip


async def _answered(session: AsyncSession, bank: Bank, picks: list[str], items: int = 6,
                    kind: str = "chapter", **fields: Any) -> dict[str, Any]:  # fmt: skip
    for _ in range(items):
        await live(session, bank)
    out = await start(
        session, bank, kind, **(fields or {"node_id": str(bank.free), "count": items})
    )
    for item, pick in zip(out["items"], picks, strict=False):
        await answer(session, out["session_id"], body(item["question_version_id"], pick),
                     user=bank.student)  # fmt: skip
    return out


async def _complete(session: AsyncSession, bank: Bank, sid: Any) -> dict[str, Any]:
    return await session_complete.complete(session, actor_for(bank.student), sid, LATER)


async def test_learn_summary_reward_event_and_replay(session: AsyncSession, bank: Bank) -> None:
    out = await _answered(session, bank, ["ga", "ga", "ga", "ga", "ka"])
    got = await _complete(session, bank, out["session_id"])
    assert got == {"score": 67, "correct": 4, "wrong": 1, "skipped": 1, "xp_earned": 32,
                   "streak": {"length": 1, "counted_today": True},
                   "goal": {"xp": 32, "target": 50, "reached": False},
                   "next": {"kind": "review_mistakes", "node_id": str(bank.subject)}}  # fmt: skip
    assert await _complete(session, bank, out["session_id"]) == got  # stored, 200 again
    async with session.begin():
        reasons = (await session.scalars(select(RewardTransaction.reason_code).where(
            RewardTransaction.user_id == bank.student))).all()  # fmt: skip
        event = await session.scalar(select(OutboxEvent).where(
            OutboxEvent.event_type == "session.completed"))  # fmt: skip
    assert reasons.count("session_completed") == 1
    assert event is not None
    assert set(event.payload) == COMPLETED_FIELDS
    assert (event.payload["answered"], event.payload["xp_earned"]) == (5, 32)


async def test_short_session_and_test_mode_results(session: AsyncSession, bank: Bank) -> None:
    out = await _answered(session, bank, ["ga", "ga", "ka"], items=5, kind="custom", mode="test",
                          filters={"node_ids": [str(bank.free)], "count": 5,
                                   "negative_marking": {"enabled": True, "per_wrong": 0.5}})  # fmt: skip
    got = await _complete(session, bank, out["session_id"])
    assert (got["correct"], got["wrong"], got["skipped"], got["xp_earned"]) == (2, 1, 2, 12)
    assert (Decimal(got["marks"]), Decimal(got["negative_loss"])) == (
        Decimal("1.5"),
        Decimal("0.5"),
    )
    results = got["results"]
    assert [r["is_correct"] for r in results] == [True, True, False]
    assert [r["xp_awarded"] for r in results] == [5, 5, 2]
    assert all(r["answer_key"] for r in results)


async def test_abandoned_and_foreign_sessions(session: AsyncSession, bank: Bank) -> None:
    out = await _answered(session, bank, [])
    async with session.begin():
        stranger = (await make_user(session)).id
    with pytest.raises(NotFoundError):
        await session_complete.complete(session, actor_for(stranger), out["session_id"], LATER)
    await session_view.abandon(session, actor_for(bank.student), out["session_id"], LATER)
    with pytest.raises(ConflictError) as err:
        await _complete(session, bank, out["session_id"])
    assert err.value.code == "session_not_open"


async def test_a_failed_reward_is_pending_then_repaired_once(
    session: AsyncSession, bank: Bank, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = await _answered(session, bank, ["ga"] * 5)

    async def broken(*_: object) -> gam.SessionReward:
        raise RuntimeError("injected")

    with monkeypatch.context() as patch:
        patch.setattr(gam, "record_session_completed", broken)
        got = await _complete(session, bank, out["session_id"])
    assert (got["reward_pending"], got["xp_earned"]) == (True, 25)
    async with session.begin():
        job = await session.scalar(select(Job).where(Job.kind == session_rewards.KIND))
    assert job is not None
    for _ in range(2):  # a retried job awards nothing twice
        async with session.begin():
            await session_rewards.handle(JobContext(uuid7(), job.kind, "gam", 1, session, LATER),
                                         job.payload)  # fmt: skip
    async with session.begin():
        xp = await gam.session_xp(session, bank.student, out["session_id"], [])
        summary = await gam.get_summary(session, bank.student, LATER)
    assert (xp, summary["xp_total"]) == (10, 35)
