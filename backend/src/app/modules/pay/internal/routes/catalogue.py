"""Catalogue and access for students (07 §D.4, 14 §3.11).

- ``GET /v1/products``: Public, T-read by IP. Active products, optionally for one track.
- ``GET /v1/me/entitlements``: the plan, active entitlements and every quota.
- ``POST /v1/me/trials``: start a trial; ``Idempotency-Key`` required.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.ratelimit import client_ip, rate_limit
from app.core.security.actor import Actor
from app.core.security.deps import user_tier
from app.modules import nfr
from app.modules.pay.contracts.access import QuotaFeature
from app.modules.pay.internal.repositories import catalogue, entitlements
from app.modules.pay.internal.schemas.admin import TrialIn
from app.modules.pay.internal.services import access, quotas, trials
from app.modules.pay.internal.services.views import entitlement_out, product_out

router = APIRouter(prefix="/v1", tags=["commerce"])
Session = Annotated[AsyncSession, Depends(get_session)]
Now = Annotated[Clock, Depends(get_clock)]
Reader = Annotated[Actor, Depends(user_tier("read"))]
Writer = Annotated[Actor, Depends(user_tier("write"))]


def _by_ip(request: Request) -> Mapping[str, str]:
    return {"user": f"ip:{client_ip(request)}"}


def lang_of(accept_language: str | None) -> str:
    return "en" if (accept_language or "").lower().startswith("en") else "bn"


async def writer_id(actor: Writer) -> uuid.UUID:
    return actor.user_id


TrialIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("pay.trial.start", user=writer_id))]


@router.get("/products", dependencies=[Depends(rate_limit("read", _by_ip))])
async def list_products(
    session: Session,
    track_id: Annotated[uuid.UUID | None, Query()] = None,
    accept_language: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    lang = lang_of(accept_language)
    async with session.begin():
        rows = await catalogue.list_products(session, track_id=track_id, active_only=True)
        grants = await catalogue.grants_by_product(session, [p.id for p in rows])
    return {"items": [product_out(p, grants.get(p.id, []), lang) for p in rows]}


@router.get("/me/entitlements")
async def my_entitlements(actor: Reader, session: Session, clock: Now) -> dict[str, Any]:
    now = clock.now()
    async with session.begin():
        rows = await entitlements.active_for_user(session, actor.user_id, now)
        products = {r.product_id: await catalogue.get_product(session, r.product_id) for r in rows}
        summary = await access.get_access_summary(session, actor.user_id, now)
        limits = [await quotas.quota_status(session, actor.user_id, f, now) for f in QuotaFeature]
    return {
        "plan_code": summary.plan_code,
        "active": [entitlement_out(r, products[r.product_id]) for r in rows],
        "quotas": [{"feature": str(q.feature), "plan_code": q.plan_code, "limit": q.limit,
                    "used": q.used, "resets_at": q.resets_at.isoformat()} for q in limits],
    }  # fmt: skip


@router.post("/me/trials", status_code=201)
async def start_trial(
    body: TrialIn, actor: Writer, session: Session, clock: Now, idem: TrialIdem
) -> Response:
    if idem.replay is not None:
        return idem.replay
    out = await trials.start_trial(session, actor.user_id, body.product_id, clock.now(), idem)
    return JSONResponse(out, 201)
