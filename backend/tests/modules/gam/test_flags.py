"""Board flags (07 §C.3 flags.py, step 8): rapid guesses hide a learner after 20 in 7 days;
a reviewer shows or hides them (audited); the boards follow; closed snapshots leave them out."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules.gam.internal.boards import keys
from app.modules.gam.internal.models import BoardFlag
from app.modules.gam.internal.repositories import social
from app.modules.gam.internal.services import flags
from app.modules.nfr.contracts.events import EventEnvelope
from app.modules.nfr.contracts.jobs import JobContext
from app.modules.nfr.internal.models import Job
from app.modules.ops.internal.models import AuditLog
from app.shared.dhaka_date import dhaka_date
from tests.modules.gam.boards_rig import (
    YEAR,
    Pupil,
    apply,
    board,
    earn,
    make_world,
    pupil,
    scores,
    view,
)
from tests.modules.gam.conftest import NOON
from tests.support.full_app import STAFF, STAFF_NO_GRANT, staff_header

pytestmark = [pytest.mark.db]


def answered(who: Pupil, *, rapid: bool = True, at: datetime = NOON) -> EventEnvelope:
    return EventEnvelope(event_id=uuid7(), type=flags.ANSWER_RECORDED, occurred_at=at,
                         recorded_at=at, aggregate_type="answer", aggregate_id=uuid7(),
                         user_id=who.user, track_enrolment_id=who.enrolment,
                         payload={"rapid_guess": rapid,
                                  "effective_dhaka_date": dhaka_date(at).isoformat()})  # fmt: skip


async def record(session: AsyncSession, *events: EventEnvelope) -> set[object]:
    async with session.begin():
        return set(await flags.record(session, list(events), NOON))


async def follow_jobs(session: AsyncSession) -> int:
    """Run the queued ``gam.board.member`` jobs; how many ran."""
    async with session.begin():
        jobs = (await session.scalars(select(Job).where(Job.kind == flags.MEMBER_KIND,
                                                        Job.status == "queued"))).all()  # fmt: skip
        for job in jobs:
            await flags.handle_member(
                JobContext(job.id, job.kind, "gam", 1, session, NOON), job.payload
            )
            job.status = "done"
    return len(jobs)


async def test_twenty_rapid_guesses_in_a_week_hide_a_learner(
    session: AsyncSession, app_redis: Redis
) -> None:
    world = await make_world(session)
    a, b = await pupil(session, world, "Ana"), await pupil(session, world, "Bob")
    gained = await earn(session, a, 40)
    await apply(session, gained, await earn(session, b, 10))
    old = NOON - timedelta(days=8)
    assert await record(session, *[answered(a, at=old) for _ in range(5)]) == set()
    assert (
        await record(session, *[answered(a) for _ in range(19)], answered(a, rapid=False)) == set()
    )
    assert await record(session, answered(a)) == {a.user}
    async with session.begin():
        row = await session.get(BoardFlag, a.user, populate_existing=True)
        assert row is not None
        assert (row.flag_count, sum(row.recent.values()), row.reason) == (
            25,
            20,
            "auto_rapid_guess",
        )
    assert await follow_jobs(session) == 1
    national = board(world, "weekly", "national", "all")
    assert await scores(app_redis, national) == {str(b.user): 10}
    assert await apply(session, await earn(session, a, 5)) == 0  # skipped while hidden
    assert (await view(session, world, a))["me"] == {"rank": None, "xp": 0, "neighbours": [],
                                                     "visible": False}  # fmt: skip
    week = keys.period_of("weekly", NOON - timedelta(days=7))
    track = keys.track_part(world.track, YEAR)
    async with session.begin():
        await social.save_snapshot(session, keys.board_name(week, track, "national", "all"), week.key,
                                   NOON, [{"user_id": str(a.user), "xp": 40},
                                          {"user_id": str(b.user), "xp": 10}])  # fmt: skip
    closed = await view(session, world, b, period_key=week.key)
    assert [(r["first_name"], r["rank"]) for r in closed["top"]] == [("Bob", 1)]


async def test_review_shows_and_hides_over_http(
    api: httpx.AsyncClient, session: AsyncSession, app_redis: Redis
) -> None:
    world = await make_world(session)
    a = await pupil(session, world, "Ana")
    gained = await earn(session, a, 40)
    await apply(session, gained)
    await record(session, *[answered(a) for _ in range(20)])
    await follow_jobs(session)
    staff = staff_header(STAFF)
    page = (await api.get("/v1/admin/gam/flags", params={"hidden": "true"}, headers=staff)).json()
    assert page["items"] == [{"user_id": str(a.user), "flag_count": 20, "hidden": True,
                              "last_flag_at": page["items"][0]["last_flag_at"]}]  # fmt: skip
    assert (
        await api.get("/v1/admin/gam/flags", headers=staff_header(STAFF_NO_GRANT))
    ).status_code == 403
    url = f"/v1/admin/gam/flags/{a.user}:decide"
    body = {"hide": False, "reason": "checked: a fast reader"}
    assert (await api.post(url, json=body, headers=staff)).status_code == 422  # no Idempotency-Key
    shown = await api.post(url, json=body, headers=staff | {"Idempotency-Key": str(uuid7())})
    assert (shown.status_code, shown.json()["hidden"]) == (200, False)
    assert await follow_jobs(session) == 1
    assert await scores(app_redis, board(world, "all_time", "national", "all")) == {str(a.user): 40}
    assert await apply(session, gained) == 0  # the restore marked it
    async with session.begin():
        row = await session.get(BoardFlag, a.user, populate_existing=True)
        audits = await session.scalar(select(func.count()).select_from(AuditLog)
                                      .where(AuditLog.action == "gam.board_flag.decide"))  # fmt: skip
    assert row is not None
    assert (row.recent, row.reviewed_by, audits) == ({}, STAFF, 1)
    assert await record(session, answered(a)) == set()  # the window starts again
    missing = await api.post(f"/v1/admin/gam/flags/{uuid7()}:decide", json=body,
                             headers=staff | {"Idempotency-Key": str(uuid7())})  # fmt: skip
    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "flag_not_found")


async def test_rules_publish_and_rebuild_request(
    api: httpx.AsyncClient, session: AsyncSession
) -> None:
    from app.modules.gam.internal.engine.rules import clear_cache, rules_version
    from migrations.versions.b03_08_rewards_ledger import RULES_V1

    staff = staff_header(STAFF)

    def key() -> dict[str, str]:
        return staff | {"Idempotency-Key": str(uuid7())}

    # The route checks against the real clock, so "tomorrow" is the next Dhaka day from now.
    tomorrow = f"{dhaka_date(datetime.now(UTC)) + timedelta(days=1)}T00:00:00+06:00"
    rules = {k: v for k, v in RULES_V1.items() if k not in {"version", "effective_from"}}
    too_soon = await api.post("/v1/admin/gam/rules", headers=key(),
                              json={"effective_from": NOON.isoformat(), "rules": rules})  # fmt: skip
    assert too_soon.json()["error"]["code"] == "invalid_effective_from"
    bad = await api.post("/v1/admin/gam/rules", headers=key(),
                         json={"effective_from": tomorrow, "rules": {**rules, "extra": 1}})  # fmt: skip
    assert (bad.status_code, bad.json()["error"]["code"]) == (422, "invalid_rules")
    made = await api.post("/v1/admin/gam/rules", headers=key(),
                          json={"effective_from": tomorrow, "rules": rules})  # fmt: skip
    assert (made.status_code, made.json()) == (201, {"version": 2})
    clear_cache()
    async with session.begin():
        assert (await rules_version(session, 2)).version == 2
    again = await api.post("/v1/admin/gam/rules", headers=key(),
                           json={"effective_from": tomorrow, "rules": rules})  # fmt: skip
    assert again.json()["error"]["code"] == "duplicate_effective_from"
    queued = await api.post("/v1/admin/gam/boards:rebuild", headers=key(),
                            json={"period": "weekly", "track_id": str(uuid7())})  # fmt: skip
    assert queued.status_code == 202
    future = await api.post("/v1/admin/gam/boards:rebuild", headers=key(),
                            json={"period": "monthly", "period_key": "2027-01"})  # fmt: skip
    assert future.json()["error"]["code"] == "invalid_period_key"
    async with session.begin():
        job = await session.get(Job, queued.json()["job_id"])
    assert job is not None
    assert job.payload["period"] == "weekly"
