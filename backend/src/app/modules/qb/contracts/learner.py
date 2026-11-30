"""Learner-side reads of papers and concept notes (PRAC sessions, `/v1/papers`, 07 §D.1)."""

from __future__ import annotations

import uuid
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)


class PaperItemDTO(_Frozen):
    position: int
    question_version_id: uuid.UUID
    section_label: str | None


class PaperDTO(_Frozen):
    id: uuid.UUID
    kind: str
    board_code: str | None
    year: int
    unit: str | None
    exam_name: str | None
    title_bn: str
    title_en: str
    tenant_id: uuid.UUID | None
    total_marks: Decimal
    duration_min: int
    status: str
    items: tuple[PaperItemDTO, ...] = ()
    track_ids: tuple[uuid.UUID, ...] = ()


class ConceptNoteDTO(_Frozen):
    id: uuid.UUID
    node_id: uuid.UUID
    kind: str
    title_bn: str
    title_en: str | None
    rendered_html: str | None
    status: str
    tenant_id: uuid.UUID | None


class PaperListing(_Frozen):
    """A published platform paper as the learner browses it: no items (07 §D.1)."""

    id: uuid.UUID
    kind: str
    board_code: str | None
    year: int
    unit: str | None
    exam_name: str | None
    title_bn: str
    title_en: str
    total_marks: Decimal
    duration_min: int
    question_count: int
