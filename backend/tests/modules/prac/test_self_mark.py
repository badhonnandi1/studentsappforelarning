"""Self-marking a written answer (07 §D.1, 01 §3.9): the one update, the notebook and ANL
follow, the rebuild audit agrees, and the errors (404, 409, 422) and the route's idempotency."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.ids import uuid7
from app.modules import nfr, prac, qb
from app.modules.anl.internal.jobs import audit
from app.modules.anl.internal.models import TopicProgress
from app.modules.auth.internal.models import TrackEnrolment
from app.modules.prac.internal.models import AttemptAnswer, MistakeEntry
from app.modules.prac.internal.models.attempt import SELF_MARKED
from app.modules.prac.internal.schemas.answers import SelfMarkIn
from app.modules.prac.internal.services import self_mark
from tests.modules.prac.conftest import NOW, Bank, actor_for, answer, body, live, start
from tests.support.full_app import OTHER_STUDENT, STUDENT, student_session

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]


async def _written(session: AsyncSession, bank: Bank, user: uuid.UUID | None = None,
                   enrolment: uuid.UUID | None = None) -> tuple[uuid.UUID, qb.QuestionVersionDTO]:  # fmt: skip
    """A CQ (four parts worth 1, 2, 3 and 4) answered by ``user``: (answer id, its version)."""
    qid, cq = await live(session, bank, qtype="cq")
    extra: dict[str, Any] = {"enrolment_id": str(enrolment)} if enrolment else {}
    out = await start(session, bank, "similar", user=user, question_ids=[str(qid)], **extra)
    got = await answer(session, out["session_id"], body(cq, response={"text": "উত্তর"}),
                       user=user or bank.student)  # fmt: skip
    async with session.begin():
        (version,) = await qb.get_versions(session, [cq], include_key=True)
    return got.answer_id, version


def _marks(version: qb.QuestionVersionDTO, *given: str, points: bool = True) -> dict[str, Any]:
    return {"parts": [{"subpart_id": str(p.id), "marks_awarded": m,
                       "rubric_point_ids": [str(r.id) for r in p.rubric] if points else []}
                      for p, m in zip(version.subparts, given, strict=True)]}  # fmt: skip


async def _mark(session: AsyncSession, user: uuid.UUID, answer_id: uuid.UUID,
                marks: dict[str, Any]) -> Any:  # fmt: skip
    idem = nfr.Idem(session, user, None, "POST", "test", b"")
    return await self_mark.self_mark(session, actor_for(user), answer_id,
                                     SelfMarkIn.model_validate(marks), idem)  # fmt: skip


async def _row(session: AsyncSession, user: uuid.UUID, answer_id: uuid.UUID) -> AttemptAnswer:
    async with session.begin():
        stmt = select(AttemptAnswer).where(AttemptAnswer.user_id == user,
                                           AttemptAnswer.id == answer_id)  # fmt: skip
        return (await session.scalars(stmt.execution_options(populate_existing=True))).one()


async def test_full_marks_is_correct_and_projections_follow(
    session: AsyncSession, bank: Bank
) -> None:
    prac.startup()
    answer_id, version = await _written(session, bank)
    out = await _mark(session, bank.student, answer_id, _marks(version, "1", "2", "3", "4"))
    assert out == {"marks_awarded": "10.00", "scoring_source": "self"}
    row = await _row(session, bank.student, answer_id)
    assert (row.is_correct, row.marks_awarded) == (True, Decimal("10.00"))
    assert row.flags & SELF_MARKED
    async with session.begin():
        assert await session.scalar(select(MistakeEntry)) is None
        topic = (await session.scalars(select(TopicProgress).where(
            TopicProgress.user_id == bank.student))).first()  # fmt: skip
        assert topic is not None
        assert topic.correct == 1
        assert await audit.audit_pair(session, bank.student, bank.enrolment, NOW) == []


async def test_lost_marks_keep_it_in_the_notebook(session: AsyncSession, bank: Bank) -> None:
    prac.startup()
    answer_id, version = await _written(session, bank)
    out = await _mark(session, bank.student, answer_id, _marks(version, "1", "2", "2.5", "0",
                                                               points=False))  # fmt: skip
    assert out["marks_awarded"] == "5.50"
    row = await _row(session, bank.student, answer_id)
    assert row.is_correct is False
    async with session.begin():
        entry = (await session.scalars(select(MistakeEntry))).one()
        assert entry.status == "open"
        assert await audit.audit_pair(session, bank.student, bank.enrolment, NOW) == []


async def test_once_owner_only_and_written_only(session: AsyncSession, bank: Bank) -> None:
    answer_id, version = await _written(session, bank)
    full = _marks(version, "1", "2", "3", "4")
    with pytest.raises(NotFoundError):
        await _mark(session, uuid7(), answer_id, full)
    await _mark(session, bank.student, answer_id, full)
    with pytest.raises(ConflictError) as again:
        await _mark(session, bank.student, answer_id, full)
    assert again.value.code == "already_self_marked"
    qid, mcq = await live(session, bank)
    out = await start(session, bank, "similar", question_ids=[str(qid)])
    got = await answer(session, out["session_id"], body(mcq), user=bank.student)
    with pytest.raises(ConflictError) as auto:
        await _mark(session, bank.student, got.answer_id, full)
    assert auto.value.code == "not_self_marked"


@pytest.mark.parametrize(("given", "code"), [
    (("1", "2", "3"), "parts_mismatch"),
    (("1", "2", "3", "4.01"), "marks_out_of_range"),
])  # fmt: skip
async def test_marks_must_fit_the_parts(
    session: AsyncSession, bank: Bank, given: tuple[str, ...], code: str
) -> None:
    answer_id, version = await _written(session, bank)
    marks = {"parts": _marks(version, "1", "2", "3", "4")["parts"][: len(given)]}
    for part, value in zip(marks["parts"], given, strict=True):
        part["marks_awarded"] = value
    with pytest.raises(ValidationAppError) as err:
        await _mark(session, bank.student, answer_id, marks)
    assert err.value.code == code
    assert (await _row(session, bank.student, answer_id)).is_correct is None


async def test_rubric_points_belong_to_their_part(session: AsyncSession, bank: Bank) -> None:
    answer_id, version = await _written(session, bank)
    marks = _marks(version, "1", "2", "3", "4")
    marks["parts"][0]["rubric_point_ids"] = [str(version.subparts[1].rubric[0].id)]
    with pytest.raises(ValidationAppError) as err:
        await _mark(session, bank.student, answer_id, marks)
    assert err.value.code == "unknown_rubric_point"


async def test_route_needs_a_key_and_replays(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock, bank: Bank
) -> None:
    async with session.begin():
        mine = TrackEnrolment(id=uuid7(), user_id=STUDENT, track_id=bank.track_id,
                              syllabus_version_id=bank.version_id, exam_year=NOW.year + 1,
                              version_lang="bn")  # fmt: skip
        session.add(mine)
    answer_id, version = await _written(session, bank, STUDENT, mine.id)
    me = (await student_session(session, STUDENT, clock.now()))[0]
    path, marks = f"/v1/practice/answers/{answer_id}/self-mark", _marks(version, "1", "2", "3", "0")
    unkeyed = await api.post(path, json=marks, headers=me)
    assert unkeyed.status_code == 422, unkeyed.text
    keyed = {**me, "Idempotency-Key": str(uuid.uuid4())}
    first = await api.post(path, json=marks, headers=keyed)
    assert first.status_code == 200, first.text
    assert first.json() == {"marks_awarded": "6.00", "scoring_source": "self"}
    replay = await api.post(path, json=marks, headers=keyed)
    assert (replay.status_code, replay.json()) == (200, first.json())
    assert replay.headers["Idempotent-Replay"] == "true"
    other = (await student_session(session, OTHER_STUDENT, clock.now()))[0]
    hidden = await api.post(
        path, json=marks, headers={**other, "Idempotency-Key": str(uuid.uuid4())}
    )
    assert (hidden.status_code, hidden.json()["error"]["code"]) == (404, "answer_not_found")
    twice = await api.post(path, json=marks, headers={**me, "Idempotency-Key": str(uuid.uuid4())})
    assert (twice.status_code, twice.json()["error"]["code"]) == (409, "already_self_marked")
