"""Blind two-person verification and the tie-break (06 §B.4, CMS-02, 01 §5.2 R7)."""

from __future__ import annotations

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.core.ids import uuid7
from app.modules.cms.internal.models import KeyVerification, ReviewAssignment, WorkflowEvent
from app.modules.qb.internal.models import QuestionVersion
from tests.modules.cms.conftest import (
    VERIFY,
    Staff,
    actor,
    assignee,
    enter,
    open_assignment,
    submitted,
)
from tests.modules.qb.conftest import Tree

RIGHT, WRONG, OTHER = {"correct": ["ga"]}, {"correct": ["ka"]}, {"correct": ["kha"]}


async def status_of(session: AsyncSession, version_id: object) -> str:
    async with session.begin():
        session.expire_all()
        return (await session.get_one(QuestionVersion, version_id)).status


async def test_match_verifies(session: AsyncSession, staff: Staff, tree: Tree) -> None:
    flow = await submitted(session, staff, tree)
    who = await assignee(session, staff, flow)
    assert await enter(session, who, flow, RIGHT) == {"result": "verified", "matches": True}
    assert await status_of(session, flow.version_id) == "verified"
    async with session.begin():
        rows = (await session.scalars(select(ReviewAssignment))).all()
        moves = [(e.from_status, e.to_status) for e in (await session.scalars(
            select(WorkflowEvent).order_by(WorkflowEvent.created_at))).all()]  # fmt: skip
    assert [r.status for r in rows] == ["done"]
    assert moves == [(None, "draft"), ("draft", "in_review"), ("in_review", "verified")]


async def test_mismatch_then_tiebreak_agrees_with_author(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    flow = await submitted(session, staff, tree)
    first = await assignee(session, staff, flow)
    assert (await enter(session, first, flow, WRONG))["result"] == "tiebreak_required"
    tiebreak = await open_assignment(session, flow.question_id)
    assert tiebreak.kind == "tiebreak"
    assert tiebreak.assignee_id not in {first.user_id, staff.author.user_id}
    third = staff.by_id(tiebreak.assignee_id)
    assert await enter(session, third, flow, RIGHT) == {"result": "verified", "matches": True}
    async with session.begin():
        roles = sorted(v.role for v in (await session.scalars(select(KeyVerification))).all())
    assert roles == ["tiebreak", "verifier"]


@pytest.mark.parametrize(("third_key", "note"), [(WRONG, "agreed with the verifier"),
                                                 (OTHER, "matched neither")])  # fmt: skip
async def test_tiebreak_against_author_returns_to_draft(
    session: AsyncSession, staff: Staff, tree: Tree, third_key: dict[str, list[str]], note: str
) -> None:
    flow = await submitted(session, staff, tree)
    await enter(session, await assignee(session, staff, flow), flow, WRONG)
    third = await assignee(session, staff, flow)
    out = await enter(session, third, flow, third_key)
    assert out == {"result": "returned_to_draft", "matches": False}
    assert await status_of(session, flow.version_id) == "draft"
    async with session.begin():
        last = (await session.scalars(select(WorkflowEvent).order_by(
            WorkflowEvent.created_at.desc(), WorkflowEvent.id.desc()).limit(1))).one()  # fmt: skip
        left = (await session.scalars(select(ReviewAssignment).where(
            ReviewAssignment.status == "open"))).all()  # fmt: skip
    assert (last.to_status, note in (last.note or "")) == ("draft", True)
    assert left == []


async def test_written_types_need_two_confirmations(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    flow = await submitted(session, staff, tree, "cq")
    first = await assignee(session, staff, flow)
    with pytest.raises(ValidationAppError):
        await enter(session, first, flow, {"confirm": False})
    assert (await enter(session, first, flow, {"confirm": True}))[
        "result"
    ] == "awaiting_confirmation"
    second = await assignee(session, staff, flow)
    assert second.user_id != first.user_id
    assert (await enter(session, second, flow, {"confirm": True}))["result"] == "verified"
    assert await status_of(session, flow.version_id) == "verified"


async def test_refusals(session: AsyncSession, staff: Staff, tree: Tree) -> None:
    flow = await submitted(session, staff, tree)
    who = await assignee(session, staff, flow)
    others = [v for v in staff.verifiers if v.user_id != who.user_id]
    with pytest.raises(ForbiddenError) as own:
        await enter(session, staff.author, flow, RIGHT)
    assert own.value.code == "own_version"
    with pytest.raises(ForbiddenError) as none:
        await enter(session, others[0], flow, RIGHT)
    assert none.value.code == "no_assignment"
    with pytest.raises(ValidationAppError):
        await enter(session, who, flow, {"correct": "ga"})
    with pytest.raises(ForbiddenError):  # content.verify outside the reviewer's subject
        await enter(session, actor(who.user_id, VERIFY, ("subject", uuid7())), flow, RIGHT)
    with pytest.raises(NotFoundError):
        await enter(session, who, type(flow)(flow.question_id, uuid7()), RIGHT)
    await enter(session, who, flow, WRONG)
    with pytest.raises(ConflictError) as again:
        await enter(session, who, flow, RIGHT)
    assert again.value.code == "already_verified"


async def test_not_in_review_is_409(session: AsyncSession, staff: Staff, tree: Tree) -> None:
    flow = await submitted(session, staff, tree)
    who = await assignee(session, staff, flow)
    await enter(session, who, flow, RIGHT)
    with pytest.raises(ConflictError) as exc:
        await enter(session, next(v for v in staff.verifiers if v != who), flow, RIGHT)
    assert exc.value.code == "invalid_transition"


async def test_database_rejects_author_as_verifier(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    flow = await submitted(session, staff, tree)
    author = staff.author.user_id
    with pytest.raises(IntegrityError, match="verifier_not_author"):
        async with session.begin():
            await session.execute(text(
                "INSERT INTO cms.key_verifications (id, question_version_id, author_id,"
                " verifier_id, role, entered_key, matches, created_at) VALUES (:i, :v, :a, :a,"
                " 'verifier', '{}', true, now())"),
                {"i": uuid7(), "v": flow.version_id, "a": author})  # fmt: skip
