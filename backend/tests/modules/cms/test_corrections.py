"""Error-report resolution and corrections (07 §C.1 step 11, §D.6): the successor rule, one
correction per (old, new) whichever of resolve and ``question.corrected`` comes first, the
report linked to it, scope on the status read, and the rescoring status written back."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.core.ids import uuid7
from app.modules.cms.internal.models import Correction, ErrorReport
from app.modules.cms.internal.schemas.corrections import ResolveIn
from app.modules.cms.internal.services import corrections
from app.modules.nfr.internal.models import OutboxEvent
from tests.modules.cms.conftest import Staff, actor
from tests.modules.cms.test_error_reports import TRIAGE, live, report, student
from tests.modules.prac.rescore_rig import run, successor
from tests.modules.qb.conftest import Tree
from tests.modules.tax.conftest import NOW, add, no_key

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]
KHA = {"correct": ["kha"]}


async def _resolve(session: AsyncSession, who: Any, rid: Any, **body: Any) -> dict[str, Any]:
    return dict(await corrections.resolve(session, who, uuid.UUID(str(rid)),
                                          ResolveIn(**body), NOW, no_key(session, who)))  # fmt: skip


async def _count(session: AsyncSession, event_type: str) -> int:
    async with session.begin():
        stmt = select(func.count()).where(OutboxEvent.event_type == event_type)
        return int(await session.scalar(stmt) or 0)


def test_resolve_body_rule() -> None:
    with pytest.raises(ValidationError):
        ResolveIn(resolution="key_corrected")
    with pytest.raises(ValidationError):
        ResolveIn(resolution="not_an_error", new_question_version_id=uuid7())
    assert ResolveIn(resolution="fixed_typo", note="  ok ").note == "ok"


async def test_resolve_key_corrected_opens_one_correction(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    flow = await live(session, staff, tree)
    rid = (await report(session, await student(session), flow))["id"]
    lead = actor(staff.lead.user_id, TRIAGE)
    with pytest.raises(ValidationAppError) as bad:
        await _resolve(session, lead, rid, resolution="key_corrected",
                       new_question_version_id=uuid7())  # fmt: skip
    assert bad.value.code == "invalid_correction"
    same = await successor(session, flow.version_id, {"correct": ["ga"]})
    with pytest.raises(ValidationAppError) as unchanged:
        await _resolve(session, lead, rid, resolution="key_corrected",
                       new_question_version_id=same)  # fmt: skip
    assert unchanged.value.code == "key_unchanged"
    elsewhere = actor(staff.lead.user_id, TRIAGE, ("subject", await add(
        session, staff.lead, tree.version_id, "chem", "subject")))  # fmt: skip
    new = await successor(session, flow.version_id, KHA)
    with pytest.raises(ForbiddenError):
        await _resolve(session, elsewhere, rid, resolution="key_corrected",
                       new_question_version_id=new)  # fmt: skip
    out = await _resolve(session, lead, rid, resolution="key_corrected",
                         new_question_version_id=new, note="key was kha")  # fmt: skip
    assert (out["status"], out["resolution"]) == ("resolved", "key_corrected")
    cid = uuid.UUID(out["correction_id"])
    assert await _count(session, "correction.created") == 1
    await run(session)  # question.corrected reaches CMS after the resolve: same correction
    async with session.begin():
        olds = (await session.scalars(select(Correction.old_version_id))).all()
    # publishing ``new`` retired ``same``, so QB also reports the (same, new) correction
    assert sorted(olds) == sorted([flow.version_id, same])
    view = await corrections.get(session, actor(staff.lead.user_id, ("content.read",)), cid)
    assert (view["error_report_id"], view["new_version_id"]) == (uuid.UUID(rid), new)
    assert (view["status"], view["processed"], view["affected_users"]) == ("done", 0, 0)
    assert view["finished_at"] is not None
    with pytest.raises(ConflictError):
        await _resolve(session, lead, rid, resolution="not_an_error")
    with pytest.raises(NotFoundError):
        await corrections.get(session, actor(staff.lead.user_id, ("content.read",)), uuid7())
    with pytest.raises(ForbiddenError):
        await corrections.get(session, elsewhere, cid)


async def test_consumer_first_then_resolve_links_report(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    flow = await live(session, staff, tree)
    rid = (await report(session, await student(session), flow))["id"]
    new = await successor(session, flow.version_id, KHA)
    await run(session)
    async with session.begin():
        row = (await session.scalars(select(Correction))).one()
    assert row.error_report_id is None
    out = await _resolve(session, actor(staff.lead.user_id, TRIAGE), rid,
                         resolution="key_corrected", new_question_version_id=new)  # fmt: skip
    assert out["correction_id"] == str(row.id)
    assert await _count(session, "correction.created") == 1
    async with session.begin():
        linked = await session.scalar(select(Correction.error_report_id))
        resolved = await session.get(ErrorReport, uuid.UUID(rid))
    assert linked == uuid.UUID(rid)
    assert resolved is not None
    assert resolved.status == "resolved"


async def test_not_an_error_resolves_without_correction(
    session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    flow = await live(session, staff, tree)
    rid = (await report(session, await student(session), flow))["id"]
    out = await _resolve(session, actor(staff.lead.user_id, TRIAGE), rid,
                         resolution="not_an_error")  # fmt: skip
    assert (out["resolution"], out["correction_id"]) == ("no_change", None)
