"""Public curriculum responses (06 §D.1)."""

from __future__ import annotations

import uuid
from datetime import date

from pydantic import BaseModel, ConfigDict


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class TrackOut(_Out):
    id: uuid.UUID
    code: str
    kind: str
    name_bn: str
    name_en: str
    icon: str | None
    sort: int


class TracksOut(BaseModel):
    items: list[TrackOut]


class VersionOut(_Out):
    id: uuid.UUID
    year: int
    status: str


class VersionsOut(BaseModel):
    items: list[VersionOut]


class NodeOut(_Out):
    id: uuid.UUID
    parent_id: uuid.UUID | None
    level_code: str
    depth: int
    stable_key: str
    name_bn: str
    name_en: str
    sort: int
    icon: str | None
    is_free: bool


class TreeVersionOut(_Out):
    id: uuid.UUID
    track_id: uuid.UUID
    year: int
    status: str


class TreeOut(BaseModel):
    version: TreeVersionOut
    nodes: list[NodeOut]


class NodeDetailOut(NodeOut):
    ancestors: list[NodeOut]
    children: list[NodeOut]


class ExamDateOut(_Out):
    exam_year: int
    starts_on: date
    is_confirmed: bool
    source_url: str | None


class ExamDatesOut(BaseModel):
    items: list[ExamDateOut]
