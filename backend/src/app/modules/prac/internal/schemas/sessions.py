"""Session start and read bodies (07 §D.1, 14 §2 ``QuestionPayload``)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules import qb

Kind = Literal["lesson", "custom", "chapter", "textbook", "past_paper", "mistakes", "weak_topic",
               "similar"]  # fmt: skip
Mode = Literal["learn", "test"]
Short = Annotated[str, Field(min_length=1, max_length=64)]
NEEDS_NODE = frozenset({"lesson", "chapter", "textbook", "weak_topic"})


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceFilter(_In):
    kind: Literal["board", "admission", "job", "school", "textbook_exercise", "model_test",
                  "original"]  # fmt: skip
    board: Short | None = None
    year: int | None = Field(default=None, ge=1950, le=2100)
    unit: Short | None = None
    exam_name: Short | None = None


class NegativeMarking(_In):
    enabled: bool
    per_wrong: float = 0.25

    @field_validator("per_wrong")
    @classmethod
    def _known(cls, v: float) -> float:
        if v not in (0.25, 0.5):
            raise ValueError("per_wrong must be 0.25 or 0.5")
        return v

    @property
    def per_wrong_marks(self) -> Decimal:
        return Decimal(str(self.per_wrong)) if self.enabled else Decimal(0)


class CustomFilters(_In):
    node_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    count: int = Field(ge=5, le=100)
    time_limit_s: int | None = Field(default=None, ge=60, le=14400)
    difficulty: list[Annotated[int, Field(ge=1, le=5)]] = Field(default_factory=list, max_length=5)
    source: SourceFilter | None = None
    types: list[qb.QuestionType] = Field(default_factory=list, max_length=20)
    negative_marking: NegativeMarking | None = None


class StartSessionIn(_In):
    client_session_id: uuid.UUID
    enrolment_id: uuid.UUID
    kind: Kind
    mode: Mode | None = None  # default: test for past papers, learn otherwise
    node_id: uuid.UUID | None = None
    paper_id: uuid.UUID | None = None
    filters: CustomFilters | None = None
    question_ids: list[uuid.UUID] | None = Field(default=None, min_length=1, max_length=20)
    count: int | None = Field(default=None, ge=5, le=100)  # chapter, mistakes, weak topic
    lite: bool = False

    @model_validator(mode="after")
    def _inputs(self) -> Self:
        need = {"past_paper": "paper_id", "custom": "filters", "similar": "question_ids"}.get(
            self.kind, "node_id" if self.kind in NEEDS_NODE else None)  # fmt: skip
        if need is not None and getattr(self, need) is None:
            raise ValueError(f"{need} is required for kind {self.kind}")
        return self


class OptionOut(BaseModel):
    label: str
    html: str


class MediaOut(BaseModel):
    kind: str
    url: str | None = None
    media_ref: str | None = None
    alt: str | None = None


class SubpartOut(BaseModel):
    id: uuid.UUID
    label: str
    ordinal: int
    marks: Decimal
    prompt: str


class QuestionPayload(BaseModel):
    """Never carries an answer key: keys and explanations arrive with the answer result."""

    position: int
    question_version_id: uuid.UUID
    question_id: uuid.UUID
    type: str
    lang: str
    body_html: str
    options: list[OptionOut] = Field(default_factory=list)
    media: list[MediaOut] = Field(default_factory=list)
    marks: Decimal
    time_estimate_s: int
    subparts: list[SubpartOut] = Field(default_factory=list)
    note: str | None = None  # the learner's own note on this question (01 §3.9)


class ConceptCard(BaseModel):
    note_id: uuid.UUID
    title: str


class SessionOut(BaseModel):
    session_id: uuid.UUID
    mode: Mode
    kind: str
    status: str
    items: list[QuestionPayload]
    time_limit_s: int | None = None
    negative_marking: Decimal = Decimal(0)
    concept_card: ConceptCard | None = None
    started_at: datetime
    answers: list[dict[str, Any]] = Field(default_factory=list)
