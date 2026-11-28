"""Events PRAC publishes through the outbox (v2 §3.3, 07 §C.9). Ids, scores and dates only."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.modules.nfr import register_payload

ANSWER_RECORDED = "answer.recorded"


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


register_payload(ANSWER_RECORDED, 1, AnswerRecorded)
