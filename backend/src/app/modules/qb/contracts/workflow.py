"""What CMS needs to run the workflow on a version (06 §B.4): state, author, key and scope.

CMS owns the workflow; QB owns the rows. ``qb.version_state`` reads (and optionally locks) this,
and ``qb.set_status`` applies a transition that CMS has already checked.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

Lock = Literal["version", "question"] | None


class VersionState(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    question_id: uuid.UUID
    type: str
    version_no: int
    status: str
    authored_by: uuid.UUID
    answer_key: dict[str, Any]
    supersedes_id: uuid.UUID | None
    tenant_id: uuid.UUID | None
    source_rights: str
    question_status: str
    current_version_id: uuid.UUID | None
    published_id: uuid.UUID | None  # the question's published version now, if any
    primary_node_id: uuid.UUID
    node_ids: tuple[uuid.UUID, ...]


class VersionSummary(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: uuid.UUID
    version_no: int
    status: str
    authored_by: uuid.UUID
    supersedes_id: uuid.UUID | None
    created_at: datetime
    verified_at: datetime | None
    published_at: datetime | None
    retired_at: datetime | None
    render_status: str
    index_status: str


class QuestionSummary(BaseModel):
    """The question row for the CMS editor (06 §D.2 ``GET /v1/admin/questions/{id}``)."""

    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    type: str
    status: str
    tenant_id: uuid.UUID | None
    source_rights: str
    rights_note: str | None
    current_version_id: uuid.UUID | None
    created_by: uuid.UUID
    created_at: datetime
    primary_node_id: uuid.UUID
    node_ids: tuple[uuid.UUID, ...]
    versions: tuple[VersionSummary, ...]  # newest first
