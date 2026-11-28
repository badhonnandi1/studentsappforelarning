"""07 §C.6.1, §E: one set of answers through the answer transaction, through
``gam.repair_from_answer`` and through ``rebuild_totals`` yields identical ledger keys and
amounts (extended in B5 with the exam consumer).

Two learners give the same answers with the same answer ids (ids are per user): one through
the live transaction, one with GAM failing in its savepoint and repaired by the job. The
scenario covers a wrong answer, corrects, the daily goal, repeats past 24 h and a cleared
mistake.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules import gam, prac, qb
from app.modules.auth.internal.models import TrackEnrolment
from app.modules.gam.internal.models import RewardTransaction, UserTotals
from app.modules.gam.internal.services import repair
from app.modules.gam.internal.services.rebuild import REASONS
from app.modules.nfr.contracts.jobs import JobContext
from app.modules.nfr.internal.models import Job
from app.modules.prac.internal.services import reward_context
from tests.modules.prac.conftest import NOW, Bank, answer, bank, body, curator, live, start
from tests.support.users import make_user

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]
__all__ = ["bank", "curator"]  # PRAC's fixtures, used by name
PLAN = [(0, 0, "ka"), *((0, i, "ga") for i in range(1, 11)), (25, 0, "ga"), (50, 0, "ga")]


async def _learner(session: AsyncSession, bank: Bank) -> tuple[uuid.UUID, uuid.UUID]:
    async with session.begin():
        user = (await make_user(session)).id
        row = TrackEnrolment(id=uuid7(), user_id=user, track_id=bank.track_id,
                             syllabus_version_id=bank.version_id, exam_year=NOW.year + 1,
                             version_lang="bn")  # fmt: skip
        session.add(row)
    return user, row.id


async def _answer_all(session: AsyncSession, bank: Bank, versions: list[uuid.UUID],
                      ids: list[uuid.UUID], user: uuid.UUID, enrolment: uuid.UUID) -> None:  # fmt: skip
    sessions: dict[int, str] = {}
    for n, (hours, i, selected) in enumerate(PLAN):
        if hours not in sessions:
            out = await start(session, bank, "chapter", node_id=str(bank.free), user=user,
                              enrolment_id=str(enrolment), count=len(versions))  # fmt: skip
            sessions[hours] = out["session_id"]
        at = NOW + timedelta(hours=hours, minutes=n)
        await answer(session, sessions[hours], body(versions[i], selected, answer_id=str(ids[n]),
                     answered_at=at.isoformat()), user=user, now=at)  # fmt: skip


async def _ledger(session: AsyncSession, user: uuid.UUID) -> dict[str, int]:
    async with session.begin():
        rows = await session.execute(select(RewardTransaction.idempotency_key,
                                            RewardTransaction.amount).where(
            RewardTransaction.user_id == user, RewardTransaction.reason_code.in_(REASONS)))  # fmt: skip
        return {key: amount for key, amount in rows}  # noqa: C416


async def test_transaction_repair_and_rebuild_agree(
    session: AsyncSession, bank: Bank, monkeypatch: pytest.MonkeyPatch
) -> None:
    versions = [(await live(session, bank))[1] for _ in range(11)]
    ids = [uuid7() for _ in PLAN]
    (live_user, live_enrolment), (repaired, repaired_enrolment) = (
        await _learner(session, bank), await _learner(session, bank))  # fmt: skip
    await _answer_all(session, bank, versions, ids, live_user, live_enrolment)

    async def broken(*_: object) -> gam.RewardOutcome:
        raise RuntimeError("injected")

    with monkeypatch.context() as patch:
        patch.setattr(gam, "record_answer_rewards", broken)
        await _answer_all(session, bank, versions, ids, repaired, repaired_enrolment)
    prac.startup()
    async with session.begin():
        jobs = (await session.scalars(select(Job).where(Job.kind == repair.KIND)
                                      .order_by(Job.created_at, Job.id))).all()  # fmt: skip
        payloads = [j.payload for j in jobs]
    assert len(payloads) == len(PLAN)
    for payload in payloads:  # the queue's order: the order the answers were saved
        async with session.begin():
            await repair.handle(JobContext(uuid7(), repair.KIND, "gam", 1, session,
                                           NOW + timedelta(hours=51)), payload)  # fmt: skip
    keys = await _ledger(session, live_user)
    async with session.begin():
        facts = await reward_context.for_user(session, live_user)
        rebuilt = await gam.rebuild_totals(session, live_user, facts, NOW + timedelta(hours=51),
                                           compare=True)  # fmt: skip
    assert keys == await _ledger(session, repaired) == rebuilt.keys
    # day 1: 2 + 10 x 5 = 52 >= goal 50, +10; day 2: 5 (25 h > the 24 h repeat window);
    # day 3: 5 + 5 for the clear (two correct in a row) = 77
    assert (rebuilt.missing, rebuilt.extra, rebuilt.xp_total) == (frozenset(), frozenset(), 77)
    assert gam.reward_keys.daily_goal(NOW.date()) in keys
    async with session.begin():  # a drifted total is reset from the ledger
        await session.execute(update(UserTotals).where(UserTotals.user_id == repaired)
                              .values(xp_total=999, level=9))  # fmt: skip
        facts = await reward_context.for_user(session, repaired)
        await gam.rebuild_totals(session, repaired, facts, NOW + timedelta(hours=51))
    async with session.begin():
        row = await session.get(UserTotals, repaired, populate_existing=True)
        assert row is not None
        assert (row.xp_total, row.level) == (77, 1)  # level 2 starts at 50*2*1 = 100
    assert gam.reward_keys.mistake_cleared(await _question(session, versions[0])) in keys


async def _question(session: AsyncSession, version: uuid.UUID) -> uuid.UUID:
    async with session.begin():
        return (await qb.get_versions(session, [version]))[0].question_id
