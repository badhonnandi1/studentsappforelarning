"""Frozen read models of a question version (06 §C.3) that other modules get from ``qb``.

Learner payloads use ``include_key=False``: ``answer_key`` is ``None``, and the parts of a
written question carry no model answers or rubric. Those are the answer and stay with staff,
markers and the scoring path. Explanations stay (they are shown after answering).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)


class ContentDTO(_Frozen):
    lang: str
    body: str
    options: tuple[dict[str, Any], ...] | None
    stimulus: str | None
    explanation: str | None
    rendered_html: str | None
    rendered_options: tuple[dict[str, Any], ...] | None
    rendered_explanation: str | None


class RubricPointDTO(_Frozen):
    id: uuid.UUID
    ordinal: int
    description_bn: str
    description_en: str | None
    marks: Decimal


class SubpartDTO(_Frozen):
    id: uuid.UUID
    label: str
    ordinal: int
    marks: Decimal
    bloom_level: str | None
    prompt_bn: str
    prompt_en: str | None
    model_answer_bn: str | None = None
    model_answer_en: str | None = None
    rubric: tuple[RubricPointDTO, ...] = ()


class QuestionVersionDTO(_Frozen):
    id: uuid.UUID
    question_id: uuid.UUID
    type: str
    version_no: int
    status: str
    tenant_id: uuid.UUID | None
    marks: Decimal
    time_estimate_s: int
    difficulty_author: int | None
    difficulty_computed: Decimal | None
    bloom_level: str | None
    source: dict[str, Any]
    source_board: str | None
    source_year: int | None
    source_kind: str | None
    tags: tuple[str, ...]
    video_url: str | None
    concept_note_id: uuid.UUID | None
    supersedes_id: uuid.UUID | None
    authored_by: uuid.UUID
    published_at: datetime | None
    render_status: str
    index_status: str
    content: tuple[ContentDTO, ...]
    subparts: tuple[SubpartDTO, ...]
    answer_key: dict[str, Any] | None = None

    @property
    def selectable(self) -> bool:
        """Published, rendered and indexed (v2 §7.1 step 6)."""
        return self.status == "published" and self.render_status == self.index_status == "done"


class CreatedVersion(_Frozen):
    question_id: uuid.UUID
    question_version_id: uuid.UUID
    version_no: int
    status: str
