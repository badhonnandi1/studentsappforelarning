"""Search contracts (NFR-04): what an owning module hands in to index, and how callers query.

The owning module builds ``SearchDoc`` values (QB, for question versions); NFR derives the
search columns (lexemes, folded and Banglish text, maths tokens) and stores them.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

Lang = Literal["bn", "en"]


@dataclass(frozen=True)
class SearchDoc:
    entity_id: uuid.UUID
    lang: Lang
    texts: list[str]  # body, stimulus, options, explanation...: maths inline as ``$…$``
    entity_type: str = "question_version"
    question_id: uuid.UUID | None = None
    question_version_id: uuid.UUID | None = None
    tenant_id: uuid.UUID | None = None
    node_ids: list[uuid.UUID] = field(default_factory=list)  # ancestors included
    syllabus_version_ids: list[uuid.UUID] = field(default_factory=list)
    question_type: str | None = None
    difficulty: int | None = None
    source_kind: str | None = None
    source_year: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SearchFilter:
    """Every filter is optional. ``node_ids`` matches a row mapped to any of them or to a node
    below them (rows carry their ancestors); ``direct_node_ids`` only the nodes themselves.
    ``public`` restricts to rows without a tenant; otherwise ``tenant_ids`` (when set) admits
    those tenants' rows plus the public ones. ``within`` (scope roots) narrows the same way as
    ``node_ids``, and both must hold."""

    entity_type: str = "question_version"
    lang: Lang | None = None
    statuses: tuple[str, ...] = ("active",)
    node_ids: tuple[uuid.UUID, ...] = ()
    direct_node_ids: tuple[uuid.UUID, ...] = ()
    within: tuple[uuid.UUID, ...] | None = None
    question_types: tuple[str, ...] = ()
    public: bool = False
    tenant_ids: tuple[uuid.UUID, ...] | None = None
    source_kind: str | None = None
    source_year: int | None = None
    difficulty_min: int | None = None
    difficulty_max: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)  # jsonb containment (``@>``)
    metadata_tags: tuple[str, ...] = ()  # every tag must be present


@dataclass(frozen=True)
class SearchHit:
    entity_id: uuid.UUID
    question_id: uuid.UUID | None
    lang: str
    status: str
    score: float
    metadata: dict[str, Any]


@dataclass(frozen=True)
class SearchPage:
    hits: list[SearchHit]
    next_cursor: str | None
