"""Frozen read models other modules get from ``tax`` (06 §C.3)."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)


class LevelDTO(_Frozen):
    depth: int
    level_code: str
    name_bn: str
    name_en: str


class TrackDTO(_Frozen):
    id: uuid.UUID
    code: str
    kind: str
    name_bn: str
    name_en: str
    icon: str | None
    sort: int
    is_active: bool
    bilingual_required: bool


class SyllabusVersionDTO(_Frozen):
    id: uuid.UUID
    track_id: uuid.UUID
    year: int
    status: str


class NodeDTO(_Frozen):
    id: uuid.UUID
    syllabus_version_id: uuid.UUID
    parent_id: uuid.UUID | None
    level_code: str
    depth: int
    path: str
    stable_key: str
    name_bn: str
    name_en: str
    sort: int
    icon: str | None
    is_free: bool
    marks_weight: Decimal | None
    is_active: bool


class ExamDateDTO(_Frozen):
    exam_year: int
    starts_on: date
    is_confirmed: bool
    source_url: str | None


class TreeDTO(_Frozen):
    version: SyllabusVersionDTO
    nodes: tuple[NodeDTO, ...]
