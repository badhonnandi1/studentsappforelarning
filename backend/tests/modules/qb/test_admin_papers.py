"""Papers and concept notes over HTTP (06 §D.2): published items only, unique positions, items
fixed once published, transitions, idempotent creates and one audit row per write."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ops.internal.models import AuditLog
from tests.modules.qb.conftest import Tree, create, release
from tests.support.full_app import STAFF, staff_header

pytestmark = [pytest.mark.api, pytest.mark.db]


@pytest.fixture
def admin(api: httpx.AsyncClient) -> dict[str, str]:
    del api  # the api fixture installs the signing keys first
    return staff_header()


def _key(admin: dict[str, str], key: str | None = None) -> dict[str, str]:
    return {**admin, "Idempotency-Key": key or str(uuid.uuid4())}


def _paper(*versions: uuid.UUID, **over: Any) -> dict[str, Any]:
    return {"kind": "board", "board_code": "dhaka", "year": 2024, "title_bn": "ঢাকা বোর্ড ২০২৪",
            "title_en": "Dhaka Board 2024", "total_marks": 25, "duration_min": 25,
            "items": [{"position": n + 1, "question_version_id": str(v)}
                      for n, v in enumerate(versions)], **over}  # fmt: skip


def _err(response: httpx.Response, status: int) -> dict[str, Any]:
    assert response.status_code == status, response.text
    return dict(response.json()["error"])


async def test_paper_lifecycle(
    api: httpx.AsyncClient, admin: dict[str, str], session: AsyncSession, author: uuid.UUID,
    tree: Tree,
) -> None:  # fmt: skip
    draft = await create(session, author, tree)
    live = [await create(session, author, tree) for _ in range(2)]
    for out in live:
        await release(session, out.question_version_id, piped=False)
    a, b = (out.question_version_id for out in live)
    bad = await api.post("/v1/admin/papers", json=_paper(a, draft.question_version_id),
                         headers=_key(admin))  # fmt: skip
    assert _err(bad, 422)["details"]["fields"][0]["loc"] == ["body", "items", 1,
                                                            "question_version_id"]  # fmt: skip
    dup = _paper(a, b)
    dup["items"][1]["position"] = 1
    _err(await api.post("/v1/admin/papers", json=dup, headers=_key(admin)), 422)
    _err(await api.post("/v1/admin/papers", json=_paper(a, board_code="atlantis"),
                        headers=_key(admin)), 422)  # fmt: skip
    key = _key(admin)
    made = await api.post("/v1/admin/papers", json=_paper(), headers=key)
    assert made.status_code == 201, made.text
    again = await api.post("/v1/admin/papers", json=_paper(), headers=key)
    assert again.json() == made.json()
    url = f"/v1/admin/papers/{made.json()['id']}"
    _err(await api.patch(url, json={"status": "published"}, headers=admin), 422)  # no items
    items = _paper(b, a)["items"]
    patched = await api.patch(url, json={"items": items, "status": "published"}, headers=admin)
    assert patched.status_code == 200, patched.text
    assert [i["question_version_id"] for i in patched.json()["items"]] == [str(b), str(a)]
    assert _err(await api.patch(url, json={"items": []}, headers=admin), 409)["code"] == (
        "paper_not_draft"
    )
    renamed = await api.patch(url, json={"title_en": "Dhaka 2024"}, headers=admin)
    assert renamed.json()["title_en"] == "Dhaka 2024"
    assert _err(await api.patch(url, json={"status": "draft"}, headers=admin), 409)["code"] == (
        "invalid_transition"
    )
    _err(await api.patch(f"/v1/admin/papers/{uuid.uuid4()}", json={}, headers=admin), 404)
    assert await _audit(session) == ["qb.paper.create", "qb.paper.update", "qb.paper.update"]


async def test_concept_notes(
    api: httpx.AsyncClient, admin: dict[str, str], session: AsyncSession, tree: Tree
) -> None:
    body = {"node_id": str(tree.chapter), "title_bn": "বল", "body": "F = ma"}
    missing = {**body, "node_id": str(uuid.uuid4())}
    _err(await api.post("/v1/admin/concept-notes", json=missing, headers=_key(admin)), 404)
    made = await api.post("/v1/admin/concept-notes", json=body, headers=_key(admin))
    assert made.status_code == 201, made.text
    assert (made.json()["kind"], made.json()["status"]) == ("concept", "draft")
    url = f"/v1/admin/concept-notes/{made.json()['id']}"
    out = await api.patch(url, json={"body": "F = m a", "status": "published"}, headers=admin)
    assert (out.json()["body"], out.json()["status"]) == ("F = m a", "published")
    _err(await api.patch(url, json={"status": "in_review"}, headers=admin), 409)
    retired = await api.patch(url, json={"status": "retired", "title_en": None}, headers=admin)
    assert retired.json()["status"] == "retired"
    assert await _audit(session) == ["qb.concept_note.create", "qb.concept_note.update",
                                     "qb.concept_note.update"]  # fmt: skip


async def _audit(session: AsyncSession) -> list[str]:
    async with session.begin():
        stmt = select(AuditLog.action).where(AuditLog.actor_user_id == STAFF)
        return sorted((await session.scalars(stmt)).all())  # one clock tick: compare as a set
