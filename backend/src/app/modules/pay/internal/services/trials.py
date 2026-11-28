"""Trials (PAY-02, 07 §C.3, D.4): once per user and product, on active products that offer one.

The partial unique index on ``(user_id, product_id) WHERE source = 'trial'`` settles a race
between two first trials; the loser gets the same 409 as a second request.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.modules import nfr
from app.modules.pay.internal.repositories import catalogue, entitlements
from app.modules.pay.internal.services import access, grants
from app.modules.pay.internal.services.views import entitlement_out


async def start_trial(
    session: AsyncSession, user_id: uuid.UUID, product_id: uuid.UUID, now: datetime,
    idem: nfr.Idem,
) -> Any:  # fmt: skip
    try:
        async with session.begin():
            product = await catalogue.get_product(session, product_id)
            if product is None or product.status != "active":
                raise NotFoundError("No such product")
            if not product.trial_days:
                raise ValidationAppError("This product has no trial", code="no_trial")
            if await entitlements.trial_taken(session, user_id, product.id):
                raise ConflictError("The trial for this product was already used",
                                    code="trial_used")  # fmt: skip
            row = await grants.grant(session, user_id=user_id, product_id=product.id,
                                     source="trial", source_ref=None, now=now,
                                     ends_at=now + timedelta(days=product.trial_days),
                                     actor_id=user_id)  # fmt: skip
            out = await idem.record(201, entitlement_out(row, product), row.id)
    except IntegrityError as exc:
        if "uq_entitlements_trial" not in str(exc.orig):
            raise
        raise ConflictError("The trial for this product was already used",
                            code="trial_used") from None  # fmt: skip
    await access.invalidate(user_id)
    return out
