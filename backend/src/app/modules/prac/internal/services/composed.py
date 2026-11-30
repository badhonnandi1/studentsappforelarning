"""What a composer hands to session start: the ordered items and the session's settings."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.modules import qb


@dataclass(frozen=True)
class Composed:
    items: list[tuple[uuid.UUID, uuid.UUID]]  # (question_id, question_version_id), in order
    mode: str  # the kind's default; the request's mode wins when given
    node_id: uuid.UUID | None = None
    paper_id: uuid.UUID | None = None
    filters: dict[str, Any] = field(default_factory=dict)
    time_limit_s: int | None = None
    negative_marking: Decimal = Decimal(0)

    @classmethod
    def of(cls, chosen: Iterable[qb.Candidate], **settings: Any) -> Composed:
        return cls([(c.question_id, c.question_version_id) for c in chosen], **settings)
