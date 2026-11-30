"""Events PAY publishes through the outbox (07 §C.9)."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.modules.nfr import register_payload

ENTITLEMENT_CHANGED = "entitlement.changed"


class EntitlementChanged(BaseModel):
    """``aggregate_id`` is the entitlement. ``user_id`` is whoever gains or loses the access
    (the beneficiary when there is one). Consumers drop cached access for that user."""

    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID
    product_id: uuid.UUID
    kind: Literal["granted", "revoked", "shortened"]
    source: str


register_payload(ENTITLEMENT_CHANGED, 1, EntitlementChanged)
