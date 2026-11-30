"""``NextQuestionPolicy`` (v2 §1.1): every composer chooses items through this one interface.

P0 ships ``RuleBasedPolicy``. The adaptive policy (PRAC-08, Build 7) replaces it without
changing the session API, so a policy sees candidates and history, never the request.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from app.modules import qb


@dataclass(frozen=True)
class PolicyContext:
    user_id: uuid.UUID
    seed: str  # ties break the same way on a replay of the same session
    last_attempt: Mapping[uuid.UUID, datetime] = field(default_factory=dict)  # by question_id


class NextQuestionPolicy(Protocol):
    def select(
        self, ctx: PolicyContext, candidates: Sequence[qb.Candidate], n: int
    ) -> list[qb.Candidate]:
        """Up to ``n`` candidates, in serving order, at most one per question and family."""
        ...
