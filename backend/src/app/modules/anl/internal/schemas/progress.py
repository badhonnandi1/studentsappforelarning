"""Progress responses (07 §D.1, 14 §3)."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field


class ReadinessOut(BaseModel):
    score: int = Field(ge=0, le=100)
    coverage: float
    recent_accuracy: float
    method_version: str


class TreeNodeOut(BaseModel):
    node_id: uuid.UUID
    level: str
    name: str
    attempts: int
    accuracy: float | None
    children: list[TreeNodeOut]


class TotalsOut(BaseModel):
    attempts: int
    correct: int
    study_time_ms_7d: int
    study_time_ms_30d: int


class StreakOut(BaseModel):
    length: int
    longest: int
    freezes: int


class DashboardOut(BaseModel):
    readiness: ReadinessOut
    tree: list[TreeNodeOut]
    totals: TotalsOut
    streak: StreakOut


class StartWeakOut(BaseModel):
    kind: Literal["weak_topic"]
    node_id: uuid.UUID


class WeakAreaOut(BaseModel):
    node_id: uuid.UUID
    name: str
    accuracy: float | None
    attempts: int
    start_session: StartWeakOut


class WeakAreasOut(BaseModel):
    items: list[WeakAreaOut]
