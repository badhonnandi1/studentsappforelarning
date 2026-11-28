"""The result of auto-scoring one response (consumed by PRAC and EXAM from Build 3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

Outcome = Literal["correct", "wrong", "skipped", "manual"]


@dataclass(frozen=True)
class Score:
    """``manual``: a written answer, scored later by self-marking, a teacher or AI; its marks are
    ``None``. A wrong answer under negative marking has negative marks; a skip scores 0."""

    outcome: Outcome
    marks_awarded: Decimal | None

    @property
    def is_correct(self) -> bool | None:
        return {"correct": True, "wrong": False}.get(self.outcome)
