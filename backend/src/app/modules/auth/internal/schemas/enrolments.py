"""``/v1/me/enrolments`` bodies (06 §D.1)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Group = Literal["science", "business", "humanities"]
Lang = Literal["bn", "en"]


class EnrolmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track_id: uuid.UUID
    exam_year: int = Field(ge=2020, le=2045)
    group_code: Group | None = None
    version_lang: Lang


class EnrolmentPatch(BaseModel):
    """Only the fields sent change; ``status`` can only become ``closed``."""

    model_config = ConfigDict(extra="forbid")

    group_code: Group | None = None
    version_lang: Lang | None = None
    status: Literal["closed"] | None = None


class TrackRef(BaseModel):
    id: uuid.UUID
    code: str
    kind: str
    name_bn: str
    name_en: str


class VersionRef(BaseModel):
    id: uuid.UUID
    year: int
    status: str


class EnrolmentOut(BaseModel):
    id: uuid.UUID
    track: TrackRef
    syllabus_version: VersionRef
    exam_year: int
    group_code: str | None
    version_lang: str
    status: str
    enrolled_at: datetime


class EnrolmentsOut(BaseModel):
    items: list[EnrolmentOut]
