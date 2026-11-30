"""Answer request and result (v2 §3.2, 14 §2 ``AnswerResult``, 07 §D.1)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

Lang = Literal["bn", "en"]


class ClientClock(BaseModel):
    """Monotonic evidence: ms since the device last synced with the server, and that sync."""

    model_config = ConfigDict(extra="forbid")

    monotonic_since_sync_ms: Annotated[int, Field(ge=0)] | None = None
    last_server_sync: AwareDatetime | None = None


class SaveAnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer_id: uuid.UUID  # device-generated UUIDv7; the idempotency key
    question_version_id: uuid.UUID
    lang: Lang
    response: dict[str, Any]  # validated against the item type
    time_spent_ms: int = Field(ge=0, le=86_400_000)
    answered_at: AwareDatetime  # the device's wall clock: audit only
    client: ClientClock | None = None


class AnswerResult(BaseModel):
    """Learn mode fills every field; Test mode returns only the receipt (``answer_id``,
    ``duplicate``) until the session completes."""

    answer_id: uuid.UUID
    duplicate: bool
    question_version_id: uuid.UUID | None = None
    is_correct: bool | None = None
    marks_awarded: str | None = None
    answer_key: dict[str, Any] | None = None
    explanation_html: str | None = None
    effective_at: datetime | None = None
    xp_awarded: int | None = None
    reward_pending: bool | None = None
    streak: dict[str, Any] | None = None
    goal: dict[str, Any] | None = None
