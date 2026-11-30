"""Error-report resolution and correction status (07 §D.6)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

Resolution = Literal["fixed_typo", "key_corrected", "explanation_fixed", "not_an_error"]


class ResolveIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    resolution: Resolution
    new_question_version_id: uuid.UUID | None = None
    note: Annotated[str, StringConstraints(max_length=2000)] | None = None

    @model_validator(mode="after")
    def _version(self) -> Self:
        if (self.resolution == "key_corrected") != (self.new_question_version_id is not None):
            raise ValueError("new_question_version_id is required for key_corrected and only "
                             "for it")  # fmt: skip
        return self


class ResolvedOut(BaseModel):
    id: uuid.UUID
    question_id: uuid.UUID
    status: str
    merged_into_id: uuid.UUID | None
    resolution: str | None
    correction_id: uuid.UUID | None


class CorrectionOut(BaseModel):
    id: uuid.UUID
    question_id: uuid.UUID
    status: str
    old_version_id: uuid.UUID
    new_version_id: uuid.UUID
    error_report_id: uuid.UUID | None
    processed: int
    changed: int
    total_estimate: int | None
    affected_users: int
    started_at: datetime | None
    finished_at: datetime | None
