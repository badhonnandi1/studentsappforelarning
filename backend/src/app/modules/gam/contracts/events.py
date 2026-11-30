"""Events GAM publishes through the outbox (07 §C.9). Ids, amounts and dates only: no PII."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.modules.nfr import register_payload

REWARD_GRANTED = "reward.granted"
STREAK_SETTLED = "streak.settled"


class RewardGranted(BaseModel):
    """``aggregate_id`` is the transaction; boards apply ``kind == 'xp'`` rows by
    ``recorded_at`` to the enrolment's track."""

    model_config = ConfigDict(extra="forbid")

    transaction_id: uuid.UUID
    kind: Literal["xp", "freeze", "badge", "coins"]
    amount: int
    reason_code: str
    track_enrolment_id: uuid.UUID | None
    effective_dhaka_date: date
    recorded_at: datetime
    rule_version: int


class StreakSettled(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dhaka_date: date
    status: Literal["counted", "frozen", "missed"]
    length: int
    freezes_held: int


register_payload(REWARD_GRANTED, 1, RewardGranted)
register_payload(STREAK_SETTLED, 1, StreakSettled)
