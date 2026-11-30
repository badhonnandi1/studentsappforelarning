"""Write ledger rows for intents and publish ``reward.granted`` for each new one."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules import nfr
from app.modules.gam.contracts.events import REWARD_GRANTED, RewardGranted
from app.modules.gam.contracts.rewards import RewardIntent
from app.modules.gam.internal.models import RewardTransaction
from app.modules.gam.internal.repositories import ledger


async def write(
    session: AsyncSession, user_id: uuid.UUID, enrolment_id: uuid.UUID | None,
    intents: Sequence[RewardIntent], *, on: date, recorded_at: datetime, rule_version: int,
) -> list[RewardTransaction]:  # fmt: skip
    rows = [{"id": uuid7(), "user_id": user_id, "track_enrolment_id": enrolment_id,
             "kind": i.kind, "amount": i.amount, "reason_code": i.reason_code,
             "source_type": i.source_type, "source_id": i.source_id, "idempotency_key": i.key,
             "rule_version": rule_version, "effective_dhaka_date": on, "recorded_at": recorded_at}
            for i in intents]  # fmt: skip
    new = await ledger.insert_new(session, rows)
    for row in new:
        payload = RewardGranted(
            transaction_id=row.id, kind=row.kind, amount=row.amount,  # type: ignore[arg-type]
            reason_code=row.reason_code, track_enrolment_id=row.track_enrolment_id,
            effective_dhaka_date=row.effective_dhaka_date, recorded_at=row.recorded_at,
            rule_version=row.rule_version)  # fmt: skip
        await nfr.publish(session, nfr.make_event(
            REWARD_GRANTED, aggregate_type="reward_transaction", aggregate_id=row.id,
            payload=payload.model_dump(mode="json"), now=recorded_at, user_id=user_id,
            track_enrolment_id=row.track_enrolment_id))  # fmt: skip
    order = {i.key: n for n, i in enumerate(intents)}
    return sorted(new, key=lambda r: order[r.idempotency_key])
