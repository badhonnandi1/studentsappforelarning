"""Session start (07 §C.5): the lesson rule, the other kinds, replay, access and bank errors,
and abandon."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.modules import pay
from app.modules.auth.internal.models import TrackEnrolment
from app.modules.prac.internal.models import PracticeSession, SessionItem
from app.modules.prac.internal.services import session_view
from tests.modules.pay.conftest import make_product
from tests.modules.prac.conftest import NOW, Bank, actor_for, live, make_paper, start
from tests.support.users import make_user

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]


def versions(out: dict[str, object]) -> list[uuid.UUID]:
    return [i["question_version_id"] for i in out["items"]]  # type: ignore[attr-defined]


async def test_lesson_fills_recall_application_and_past_paper_slots(
    session: AsyncSession, bank: Bank
) -> None:
    _, recall = await live(session, bank, bloom_level="knowledge", difficulty_author=4)
    apps = [(await live(session, bank, bloom_level="application"))[1] for _ in range(4)]
    _, board = await live(session, bank, source={"kind": "board", "board": "dhaka", "year": 2023})
    for _ in range(3):
        await live(session, bank)
    out = await start(session, bank, "lesson", node_id=str(bank.free))
    got = versions(out)
    assert (out["mode"], out["kind"], out["status"]) == ("learn", "lesson", "open")
    assert 5 <= len(got) <= 8
    assert got[0] == recall
    assert set(got[1:4]) <= set(apps)
    assert board in got
    assert [i["position"] for i in out["items"]] == list(range(1, len(got) + 1))


async def test_replay_returns_the_same_session(session: AsyncSession, bank: Bank) -> None:
    for _ in range(6):
        await live(session, bank)
    client = str(uuid.uuid4())
    first = await start(session, bank, "chapter", node_id=str(bank.free), client_session_id=client)
    again = await start(session, bank, "chapter", node_id=str(bank.free), client_session_id=client)
    assert again["session_id"] == first["session_id"]
    assert versions(again) == versions(first)
    async with session.begin():
        count = await session.scalar(select(func.count()).select_from(PracticeSession))
    assert count == 1


async def test_paid_content_needs_an_upgrade(session: AsyncSession, bank: Bank) -> None:
    for _ in range(5):
        await live(session, bank, bank.paid)
    offer = await make_product(session, ("track", bank.track_id, None))
    with pytest.raises(ForbiddenError) as err:
        await start(session, bank, "chapter", node_id=str(bank.paid))
    assert err.value.details == {"upgrade": [str(offer)]}
    async with session.begin():
        await pay.grant(session, user_id=bank.student, product_id=offer, source="admin",
                        source_ref=None, now=NOW)  # fmt: skip
    await pay.invalidate_access(bank.student)
    assert len(versions(await start(session, bank, "chapter", node_id=str(bank.paid)))) == 5


async def test_too_few_questions_is_422(session: AsyncSession, bank: Bank) -> None:
    for _ in range(3):
        await live(session, bank)
    with pytest.raises(ValidationAppError) as err:
        await start(session, bank, "chapter", node_id=str(bank.free))
    assert (err.value.code, err.value.details) == ("too_few_candidates", {"available": 3})


async def test_enrolment_and_node_checks(session: AsyncSession, bank: Bank) -> None:
    async with session.begin():
        stranger = (await make_user(session)).id
    with pytest.raises(NotFoundError) as err:
        await start(session, bank, "chapter", node_id=str(bank.free), user=stranger)
    assert err.value.code == "enrolment_not_found"
    with pytest.raises(NotFoundError) as err:
        await start(session, bank, "chapter", node_id=str(uuid.uuid4()))
    assert err.value.code == "node_not_found"
    async with session.begin():
        await session.execute(update(TrackEnrolment).where(TrackEnrolment.id == bank.enrolment)
                              .values(status="closed", closed_at=NOW))  # fmt: skip
    with pytest.raises(ConflictError) as conflict:
        await start(session, bank, "chapter", node_id=str(bank.free))
    assert conflict.value.code == "enrolment_inactive"


async def test_past_paper_keeps_paper_order_in_test_mode(session: AsyncSession, bank: Bank) -> None:
    made = [(await live(session, bank))[1] for _ in range(3)]
    paper = await make_paper(session, bank, list(reversed(made)))
    out = await start(session, bank, "past_paper", paper_id=str(paper))
    assert versions(out) == list(reversed(made))
    assert (out["mode"], out["time_limit_s"]) == ("test", 25 * 60)
    draft = await make_paper(session, bank, made, status="draft")
    with pytest.raises(NotFoundError):
        await start(session, bank, "past_paper", paper_id=str(draft))


async def test_similar_keeps_the_given_order_and_custom_applies_filters(
    session: AsyncSession, bank: Bank
) -> None:
    made = [await live(session, bank, difficulty_author=d) for d in (1, 2, 3, 4, 5, 5)]
    asked = [q for q, _ in reversed(made)][:3]
    out = await start(session, bank, "similar", question_ids=[str(q) for q in asked])
    assert [i["question_id"] for i in out["items"]] == asked
    out = await start(session, bank, "custom", filters={"node_ids": [str(bank.free)], "count": 5,
                      "difficulty": [1, 2, 3, 4, 5], "time_limit_s": 600,
                      "negative_marking": {"enabled": True, "per_wrong": 0.5}})  # fmt: skip
    assert len(out["items"]) == 5
    assert (out["time_limit_s"], str(out["negative_marking"])) == (600, "0.5")


async def test_mistakes_needs_history(session: AsyncSession, bank: Bank) -> None:
    with pytest.raises(ValidationAppError) as err:  # no attempts yet (step 3)
        await start(session, bank, "mistakes")
    assert err.value.code == "too_few_candidates"


async def test_owner_reads_and_abandons(session: AsyncSession, bank: Bank) -> None:
    for _ in range(5):
        await live(session, bank)
    out = await start(session, bank, "chapter", node_id=str(bank.free))
    sid = out["session_id"]
    async with session.begin():
        stranger = (await make_user(session)).id
    with pytest.raises(NotFoundError):
        await session_view.get(session, actor_for(stranger), sid, lite=False)
    got = await session_view.get(session, actor_for(bank.student), sid, lite=False)
    assert versions(got) == versions(out)
    await session_view.abandon(session, actor_for(bank.student), sid, NOW)
    await session_view.abandon(session, actor_for(bank.student), sid, NOW)  # idempotent
    async with session.begin():
        row = await session.get(PracticeSession, sid, populate_existing=True)
        items = await session.scalar(select(func.count()).select_from(SessionItem))
        assert row is not None
        row.status = "completed"
        row.completed_at = NOW
    assert items == 5
    with pytest.raises(ConflictError) as err:
        await session_view.abandon(session, actor_for(bank.student), sid, NOW)
    assert err.value.code == "session_completed"
