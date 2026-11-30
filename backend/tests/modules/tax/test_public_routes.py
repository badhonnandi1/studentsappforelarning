"""Curriculum HTTP API (06 §D.1, §E): admin writes, draft hiding, ETag/304, depth and root."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from tests.support.full_app import STAFF_NO_GRANT, staff_header

LEVELS = [
    {"depth": 1, "level_code": "subject", "name_bn": "বিষয়", "name_en": "Subject"},
    {"depth": 2, "level_code": "chapter", "name_bn": "অধ্যায়", "name_en": "Chapter"},
]


@pytest.fixture
def admin(api: httpx.AsyncClient) -> dict[str, str]:
    del api  # the api fixture installs the signing keys first
    return staff_header()


def _key(admin: dict[str, str]) -> dict[str, str]:
    return {**admin, "Idempotency-Key": str(uuid.uuid4())}


async def _post(
    api: httpx.AsyncClient, admin: dict[str, str], path: str, body: dict[str, Any]
) -> dict[str, Any]:
    response = await api.post(path, json=body, headers=_key(admin))
    assert response.status_code == 201, response.text
    return dict(response.json())


async def _build(api: httpx.AsyncClient, admin: dict[str, str]) -> dict[str, str]:
    track = await _post(api, admin, "/v1/admin/tracks", {"code": "ssc-test", "kind": "academic",
                        "name_bn": "এসএসসি", "name_en": "SSC", "levels": LEVELS})  # fmt: skip
    version = await _post(api, admin, "/v1/admin/syllabus-versions",
                          {"track_id": track["id"], "year": 2028})  # fmt: skip
    base = {"syllabus_version_id": version["id"], "name_bn": "x"}
    phy = await _post(api, admin, "/v1/admin/nodes", {**base, "level_code": "subject",
                      "stable_key": "physics", "name_en": "Physics", "sort": 10})  # fmt: skip
    await _post(api, admin, "/v1/admin/nodes", {**base, "level_code": "subject", "stable_key": "math",
                "name_en": "Math", "sort": 20})  # fmt: skip
    ch = await _post(api, admin, "/v1/admin/nodes", {**base, "level_code": "chapter",
                     "stable_key": "physics.motion", "name_en": "Motion",
                     "parent_id": phy["id"]})  # fmt: skip
    return {"track": track["id"], "version": version["id"], "physics": phy["id"], "ch": ch["id"],
            "ch_etag": ch["etag"]}  # fmt: skip


async def test_drafts_are_hidden_until_activated(
    api: httpx.AsyncClient, admin: dict[str, str]
) -> None:
    ids = await _build(api, admin)
    tree_url = f"/v1/syllabus-versions/{ids['version']}/tree"
    assert (await api.get(tree_url)).status_code == 404
    listed = await api.get(f"/v1/tracks/{ids['track']}/syllabus-versions")
    assert listed.json() == {"items": []}
    staff_view = await api.get(f"/v1/admin/syllabus-versions/{ids['version']}/tree", headers=admin)
    assert len(staff_view.json()["nodes"]) == 3
    patch = await api.patch(f"/v1/admin/syllabus-versions/{ids['version']}",
                            json={"status": "active"}, headers=admin)  # fmt: skip
    assert patch.json()["status"] == "active"
    assert (await api.get(tree_url)).status_code == 200
    relevel = await api.patch(f"/v1/admin/tracks/{ids['track']}", json={"levels": LEVELS[:1]},
                              headers=admin)  # fmt: skip
    assert relevel.json()["error"]["code"] == "levels_locked"


async def test_tree_etag_depth_root_and_node_detail(
    api: httpx.AsyncClient, admin: dict[str, str]
) -> None:
    ids = await _build(api, admin)
    await api.patch(f"/v1/admin/syllabus-versions/{ids['version']}", json={"status": "active"},
                    headers=admin)  # fmt: skip
    url = f"/v1/syllabus-versions/{ids['version']}/tree"
    full = await api.get(url)
    assert full.headers["cache-control"] == "public, max-age=300"
    assert [n["stable_key"] for n in full.json()["nodes"]] == ["physics", "math", "physics.motion"]
    assert "path" not in full.json()["nodes"][0]
    cached = await api.get(url, headers={"If-None-Match": full.headers["etag"]})
    assert cached.status_code == 304
    top = await api.get(url, params={"depth": 1})
    assert [n["depth"] for n in top.json()["nodes"]] == [1, 1]
    under = await api.get(url, params={"root": ids["physics"], "depth": 1})
    assert [n["stable_key"] for n in under.json()["nodes"]] == ["physics", "physics.motion"]
    detail = (await api.get(f"/v1/nodes/{ids['ch']}")).json()
    assert [a["stable_key"] for a in detail["ancestors"]] == ["physics"]
    assert detail["children"] == []
    stale = await api.patch(f"/v1/admin/nodes/{ids['ch']}", json={"name_en": "Kinematics"},
                            headers={**admin, "If-Match": ids["ch_etag"]})  # fmt: skip
    assert stale.status_code == 200
    again = await api.patch(f"/v1/admin/nodes/{ids['ch']}", json={"sort": 5},
                            headers={**admin, "If-Match": ids["ch_etag"]})  # fmt: skip
    assert again.json()["error"]["code"] == "version_conflict"
    changed = await api.get(url, headers={"If-None-Match": full.headers["etag"]})
    assert changed.status_code == 200
    assert "Kinematics" in changed.text


async def test_tracks_list_exam_dates_and_replay(
    api: httpx.AsyncClient, admin: dict[str, str]
) -> None:
    headers = _key(admin)
    body = {"code": "bcs-test", "kind": "job", "name_bn": "বিসিএস", "name_en": "BCS",
            "levels": LEVELS}  # fmt: skip
    first = await api.post("/v1/admin/tracks", json=body, headers=headers)
    replay = await api.post("/v1/admin/tracks", json=body, headers=headers)
    assert replay.headers.get("idempotent-replay") == "true"
    assert replay.json() == first.json()
    dup = await api.post("/v1/admin/tracks", json=body, headers=_key(admin))
    assert dup.json()["error"]["code"] == "duplicate_code"
    listed = await api.get("/v1/tracks", params={"kind": "job"})
    assert [t["code"] for t in listed.json()["items"]] == ["bcs-test"]
    again = await api.get("/v1/tracks", params={"kind": "job"},
                          headers={"If-None-Match": listed.headers["etag"]})  # fmt: skip
    assert again.status_code == 304
    track_id = first.json()["id"]
    put = await api.put(f"/v1/admin/tracks/{track_id}/exam-dates/2027",
                        json={"starts_on": "2027-05-01", "is_confirmed": False}, headers=admin)  # fmt: skip
    assert put.status_code == 200, put.text
    dates = await api.get(f"/v1/tracks/{track_id}/exam-dates")
    assert dates.json()["items"] == [{"exam_year": 2027, "starts_on": "2027-05-01",
                                      "is_confirmed": False, "source_url": None}]  # fmt: skip


async def test_admin_routes_need_the_curriculum_permission(
    api: httpx.AsyncClient, admin: dict[str, str]
) -> None:
    assert (await api.get("/v1/admin/tracks")).status_code == 401
    denied = await api.get("/v1/admin/tracks", headers=staff_header(STAFF_NO_GRANT))
    assert denied.status_code == 403
