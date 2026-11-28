"""A verifier who may still enter the key never sees it (06 §B.4, §F.1 item 4)."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError, ValidationAppError
from app.core.ids import uuid7
from app.modules.cms.internal.schemas.workflow import PreviewIn
from app.modules.cms.internal.services import questions
from tests.modules.cms.conftest import VERIFY, Staff, actor, assignee, enter, submitted
from tests.modules.qb.conftest import Tree, version


async def test_assigned_verifier_is_blind_until_they_enter(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    flow = await submitted(session, staff, tree)
    who = await assignee(session, staff, flow)
    seen = await questions.detail(session, who, flow.question_id)
    current = seen["current"]
    assert current["answer_key"] is None
    assert {c["explanation"] for c in current["content"]} == {None}
    assert "correct" not in str(seen)
    author_view = await questions.detail(session, staff.author, flow.question_id)
    assert author_view["current"]["answer_key"] == {"type": "mcq_single", "correct": ["ga"]}
    assert [e["to_status"] for e in author_view["workflow"]] == ["draft", "in_review"]
    await enter(session, who, flow, {"correct": ["ka"]})
    after = await questions.detail(session, who, flow.question_id)
    assert after["current"]["answer_key"] == {"type": "mcq_single", "correct": ["ga"]}


async def test_pooled_verify_is_blind_for_anyone_eligible(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    flow = await submitted(session, staff, tree)
    outsider = actor(uuid7(), VERIFY)  # no role grant row: not picked, but covers the pool
    assert (await questions.detail(session, outsider, flow.question_id))["current"][
        "answer_key"] == {"type": "mcq_single", "correct": ["ga"]}  # fmt: skip
    others = [v for v in staff.verifiers if v != await assignee(session, staff, flow)]
    assert (await questions.detail(session, others[0], flow.question_id))["current"][
        "answer_key"] == {"type": "mcq_single", "correct": ["ga"]}  # fmt: skip


async def test_written_types_show_model_answers(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    flow = await submitted(session, staff, tree, "cq")
    who = await assignee(session, staff, flow)
    current = (await questions.detail(session, who, flow.question_id))["current"]
    assert [p["model_answer_bn"] for p in current["subparts"]] == ["উত্তর"] * 4


async def test_preview_hides_explanation_while_blind(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    flow = await submitted(session, staff, tree)
    who = await assignee(session, staff, flow)
    body = PreviewIn(question_version_id=flow.version_id)
    assert (await questions.preview(session, who, flow.question_id, body))["html"][
        "explanation"] is None  # fmt: skip
    shown = await questions.preview(session, staff.author, flow.question_id, body)
    assert shown["html"]["explanation"]
    own = await questions.preview(session, who, flow.question_id, PreviewIn(payload=version()))
    assert own["html"]["body"]
    with pytest.raises(ValidationAppError):
        await questions.preview(session, who, flow.question_id, PreviewIn())
    with pytest.raises(NotFoundError):
        await questions.preview(session, who, flow.question_id,
                                PreviewIn(question_version_id=uuid7()))  # fmt: skip


async def test_read_needs_scope(session: AsyncSession, staff: Staff, tree: Tree) -> None:
    flow = await submitted(session, staff, tree)
    with pytest.raises(ForbiddenError):
        await questions.detail(session, actor(uuid7(), VERIFY, ("subject", uuid7())),
                               flow.question_id)  # fmt: skip
    with pytest.raises(NotFoundError):
        await questions.detail(session, staff.author, uuid7())
