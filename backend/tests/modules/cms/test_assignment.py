"""Assignment selection, manual assignment, my queue and the rebalance job (06 §C.3, CMS-03)."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, ValidationAppError
from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules.cms.internal.jobs import rebalance
from app.modules.cms.internal.models import ReviewAssignment
from app.modules.cms.internal.schemas.workflow import AssignIn
from app.modules.cms.internal.services import assign, queues, scope
from app.modules.nfr.contracts.jobs import JobContext
from app.modules.nfr.internal.models import OutboxEvent
from tests.modules.cms.conftest import (
    Staff,
    assignee,
    enter,
    open_assignment,
    staff_user,
    submitted,
)
from tests.modules.qb.conftest import Tree
from tests.modules.tax.conftest import NOW, add, no_key


async def test_least_loaded_round_robin_skips_author(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    picked = [(await assignee(session, staff, await submitted(session, staff, tree))).user_id
              for _ in range(3)]  # fmt: skip
    assert sorted(picked) == sorted(v.user_id for v in staff.verifiers)
    assert staff.author.user_id not in picked


async def test_out_of_scope_reviewer_is_not_eligible(
    session: AsyncSession, staff: Staff, tree: Tree, curator: Actor
) -> None:
    other = await add(session, curator, tree.version_id, "chem", "subject")
    await staff_user(session, "reviewer", ("subject", other))
    async with session.begin():
        found = await assign.eligible(session, "verify", tree.chapter, set())
    assert sorted(found) == sorted(v.user_id for v in staff.verifiers)
    track_reviewer = await staff_user(session, "reviewer", ("track", await _track(session, tree)))
    async with session.begin():
        assert track_reviewer in await assign.eligible(session, "verify", tree.chapter, set())


async def _track(session: AsyncSession, tree: Tree) -> uuid.UUID:
    async with session.begin():
        track = await scope.track_of(session, tree.chapter)
    assert track is not None
    return track


async def test_nobody_eligible_pools_and_tells_leads(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    async with session.begin():
        await session.execute(update(ReviewAssignment).values(status="cancelled"))
        for v in staff.verifiers:
            await session.execute(text(
                "UPDATE identity.role_grants SET revoked_at = now() WHERE user_id = :u"),
                {"u": v.user_id})  # fmt: skip
    flow = await submitted(session, staff, tree)
    row = await open_assignment(session, flow.question_id)
    assert row.assignee_id is None
    assert row.subject_node_id == tree.subject
    async with session.begin():
        sent = (await session.scalars(select(OutboxEvent).where(
            OutboxEvent.event_type == "cms.assignment_unassigned"))).all()  # fmt: skip
    assert [e.payload["question_id"] for e in sent] == [str(flow.question_id)]
    claimer = staff.verifiers[0]  # the grant row is revoked, but the actor's grant covers the pool
    assert (await enter(session, claimer, flow, {"correct": ["ga"]}))["result"] == "verified"


async def test_manual_assign_and_queue(session: AsyncSession, staff: Staff, tree: Tree) -> None:
    flows = [await submitted(session, staff, tree) for _ in range(3)]
    target = staff.verifiers[0]
    body = AssignIn(question_ids=[f.question_id for f in flows], assignee_id=target.user_id,
                    kind="verify")  # fmt: skip
    out = await queues.assign_many(session, staff.lead, body, NOW, no_key(session, staff.lead))
    assert out == {"created": 3}
    page = await queues.my_queue(session, target, kind="verify", status="open", cursor=None,
                                 limit=2)  # fmt: skip
    assert len(page["items"]) == 2
    assert page["next_cursor"]
    assert page["items"][0]["subject"]["id"] == str(tree.subject)
    assert page["items"][0]["version_id"] == str(flows[0].version_id)
    rest = await queues.my_queue(session, target, kind=None, status="open",
                                 cursor=page["next_cursor"], limit=2)  # fmt: skip
    assert len(rest["items"]) == 1
    assert rest["next_cursor"] is None
    async with session.begin():
        cancelled = (await session.scalars(select(ReviewAssignment).where(
            ReviewAssignment.status == "cancelled"))).all()  # fmt: skip
    assert len(cancelled) == 3  # the automatic ones were replaced


async def test_manual_assign_refusals(session: AsyncSession, staff: Staff, tree: Tree) -> None:
    flow = await submitted(session, staff, tree)

    async def assign_to(who: uuid.UUID, kind: str = "verify", ids: list[uuid.UUID] | None = None,
                        by: Actor | None = None) -> None:  # fmt: skip
        lead = by or staff.lead
        body = AssignIn.model_validate({"question_ids": ids or [flow.question_id],
                                        "assignee_id": who, "kind": kind})  # fmt: skip
        await queues.assign_many(session, lead, body, NOW, no_key(session, lead))

    for who, ids in [(staff.author.user_id, None), (uuid7(), None),
                     (staff.verifiers[0].user_id, [uuid7()])]:  # fmt: skip
        with pytest.raises(ValidationAppError):
            await assign_to(who, ids=ids)
    with pytest.raises(ForbiddenError):
        await assign_to(staff.verifiers[0].user_id, by=staff.verifiers[1])
    first = await assignee(session, staff, flow)
    await enter(session, first, flow, {"correct": ["ka"]})
    with pytest.raises(ValidationAppError, match="already entered"):
        await assign_to(first.user_id, kind="tiebreak")
    done = await submitted(session, staff, tree)
    await enter(session, await assignee(session, staff, done), done, {"correct": ["ga"]})
    with pytest.raises(ValidationAppError, match="no version in review"):
        await assign_to(staff.verifiers[0].user_id, ids=[done.question_id])


async def test_rebalance_moves_stale_work(session: AsyncSession, staff: Staff, tree: Tree) -> None:
    flow = await submitted(session, staff, tree)
    row = await open_assignment(session, flow.question_id)
    old = row.assignee_id
    later = NOW + timedelta(hours=73)
    async with session.begin():
        await rebalance.handle(JobContext(uuid7(), rebalance.KIND, "maintenance", 1, session,
                                          NOW + timedelta(hours=1)), {})  # fmt: skip
    assert (await open_assignment(session, flow.question_id)).assignee_id == old
    async with session.begin():
        await rebalance.handle(JobContext(uuid7(), rebalance.KIND, "maintenance", 1, session,
                                          later), {})  # fmt: skip
    moved = await open_assignment(session, flow.question_id)
    assert moved.assignee_id not in {old, staff.author.user_id, None}
    assert moved.due_at == later + assign.SLA


async def test_rebalance_cancels_work_without_an_open_version(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    flow = await submitted(session, staff, tree)
    async with session.begin():
        await session.execute(text(
            "UPDATE qbank.question_versions SET status = 'retired' WHERE id = :v"),
            {"v": flow.version_id})  # fmt: skip
    async with session.begin():
        await rebalance.handle(JobContext(uuid7(), rebalance.KIND, "maintenance", 1, session,
                                          NOW + timedelta(hours=80)), {})  # fmt: skip
        rows = (await session.scalars(select(ReviewAssignment))).all()
    assert [r.status for r in rows] == ["cancelled"]
