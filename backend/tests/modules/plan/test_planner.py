"""Countdowns (07 §D.5), the nightly study hour, and the audited template editor."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules import plan
from app.modules.nfr.contracts.jobs import JobContext
from app.modules.ops.internal.models import AuditLog
from app.modules.plan.internal.jobs import study_hour
from app.modules.plan.internal.models import Preference
from app.modules.prac.internal.models import AttemptAnswer
from app.modules.prac.internal.repositories.hours import study_hours
from app.modules.tax.internal.models import TrackExamDate
from app.shared.dhaka_date import DHAKA, dhaka_date
from tests.modules.prac.conftest import NOW, answer, body, live, make_bank, start
from tests.support.full_app import STAFF_NO_GRANT, staff_header, student_session
from tests.support.users import make_user

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]
CURATOR = Actor(user_id=uuid7(), session_id=uuid7(), roles=frozenset({"content_lead"}),
                audience="admin", sso=True, amr=("mfa",))  # fmt: skip


@pytest.fixture
def hours() -> Iterator[None]:
    plan.set_answer_hours(study_hours)
    yield
    plan.set_answer_hours(None)


def key(headers: dict[str, str]) -> dict[str, str]:
    return {**headers, "Idempotency-Key": str(uuid.uuid4())}


async def test_countdowns(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock
) -> None:
    bank = await make_bank(session, CURATOR)
    me = (await student_session(session, bank.student, clock.now()))[0]
    first = (await api.get("/v1/countdowns", headers=me)).json()["items"]
    assert [(i["enrolment_id"], i["starts_on"], i["days_left"], i["is_confirmed"])
            for i in first] == [(str(bank.enrolment), None, None, False)]  # fmt: skip
    exam = dhaka_date(clock.now()) + timedelta(days=40)
    async with session.begin():
        session.add(TrackExamDate(id=uuid7(), track_id=bank.track_id, exam_year=NOW.year + 1,
                                  starts_on=exam, is_confirmed=True))  # fmt: skip
    got = (await api.get("/v1/countdowns", headers=me | {"Accept-Language": "en"})).json()
    item = got["items"][0]
    assert (item["starts_on"], item["days_left"], item["is_confirmed"]) == (
        exam.isoformat(),
        40,
        True,
    )
    assert (item["track"]["id"], item["exam_year"]) == (str(bank.track_id), NOW.year + 1)


@pytest.mark.usefixtures("hours")
async def test_study_hour_is_the_most_common_answer_hour(session: AsyncSession) -> None:
    bank = await make_bank(session, CURATOR)
    for _ in range(5):  # a chapter session needs 5 questions
        await live(session, bank)
    out = await start(session, bank, "chapter", node_id=str(bank.free))
    await answer(session, out["session_id"], body(out["items"][0]["question_version_id"]),
                 user=bank.student)  # fmt: skip
    async with session.begin():
        quiet = (await make_user(session)).id
        session.add(Preference(user_id=quiet, usual_study_hour=6))
        at = await session.scalar(select(AttemptAnswer.effective_at)
                                  .where(AttemptAnswer.user_id == bank.student))  # fmt: skip
    assert at is not None
    later = NOW + timedelta(days=1)
    async with session.begin():
        await study_hour.handle(JobContext(uuid.uuid4(), study_hour.KIND, "notify", 1, session,
                                           later), {})  # fmt: skip
        hours = await plan.get_usual_study_hours(session, {bank.student, quiet})
    assert hours == {bank.student: at.astimezone(DHAKA).hour, quiet: 6}  # no answers: kept
    async with session.begin():
        assert await plan.users_with_study_hour(session, 6, None, 10) == [quiet]


def template(code: str, **over: Any) -> dict[str, Any]:
    return {"code": code, "lang": "en", "channel": "inbox", "body": "Hi {name}\nSee {what}", **over}


async def test_template_editor(api: httpx.AsyncClient, session: AsyncSession) -> None:
    staff, code = staff_header(), f"plan.test_{uuid.uuid4().hex[:8]}"
    denied = await api.post("/v1/admin/templates", json=template(code),
                            headers=key(staff_header(STAFF_NO_GRANT)))  # fmt: skip
    assert denied.status_code == 403
    made = await api.post("/v1/admin/templates", json=template(code), headers=key(staff))
    assert (made.status_code, made.json()["version"]) == (201, 1)
    again = await api.post("/v1/admin/templates", json=template(code), headers=key(staff))
    assert again.json()["error"]["code"] == "template_exists"
    bad = {"sms": template(code, channel="sms", body="x" * 400)["body"], "inbox": "\nNo title",
           "push": "Hello {Name}"}  # fmt: skip
    codes = []
    for channel, text in bad.items():
        r = await api.post("/v1/admin/templates", json=template(code, channel=channel, body=text),
                           headers=key(staff))  # fmt: skip
        codes.append(r.json()["error"]["code"])
    assert codes == ["template_too_long", "template_title_missing", "invalid_placeholder"]
    patch = {"lang": "en", "channel": "inbox", "body": "Hi {name}\nDone", "version": 1}
    edited = await api.patch(f"/v1/admin/templates/{code}", json=patch, headers=key(staff))
    assert (edited.status_code, edited.json()["version"]) == (200, 2)
    stale = await api.patch(f"/v1/admin/templates/{code}", json=patch, headers=key(staff))
    assert (stale.status_code, stale.json()["error"]["code"]) == (409, "version_conflict")
    grown = patch | {"body": "Hi {name} {extra}", "version": 2}
    refused = await api.patch(f"/v1/admin/templates/{code}", json=grown, headers=key(staff))
    assert refused.json()["error"]["code"] == "placeholders_changed"
    missing = await api.patch("/v1/admin/templates/plan.nope", json=patch, headers=key(staff))
    assert missing.status_code == 404
    async with session.begin():
        actions = (await session.scalars(select(AuditLog.action).where(
            AuditLog.target_id == f"{code}:en:inbox").order_by(AuditLog.occurred_at))).all()  # fmt: skip
    assert list(actions) == ["plan.template.create", "plan.template.update"]
