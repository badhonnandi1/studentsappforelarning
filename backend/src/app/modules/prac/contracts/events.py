"""Events PRAC publishes through the outbox (v2 §3.3, 07 §C.9). Ids, scores and dates only."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.modules.nfr import register_payload

ANSWER_RECORDED = "answer.recorded"
SESSION_COMPLETED = "session.completed"


class AnswerRecorded(BaseModel):
    """``occurred_at`` is the answer's effective time; ``topic_node_ids`` is the primary node
    then its ancestors, root last."""

    model_config = ConfigDict(extra="forbid")

    answer_id: uuid.UUID
    context: str
    session_id: uuid.UUID | None
    question_id: uuid.UUID
    question_version_id: uuid.UUID
    topic_node_ids: list[uuid.UUID]
    is_correct: bool | None
    marks_awarded: Decimal
    time_spent_ms: int
    effective_dhaka_date: date
    rapid_guess: bool = False  # GAM's board flags (07 §C.3 flags.py)


register_payload(ANSWER_RECORDED, 1, AnswerRecorded)


class SessionCompleted(BaseModel):
    """``occurred_at`` is the completion time. No field names a person (07 §C.9)."""

    model_config = ConfigDict(extra="forbid")

    session_id: uuid.UUID
    kind: str
    mode: str
    item_count: int
    answered: int
    correct: int
    wrong: int
    skipped: int
    score: Decimal
    xp_earned: int
    completed_dhaka_date: date


register_payload(SESSION_COMPLETED, 1, SessionCompleted)
