"""The CMS workflow over HTTP: scoped grants pass the route check, idempotent replays, blind
reads, and one audit row per write (06 §D.2, §F.1)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import actor as actor_mod
from app.core.security.actor import Actor, Grant
from app.modules.ops.internal.models import AuditLog
from tests.modules.cms.conftest import Staff
from tests.modules.qb.conftest import Tree, question
from tests.support.tokens import bearer, staff_token

pytestmark = [pytest.mark.api, pytest.mark.db]


@pytest.fixture
def grants(api: httpx.AsyncClient, staff: Staff) -> Iterator[None]:
    del api  # installs the keys and its own loader first
    table: dict[uuid.UUID, tuple[Grant, ...]] = {
        a.user_id: a.grants for a in (staff.author, staff.lead, *staff.verifiers)}  # fmt: skip

    async def loader(user_id: uuid.UUID) -> tuple[Grant, ...]:
        return table.get(user_id, ())

    actor_mod.set_grants_loader(loader)
    yield
    actor_mod.set_grants_loader(None)


def h(who: Actor, key: str | None = None) -> dict[str, str]:
    out = bearer(staff_token(who.user_id, roles=("content_author",)))
    return out | ({"Idempotency-Key": key} if key else {})


def ok(response: httpx.Response, status: int = 200) -> dict[str, Any]:
    assert response.status_code == status, response.text
    return dict(response.json())


async def test_workflow_over_http(
    api: httpx.AsyncClient, grants: None, staff: Staff, tree: Tree, session: AsyncSession
) -> None:
    del grants
    body = question(tree).model_dump(mode="json")
    key = str(uuid.uuid4())
    made = ok(await api.post("/v1/admin/questions", json=body, headers=h(staff.author, key)), 201)
    again = await api.post("/v1/admin/questions", json=body, headers=h(staff.author, key))
    assert ok(again, 201) == made
    qid, vid = made["question_id"], made["question_version_id"]
    ok(await api.post(f"/v1/admin/questions/{qid}:submit-review",
                      json={"question_version_id": vid},
                      headers=h(staff.author, str(uuid.uuid4()))))  # fmt: skip
    queues = [ok(await api.get("/v1/admin/assignments", headers=h(v)))["items"]
              for v in staff.verifiers]  # fmt: skip
    (who,) = [v for v, items in zip(staff.verifiers, queues, strict=True) if items]
    seen = ok(await api.get(f"/v1/admin/questions/{qid}", headers=h(who)))
    assert seen["current"]["answer_key"] is None
    out = ok(await api.post(f"/v1/admin/question-versions/{vid}/verifications",
                            json={"entered_key": {"correct": ["ga"]}},
                            headers=h(who, str(uuid.uuid4()))))  # fmt: skip
    assert out == {"result": "verified", "matches": True}
    ok(await api.post(f"/v1/admin/question-versions/{vid}:publish",
                      headers=h(staff.lead, str(uuid.uuid4()))))  # fmt: skip
    ok(await api.post(f"/v1/admin/question-versions/{vid}:retire", json={"reason": "dup"},
                      headers=h(staff.lead, str(uuid.uuid4()))))  # fmt: skip
    async with session.begin():
        audits = (await session.execute(select(AuditLog.action, func.count()).where(
            AuditLog.action.startswith("cms.")).group_by(AuditLog.action))).all()  # fmt: skip
    assert dict(audits) == {"cms.question.create": 1, "cms.question.submit": 1,
                            "cms.verification.create": 1, "cms.question.publish": 1,
                            "cms.question.retire": 1}  # fmt: skip


async def test_route_permissions(
    api: httpx.AsyncClient, grants: None, staff: Staff, tree: Tree
) -> None:
    del grants
    body = question(tree).model_dump(mode="json")
    denied = await api.post("/v1/admin/questions", json=body,
                            headers=h(staff.verifiers[0], str(uuid.uuid4())))  # fmt: skip
    assert denied.status_code == 403
    missing = await api.post("/v1/admin/questions", json=body, headers=h(staff.author))
    assert missing.status_code in (400, 422, 428), missing.text
    draft = await api.put(f"/v1/admin/questions/{uuid.uuid4()}/draft", json={"payload": {}},
                          headers=h(staff.author))  # fmt: skip
    assert draft.status_code == 404
    lead_only = await api.post("/v1/admin/assignments", headers=h(staff.author, "k1"), json={
        "question_ids": [str(uuid.uuid4())], "assignee_id": str(uuid.uuid4()), "kind": "verify"})  # fmt: skip
    assert lead_only.status_code == 403
