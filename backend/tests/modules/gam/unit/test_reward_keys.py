"""Golden values for every ``reward_keys`` function (07 §C.6.1)."""

from __future__ import annotations

import uuid
from datetime import date

import pytest

from app.modules.gam.contracts import reward_keys as k

pytestmark = [pytest.mark.unit]
A = uuid.UUID("018f0000-0000-7000-8000-000000000001")
B = uuid.UUID("018f0000-0000-7000-8000-000000000002")
D = date(2026, 11, 26)


def test_golden_keys() -> None:
    assert [k.answer_attempted(A), k.answer_correct(A), k.key_correction(A, B),
            k.mistake_cleared(A), k.session_completed(A), k.daily_goal(D),
            k.mock_submitted(A, D), k.live_exam_submitted(A), k.written_attempt(A),
            k.ai_quiz_completed(A), k.freeze_grant(D, 7), k.freeze_consume(D),
            k.badge("first_week")] == [
        f"xp:answer_attempted:{A}", f"xp:answer_correct:{A}", f"xp:key_correction:{A}:{B}",
        f"xp:mistake_cleared:{A}", f"xp:session_completed:{A}", "xp:daily_goal:2026-11-26",
        f"xp:mock_submitted:{A}:2026-11-26", f"xp:live_exam_submitted:{A}",
        f"xp:written_attempt:{A}", f"xp:ai_quiz_completed:{A}", "freeze:grant:2026-11-26:7",
        "freeze:consume:2026-11-26", "badge:first_week"]  # fmt: skip
