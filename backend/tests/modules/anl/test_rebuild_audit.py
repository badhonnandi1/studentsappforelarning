"""The weekly rebuild audit (07 §C.13, 01 ``rebuild_audits``): a clean sample records no
mismatch; drift in any projection is found, stored with its keys, logged and published."""

from __future__ import annotations

import json
from datetime import UTC, datetime, time, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.core.storage import get_storage
from app.modules import nfr, prac
from app.modules.anl.internal.jobs import audit
from app.modules.anl.internal.models import RebuildAudit, TopicProgress
from app.modules.gam.internal.models import DailyActivity, StreakState, UserTotals
from app.modules.nfr.contracts.jobs import JobContext
from app.modules.nfr.internal.models import OutboxEvent
from app.modules.prac.internal.models import MistakeEntry
from app.shared.dhaka_date import DHAKA
from tests.modules.prac.conftest import NOW, Bank, answer, bank, body, curator, live, start

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]
__all__ = ["bank", "curator"]  # PRAC's fixtures, used by name


async def _practice(session: AsyncSession, bank: Bank) -> None:
    """Two sessions over five questions: the first one wrong once (an open entry), ten
    answers on one day (a counted streak day)."""
    versions = [(await live(session, bank))[1] for _ in range(5)]
    for n, picks in enumerate((["ka", *["ga"] * 4], ["ga"] * 5)):
        out = await start(session, bank, "chapter", node_id=str(bank.free), count=5)
        for i, selected in enumerate(picks):
            at = NOW + timedelta(minutes=10 * n + i)
            await answer(session, out["session_id"], body(versions[i], selected,
                         answered_at=at.isoformat()), user=bank.student, now=at)  # fmt: skip


async def _run(session: AsyncSession, now: datetime) -> RebuildAudit:
    async with session.begin():
        ctx = JobContext(uuid7(), audit.KIND, "maintenance", 1, session, now)
        await audit.handle(ctx, {"bucket": 0, "buckets": 1})
        stmt = select(RebuildAudit).order_by(RebuildAudit.run_at.desc())
        return (await session.scalars(stmt)).first() or pytest.fail("no audit row")


async def test_clean_then_drifted(session: AsyncSession, bank: Bank) -> None:
    prac.startup()
    storage = get_storage()
    await storage.ensure_bucket(storage.settings.s3_bucket_events)
    await _practice(session, bank)
    later = NOW + timedelta(days=2)
    clean = await _run(session, later)
    assert (clean.sample_size, clean.mismatches, clean.details_key) == (1, 0, None)
    user = bank.student
    async with session.begin():
        for stmt in (
            update(TopicProgress).where(TopicProgress.user_id == user).values(correct=1, wrong=9),
            update(MistakeEntry).where(MistakeEntry.user_id == user).values(consecutive_correct=0),
            update(DailyActivity).where(DailyActivity.user_id == user).values(answers_count=1),
            update(UserTotals).where(UserTotals.user_id == user).values(xp_total=1),
            update(StreakState).where(StreakState.user_id == user).values(longest=9),
        ):
            await session.execute(stmt)
    drifted = await _run(session, later + timedelta(minutes=1))
    assert (drifted.sample_size, drifted.mismatches) == (1, 1)
    assert drifted.details_key is not None
    stored = json.loads(await storage.get_object(storage.settings.s3_bucket_events,
                                                 drifted.details_key))  # fmt: skip
    kinds = {d.split(":")[0] for d in stored[0]["differences"]}
    assert kinds == {"topic", "notebook", "day", "totals", "streak"}
    assert stored[0]["user_id"] == str(user)
    async with session.begin():
        event = (await session.scalars(select(OutboxEvent).where(
            OutboxEvent.event_type == "anl.rebuild_mismatch"))).one()  # fmt: skip
        assert event.payload["mismatches"] == 1


def test_weekly_slot_and_bucket() -> None:
    slot = nfr.weekly_dhaka(audit.FRIDAY, time(4), "anl-audit")
    friday = datetime(2026, 11, 27, 4, 0, tzinfo=DHAKA)
    for now in (friday, friday + timedelta(days=6, hours=23)):
        assert slot(now) == ("anl-audit:2026-11-27", friday, friday + timedelta(days=7))
    assert slot(friday - timedelta(minutes=1))[0] == "anl-audit:2026-11-20"
    week = [audit.bucket_of(datetime(2026, 11, 23, tzinfo=UTC) + timedelta(days=d))
            for d in range(7)]  # fmt: skip
    assert len(set(week)) == 1
    assert 0 <= week[0] < audit.BUCKETS
