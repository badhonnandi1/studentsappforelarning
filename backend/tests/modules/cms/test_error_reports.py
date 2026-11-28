"""Error reports (06 §E ``test_error_reports``): create with moderated text, merge into an
open report, SLA timestamps, the overdue filter and scope, triage, and the SLA job emitting
each breach once."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    TooManyRequestsError,
    ValidationAppError,
)
from app.core.ids import uuid7
from app.modules import cms
from app.modules.cms.internal.jobs import sla_check
from app.modules.cms.internal.models import ErrorReport
from app.modules.cms.internal.schemas.error_reports import QueueParams, TriageIn
from app.modules.cms.internal.services import error_reports, publish
from app.modules.nfr.contracts.jobs import JobContext
from app.modules.nfr.internal.models import OutboxEvent
from tests.modules.cms.conftest import Flow, Staff, actor, created, verified
from tests.modules.com.conftest import add_terms
from tests.modules.qb.conftest import Tree
from tests.modules.tax.conftest import NOW, add, no_key
from tests.support.users import make_user

pytestmark = pytest.mark.db
TRIAGE = ("content.read", "content.triage")


async def live(session: AsyncSession, staff: Staff, tree: Tree) -> Flow:
    flow = await verified(session, staff, tree)
    await publish.publish(session, staff.lead, flow.version_id, NOW, no_key(session, staff.lead))
    return flow


async def student(session: AsyncSession) -> uuid.UUID:
    async with session.begin():
        return (await make_user(session)).id


async def report(session: AsyncSession, who: uuid.UUID, flow: Flow, *, kind: str = "wrong_key",
                 text: str | None = "উত্তর ভুল", at: datetime = NOW) -> dict[str, Any]:  # fmt: skip
    async with session.begin():
        return await cms.create_error_report(session, reporter_user_id=who, kind=kind, text=text,
                                             question_version_id=flow.version_id, now=at)  # fmt: skip


async def queue(session: AsyncSession, who: Any, at: datetime = NOW, **p: Any) -> list[dict]:  # type: ignore[type-arg]
    return list((await error_reports.queue(session, who, QueueParams(**p), at))["items"])


async def triage(session: AsyncSession, who: Any, rid: Any, **body: Any) -> dict[str, Any]:
    return dict(await error_reports.triage(session, who, uuid.UUID(str(rid)),
                                           TriageIn(**body), NOW, no_key(session, who)))  # fmt: skip


async def test_create_merges_and_sets_sla(session: AsyncSession, staff: Staff, tree: Tree) -> None:
    flow, me = await live(session, staff, tree), await student(session)
    first = await report(session, me, flow)
    second = await report(session, await student(session), flow, kind="typo", text=None)
    assert (first["status"], second["status"]) == ("open", "merged")
    assert second["merged_into_id"] == first["id"]
    async with session.begin():
        row = await session.get(ErrorReport, uuid.UUID(first["id"]))
    assert row is not None
    assert row.subject_node_id == tree.subject
    assert (row.triage_due_at - NOW, row.resolve_due_at - NOW) == (timedelta(hours=24),
                                                                   timedelta(hours=72))  # fmt: skip
    lead = actor(staff.lead.user_id, TRIAGE)
    (item,) = await queue(session, lead, NOW + timedelta(hours=5))
    assert (item["id"], item["count"], item["age_h"]) == (first["id"], 2, 5)


async def test_create_refusals(session: AsyncSession, staff: Staff, tree: Tree) -> None:
    flow, me = await live(session, staff, tree), await student(session)
    await add_terms(session, ("en", "idiot", 2))
    with pytest.raises(ValidationAppError, match="not allowed"):
        await report(session, me, flow, text="the author is an idiot")
    with pytest.raises(ValidationAppError, match="kind"):
        await report(session, me, flow, kind="rude")
    draft = await created(session, staff, tree)
    with pytest.raises(NotFoundError):
        await report(session, me, draft)
    for n in range(error_reports.DAILY_LIMIT):
        await report(session, me, flow, at=NOW + timedelta(minutes=n))
    with pytest.raises(TooManyRequestsError):
        await report(session, me, flow, at=NOW + timedelta(hours=1))
    await report(session, me, flow, at=NOW + timedelta(hours=25))  # the window moved on


async def test_queue_filters_and_scope(
    session: AsyncSession, staff: Staff, tree: Tree, curator: Any
) -> None:
    flow = await live(session, staff, tree)
    await report(session, await student(session), flow)
    lead = actor(staff.lead.user_id, TRIAGE)
    assert await queue(session, lead, overdue=True) == []
    assert len(await queue(session, lead, NOW + timedelta(hours=25), overdue=True)) == 1
    assert len(await queue(session, lead, kind="typo")) == 0
    assert len(await queue(session, lead, subject_node_id=tree.subject)) == 1
    other = await add(session, curator, tree.version_id, "chem", "subject")
    elsewhere = actor(staff.lead.user_id, TRIAGE, ("subject", other))
    assert await queue(session, elsewhere) == []
    assert await queue(session, elsewhere, subject_node_id=tree.subject) == []
    assert (
        len(await queue(session, actor(staff.lead.user_id, TRIAGE, ("subject", tree.subject)))) == 1
    )


async def _extra(session: AsyncSession, flow: Flow, tree: Tree, **over: Any) -> uuid.UUID:
    """A second active report on the same question (create would merge it)."""
    async with session.begin():
        row = ErrorReport(id=uuid7(), question_id=flow.question_id, kind="typo",
                          question_version_id=flow.version_id, subject_node_id=tree.subject,
                          reporter_user_id=(await make_user(session)).id,
                          triage_due_at=NOW + timedelta(hours=24),
                          resolve_due_at=NOW + timedelta(hours=72), **over)  # fmt: skip
        session.add(row)
    return row.id


async def test_triage_actions(session: AsyncSession, staff: Staff, tree: Tree) -> None:
    flow = await live(session, staff, tree)
    first = (await report(session, await student(session), flow))["id"]
    lead = actor(staff.lead.user_id, TRIAGE)
    assert (await triage(session, lead, first, action="accept"))["status"] == "triaged"
    with pytest.raises(ConflictError, match="triaged"):
        await triage(session, lead, first, action="accept")
    second = await _extra(session, flow, tree)
    child = await _extra(session, flow, tree, status="merged", merged_into_id=second)
    with pytest.raises(ConflictError) as caught:
        await triage(session, lead, second, action="merge", merge_into_id=second)
    assert caught.value.code == "invalid_merge_target"
    merged = await triage(session, lead, second, action="merge", merge_into_id=first)
    assert (merged["status"], merged["merged_into_id"]) == ("merged", first)
    async with session.begin():
        moved = await session.get(ErrorReport, child)
    assert moved is not None
    assert str(moved.merged_into_id) == first
    (item,) = await queue(session, lead)
    assert item["count"] == 3
    with pytest.raises(ForbiddenError):
        await triage(session, actor(staff.lead.user_id, ("content.read",)), first,
                     action="reject")  # fmt: skip
    rejected = await triage(session, lead, first, action="reject", note="key is right")
    assert (rejected["status"], rejected["resolution"]) == ("rejected", "no_change")
    with pytest.raises(NotFoundError):
        await triage(session, lead, uuid.uuid4(), action="accept")
    with pytest.raises(ValueError, match="merge_into_id"):
        TriageIn(action="accept", merge_into_id=uuid.uuid4())


async def _sla_run(session: AsyncSession, at: datetime) -> list[dict[str, Any]]:
    async with session.begin():
        await sla_check.handle(JobContext(uuid.uuid4(), sla_check.KIND, "maintenance", 1, session,
                                          at), {})  # fmt: skip
    async with session.begin():
        rows = (await session.scalars(select(OutboxEvent).where(
            OutboxEvent.event_type == "cms.sla_breached").order_by(OutboxEvent.id))).all()  # fmt: skip
    return [r.payload for r in rows]


async def test_sla_job_emits_each_breach_once(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    flow = await live(session, staff, tree)
    rid = (await report(session, await student(session), flow))["id"]
    assert await _sla_run(session, NOW + timedelta(hours=23)) == []
    (sent,) = await _sla_run(session, NOW + timedelta(hours=25))
    assert (sent["sla"], sent["question_id"]) == ("triage", str(flow.question_id))
    assert len(await _sla_run(session, NOW + timedelta(hours=26))) == 1
    await triage(session, actor(staff.lead.user_id, TRIAGE), rid, action="accept")
    sent_all = await _sla_run(session, NOW + timedelta(hours=73))
    assert [s["sla"] for s in sent_all] == ["triage", "resolve"]
    assert len(await _sla_run(session, NOW + timedelta(hours=80))) == 2
    assert sla_check.PERIODIC.slot(NOW)[0].startswith("cms-sla-check:")
