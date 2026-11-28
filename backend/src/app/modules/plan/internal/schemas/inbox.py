"""PLAN inbox, push tokens and preferences (07 §D.5)."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class NotificationOut(BaseModel):
    id: uuid.UUID
    category: str
    title: str
    body: str
    deep_link: str | None
    created_at: datetime
    read_at: datetime | None


class NotificationsPage(BaseModel):
    items: list[NotificationOut]
    next_cursor: str | None = None
    unread_count: int


class MarkReadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[uuid.UUID] | None = Field(default=None, min_length=1, max_length=100)
    all: bool = False

    @model_validator(mode="after")
    def _one(self) -> Self:
        if (self.ids is None) == (not self.all):
            raise ValueError("send either ids or all: true")
        return self


class PushTokenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=20, max_length=4096)
    platform: Literal["android", "web"]  # both are FCM tokens (stored platform: fcm)
    device_session_id: uuid.UUID | None = None


class PushTokenOut(BaseModel):
    id: uuid.UUID


class Categories(BaseModel):
    model_config = ConfigDict(extra="forbid")

    streak: bool = True
    exam: bool = True
    results: bool = True
    content: bool = True
    payment: bool = True


class PreferencesIO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    push_enabled: bool = True
    quiet_start: str | None = "22:00"  # Dhaka time; both null = no quiet hours
    quiet_end: str | None = "07:00"
    categories: Categories = Field(default_factory=Categories)

    @field_validator("quiet_start", "quiet_end")
    @classmethod
    def _hhmm(cls, value: str | None) -> str | None:
        if value is not None and not HHMM.fullmatch(value):
            raise ValueError("use HH:MM (24-hour)")
        return value

    @model_validator(mode="after")
    def _pair(self) -> Self:
        if (self.quiet_start is None) != (self.quiet_end is None):
            raise ValueError("set both quiet_start and quiet_end, or neither")
        return self
