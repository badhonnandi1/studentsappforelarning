"""Events ANL publishes through the outbox. Ids and counts only: no PII."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict

from app.modules.nfr import register_payload

REBUILD_MISMATCH = "anl.rebuild_mismatch"


class RebuildMismatch(BaseModel):
    """The weekly audit found projections that differ from their rebuild; the per-user
    differences are in the events bucket at ``details_key``."""

    model_config = ConfigDict(extra="forbid")

    audit_id: uuid.UUID
    sample_size: int
    mismatches: int
    details_key: str


register_payload(REBUILD_MISMATCH, 1, RebuildMismatch)
