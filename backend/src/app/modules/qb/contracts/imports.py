"""Import jobs as other modules see them (06 §D.2 ``/v1/admin/imports``, QB-07)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.modules.qb.contracts.authoring import QuestionIn

QUESTION_KINDS = ("xlsx", "csv", "docx", "json")
COMMIT_BATCH = 200


@dataclass(frozen=True)
class ImportDefaults:
    """Job-level values a row may leave out."""

    source_rights: str
    rights_note: str | None = None
    default_node_id: uuid.UUID | None = None
    mapping: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ParsedRow:
    """One file row: its 1-based number in the file, what was read, and either a question or
    the field errors (``[{loc, msg}]``)."""

    row_no: int
    raw: dict[str, Any]
    question: QuestionIn | None
    errors: list[dict[str, Any]]


@dataclass(frozen=True)
class ImportJobView:
    id: uuid.UUID
    kind: str
    status: str
    uploaded_by: uuid.UUID
    storage_key: str
    source_rights: str
    source_note: str | None
    default_node_id: uuid.UUID | None
    mapping_profile: dict[str, Any]
    totals: dict[str, Any]
    report_key: str | None
    created_at: datetime
    finished_at: datetime | None


@dataclass(frozen=True)
class ImportRowView:
    id: uuid.UUID
    row_no: int
    status: str
    errors: list[dict[str, Any]]
    payload: dict[str, Any]
    question_id: uuid.UUID | None
