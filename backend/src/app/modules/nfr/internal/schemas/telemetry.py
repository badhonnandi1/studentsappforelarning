"""Client telemetry (07 §D.6, 14: ``POST /v1/events:batch``).

The batch is checked as a whole (1 to 100 events). Each event is then checked on its own, so
one bad event is reported by index and the rest are kept.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    WithJsonSchema,
)

EventType = Literal["screen_view", "lesson_open", "question_view", "time_on_question",
                    "client_timing"]  # fmt: skip
TYPES = frozenset(EventType.__args__)  # type: ignore[attr-defined]
PropKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
PropValue = Annotated[str, StringConstraints(max_length=200)] | int | float | bool | None


class TelemetryEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: EventType
    occurred_at: AwareDatetime
    session_id: uuid.UUID | None = None
    question_version_id: uuid.UUID | None = None
    props: dict[PropKey, PropValue] = Field(default_factory=dict)


# Events stay loose here and are checked one by one; the schema still shows their shape.
Events = Annotated[list[Any], Field(min_length=1, max_length=100),
                   WithJsonSchema({"type": "array", "minItems": 1, "maxItems": 100,
                                   "items": TelemetryEvent.model_json_schema()})]  # fmt: skip


class EventBatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    events: Events


class Rejected(BaseModel):
    index: int
    reason: Literal["unknown_type", "invalid", "props_too_large"]


class EventBatchOut(BaseModel):
    accepted: int
    rejected: list[Rejected]
