"""Admin curriculum requests (06 §D.1)."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Icon = Annotated[str, StringConstraints(max_length=200)]
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{2,39}$")]
LevelCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
StableKey = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_.-]{1,200}$")]
Year = Annotated[int, Field(ge=2020, le=2045)]  # the DB range (01 §4.6), inside 14's 2000–2100
TrackKind = Literal["academic", "admission", "job", "madrasah", "technical"]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LevelIn(In):
    depth: Annotated[int, Field(ge=1, le=8)]
    level_code: LevelCode
    name_bn: Name
    name_en: Name


def _check_levels(levels: list[LevelIn] | None) -> None:
    if levels is None:
        return
    depths = sorted(level.depth for level in levels)
    if depths != list(range(1, len(levels) + 1)):
        raise ValueError("level depths must be 1..n with no gaps")
    if len({level.level_code for level in levels}) != len(levels):
        raise ValueError("level codes must be unique")


class TrackIn(In):
    code: Slug
    kind: TrackKind
    name_bn: Name
    name_en: Name
    icon: Icon | None = None
    sort: int = 0
    bilingual_required: bool = False
    levels: Annotated[list[LevelIn], Field(min_length=1, max_length=8)]

    @model_validator(mode="after")
    def _levels(self) -> TrackIn:
        _check_levels(self.levels)
        return self


class TrackPatch(In):
    name_bn: Name | None = None
    name_en: Name | None = None
    icon: Icon | None = None
    sort: int | None = None
    is_active: bool | None = None
    bilingual_required: bool | None = None
    levels: Annotated[list[LevelIn] | None, Field(min_length=1, max_length=8)] = None

    @model_validator(mode="after")
    def _levels(self) -> TrackPatch:
        _check_levels(self.levels)
        return self


class VersionIn(In):
    track_id: uuid.UUID
    year: Year
    copy_from_version_id: uuid.UUID | None = None


class VersionPatch(In):
    status: Literal["active", "retired"]


class NodeIn(In):
    syllabus_version_id: uuid.UUID
    parent_id: uuid.UUID | None = None
    level_code: LevelCode
    stable_key: StableKey
    name_bn: Name
    name_en: Name
    sort: int = 0
    icon: Icon | None = None
    is_free: bool = False
    marks_weight: Annotated[Decimal, Field(ge=0, le=100, decimal_places=2)] | None = None


class NodePatch(In):
    name_bn: Name | None = None
    name_en: Name | None = None
    sort: int | None = None
    icon: Icon | None = None
    is_free: bool | None = None
    is_active: bool | None = None
    marks_weight: Annotated[Decimal, Field(ge=0, le=100, decimal_places=2)] | None = None
    parent_id: uuid.UUID | None = None


class ExamDateIn(In):
    starts_on: date
    is_confirmed: bool = False
    source_url: HttpUrl | None = None
