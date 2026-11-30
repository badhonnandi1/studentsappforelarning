"""Home, papers and concept notes (07 §D.1)."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel


class EnrolmentCard(BaseModel):
    enrolment_id: uuid.UUID
    track_id: uuid.UUID
    track_name: str | None
    exam_year: int


class PathStep(BaseModel):
    node_id: uuid.UUID
    name: str
    state: Literal["done", "current", "locked", "free"]
    progress_pct: int


class Tomorrow(BaseModel):
    kind: Literal["review_mistakes", "weak_topic", "next_topic"]
    node_id: uuid.UUID | None = None
    count: int


class Countdown(BaseModel):
    exam_name: str
    days: int


class GoalSmall(BaseModel):
    xp: int
    goal_xp: int
    reached: bool


class StreakSmall(BaseModel):
    length: int
    today_counted: bool
    at_risk: bool


class SummarySmall(BaseModel):
    xp_total: int
    level: int
    goal: GoalSmall
    streak: StreakSmall


class HomeOut(BaseModel):
    enrolment: EnrolmentCard
    path: list[PathStep]
    tomorrow: Tomorrow
    mistakes_open: int
    countdown: Countdown | None
    rewards: SummarySmall
    banners: list[dict[str, str]]


class PaperOut(BaseModel):
    paper_id: uuid.UUID
    title: str
    board: str | None
    year: int
    unit: str | None
    total_marks: str
    duration_min: int
    question_count: int


class PaperDetail(PaperOut):
    kind: str
    exam_name: str | None
    track_ids: list[uuid.UUID]


class PapersOut(BaseModel):
    items: list[PaperOut]
    next_cursor: str | None


class ConceptNoteOut(BaseModel):
    id: uuid.UUID
    title: str
    html: str | None
    node_id: uuid.UUID
