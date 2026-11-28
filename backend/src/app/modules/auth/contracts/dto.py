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


class StaffGrantDTO(BaseModel):
    """One active (user, permission scope) pair: CMS picks eligible reviewers from these."""

    model_config = ConfigDict(frozen=True)

    user_id: uuid.UUID
    role_code: str
    scope_type: str
    scope_id: uuid.UUID | None


class BoardProfile(BaseModel):
    """What a leaderboard may know about a learner (NFR-07): the first name, the self-reported
    institution, the audiences it places them in, and whether others may see them."""

    model_config = ConfigDict(frozen=True)

    user_id: uuid.UUID
    first_name: str | None
    institution_name: str | None
    district_id: int | None
    institution_id: uuid.UUID | None
    visible: bool
