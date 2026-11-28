"""Submit, publish, retire and new versions through CMS (06 §B.4, §D.2; R8)."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.core.ids import uuid7
from app.modules.cms.internal.schemas.workflow import DraftIn, SubmitIn
from app.modules.cms.internal.services import drafts, publish, questions
from app.modules.nfr.internal.models import OutboxEvent
from app.modules.qb.internal.models import Question, QuestionVersion
from tests.modules.cms.conftest import (
    LEAD,
    Flow,
    Staff,
    actor,
    assignee,
    created,
    enter,
    submitted,
    verified,
)
from tests.modules.qb.conftest import Tree, version
from tests.modules.tax.conftest import NOW, no_key


async def events(
    session: AsyncSession, prefix: str = "question."
) -> list[tuple[str, dict[str, Any]]]:
    async with session.begin():
        rows = (await session.scalars(select(OutboxEvent).where(
            OutboxEvent.event_type.startswith(prefix)).order_by(OutboxEvent.id))).all()  # fmt: skip
    return [(r.event_type, r.payload) for r in rows]


async def go_live(session: AsyncSession, staff: Staff, version_id: uuid.UUID) -> dict[str, Any]:
    return dict(await publish.publish(session, staff.lead, version_id, NOW,
                                      no_key(session, staff.lead)))  # fmt: skip


async def statuses(session: AsyncSession, question_id: uuid.UUID) -> tuple[str, list[str]]:
    async with session.begin():
        session.expire_all()
        q = await session.get_one(Question, question_id)
        vs = (await session.scalars(select(QuestionVersion.status).where(
            QuestionVersion.question_id == question_id).order_by(QuestionVersion.version_no))).all()  # fmt: skip
    return q.status, list(vs)


async def second_version(session: AsyncSession, staff: Staff, flow: Flow) -> Flow:
    """A copied-forward v2 in review whose first verifier disagreed (a tie-break is open)."""
    out = await questions.new_version(session, staff.author, flow.question_id, None, NOW,
                                      no_key(session, staff.author))  # fmt: skip
    v2 = Flow(flow.question_id, uuid.UUID(out["question_version_id"]))
    await publish.submit(session, staff.author, v2.question_id,
                         SubmitIn(question_version_id=v2.version_id), NOW,
                         no_key(session, staff.author))  # fmt: skip
    assert (await enter(session, await assignee(session, staff, v2), v2,
                        {"correct": ["kha"]}))["result"] == "tiebreak_required"  # fmt: skip
    return v2


async def test_publish_then_correct(session: AsyncSession, staff: Staff, tree: Tree) -> None:
    flow = await verified(session, staff, tree)
    assert await go_live(session, staff, flow.version_id) == {"status": "published",
                                                              "selectable": False}  # fmt: skip
    assert await statuses(session, flow.question_id) == ("published", ["published"])
    published = await events(session, "question.published")
    assert published[0][1]["question_version_id"] == str(flow.version_id)
    assert published[0][1]["node_ids"] == [str(tree.chapter)]
    out = await questions.new_version(
        session, staff.author, flow.question_id,
        version(answer_key={"correct": ["kha"]}), NOW, no_key(session, staff.author))  # fmt: skip
    assert out["version_no"] == 2
    v2 = Flow(flow.question_id, uuid.UUID(out["question_version_id"]))
    await publish.submit(session, staff.author, flow.question_id,
                         SubmitIn(question_version_id=v2.version_id), NOW,
                         no_key(session, staff.author))  # fmt: skip
    assert (await enter(session, await assignee(session, staff, v2), v2,
                        {"correct": ["kha"]}))["result"] == "verified"  # fmt: skip
    await go_live(session, staff, v2.version_id)
    assert await statuses(session, flow.question_id) == ("published", ["retired", "published"])
    corrected = await events(session, "question.corrected")
    assert corrected == [("question.corrected", {
        "question_id": str(flow.question_id), "old_version_id": str(flow.version_id),
        "new_version_id": str(v2.version_id), "key_changed": True})]  # fmt: skip


async def test_publish_refusals(session: AsyncSession, staff: Staff, tree: Tree) -> None:
    flow = await verified(session, staff, tree)
    mine = actor(staff.author.user_id, LEAD)
    with pytest.raises(ForbiddenError) as own:
        await publish.publish(session, mine, flow.version_id, NOW, no_key(session, mine))
    assert own.value.code == "own_version"
    with pytest.raises(ForbiddenError):
        await publish.publish(session, staff.verifiers[0], flow.version_id, NOW,
                              no_key(session, staff.verifiers[0]))  # fmt: skip
    with pytest.raises(NotFoundError):
        await go_live(session, staff, uuid7())
    async with session.begin():
        await session.execute(text("UPDATE qbank.questions SET source_rights = 'unknown' "
                                   "WHERE id = :q"), {"q": flow.question_id})  # fmt: skip
    with pytest.raises(ValidationAppError) as rights:
        await go_live(session, staff, flow.version_id)
    assert rights.value.code == "rights_unknown"


async def test_supersede_mismatch(session: AsyncSession, staff: Staff, tree: Tree) -> None:
    flow = await verified(session, staff, tree)
    await go_live(session, staff, flow.version_id)
    v2 = await second_version(session, staff, flow)
    third = await assignee(session, staff, v2)
    await publish.retire(session, staff.lead, flow.version_id, "withdrawn", NOW,
                         no_key(session, staff.lead))  # fmt: skip
    assert (await enter(session, third, v2, {"correct": ["ga"]}))["result"] == "verified"
    with pytest.raises(ConflictError) as exc:
        await go_live(session, staff, v2.version_id)
    assert exc.value.code == "supersede_mismatch"


async def test_retire(session: AsyncSession, staff: Staff, tree: Tree) -> None:
    flow = await verified(session, staff, tree)
    with pytest.raises(ConflictError):
        await publish.retire(session, staff.lead, flow.version_id, "x", NOW,
                             no_key(session, staff.lead))  # fmt: skip
    await go_live(session, staff, flow.version_id)
    out = await publish.retire(session, staff.lead, flow.version_id, "copyright claim", NOW,
                               no_key(session, staff.lead))  # fmt: skip
    assert out == {"status": "retired"}
    assert await statuses(session, flow.question_id) == ("retired", ["retired"])
    assert (await events(session, "question.retired"))[0][1]["question_version_id"] == str(
        flow.version_id)  # fmt: skip


async def test_submit_refusals(session: AsyncSession, staff: Staff, tree: Tree) -> None:
    unknown = await created(session, staff, tree, source_rights="unknown")
    with pytest.raises(ValidationAppError) as rights:
        await publish.submit(session, staff.author, unknown.question_id,
                             SubmitIn(question_version_id=unknown.version_id), NOW,
                             no_key(session, staff.author))  # fmt: skip
    assert rights.value.code == "rights_unknown"
    flow = await submitted(session, staff, tree)
    again = SubmitIn(question_version_id=flow.version_id)
    with pytest.raises(ConflictError):
        await publish.submit(session, staff.author, flow.question_id, again, NOW,
                             no_key(session, staff.author))  # fmt: skip
    with pytest.raises(NotFoundError):
        await publish.submit(session, staff.author, unknown.question_id, again, NOW,
                             no_key(session, staff.author))  # fmt: skip


async def test_new_version_from_draft(session: AsyncSession, staff: Staff, tree: Tree) -> None:
    flow = await verified(session, staff, tree)
    await go_live(session, staff, flow.version_id)
    with pytest.raises(ValidationAppError) as bad:
        await questions.new_version(session, staff.author, flow.question_id, {"marks": "x"},
                                    NOW, no_key(session, staff.author))  # fmt: skip
    assert bad.value.details is not None
    assert bad.value.details["fields"]
    edited = version(content={"bn": {"body": "নতুন প্রশ্ন", "options": version()["content"]["bn"][
        "options"]}})  # fmt: skip
    first = await drafts.save(session, staff.author, flow.question_id, DraftIn(payload=edited), NOW)
    with pytest.raises(ConflictError) as stale:
        await drafts.save(session, staff.author, flow.question_id, DraftIn(payload=edited), NOW)
    assert stale.value.code == "version_conflict"
    later = NOW + timedelta(seconds=5)
    body = DraftIn(payload=edited, base_updated_at=first["updated_at"])
    await drafts.save(session, staff.author, flow.question_id, body, later)
    with pytest.raises(ConflictError):
        await drafts.save(session, staff.author, flow.question_id, body, later)
    seen = await questions.detail(session, staff.author, flow.question_id)
    assert seen["draft"]["payload"]["content"]["bn"]["body"] == "নতুন প্রশ্ন"
    out = await questions.new_version(session, staff.author, flow.question_id, None, NOW,
                                      no_key(session, staff.author))  # fmt: skip
    detail = await questions.detail(session, staff.author, flow.question_id)
    assert detail["draft"] is None
    assert detail["current"]["id"] == out["question_version_id"]
    assert detail["current"]["content"][0]["body"] == "নতুন প্রশ্ন"
