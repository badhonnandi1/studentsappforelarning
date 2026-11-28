"""Frozen read models other modules get from ``auth`` (06 §C.1 step 2)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class EnrolmentDTO(BaseModel):
    """The context practice, exams and analytics attach to a student's work."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    track_id: uuid.UUID
    syllabus_version_id: uuid.UUID
    exam_year: int
    group_code: str | None
    version_lang: str
    status: str
    enrolled_at: datetime
