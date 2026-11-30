"""Practice rescoring after a key correction (07 §C.1 step 11, §B.4; v2 §5.5): adjustments
across partitions, one +3 per newly correct answer, the notebook and ANL recomputed both
ways, XP never taken back, one notice per affected user, and a run killed mid-way that
resumes from its cursor without repeating work."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules import nfr
from app.modules.anl.internal.models import TopicProgress
from app.modules.cms.internal.models import Correction
from app.modules.plan.internal.models import Notification
from app.modules.prac.internal.jobs import rescore_correction as job
from app.modules.prac.internal.models import MistakeEntry, ScoreAdjustment
from app.modules.prac.internal.services import adjustments
from tests.modules.prac.conftest import NOW, Bank, answer, body, live
from tests.modules.prac.rescore_rig import chapter, run, student, successor, xp

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]
KHA = {"correct": ["kha"]}


async def _answered(session: AsyncSession, bank: Bank, picks: list[str]) -> Any:
    """One live question answered once per pick, each by a different student."""
    qid, vid = await live(session, bank)
    for _ in range(4):
        await live(session, bank)
    users = []
    for pick in picks:
        user, enrolment = await student(session, bank)
        sid = await chapter(session, bank, user, enrolment)
        await answer(session, sid, body(vid, pick), user=user)
        users.append(user)
    return qid, vid, users


async def _rows(session: AsyncSession, model: Any, *where: Any) -> list[Any]:
    async with session.begin():
        stmt = select(model).where(*where).execution_options(populate_existing=True)
        return list((await session.scalars(stmt)).all())


async def _correction(session: AsyncSession, old: uuid.UUID) -> Correction:
    async with session.begin():
        return (await session.scalars(select(Correction)
                                      .where(Correction.old_version_id == old)
                                      .execution_options(populate_existing=True))).one()  # fmt: skip


async def _progress(session: AsyncSession, bank: Bank, user: uuid.UUID) -> tuple[int, int]:
    rows = await _rows(session, TopicProgress, TopicProgress.user_id == user,
                       TopicProgress.node_id == bank.free)  # fmt: skip
    return rows[0].correct, rows[0].wrong


async def test_upward_correction_rewards_once_and_clears_notebook(
    session: AsyncSession, bank: Bank
) -> None:
    qid, vid, users = await _answered(session, bank, ["kha"] * 4)
    before = {u: await xp(session, u) for u in users}
    open_before = await _rows(session, MistakeEntry, MistakeEntry.question_id == qid)
    assert {e.status for e in open_before} == {"open"}
    assert {await _progress(session, bank, u) for u in users} == {(0, 1)}
    new = await successor(session, vid, KHA)
    await run(session)
    rows = await _rows(session, ScoreAdjustment, ScoreAdjustment.user_id.in_(users))
    assert sorted(a.user_id for a in rows) == sorted(users)
    assert {(a.old_is_correct, a.new_is_correct) for a in rows} == {(False, True)}
    for u in users:
        assert await xp(session, u) - before[u] == 3
        assert await xp(session, u, "key_correction") == 3
        assert await _progress(session, bank, u) == (1, 0)
    after = await _rows(session, MistakeEntry, MistakeEntry.question_id == qid)
    assert "open" not in {e.status for e in after}
    notes = await _rows(session, Notification, Notification.template_code == "prac.correction")
    assert sorted(n.user_id for n in notes) == sorted(users)
    row = await _correction(session, vid)
    assert (row.new_version_id, row.rescoring_status) == (new, "done")
    assert (row.processed, row.changed, row.affected_users) == (4, 4, 4)
    assert row.finished_at is not None
    # A replay from the first cursor writes nothing twice.
    async with session.begin():
        payload = job.first_payload(row.id, row.question_id, row.old_version_id,
                                    row.new_version_id)  # fmt: skip
        await nfr.enqueue(session, job.KIND, payload, now=NOW, queue=job.QUEUE,
                          dedupe_key=f"replay:{uuid7()}")  # fmt: skip
    await run(session)
    assert len(await _rows(session, ScoreAdjustment, ScoreAdjustment.user_id.in_(users))) == 4
    assert {await xp(session, u, "key_correction") for u in users} == {3}
    notes = await _rows(session, Notification, Notification.template_code == "prac.correction")
    assert len(notes) == 4


async def test_downward_correction_keeps_xp_and_resumes_after_a_kill(
    session: AsyncSession, bank: Bank, monkeypatch: pytest.MonkeyPatch
) -> None:
    qid, vid, users = await _answered(session, bank, ["ga", "ga", "ga"])
    before = {u: await xp(session, u) for u in users}
    assert {await _progress(session, bank, u) for u in users} == {(1, 0)}
    await successor(session, vid, KHA)
    monkeypatch.setattr(job, "BATCH", 1)
    real, calls = adjustments.apply_adjustments, {"n": 0}

    async def dying(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("worker killed")
        return await real(*args, **kwargs)

    monkeypatch.setattr(job, "apply_adjustments", dying)
    with pytest.raises(RuntimeError, match="worker killed"):
        await run(session)
    async with session.begin():
        done = await session.scalar(select(func.count()).select_from(ScoreAdjustment)
                                    .where(ScoreAdjustment.user_id.in_(users)))  # fmt: skip
    assert done == 1  # the killed batch rolled back whole
    await run(session)
    rows = await _rows(session, ScoreAdjustment, ScoreAdjustment.user_id.in_(users))
    assert {(a.old_is_correct, a.new_is_correct) for a in rows} == {(True, False)}
    assert len(rows) == 3
    for u in users:
        assert await xp(session, u) == before[u]
        assert await xp(session, u, "key_correction") == 0
        assert await _progress(session, bank, u) == (0, 1)
    entries = await _rows(session, MistakeEntry, MistakeEntry.question_id == qid)
    assert sorted(e.user_id for e in entries) == sorted(users)
    assert {e.status for e in entries} == {"open"}
    row = await _correction(session, vid)
    assert (row.rescoring_status, row.processed, row.changed, row.affected_users) == (
        "done", 3, 3, 3)  # fmt: skip


async def _same_partition(session: AsyncSession, n: int) -> list[uuid.UUID]:
    """``n`` new user ids whose answers land in one hash partition."""
    found: dict[int, list[uuid.UUID]] = {}
    stmt = text("SELECT r FROM generate_series(0, 63) r WHERE satisfies_hash_partition("
                "'practice.attempt_answers'::regclass, 64, r, CAST(:u AS uuid))")  # fmt: skip
    async with session.begin():
        while True:
            user = uuid7()
            group = found.setdefault(int(await session.scalar(stmt, {"u": user}) or 0), [])
            group.append(user)
            if len(group) == n:
                return group


async def test_a_run_takes_at_most_users_learners(
    session: AsyncSession, bank: Bank, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, vid = await live(session, bank)
    for _ in range(4):
        await live(session, bank)
    users = await _same_partition(session, 3)
    for user_id in users:
        user, enrolment = await student(session, bank, user_id)
        await answer(session, await chapter(session, bank, user, enrolment), body(vid, "kha"),
                     user=user)  # fmt: skip
    monkeypatch.setattr(job, "USERS", 1)
    seen: list[int] = []
    real = adjustments.apply_adjustments

    async def counted(s: AsyncSession, r: Any, rows: list[Any], now: Any) -> Any:
        seen.append(len({row.user_id for row in rows}))
        return await real(s, r, rows, now)

    monkeypatch.setattr(job, "apply_adjustments", counted)
    await successor(session, vid, KHA)
    await run(session)
    assert seen == [1, 1, 1]
    assert {await xp(session, u, "key_correction") for u in users} == {3}
    row = await _correction(session, vid)
    assert (row.rescoring_status, row.processed, row.changed) == ("done", 3, 3)
