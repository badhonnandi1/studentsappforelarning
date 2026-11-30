"""Countdowns (07 §D.5) and the staff template editor."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CODE_PATTERN = r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$"
Lang = Literal["bn", "en"]
Channel = Literal["push", "sms", "inbox"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TrackRef(BaseModel):
    id: uuid.UUID
    code: str | None
    name: str | None


class CountdownOut(BaseModel):
    enrolment_id: uuid.UUID
    track: TrackRef
    exam_year: int
    starts_on: date | None
    days_left: int | None
    is_confirmed: bool


class CountdownsOut(BaseModel):
    items: list[CountdownOut]


class TemplateIn(_In):
    code: str = Field(pattern=CODE_PATTERN, max_length=80)
    lang: Lang
    channel: Channel
    body: str = Field(min_length=1, max_length=2000)


class TemplatePatch(_In):
    lang: Lang
    channel: Channel
    body: str = Field(min_length=1, max_length=2000)
    version: int = Field(ge=1)  # the version being replaced (optimistic concurrency)


class TemplateOut(BaseModel):
    code: str
    lang: Lang
    channel: Channel
    body: str
    version: int
    updated_at: datetime
