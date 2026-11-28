"""Bulk edit, tag, move and retire (06 §D.2, §E): per-question results in savepoints, tags and
difficulty on a draft, node map at question level with an audit row, retire as ``:retire``."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules import qb
from app.modules.cms.internal.schemas.search import BulkIn
from app.modules.cms.internal.services import bulk, publish
from app.modules.ops.internal.models import AuditLog
from app.modules.qb.internal.models import QuestionVersion
from tests.modules.cms.conftest import (
    AUTHOR,
    LEAD,
    Flow,
    Staff,
    actor,
    created,
    submitted,
    verified,
)
from tests.modules.qb.conftest import Tree, version
from tests.modules.tax.conftest import NOW, no_key


async def run(
    session: AsyncSession, who: Any, ids: list[uuid.UUID], action: str, **params: Any
) -> list[dict[str, Any]]:
    body = BulkIn(question_ids=ids, action=action, params=params)  # type: ignore[arg-type]
    out = await bulk.run(session, who, body, NOW, no_key(session, who))
    return list(out["results"])


async def live(session: AsyncSession, staff: Staff, tree: Tree) -> Flow:
    flow = await verified(session, staff, tree)
    await publish.publish(session, staff.lead, flow.version_id, NOW, no_key(session, staff.lead))
    return flow


async def summary(session: AsyncSession, question_id: uuid.UUID) -> qb.QuestionSummary:
    async with session.begin():
        found = await qb.question_summary(session, question_id)
    assert found is not None
    return found


async def versions(session: AsyncSession, question_id: uuid.UUID) -> list[QuestionVersion]:
    async with session.begin():
        stmt = select(QuestionVersion).where(QuestionVersion.question_id == question_id) \
            .order_by(QuestionVersion.version_no).execution_options(populate_existing=True)  # fmt: skip
        return list((await session.scalars(stmt)).all())


async def audits(session: AsyncSession, action: str) -> int:
    async with session.begin():
        return int(await session.scalar(select(func.count()).select_from(AuditLog)
                                        .where(AuditLog.action == action)) or 0)  # fmt: skip


async def test_tags_and_difficulty_edit_the_draft_or_copy_forward(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    draft = await created(session, staff, tree, version=version(tags=["old"]))
    published = await live(session, staff, tree)
    ids = [draft.question_id, published.question_id]
    assert all(r["ok"] for r in await run(session, staff.author, ids, "add_tags", tags=["new"]))
    (only,) = await versions(session, draft.question_id)
    assert (only.status, only.tags) == ("draft", ["old", "new"])
    first, second = await versions(session, published.question_id)
    assert (first.status, first.tags) == ("published", [])
    assert (second.status, second.tags, second.supersedes_id) == ("draft", ["new"], first.id)
    await run(session, staff.author, ids, "remove_tags", tags=["old"])
    await run(session, staff.author, ids, "set_difficulty", difficulty=3)
    (only,) = await versions(session, draft.question_id)
    assert (only.tags, only.difficulty_author) == (["new"], 3)
    assert len(await versions(session, published.question_id)) == 2
    assert await audits(session, "cms.question.bulk") == 3


async def test_versions_in_the_workflow_and_unknown_questions_fail_alone(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    review = await submitted(session, staff, tree)
    draft = await created(session, staff, tree)
    results = await run(session, staff.author, [review.question_id, uuid7(), draft.question_id],
                        "add_tags", tags=["x"])  # fmt: skip
    assert [(r["ok"], r.get("error", {}).get("code")) for r in results] == [
        (False, "version_in_workflow"), (False, "not_found"), (True, None)]  # fmt: skip
    assert (await versions(session, review.question_id))[0].tags == []


async def test_node_map_moves_with_an_audit_row(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    flow = await created(session, staff, tree)
    qid = flow.question_id
    assert (await run(session, staff.author, [qid], "map_nodes", node_ids=[tree.subject]))[0]["ok"]
    assert set((await summary(session, qid)).node_ids) == {tree.chapter, tree.subject}
    (bad,) = await run(session, staff.author, [qid], "unmap_nodes", node_ids=[tree.chapter])
    assert bad["error"]["code"] == "primary_node_required"
    (good,) = await run(session, staff.author, [qid], "unmap_nodes", node_ids=[tree.chapter],
                        primary_node_id=tree.subject)  # fmt: skip
    assert good["ok"]
    after = await summary(session, qid)
    assert (list(after.node_ids), after.primary_node_id) == ([tree.subject], tree.subject)
    assert await audits(session, "cms.question.nodes_update") == 2
    (missing,) = await run(session, staff.author, [qid], "map_nodes", node_ids=[uuid7()])
    assert missing["error"]["code"] == "not_found"


async def test_retire_needs_publish_and_a_published_version(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    published = await live(session, staff, tree)
    draft = await created(session, staff, tree)
    (denied,) = await run(session, staff.author, [published.question_id], "retire", reason="dup")
    assert denied["error"]["code"] == "forbidden"
    lead = actor(staff.lead.user_id, (*LEAD, *AUTHOR[1:]))
    results = await run(session, lead, [published.question_id, draft.question_id], "retire",
                        reason="dup")  # fmt: skip
    assert [r.get("error", {}).get("code") for r in results] == [None, "not_published"]
    assert (await versions(session, published.question_id))[0].status == "retired"
    assert await audits(session, "cms.question.retire") == 1


async def test_out_of_scope_author_fails_per_question(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    flow = await created(session, staff, tree)
    elsewhere = actor(uuid7(), AUTHOR, ("subject", uuid7()))
    (result,) = await run(session, elsewhere, [flow.question_id], "add_tags", tags=["x"])
    assert result["error"]["code"] == "forbidden"


def test_body_checks_the_action_params_and_the_500_limit() -> None:
    with pytest.raises(ValidationError, match=r"needs params\.tags"):
        BulkIn(question_ids=[uuid7()], action="add_tags")
    with pytest.raises(ValidationError, match=r"needs params\.reason"):
        BulkIn(question_ids=[uuid7()], action="retire")
    with pytest.raises(ValidationError):
        BulkIn(question_ids=[uuid7() for _ in range(501)], action="set_difficulty")
    assert BulkIn(question_ids=[uuid7()], action="set_difficulty").params.difficulty is None
