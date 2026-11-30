"""Admin catalogue under ``/v1/admin`` (07 §D.4, 14 §3.11): Staff ``pay.catalogue``, T-admin.

POSTs need an ``Idempotency-Key``; every write is audited and returns the full record.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.security.actor import Actor
from app.core.security.deps import staff_permission
from app.modules import nfr
from app.modules.pay.internal.schemas.admin import (
    ProductIn,
    ProductPatch,
    QuotaPolicyIn,
    QuotaPolicyPatch,
)
from app.modules.pay.internal.services import catalogue_admin as service

router = APIRouter(prefix="/v1/admin", tags=["admin"])
Manager = Annotated[Actor, Depends(staff_permission("pay.catalogue"))]
Session = Annotated[AsyncSession, Depends(get_session)]
Now = Annotated[Clock, Depends(get_clock)]


async def manager_id(actor: Manager) -> uuid.UUID:
    return actor.user_id


ProductIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("pay.product.create", user=manager_id))]
PolicyIdem = Annotated[
    nfr.Idem, Depends(nfr.idempotent("pay.quota_policy.create", user=manager_id))
]


@router.post("/products", status_code=201)
async def create_product(
    body: ProductIn, actor: Manager, session: Session, clock: Now, idem: ProductIdem
) -> Response:
    if idem.replay is not None:
        return idem.replay
    return JSONResponse(await service.create_product(session, actor, body, clock.now(), idem), 201)


@router.patch("/products/{product_id}")
async def update_product(
    product_id: uuid.UUID, body: ProductPatch, actor: Manager, session: Session, clock: Now
) -> dict[str, Any]:
    return await service.update_product(session, actor, product_id, body, clock.now())


@router.post("/quota-policies", status_code=201)
async def create_policy(
    body: QuotaPolicyIn, actor: Manager, session: Session, clock: Now, idem: PolicyIdem
) -> Response:
    if idem.replay is not None:
        return idem.replay
    return JSONResponse(await service.create_policy(session, actor, body, clock.now(), idem), 201)


@router.patch("/quota-policies/{policy_id}")
async def update_policy(
    policy_id: uuid.UUID, body: QuotaPolicyPatch, actor: Manager, session: Session, clock: Now
) -> dict[str, Any]:
    return await service.update_policy(session, actor, policy_id, body, clock.now())
