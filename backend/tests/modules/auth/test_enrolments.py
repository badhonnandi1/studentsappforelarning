"""Track enrolments (AUTH-05, 06 §D.1, §E): several tracks, one active per track and year,
the syllabus version pinned through TAX, group rules, close and re-enrol, owner-only PATCH."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules import auth
from app.modules.tax.internal.schemas.admin import VersionPatch
from app.modules.tax.internal.services import catalog
from tests.modules.auth.conftest import auth_header, sign_up
from tests.modules.tax.conftest import NOW, Built, add, make_track

pytestmark = [pytest.mark.api, pytest.mark.db]
CURATOR = Actor(user_id=uuid7(), session_id=uuid7(), roles=frozenset({"content_lead"}),
                audience="admin", sso=True, amr=("mfa",))  # fmt: skip
OTHER_PHONE = "+8801700000002"


async def _active(session: AsyncSession, built: Built) -> Built:
    await catalog.update_version(
        session, CURATOR, built.version_id, VersionPatch(status="active"), NOW
    )
    return built


async def _ssc(session: AsyncSession) -> Built:
    """Groups science and humanities (no business) over subjects; 2028 active."""
    built = await make_track(session, CURATOR, levels=("group", "subject"))
    science = await add(session, CURATOR, built.version_id, "science", "group")
    await add(session, CURATOR, built.version_id, "humanities", "group")
    await add(session, CURATOR, built.version_id, "science.physics", "subject", science)
    return await _active(session, built)


async def _job(session: AsyncSession, *, active: bool = True) -> Built:
    built = await make_track(session, CURATOR, year=2027, levels=("subject", "chapter"))
    await add(session, CURATOR, built.version_id, "bangla", "subject")
    return await _active(session, built) if active else built


def _body(built: Built, year: int = 2028, **extra: Any) -> dict[str, Any]:
    return {"track_id": str(built.track_id), "exam_year": year, "version_lang": "bn", **extra}


async def test_several_tracks_and_one_active_per_year(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    ssc, job = await _ssc(session), await _job(session)
    headers = auth_header(await sign_up(client))
    first = await client.post("/v1/me/enrolments", json=_body(ssc, group_code="science"),
                              headers=headers)  # fmt: skip
    assert first.status_code == 201, first.text
    assert first.json()["syllabus_version"] == {"id": str(ssc.version_id), "year": 2028,
                                                "status": "active"}  # fmt: skip
    second = await client.post("/v1/me/enrolments", json=_body(job, 2027), headers=headers)
    assert second.status_code == 201, second.text
    again = await client.post("/v1/me/enrolments", json=_body(ssc, group_code="humanities"),
                              headers=headers)  # fmt: skip
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "already_enrolled"
    listed = (await client.get("/v1/me/enrolments", headers=headers)).json()["items"]
    assert {e["track"]["id"] for e in listed} == {str(ssc.track_id), str(job.track_id)}
    rows = await session.execute(
        text("SELECT track_enrolment_id, payload FROM platform.outbox "
             "WHERE event_type = 'enrolment.created'")
    )  # fmt: skip
    events = {str(r.track_enrolment_id): r.payload for r in rows}
    await session.commit()
    assert set(events) == {first.json()["id"], second.json()["id"]}
    assert events[first.json()["id"]]["group_code"] == "science"
    owner = await session.scalar(
        text("SELECT user_id FROM identity.track_enrolments WHERE id = :id"),
        {"id": first.json()["id"]},
    )
    active = await auth.get_active_enrolments(session, owner)
    await session.commit()
    assert [e.id for e in active] == [uuid.UUID(first.json()["id"]), uuid.UUID(second.json()["id"])]


async def test_enrol_rejections(client: httpx.AsyncClient, session: AsyncSession) -> None:
    ssc, draft = await _ssc(session), await _job(session, active=False)
    headers = auth_header(await sign_up(client))

    async def code(body: dict[str, Any]) -> tuple[int, str]:
        response = await client.post("/v1/me/enrolments", json=body, headers=headers)
        return response.status_code, response.json()["error"]["code"]

    assert await code(_body(ssc, 2029, group_code="science")) == (422, "no_syllabus_version")
    assert await code(_body(draft, 2027)) == (422, "no_syllabus_version")
    assert await code(_body(ssc)) == (422, "group_required")
    assert await code(_body(ssc, group_code="business")) == (422, "unknown_group")
    job = await _job(session)
    assert await code(_body(job, 2027, group_code="science")) == (422, "group_not_applicable")
    missing = {**_body(ssc), "track_id": str(uuid.uuid4())}
    assert (await code(missing))[0] == 404


async def test_change_close_and_re_enrol(client: httpx.AsyncClient, session: AsyncSession) -> None:
    ssc = await _ssc(session)
    headers = auth_header(await sign_up(client))
    key = {**headers, "Idempotency-Key": str(uuid.uuid4())}
    made = await client.post("/v1/me/enrolments", json=_body(ssc, group_code="science"),
                             headers=key)  # fmt: skip
    replay = await client.post("/v1/me/enrolments", json=_body(ssc, group_code="science"),
                               headers=key)  # fmt: skip
    assert replay.headers.get("idempotent-replay") == "true"
    assert replay.json() == made.json()
    url = f"/v1/me/enrolments/{made.json()['id']}"
    other = auth_header(await sign_up(client, OTHER_PHONE, device_id="device-0002"))
    assert (await client.patch(url, json={"status": "closed"}, headers=other)).status_code == 404
    changed = await client.patch(url, json={"group_code": "humanities", "version_lang": "en"},
                                 headers=headers)  # fmt: skip
    assert (changed.json()["group_code"], changed.json()["version_lang"]) == ("humanities", "en")
    bad = await client.patch(url, json={"group_code": "business"}, headers=headers)
    assert bad.json()["error"]["code"] == "unknown_group"
    closed = await client.patch(url, json={"status": "closed"}, headers=headers)
    assert closed.json()["status"] == "closed"
    late = await client.patch(url, json={"version_lang": "bn"}, headers=headers)
    assert late.json()["error"]["code"] == "enrolment_closed"
    fresh = await client.post("/v1/me/enrolments", json=_body(ssc, group_code="science"),
                              headers=headers)  # fmt: skip
    assert fresh.status_code == 201
    items = (await client.get("/v1/me/enrolments", headers=headers)).json()["items"]
    assert [e["status"] for e in items] == ["active", "closed"]


async def test_profile_board_must_exist(client: httpx.AsyncClient) -> None:
    headers = auth_header(await sign_up(client))
    body = {"class_level": "job", "version_lang": "bn", "curriculum": "general"}
    bad = await client.put("/v1/me/profile", json={**body, "board_code": "atlantis"},
                           headers=headers)  # fmt: skip
    assert bad.json()["error"]["details"] == {"field": "board_code"}
    good = await client.put("/v1/me/profile", json={**body, "board_code": "dhaka"},
                            headers=headers)  # fmt: skip
    assert good.json()["board_code"] == "dhaka"
