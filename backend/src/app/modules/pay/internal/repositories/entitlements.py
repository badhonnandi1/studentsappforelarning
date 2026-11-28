"""Entitlements and their history (07 §C.3)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules.pay.internal.models import Entitlement, EntitlementEvent


def _active_at(at: datetime) -> Any:
    return (
        (Entitlement.status == "active")
        & (Entitlement.starts_at <= at)
        & or_(Entitlement.ends_at.is_(None), Entitlement.ends_at > at)
    )


async def active_for_user(
    session: AsyncSession, user_id: uuid.UUID, at: datetime
) -> Sequence[Entitlement]:
    """Entitlements the user benefits from at ``at``: their own, or bought for them. A buyer
    gains nothing from an entitlement bought for someone else."""
    who = or_(
        Entitlement.beneficiary_user_id == user_id,
        (Entitlement.user_id == user_id) & Entitlement.beneficiary_user_id.is_(None),
    )
    stmt = select(Entitlement).where(who, _active_at(at)).order_by(Entitlement.starts_at)
    return (await session.scalars(stmt)).all()


async def get(
    session: AsyncSession, entitlement_id: uuid.UUID, *, lock: bool = False
) -> Entitlement | None:
    stmt = select(Entitlement).where(Entitlement.id == entitlement_id)
    return await session.scalar(stmt.with_for_update() if lock else stmt)


async def trial_taken(session: AsyncSession, user_id: uuid.UUID, product_id: uuid.UUID) -> bool:
    stmt = select(Entitlement.id).where(
        Entitlement.user_id == user_id,
        Entitlement.product_id == product_id,
        Entitlement.source == "trial",
    )
    return await session.scalar(stmt) is not None


def snapshot(row: Entitlement) -> dict[str, Any]:
    return {
        "status": row.status,
        "starts_at": row.starts_at.isoformat(),
        "ends_at": None if row.ends_at is None else row.ends_at.isoformat(),
    }


def add_event(
    session: AsyncSession, row: Entitlement, kind: str, *, actor_id: uuid.UUID | None,
    reason: str | None, before: dict[str, Any] | None, now: datetime,
) -> None:  # fmt: skip
    session.add(EntitlementEvent(id=uuid7(), entitlement_id=row.id, kind=kind, reason=reason,
                                 actor_id=actor_id, before=before, after=snapshot(row),
                                 created_at=now))  # fmt: skip
