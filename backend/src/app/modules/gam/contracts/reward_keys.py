"""The only builder of reward idempotency keys (07 §C.6.1, R-05).

Every path that can award (the answer transaction, the repair job, a rebuild, from B5 the exam
consumer) calls these functions, so the same event always yields the same key, which is unique
per user in ``reward_transactions``. No other code may build a key string.
"""

from __future__ import annotations

import uuid
from datetime import date


def answer_attempted(answer_id: uuid.UUID) -> str:
    return f"xp:answer_attempted:{answer_id}"


def answer_correct(answer_id: uuid.UUID) -> str:
    return f"xp:answer_correct:{answer_id}"


def key_correction(answer_id: uuid.UUID, correction_id: uuid.UUID) -> str:
    return f"xp:key_correction:{answer_id}:{correction_id}"


def mistake_cleared(question_id: uuid.UUID) -> str:
    return f"xp:mistake_cleared:{question_id}"


def session_completed(session_id: uuid.UUID) -> str:
    return f"xp:session_completed:{session_id}"


def daily_goal(dhaka_date: date) -> str:
    return f"xp:daily_goal:{dhaka_date.isoformat()}"


def mock_submitted(paper_or_exam_id: uuid.UUID, dhaka_date: date) -> str:
    return f"xp:mock_submitted:{paper_or_exam_id}:{dhaka_date.isoformat()}"


def live_exam_submitted(attempt_id: uuid.UUID) -> str:
    return f"xp:live_exam_submitted:{attempt_id}"


def written_attempt(submission_id: uuid.UUID) -> str:
    """B6."""
    return f"xp:written_attempt:{submission_id}"


def ai_quiz_completed(session_id: uuid.UUID) -> str:
    """B7."""
    return f"xp:ai_quiz_completed:{session_id}"


def freeze_grant(streak_started_on: date, milestone: int) -> str:
    return f"freeze:grant:{streak_started_on.isoformat()}:{milestone}"


def freeze_consume(dhaka_date: date) -> str:
    return f"freeze:consume:{dhaka_date.isoformat()}"


def badge(badge_code: str) -> str:
    """B7."""
    return f"badge:{badge_code}"
