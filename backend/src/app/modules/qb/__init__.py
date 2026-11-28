"""QB (qbank): question bank. Public API of the module.

Build 2 step 3 adds the answer-key type system: ``parse_key``/``parse_response`` validate key
and response JSON per question type, ``keys_equal`` backs blind verification, and
``score_response`` auto-scores one response (PRAC and EXAM from Build 3).
"""

from __future__ import annotations

from app.modules.qb.contracts.question_types import (
    AUTO_SCORED,
    OPTION_TYPES,
    QUESTION_TYPES,
    WRITTEN_TYPES,
    AnswerKey,
    QuestionType,
    Response,
    parse_key,
    parse_response,
)
from app.modules.qb.contracts.scoring import Score
from app.modules.qb.internal.services.key_compare import keys_equal
from app.modules.qb.internal.services.scoring import score_response

CODE = "QB"
SCHEMA = "qbank"

__all__ = [
    "AUTO_SCORED",
    "CODE",
    "OPTION_TYPES",
    "QUESTION_TYPES",
    "SCHEMA",
    "WRITTEN_TYPES",
    "AnswerKey",
    "QuestionType",
    "Response",
    "Score",
    "keys_equal",
    "parse_key",
    "parse_response",
    "score_response",
]
