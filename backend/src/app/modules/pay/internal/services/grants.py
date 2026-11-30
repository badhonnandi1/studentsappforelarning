"""``grant``, ``revoke`` and ``shorten`` (PAY-02, 07 §C.3, §B.4).

Each runs inside the caller's transaction: trials now, admin grants and payments in B6. Each
writes the entitlement, an ``entitlement_events`` row and an ``entitlement.changed`` outbox
event. Callers call ``access.invalidate`` after they commit, so the change shows at once.

Validity, when the caller gives no end:
- ``days``: ``starts_at`` plus the product's days.
- ``until_exam``: the end of the first exam day (Dhaka) of the user's active enrolment in the
  product's track. With no such enrolment, or no exam date, the grant is refused.
"""

from __future__ import annotations

import uuid
from datetime import datetime, time, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, ValidationAppError
from app.core.ids import uuid7
from app.modules import auth, nfr, tax
from app.modules.pay.contracts.events import ENTITLEMENT_CHANGED
from app.modules.pay.internal.models import Entitlement, Product
from app.modules.pay.internal.repositories import catalogue, entitlements
from app.shared.dhaka_date import DHAKA


async def _ends_at(
    session: AsyncSession, product: Product, user_id: uuid.UUID, starts_at: datetime
) -> datetime:
    if product.validity_kind == "days" and product.validity_days:
        return starts_at + timedelta(days=product.validity_days)
    track_id = product.until_exam_track_id
    enrolments = [e for e in await auth.get_active_enrolments(session, user_id)
                  if e.track_id == track_id]  # fmt: skip
    exam = None
    if enrolments and track_id is not None:
        exam = await tax.get_exam_date(session, track_id, enrolments[0].exam_year)
    if exam is None:
        raise ValidationAppError("The exam date for this product is not known",
                                 code="exam_date_unknown")  # fmt: skip
    ends = datetime.combine(exam.starts_on + timedelta(days=1), time(), DHAKA)
    if ends <= starts_at:
        raise ValidationAppError("This product's exam has passed", code="exam_passed")
    return ends


async def _emit(session: AsyncSession, row: Entitlement, kind: str, now: datetime) -> None:
    holder = row.beneficiary_user_id or row.user_id
    await nfr.publish(session, nfr.make_event(
        ENTITLEMENT_CHANGED, aggregate_type="entitlement", aggregate_id=row.id,
        payload={"user_id": str(holder), "product_id": str(row.product_id), "kind": kind,
                 "source": row.source},
        now=now, user_id=holder))  # fmt: skip


async def grant(
    session: AsyncSession, *, user_id: uuid.UUID, product_id: uuid.UUID, source: str,
    source_ref: str | None, now: datetime, starts_at: datetime | None = None,
    ends_at: datetime | None = None, beneficiary_user_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None, reason: str | None = None,
) -> Entitlement:  # fmt: skip
    product = await catalogue.get_product(session, product_id)
    if product is None:
        raise NotFoundError("No such product")
    start = starts_at or now
    end = ends_at or await _ends_at(session, product, beneficiary_user_id or user_id, start)
    row = Entitlement(id=uuid7(), user_id=user_id, beneficiary_user_id=beneficiary_user_id,
                      product_id=product.id, source=source, source_ref=source_ref,
                      starts_at=start, ends_at=end, status="active", created_at=now,
                      updated_at=now)  # fmt: skip
    session.add(row)
    await session.flush()
    entitlements.add_event(session, row, "granted", actor_id=actor_id, reason=reason,
                           before=None, now=now)  # fmt: skip
    await _emit(session, row, "granted", now)
    return row


async def _locked(session: AsyncSession, entitlement_id: uuid.UUID) -> Entitlement:
    row = await entitlements.get(session, entitlement_id, lock=True)
    if row is None:
        raise NotFoundError("No such entitlement")
    return row


async def revoke(
    session: AsyncSession, entitlement_id: uuid.UUID, *, now: datetime,
    actor_id: uuid.UUID | None, reason: str | None,
) -> Entitlement:  # fmt: skip
    row = await _locked(session, entitlement_id)
    if row.status == "revoked":
        return row
    before = entitlements.snapshot(row)
    row.status, row.updated_at = "revoked", now
    await session.flush()
    entitlements.add_event(session, row, "revoked", actor_id=actor_id, reason=reason,
                           before=before, now=now)  # fmt: skip
    await _emit(session, row, "revoked", now)
    return row


async def shorten(
    session: AsyncSession, entitlement_id: uuid.UUID, ends_at: datetime, *, now: datetime,
    actor_id: uuid.UUID | None, reason: str | None,
) -> Entitlement:  # fmt: skip
    """Move the end earlier (never later: extending is a new grant)."""
    row = await _locked(session, entitlement_id)
    if ends_at <= row.starts_at or (row.ends_at is not None and ends_at >= row.ends_at):
        raise ValidationAppError("The new end must fall inside the current validity",
                                 code="invalid_end")  # fmt: skip
    before = entitlements.snapshot(row)
    row.ends_at, row.updated_at = ends_at, now
    await session.flush()
    entitlements.add_event(session, row, "shortened", actor_id=actor_id, reason=reason,
                           before=before, now=now)  # fmt: skip
    await _emit(session, row, "shortened", now)
    return row
