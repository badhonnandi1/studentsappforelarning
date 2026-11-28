"""v2 §5.5 exactly (07 §E, F.1 #2): an offline answer at 23:58, synced at 00:05 twice, its key
corrected on 28 November.

Streak 6 through Wed 25 Nov and four answers on Thu 26 Nov; the fifth, picked খ (``kha``)
offline at 23:58 against the key গ (``ga``), syncs Fri 27 Nov 00:05 and again with the same
``answer_id``. On Sat 28 Nov the key becomes খ. Result: one attempt, 5 XP from the answer
(2 attempted, then +3 ``key_correction``), streak 7 with 26 Nov counted; the 2 XP fall in the
board week Sat 21 to Fri 27 Nov (by ``recorded_at``) and the +3 in the next; the notebook entry
is cleared and topic progress recomputed. Friday's 06:00 settlement runs between the two. The correction runs ``apply_adjustments`` directly
at the rig's calendar date (the job's relay path is ``test_rescore_correction``).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.core.ids import uuid7
from app.modules.anl.internal.models import TopicProgress
from app.modules.gam.contracts import reward_keys
from app.modules.gam.internal.boards import keys
from app.modules.gam.internal.models import RewardTransaction, StreakDay, StreakState
from app.modules.gam.internal.services import settle_job
from app.modules.nfr.contracts.jobs import JobContext
from app.modules.prac.internal.models import AttemptAnswer, MistakeEntry
from app.modules.prac.internal.repositories import rescoring
from app.modules.prac.internal.services.adjustments import Rescore, apply_adjustments
from tests.modules.gam.clock_rig import FRI, SAT, THU, WED, Rig, rig
from tests.modules.gam.conftest import dhaka, seed
from tests.modules.prac.conftest import bank, curator

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]
__all__ = ["bank", "curator", "rig"]  # fixtures, used by name
SAT_21 = date(2026, 11, 21)  # the board week Sat 21 to Fri 27 Nov


async def _ledger(rig: Rig, prefix: str) -> list[RewardTransaction]:
    t = RewardTransaction
    async with rig.session.begin():
        stmt = select(t).where(t.user_id == rig.bank.student, t.idempotency_key.startswith(prefix))
        return list((await rig.session.scalars(stmt)).all())


async def _correct(rig: Rig) -> None:
    """Sat 28 Nov: the key of version 4 becomes খ and its answers are rescored."""
    version = rig.versions[4]
    async with rig.session.begin():
        rows = [row for part in range(rescoring.MODULUS)
                for row in await rescoring.batch(rig.session, version, part, None, 1000)]  # fmt: skip
        question = await rig.session.scalar(select(AttemptAnswer.question_id)
                                            .where(AttemptAnswer.question_version_id == version))  # fmt: skip
        assert question is not None
        r = Rescore(uuid7(), question, "mcq_single", {"correct": ["kha"]}, Decimal(1))
        applied = await apply_adjustments(rig.session, r, rows, dhaka(SAT, 10, 0))
    assert applied.changed == 1


async def test_offline_answer_double_sync_and_corrected_key(rig: Rig) -> None:
    me = rig.bank.student
    await seed(rig.session, me, length=6, settled=WED, counted=(WED,))
    sid = await rig.open()
    await rig.day(sid, THU, n=4)
    answer_id = uuid7()
    first = await rig.send(sid, 4, device=dhaka(THU, 23, 58), received=dhaka(FRI, 0, 5),
                           selected="kha", answer_id=answer_id)  # fmt: skip
    again = await rig.send(sid, 4, device=dhaka(THU, 23, 58), received=dhaka(FRI, 0, 5),
                           selected="kha", answer_id=answer_id)  # fmt: skip
    assert (first.duplicate, first.is_correct, again.duplicate) == (False, False, True)
    assert first.streak is not None
    assert first.streak["length"] == 7
    row = await rig.stored(answer_id)
    assert (row.effective_at, row.effective_dhaka_date) == (dhaka(THU, 23, 58), THU)
    async with rig.session.begin():
        attempts = await rig.session.scalar(select(func.count()).select_from(AttemptAnswer)
                                            .where(AttemptAnswer.question_version_id == rig.versions[4]))  # fmt: skip
        entry = await rig.session.get(MistakeEntry, (me, row.question_id))
        assert entry is not None
        assert entry.status == "open"
    assert attempts == 1
    (attempted,) = await _ledger(rig, reward_keys.answer_attempted(answer_id))
    assert (attempted.amount, attempted.effective_dhaka_date) == (2, THU)
    assert attempted.recorded_at == dhaka(FRI, 0, 5)
    assert await _ledger(rig, reward_keys.answer_correct(answer_id)) == []

    async with rig.session.begin():  # Friday's 06:00 settlement counts Thursday
        await settle_job.handle(JobContext(uuid7(), settle_job.KIND, "gam", 1, rig.session,
                                           dhaka(FRI, 6, 0)), {})  # fmt: skip
    await _correct(rig)
    (plus,) = await _ledger(rig, f"xp:key_correction:{answer_id}:")
    assert (plus.amount, plus.reason_code, plus.recorded_at) == (3, "key_correction",
                                                                  dhaka(SAT, 10, 0))  # fmt: skip
    assert attempted.amount + plus.amount == 5
    week = keys.period_of("weekly", attempted.recorded_at)
    assert week.key == keys.period_of("weekly", dhaka(SAT_21)).key
    assert (
        keys.period_of("weekly", plus.recorded_at).key == keys.period_of("weekly", dhaka(SAT)).key
    )
    assert keys.period_of("weekly", plus.recorded_at).key != week.key
    async with rig.session.begin():
        streak = await rig.session.get(StreakState, me, populate_existing=True)
        day = await rig.session.get(StreakDay, (me, THU), populate_existing=True)
        entry = await rig.session.get(MistakeEntry, (me, row.question_id), populate_existing=True)
        topic = (await rig.session.scalars(select(TopicProgress).where(
            TopicProgress.user_id == me, TopicProgress.node_id == rig.bank.free))).one()  # fmt: skip
    assert streak is not None
    assert streak.current_length == 7
    assert day is not None
    assert day.status == "counted"
    assert entry is not None
    assert entry.status == "cleared"
    assert (topic.correct, topic.wrong) == (5, 0)
