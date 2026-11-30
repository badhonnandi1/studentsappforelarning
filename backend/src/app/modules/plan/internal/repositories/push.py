"""``notify.push_tokens`` and ``notify.deliveries``."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules.plan.internal.models import Delivery, PushToken


async def upsert_token(
    session: AsyncSession, user_id: uuid.UUID, *, token_hash: bytes, token_enc: bytes,
    device_session_id: uuid.UUID | None, now: datetime,
) -> uuid.UUID:  # fmt: skip
    """A known token moves to this user and device and becomes live again."""
    values = {"user_id": user_id, "device_session_id": device_session_id, "token_enc": token_enc,
              "last_used_at": now, "invalidated_at": None}  # fmt: skip
    stmt = (insert(PushToken).values(id=uuid7(), token_hash=token_hash, platform="fcm",
                                     created_at=now, **values)
            .on_conflict_do_update(index_elements=["token_hash"], set_=values)
            .returning(PushToken.id))  # fmt: skip
    return (await session.execute(stmt)).scalar_one()


async def delete_token(session: AsyncSession, user_id: uuid.UUID, token_id: uuid.UUID) -> bool:
    stmt = delete(PushToken).where(PushToken.id == token_id, PushToken.user_id == user_id)
    return bool(getattr(await session.execute(stmt), "rowcount", 0))


async def live_tokens(session: AsyncSession, user_id: uuid.UUID) -> list[PushToken]:
    stmt = (select(PushToken).where(PushToken.user_id == user_id,
                                    PushToken.invalidated_at.is_(None))
            .order_by(PushToken.created_at))  # fmt: skip
    return list((await session.scalars(stmt)).all())


async def deliveries(
    session: AsyncSession, notification_id: uuid.UUID, created_on: date
) -> dict[uuid.UUID, Delivery]:
    """This notice's push deliveries by token (the job's own day partition and later)."""
    stmt = select(Delivery).where(Delivery.notification_id == notification_id,
                                  Delivery.created_on >= created_on,
                                  Delivery.channel == "push")  # fmt: skip
    return {d.push_token_id: d for d in await session.scalars(stmt) if d.push_token_id}


def new_delivery(notification_id: uuid.UUID, token_id: uuid.UUID, now: datetime) -> Delivery:
    return Delivery(id=uuid7(), created_on=now.astimezone(UTC).date(), notification_id=notification_id,
                    channel="push", push_token_id=token_id, status="pending", attempts=0,
                    created_at=now)  # fmt: skip
