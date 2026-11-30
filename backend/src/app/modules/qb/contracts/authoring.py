"""The authoring payload (06 §D.2 ``POST /v1/admin/questions``), shared by CMS drafts and imports.

These models check shape and per-field limits only. Cross-field rules (the key against the
options, CQ marks, rubric sums, languages) live in ``qb.internal.services.validation`` and
report every problem at once with its field path.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.modules.qb.contracts.question_types import Label, QuestionType

Rights = Literal["own", "licensed", "public_board", "unknown"]
Bloom = Literal["knowledge", "comprehension", "application", "higher_ability"]
SourceKind = Literal[
    "board", "admission", "job", "school", "textbook_exercise", "model_test", "original"
]
Lang = Literal["bn", "en"]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20_000)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
Marks = Annotated[Decimal, Field(gt=0, max_digits=7, decimal_places=2)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OptionIn(_In):
    """``column`` is only for matching: ``left`` items are keys of the pairs, ``right`` values."""

    label: Label
    text: Text
    column: Literal["left", "right"] | None = None


class ContentIn(_In):
    body: Text
    options: list[OptionIn] | None = Field(default=None, max_length=20)
    stimulus: Text | None = None
    explanation: Text | None = None


class RubricIn(_In):
    ordinal: int = Field(ge=1, le=20)
    description_bn: Text
    description_en: Text | None = None
    marks: Marks


class SubpartIn(_In):
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8)]
    ordinal: int = Field(ge=1, le=8)
    marks: Marks
    bloom_level: Bloom | None = None
    prompt_bn: Text
    prompt_en: Text | None = None
    model_answer_bn: Text | None = None
    model_answer_en: Text | None = None
    rubric: list[RubricIn] = Field(default_factory=list, max_length=20)


class SourceIn(_In):
    board: str | None = Field(default=None, max_length=32)
    year: int | None = Field(default=None, ge=1950, le=2100)
    kind: SourceKind | None = None
    school: Short | None = None
    university: Short | None = None
    unit: Short | None = None
    bcs_no: int | None = Field(default=None, ge=1, le=200)
    exam_name: Short | None = None


class VersionIn(_In):
    answer_key: dict[str, Any]
    marks: Marks = Decimal(1)
    time_estimate_s: int = Field(default=60, ge=5, le=7200)
    difficulty_author: int | None = Field(default=None, ge=1, le=5)
    bloom_level: Bloom | None = None
    source: SourceIn = Field(default_factory=SourceIn)
    tags: list[Tag] = Field(default_factory=list, max_length=30)
    video_url: Annotated[str, StringConstraints(pattern=r"^https://", max_length=500)] | None = None
    concept_note_id: uuid.UUID | None = None
    content: dict[Lang, ContentIn] = Field(min_length=1)
    subparts: list[SubpartIn] = Field(default_factory=list, max_length=6)

    @field_validator("tags")
    @classmethod
    def _unique_tags(cls, tags: list[str]) -> list[str]:
        return list(dict.fromkeys(tag.lower() for tag in tags))


class QuestionIn(_In):
    type: QuestionType
    source_rights: Rights
    rights_note: Short | None = None
    node_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    primary_node_id: uuid.UUID
    version: VersionIn
