"""``POST /v1/practice/answers:sync`` (07 §D.1): up to 50 offline answers, each with its
session, and one result per answer in request order. ``POST /v1/practice/answers/{id}/self-mark``:
the marks a learner gives each part of a written answer against its rubric."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.prac.contracts.answers import AnswerResult, SaveAnswerRequest


class SyncAnswer(SaveAnswerRequest):
    session_id: uuid.UUID


class SyncIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answers: list[SyncAnswer] = Field(min_length=1, max_length=50)


class SyncError(BaseModel):
    code: str


class SyncItem(BaseModel):
    answer_id: uuid.UUID
    status: Literal["stored", "duplicate", "rejected"]
    error: SyncError | None = None
    result: AnswerResult | None = None


class SyncOut(BaseModel):
    results: list[SyncItem]


class SelfMarkPart(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subpart_id: uuid.UUID
    marks_awarded: Decimal = Field(ge=0, max_digits=7, decimal_places=2)
    rubric_point_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)


class SelfMarkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parts: list[SelfMarkPart] = Field(min_length=1, max_length=6)


class SelfMarkOut(BaseModel):
    marks_awarded: str
    scoring_source: Literal["self"] = "self"
