"""What ANL needs to know about one answer (07 §C.4 step 5). PRAC builds it; ANL never reads
``practice`` tables, so a rebuild is fed the same facts in the same order."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

Outcome = Literal[
    "correct", "wrong", "skipped", "pending"
]  # pending: a written item not yet marked


@dataclass(frozen=True)
class AnswerFact:
    user_id: uuid.UUID
    track_enrolment_id: uuid.UUID
    node_id: uuid.UUID  # the question's primary node
    outcome: Outcome
    time_spent_ms: int
    effective_at: datetime
    effective_dhaka_date: date
    new_session: bool  # the first answer of its session counts the session on this day
