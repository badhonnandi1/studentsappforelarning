"""Answer save (07 §C.4): Learn and Test results, replay, per-user ids, the checks, written
items, flags and the quota."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.ids import uuid7
from app.modules import pay
from app.modules.auth.internal.models import TrackEnrolment
from app.modules.prac.internal.models import AttemptAnswer, MistakeEntry
from app.modules.prac.internal.models.attempt import LATE_SYNC, RAPID_GUESS
from app.modules.prac.internal.services import session_view
from tests.modules.prac.conftest import NOW, Bank, actor_for, answer, body, live, make_paper, start
from tests.support.users import make_user

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]


async def _row(session: AsyncSession, user: uuid.UUID, answer_id: uuid.UUID) -> AttemptAnswer:
    async with session.begin():
        stmt = select(AttemptAnswer).where(AttemptAnswer.user_id == user,
                                           AttemptAnswer.id == answer_id)  # fmt: skip
        return (await session.scalars(stmt)).one()


async def _chapter(
    session: AsyncSession, bank: Bank, n: int = 5
) -> tuple[uuid.UUID, list[uuid.UUID]]:
    made = [(await live(session, bank))[1] for _ in range(n)]
    out = await start(session, bank, "chapter", node_id=str(bank.free))
    return out["session_id"], made


async def _used(session: AsyncSession, user: uuid.UUID) -> int:
    return (await pay.quota_status(session, user, pay.QuotaFeature.QUESTIONS, NOW)).used


async def test_learn_scores_and_reveals_the_key(session: AsyncSession, bank: Bank) -> None:
    sid, made = await _chapter(session, bank)
    right = await answer(session, sid, body(made[0]), user=bank.student)
    assert (right.duplicate, right.is_correct, right.marks_awarded) == (False, True, "1.00")
    assert right.answer_key == {"type": "mcq_single", "correct": ["ga"]}
    wrong = await answer(session, sid, body(made[1], "ka"), user=bank.student)
    assert wrong.is_correct is False
    row = await _row(session, bank.student, right.answer_id)
    assert (row.context, row.effective_source, row.scoring_source) == (
        "practice_learn",
        "receipt",
        "auto",
    )
    assert (row.effective_at, row.track_enrolment_id) == (NOW, bank.enrolment)
    assert await _used(session, bank.student) == 2
    view = await session_view.get(session, actor_for(bank.student), sid, lite=False)
    assert [(a["answer_id"], a["is_correct"]) for a in view["answers"]] == [
        (right.answer_id, True), (wrong.answer_id, False)]  # fmt: skip


async def test_test_mode_returns_only_the_receipt(session: AsyncSession, bank: Bank) -> None:
    made = [(await live(session, bank))[1] for _ in range(3)]
    out = await start(
        session, bank, "past_paper", paper_id=str(await make_paper(session, bank, made))
    )
    got = await answer(session, out["session_id"], body(made[0], "ka"), user=bank.student)
    assert got.model_dump(exclude_unset=True) == {"answer_id": got.answer_id, "duplicate": False}
    assert (await _row(session, bank.student, got.answer_id)).context == "practice_test"
    view = await session_view.get(session, actor_for(bank.student), out["session_id"], lite=False)
    assert view["answers"] == [{"answer_id": got.answer_id, "question_version_id": made[0]}]


async def test_replay_returns_the_stored_row_and_refunds(session: AsyncSession, bank: Bank) -> None:
    sid, made = await _chapter(session, bank)
    first = body(made[0], "ka")
    await answer(session, sid, first, user=bank.student)
    changed = first.model_copy(update={"response": {"selected": ["ga"]}})
    again = await answer(session, sid, changed, user=bank.student)
    assert (again.duplicate, again.answer_id, again.is_correct) == (True, first.answer_id, False)
    assert await _used(session, bank.student) == 1


async def test_the_same_answer_id_from_another_user_is_its_own_row(
    session: AsyncSession, bank: Bank
) -> None:
    sid, made = await _chapter(session, bank)
    async with session.begin():
        other = (await make_user(session)).id
        session.add(TrackEnrolment(id=uuid7(), user_id=other, track_id=bank.track_id,
                                   syllabus_version_id=bank.version_id, exam_year=NOW.year + 1,
                                   version_lang="bn"))  # fmt: skip
    async with session.begin():
        enrolment = await session.scalar(select(TrackEnrolment.id).where(
            TrackEnrolment.user_id == other))  # fmt: skip
    theirs = await start(session, bank, "chapter", node_id=str(bank.free), user=other,
                         enrolment_id=str(enrolment))  # fmt: skip
    shared = body(made[0], "ka")
    mine = await answer(session, sid, shared, user=bank.student)
    got = await answer(session, theirs["session_id"], shared, user=other)
    assert (mine.duplicate, got.duplicate, got.is_correct) == (False, False, False)
    with pytest.raises(NotFoundError):  # and nobody answers into another user's session
        await answer(session, sid, body(made[1]), user=other)


async def test_checks(session: AsyncSession, bank: Bank) -> None:
    sid, made = await _chapter(session, bank)
    _, stranger = await live(session, bank)
    cases = [(body(stranger), NotFoundError, "item_not_in_session"),
             (body(made[0], response={"value": "9"}), ValidationAppError, "invalid_response"),
             (body(made[0], lang="en"), ValidationAppError, "lang_unavailable")]  # fmt: skip
    for request, error, code in cases:
        with pytest.raises(error) as err:
            await answer(session, sid, request, user=bank.student)
        assert err.value.code == code
    await answer(session, sid, body(made[0]), user=bank.student)
    with pytest.raises(ConflictError) as conflict:
        await answer(session, sid, body(made[0]), user=bank.student)
    assert conflict.value.code == "item_already_answered"
    await session_view.abandon(session, actor_for(bank.student), sid, NOW)
    with pytest.raises(ConflictError) as closed:
        await answer(session, sid, body(made[1]), user=bank.student)
    assert closed.value.code == "session_not_open"
    assert await _used(session, bank.student) == 1  # failures are refunded


async def test_time_limit(session: AsyncSession, bank: Bank) -> None:
    for _ in range(5):
        await live(session, bank)
    out = await start(session, bank, "custom", filters={"node_ids": [str(bank.free)], "count": 5,
                      "time_limit_s": 600})  # fmt: skip
    late = NOW + timedelta(minutes=11)
    vid = out["items"][0]["question_version_id"]
    with pytest.raises(ConflictError) as err:
        await answer(session, out["session_id"], body(vid), user=bank.student, now=late)
    assert err.value.code == "time_limit_passed"


async def test_written_items_wait_for_their_self_mark(session: AsyncSession, bank: Bank) -> None:
    qid, cq = await live(session, bank, qtype="cq")
    out = await start(session, bank, "similar", question_ids=[str(qid)])
    got = await answer(session, out["session_id"], body(cq, response={"text": "উত্তর"}),
                       user=bank.student)  # fmt: skip
    row = await _row(session, bank.student, got.answer_id)
    assert (row.context, row.scoring_source, row.is_correct) == ("written_self", "self", None)
    async with session.begin():
        assert await session.scalar(select(MistakeEntry)) is None


async def test_flags_and_a_skewed_wall_clock(session: AsyncSession, bank: Bank) -> None:
    sid, made = await _chapter(session, bank)
    stale = {"last_server_sync": (NOW - timedelta(hours=7)).isoformat(),
             "monotonic_since_sync_ms": 1000}  # fmt: skip
    got = await answer(session, sid, body(made[0], time_spent_ms=500, client=stale,
                                          answered_at="2031-01-01T00:00:00+00:00"),
                       user=bank.student)  # fmt: skip
    row = await _row(session, bank.student, got.answer_id)
    assert row.flags == RAPID_GUESS | LATE_SYNC
    assert (row.effective_at, row.effective_source) == (NOW, "receipt")
    fresh = {"last_server_sync": (NOW - timedelta(minutes=10)).isoformat(),
             "monotonic_since_sync_ms": 60_000}  # fmt: skip
    got = await answer(session, sid, body(made[1], client=fresh), user=bank.student)
    row = await _row(session, bank.student, got.answer_id)
    assert (row.effective_at, row.effective_source, row.flags) == (
        NOW - timedelta(minutes=9), "device", 0)  # fmt: skip
