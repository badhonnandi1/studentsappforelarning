"""The Mistake Notebook (PRAC-05): wrong or skipped adds, two correct in a row clear, a later
wrong reopens; order is by effective time, so a late sync lands where it happened."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.prac.internal.models import MistakeEntry
from app.modules.prac.internal.repositories.attempts import Scored
from app.modules.prac.internal.services import history
from app.modules.prac.internal.services.notebook import _state
from tests.modules.prac.conftest import NOW, Bank, answer, body, live, start

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]


def _seq(*marks: bool | None) -> list[Scored]:
    return [Scored(uuid.uuid4(), NOW + timedelta(minutes=i), m) for i, m in enumerate(marks)]


@pytest.mark.parametrize(
    ("marks", "status", "tail"),
    [
        ((True, True), "none", 2),
        ((False,), "open", 0),
        ((None,), "open", 0),  # a skip counts as wrong
        ((False, True), "open", 1),
        ((False, True, True), "cleared", 2),
        ((False, True, True, False), "open", 0),
        ((True, False, True, True, True), "cleared", 3),
    ],
)
def test_rule(marks: tuple[bool | None, ...], status: str, tail: int) -> None:
    got = _state(_seq(*marks))
    assert (got[0], got[1]) == (status, tail)


def test_cleared_at_is_the_second_correct_answer() -> None:
    seq = _seq(False, True, True, True)
    assert _state(seq)[3] == seq[2].effective_at


async def _entry(session: AsyncSession, bank: Bank) -> MistakeEntry | None:
    async with session.begin():
        return await session.scalar(select(MistakeEntry).where(MistakeEntry.user_id == bank.student)
                                    .execution_options(populate_existing=True))  # fmt: skip


async def _answer_once(
    session: AsyncSession, bank: Bank, qid: uuid.UUID, vid: uuid.UUID, selected: str | None,
    at: datetime = NOW,
) -> None:  # fmt: skip
    out = await start(session, bank, "similar", question_ids=[str(qid)])
    await answer(session, out["session_id"], body(vid, selected), user=bank.student, now=at)


async def test_wrong_adds_two_right_clear_and_wrong_reopens(
    session: AsyncSession, bank: Bank
) -> None:
    qid, vid = await live(session, bank)
    await _answer_once(session, bank, qid, vid, "ga")
    assert await _entry(session, bank) is None  # never wrong: no row
    await _answer_once(session, bank, qid, vid, None, NOW + timedelta(minutes=1))
    entry = await _entry(session, bank)
    assert entry is not None
    assert (entry.status, entry.subject_node_id, entry.first_wrong_at) == (
        "open", bank.subject, NOW + timedelta(minutes=1))  # fmt: skip
    async with session.begin():
        assert await history.open_mistakes(session, bank.student, bank.subject, 10) == [qid]
    for minute in (2, 3):
        await _answer_once(session, bank, qid, vid, "ga", NOW + timedelta(minutes=minute))
    entry = await _entry(session, bank)
    assert entry is not None
    assert (entry.status, entry.consecutive_correct, entry.cleared_at) == (
        "cleared", 2, NOW + timedelta(minutes=3))  # fmt: skip
    await _answer_once(session, bank, qid, vid, "ka", NOW + timedelta(minutes=4))
    entry = await _entry(session, bank)
    assert entry is not None
    assert (entry.status, entry.cleared_at, entry.consecutive_correct) == ("open", None, 0)


async def test_a_late_sync_is_ordered_by_when_it_happened(
    session: AsyncSession, bank: Bank
) -> None:
    qid, vid = await live(session, bank)
    await _answer_once(session, bank, qid, vid, "ka")
    for minute in (10, 11):
        await _answer_once(session, bank, qid, vid, "ga", NOW + timedelta(minutes=minute))
    # a wrong answer made offline at minute 5 arrives last: the two latest are still correct
    out = await start(session, bank, "similar", question_ids=[str(qid)])
    offline = {"last_server_sync": (NOW + timedelta(minutes=4)).isoformat(),
               "monotonic_since_sync_ms": 60_000}  # fmt: skip
    await answer(session, out["session_id"], body(vid, "ka", client=offline), user=bank.student,
                 now=NOW + timedelta(minutes=12))  # fmt: skip
    entry = await _entry(session, bank)
    assert entry is not None
    assert (entry.status, entry.last_answer_at) == ("cleared", NOW + timedelta(minutes=11))


async def test_history_feeds_the_mistakes_session(session: AsyncSession, bank: Bank) -> None:
    made = [await live(session, bank) for _ in range(5)]
    out = await start(session, bank, "chapter", node_id=str(bank.free))
    for _, vid in made:
        await answer(session, out["session_id"], body(vid, "ka"), user=bank.student)
    async with session.begin():
        seen = await history.last_attempts(session, bank.student, [q for q, _ in made])
    assert set(seen) == {q for q, _ in made}
    again = await start(session, bank, "mistakes")
    assert {i["question_id"] for i in again["items"]} == {q for q, _ in made}
