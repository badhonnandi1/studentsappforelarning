"""GAM admin (07 §D.3): flags, rule versions and board rebuilds."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, Field


class FlagOut(BaseModel):
    user_id: uuid.UUID
    flag_count: int
    hidden: bool
    last_flag_at: datetime | None


class FlagsPage(BaseModel):
    items: list[FlagOut]
    next_cursor: str | None = None


class DecideIn(BaseModel):
    hide: bool
    reason: str = Field(min_length=3, max_length=500)


class RulesIn(BaseModel):
    effective_from: AwareDatetime
    rules: dict[str, Any]  # a RuleSet without version and effective_from (checked in the service)


class RulesOut(BaseModel):
    version: int


class RebuildIn(BaseModel):
    period: Literal["weekly", "monthly", "all_time"]
    period_key: str | None = Field(default=None, max_length=10)
    track_id: uuid.UUID | None = None


class JobOut(BaseModel):
    job_id: uuid.UUID
