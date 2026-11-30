"""Inputs and outputs of ``qb.get_selectable_versions`` (06 §B.2; PRAC candidates in 07 §C).

A version is selectable when it is published, rendered and indexed. Candidates are small rows
for a selection policy; the policy then loads the chosen versions with ``qb.get_versions``.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.qb.contracts.question_types import QuestionType

MAX_CANDIDATES = 5_000


class SelectableFilter(BaseModel):
    """Empty tuples mean "any". ``tenant_id=None`` reads the platform bank only; a tenant reads
    the platform bank and its own questions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    node_ids: tuple[uuid.UUID, ...] = ()
    include_descendants: bool = True
    types: tuple[QuestionType, ...] = ()
    difficulty: tuple[int, ...] = ()
    source_kind: str | None = None
    source_board: str | None = None
    source_year: int | None = None
    source_unit: str | None = None
    source_exam_name: str | None = None
    tenant_id: uuid.UUID | None = None
    lang: Literal["bn", "en"] | None = None
    exclude_ids: tuple[uuid.UUID, ...] = ()
    question_ids: tuple[uuid.UUID, ...] = ()
    limit: int = Field(default=1_000, ge=1, le=MAX_CANDIDATES)


class Candidate(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)

    question_version_id: uuid.UUID
    question_id: uuid.UUID
    type: str
    family_id: uuid.UUID | None
    marks: Decimal
    difficulty_author: int | None
    bloom_level: str | None
    primary_node_id: uuid.UUID | None
    source_kind: str | None
    source_board: str | None
    source_year: int | None
