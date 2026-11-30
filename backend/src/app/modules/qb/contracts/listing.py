"""The admin question list (CMS ``GET /v1/admin/questions`` without ``q``): one row per
question, showing its latest version."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class ListFilter:
    """Every filter is optional. ``node_ids`` and ``within`` are node sets the caller has
    already expanded (descendants included when wanted); a question matches when any of its
    mapped nodes is in the set, and must match both. ``tenant_ids=None`` admits every tenant."""

    types: tuple[str, ...] = ()
    statuses: tuple[str, ...] = ()
    node_ids: frozenset[uuid.UUID] | None = None
    within: frozenset[uuid.UUID] | None = None
    source_board: str | None = None
    source_year: int | None = None
    bloom: str | None = None
    difficulty_min: int | None = None
    difficulty_max: int | None = None
    tags: tuple[str, ...] = ()
    rights: str | None = None
    author_id: uuid.UUID | None = None
    has_explanation: bool | None = None
    lang: str | None = None
    tenant_ids: tuple[uuid.UUID, ...] | None = None


@dataclass(frozen=True)
class QuestionRow:
    question_id: uuid.UUID
    version_id: uuid.UUID
    type: str
    status: str
    snippet_bn: str | None
    snippet_en: str | None
    node_ids: list[uuid.UUID]
    primary_node_id: uuid.UUID
    source: dict[str, Any]
    difficulty: int | None
    tags: list[str]
    updated_at: datetime
