"""ANL (07 §E): ancestor upserts, accuracy, study time by Dhaka date, readiness with node
weights, the weak-area threshold of 10, and rebuild equal to the live state."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.modules import anl
from app.modules.anl.internal.models import DailyStudy, TopicProgress
from app.modules.anl.internal.services import dashboard
from app.modules.tax.internal.models import TaxonomyNode
from tests.modules.anl.conftest import NOW, Syllabus, days_ago, fact, record, today
from tests.modules.prac.conftest import actor_for

pytestmark = [pytest.mark.db]


async def _progress(session: AsyncSession, s: Syllabus) -> dict[object, tuple[int, int, str]]:
    async with session.begin():
        rows = (await session.scalars(select(TopicProgress).where(TopicProgress.user_id == s.user)
                .execution_options(populate_existing=True))).all()  # fmt: skip
    return {r.node_id: (r.attempts, r.correct, r.recent) for r in rows}


async def test_an_answer_counts_on_the_node_and_every_ancestor(
    session: AsyncSession, syllabus: Syllabus
) -> None:
    s = syllabus
    await record(session, fact(s, s.a1), fact(s, s.a2, "wrong"), fact(s, s.a2, "skipped"),
                 fact(s, s.b1, "pending", time_spent_ms=5000))  # fmt: skip
    got = await _progress(session, s)
    assert got[s.subject] == (3, 1, "100")
    assert got[s.ch_a] == (3, 1, "100")
    assert (got[s.a1], got[s.a2]) == ((1, 1, "1"), (2, 0, "00"))
    assert got[s.b1] == (0, 0, "")  # a written answer waits for its mark
    async with session.begin():
        day = (await session.scalars(select(DailyStudy))).one()
    assert (day.dhaka_date, day.answers, day.time_spent_ms) == (today(), 4, 8000)


async def test_dashboard_totals_tree_and_study_time(
    session: AsyncSession, syllabus: Syllabus
) -> None:
    s = syllabus
    await record(session, fact(s, s.a1), fact(s, s.a1, "wrong", at=days_ago(6)),
                 fact(s, s.b1, at=days_ago(8), new_session=True))  # fmt: skip
    out = await dashboard.dashboard(session, actor_for(s.user), s.enrolment, NOW)
    assert out["totals"] == {"attempts": 3, "correct": 2, "study_time_ms_7d": 2000,
                             "study_time_ms_30d": 3000}  # fmt: skip
    subject = out["tree"][0]
    assert (subject["node_id"], subject["attempts"], subject["accuracy"]) == (s.subject, 3, 0.6667)
    assert [c["node_id"] for c in subject["children"]] == [s.ch_a, s.ch_b]
    assert subject["children"][0]["children"][1] == {
        "node_id": s.a2, "level": "topic", "name": "phy.a.2", "attempts": 0, "accuracy": None,
        "children": []}  # fmt: skip
    with pytest.raises(NotFoundError):
        await dashboard.dashboard(session, actor_for(s.ch_a), s.enrolment, NOW)


async def test_readiness_weights_chapters_by_marks(
    session: AsyncSession, syllabus: Syllabus
) -> None:
    s = syllabus
    await record(session, fact(s, s.a1))
    out = await dashboard.dashboard(session, actor_for(s.user), s.enrolment, NOW)
    # equal weights: chapter A covers 1 of 2 topics at 100%, chapter B nothing
    assert (out["readiness"]["score"], out["readiness"]["coverage"]) == (25, 0.25)
    async with session.begin():
        for node, weight in ((s.ch_a, 60), (s.ch_b, 40)):
            await session.execute(update(TaxonomyNode).where(TaxonomyNode.id == node)
                                  .values(marks_weight=Decimal(weight)))  # fmt: skip
    out = await dashboard.dashboard(session, actor_for(s.user), s.enrolment, NOW)
    assert out["readiness"] == {"score": 30, "coverage": 0.3, "recent_accuracy": 1.0,
                                "method_version": "readiness-v1"}  # fmt: skip


async def test_weak_areas_need_ten_attempts(session: AsyncSession, syllabus: Syllabus) -> None:
    s = syllabus
    await record(session, *[fact(s, s.a1, "correct" if i < 3 else "wrong") for i in range(10)],
                 *[fact(s, s.a2, "wrong") for _ in range(9)],
                 *[fact(s, s.b1, "correct" if i < 8 else "wrong") for i in range(12)])  # fmt: skip
    out = await dashboard.weak_areas(session, actor_for(s.user), s.enrolment, 5)
    assert [(i["node_id"], i["accuracy"], i["attempts"]) for i in out["items"]] == [
        (s.a1, 0.3, 10), (s.b1, 0.6667, 12)]  # fmt: skip
    assert out["items"][0]["start_session"] == {"kind": "weak_topic", "node_id": s.a1}
    assert (
        len((await dashboard.weak_areas(session, actor_for(s.user), s.enrolment, 1))["items"]) == 1
    )


async def test_rebuild_equals_the_live_state(session: AsyncSession, syllabus: Syllabus) -> None:
    s = syllabus
    facts = [fact(s, s.a1, new_session=True), fact(s, s.a2, "wrong", at=days_ago(1)),
             fact(s, s.b1, "skipped"), fact(s, s.b1, "pending")]  # fmt: skip
    await record(session, *facts)
    async with session.begin():
        assert await anl.rebuild_user(session, s.user, s.enrolment, facts, compare=True) == []
        await session.execute(update(TopicProgress).where(TopicProgress.node_id == s.a2)
                              .values(attempts=5, wrong=5))  # fmt: skip
    async with session.begin():
        found = await anl.rebuild_user(session, s.user, s.enrolment, facts, compare=True)
    assert found == [f"topic:{s.a2}"]
    async with session.begin():
        assert await anl.rebuild_user(session, s.user, s.enrolment, facts) == found
    async with session.begin():
        assert await anl.rebuild_user(session, s.user, s.enrolment, facts, compare=True) == []
    assert (await _progress(session, s))[s.a2] == (1, 0, "0")
