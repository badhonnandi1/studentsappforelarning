"""``POST /v1/practice/answers:sync`` (07 §D.1): up to 50 offline answers, each with its
session, and one result per answer in request order."""

from __future__ import annotations

import uuid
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
