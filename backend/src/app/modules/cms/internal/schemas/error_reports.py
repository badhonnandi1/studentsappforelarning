"""Bodies and filters for ``/v1/admin/error-reports`` (06 §D.2)."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

Kind = Literal["wrong_key", "typo", "wrong_explanation", "out_of_syllabus", "other"]
Status = Literal["open", "triaged", "resolved", "rejected", "merged"]


class TriageIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    action: Literal["accept", "reject", "merge"]
    merge_into_id: uuid.UUID | None = None
    note: Annotated[str, StringConstraints(max_length=2000)] | None = None

    @model_validator(mode="after")
    def _target(self) -> Self:
        if (self.action == "merge") != (self.merge_into_id is not None):
            raise ValueError("merge_into_id is required for merge and only for merge")
        return self


class QueueParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Status | None = None
    kind: Kind | None = None
    subject_node_id: uuid.UUID | None = None
    overdue: bool = False
    cursor: str | None = None
    limit: int = 20
