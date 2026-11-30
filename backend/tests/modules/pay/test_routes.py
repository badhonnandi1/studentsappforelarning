"""PAY routes (07 §D.4): the public catalogue, ``/v1/me/entitlements``, trials, and the audited
admin catalogue and quota policies."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.modules.ops.internal.models import AuditLog
from tests.modules.pay.conftest import Tree, make_product
from tests.support.full_app import STAFF_NO_GRANT, STUDENT, staff_header, student_session

pytestmark = [pytest.mark.db]


def key(headers: dict[str, str]) -> dict[str, str]:
    return {**headers, "Idempotency-Key": str(uuid.uuid4())}


@pytest.fixture
async def me(api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock) -> dict[str, str]:
    del api
    return (await student_session(session, STUDENT, clock.now()))[0]


def product_body(tree: Tree, **extra: Any) -> dict[str, Any]:
    return {"code": f"ssc-{uuid.uuid4().hex[:8]}", "kind": "pass", "name_bn": "এসএসসি পাস",
            "name_en": "SSC pass", "price_poisha": 24900, "validity_kind": "days",
            "validity_days": 30, "grants": [{"scope_type": "track", "scope_id": str(tree.track_id)}],
            **extra}  # fmt: skip


async def test_catalogue_lists_active_products_for_a_track(
    api: httpx.AsyncClient, session: AsyncSession, tree: Tree
) -> None:
    mine = await make_product(session, ("track", tree.track_id, None))
    await make_product(session, ("track", uuid.uuid4(), None))  # another track
    await make_product(session, ("track", tree.track_id, None), status="draft")
    got = await api.get("/v1/products", params={"track_id": str(tree.track_id)},
                        headers={"Accept-Language": "en"})  # fmt: skip
    assert got.status_code == 200, got.text
    (item,) = got.json()["items"]
    assert item["id"] == str(mine)
    assert item["price"] == {"amount_poisha": 24900, "amount_display": "৳249.00"}
    assert item["validity"] == {"kind": "days", "days": 30}
    everything = (await api.get("/v1/products")).json()["items"]
    assert "premium" not in {p["code"] for p in everything}  # the seeded plan is a draft


async def test_entitlements_show_the_free_plan_and_every_quota(
    api: httpx.AsyncClient, me: dict[str, str]
) -> None:
    got = (await api.get("/v1/me/entitlements", headers=me)).json()
    assert (got["plan_code"], got["active"]) == ("free", [])
    limits = {q["feature"]: q["limit"] for q in got["quotas"]}
    assert limits == {"questions": 50, "ai_messages": 10, "photo_solves": 2, "live_exams": 1}


async def test_a_trial_is_taken_once(
    api: httpx.AsyncClient, session: AsyncSession, me: dict[str, str], tree: Tree
) -> None:
    trial = await make_product(session, ("all", None, None), trial_days=7)
    plain = await make_product(session, ("all", None, None))
    first_key = key(me)
    first = await api.post("/v1/me/trials", json={"product_id": str(trial)}, headers=first_key)
    assert first.status_code == 201, first.text
    assert first.json()["source"] == "trial"
    replay = await api.post("/v1/me/trials", json={"product_id": str(trial)}, headers=first_key)
    assert replay.json() == first.json()
    again = await api.post("/v1/me/trials", json={"product_id": str(trial)}, headers=key(me))
    assert (again.status_code, again.json()["error"]["code"]) == (409, "trial_used")
    none = await api.post("/v1/me/trials", json={"product_id": str(plain)}, headers=key(me))
    assert (none.status_code, none.json()["error"]["code"]) == (422, "no_trial")
    got = (await api.get("/v1/me/entitlements", headers=me)).json()
    assert got["plan_code"] == "paid"
    assert len(got["active"]) == 1


async def test_admin_products_are_validated_and_audited(
    api: httpx.AsyncClient, session: AsyncSession, tree: Tree
) -> None:
    admin = staff_header()
    body = product_body(tree)
    made = await api.post("/v1/admin/products", json=body, headers=key(admin))
    assert made.status_code == 201, made.text
    pid = made.json()["id"]
    dup = await api.post("/v1/admin/products", json=body, headers=key(admin))
    assert (dup.status_code, dup.json()["error"]["code"]) == (409, "duplicate_code")
    bad = product_body(tree, validity_kind="until_exam")
    assert (await api.post("/v1/admin/products", json=bad, headers=key(admin))).status_code == 422
    unknown = product_body(tree, grants=[{"scope_type": "track", "scope_id": str(uuid.uuid4())}])
    got = await api.post("/v1/admin/products", json=unknown, headers=key(admin))
    assert got.json()["error"]["code"] == "unknown_track"
    patch = {"status": "active", "grants": [{"scope_type": "feature", "feature_code": "questions"}]}
    changed = await api.patch(f"/v1/admin/products/{pid}", json=patch, headers=admin)
    assert changed.status_code == 200, changed.text
    assert changed.json()["grants_summary"][0]["feature_code"] == "questions"
    denied = await api.patch(f"/v1/admin/products/{pid}", json=patch,
                             headers=staff_header(STAFF_NO_GRANT))  # fmt: skip
    assert denied.status_code == 403
    async with session.begin():
        actions = set((await session.scalars(select(AuditLog.action))).all())
    assert {"pay.product.create", "pay.product.update"} <= actions


async def test_admin_quota_policies(api: httpx.AsyncClient) -> None:
    admin = staff_header()
    body = {"plan_code": "free", "feature": "questions", "limit_value": 30,
            "period": "dhaka_day", "effective_from": "2030-01-01"}  # fmt: skip
    made = await api.post("/v1/admin/quota-policies", json=body, headers=key(admin))
    assert made.status_code == 201, made.text
    dup = await api.post("/v1/admin/quota-policies", json=body, headers=key(admin))
    assert dup.status_code == 409
    pid = made.json()["id"]
    changed = await api.patch(f"/v1/admin/quota-policies/{pid}", json={"limit_value": None},
                              headers=admin)  # fmt: skip
    assert changed.json()["limit_value"] is None
