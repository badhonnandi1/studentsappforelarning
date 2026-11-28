"""``score_response``: auto-scoring of one response against a key (06 §C.3; used from B3).

- An empty response is a skip and scores 0.
- A wrong answer scores ``-negative``: the marks deducted per wrong answer (0.25 or 0.5 in
  BD exams; 0 when negative marking is off).
- Fill-in needs every blank right. Each blank is normalised the same way as ``keys_equal``.
- Matching is all-or-nothing at P0. ``partial_matching=True`` awards marks per correct pair,
  with no deduction.
- Numeric uses the key's tolerance, inclusive at the boundary.
- CQ, short and essay return ``manual``.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.modules.qb.contracts.question_types import (
    RESPONSE_MODELS,
    BlanksResponse,
    BoolResponse,
    FillInKey,
    MatchingKey,
    McqKey,
    NumericKey,
    PairsResponse,
    SelectedResponse,
    TextResponse,
    TrueFalseKey,
    ValueResponse,
    WrittenKey,
    parse_key,
)
from app.modules.qb.contracts.scoring import Score
from app.shared.bangla_text import normalise

ZERO = Decimal(0)
SKIPPED = Score("skipped", ZERO)


def _fill_in(key: FillInKey, response: BlanksResponse) -> bool | None:
    if not any(blank.strip() for blank in response.blanks):
        return None
    if len(response.blanks) != len(key.blanks):
        return False
    return all(
        normalise(given) in {normalise(a) for a in accepted}
        for given, accepted in zip(response.blanks, key.blanks, strict=True)
    )


def _right(key: Any, response: Any) -> bool | None:
    """True or False for an auto-scored answer, None for a skip."""
    match key, response:
        case McqKey(), SelectedResponse():
            return None if not response.selected else set(response.selected) == set(key.correct)
        case TrueFalseKey(), BoolResponse():
            return None if response.answer is None else response.answer is key.correct
        case FillInKey(), BlanksResponse():
            return _fill_in(key, response)
        case MatchingKey(), PairsResponse():
            return None if not response.pairs else response.pairs == key.pairs
        case NumericKey(), ValueResponse():
            return None if response.value is None else key.accepts(response.value)
    raise AssertionError("key and response checked against the type")  # pragma: no cover


def score_response(
    question_type: str,
    key: Any,
    response: Any,
    marks: Decimal,
    negative: Decimal = ZERO,
    *,
    partial_matching: bool = False,
) -> Score:
    """``key`` is key JSON or a parsed key. ``response`` must be the type's response model
    (``parse_response``); anything else raises ``ValueError``."""
    if marks <= 0 or negative < 0:
        raise ValueError("marks must be positive and negative marking non-negative")
    parsed = parse_key(question_type, key)
    if not isinstance(response, RESPONSE_MODELS[question_type]):
        raise ValueError(f"a {type(response).__name__} does not answer a {question_type}")
    if isinstance(parsed, WrittenKey) and isinstance(response, TextResponse):
        return Score("manual", None) if response.text.strip() else SKIPPED
    if partial_matching and isinstance(parsed, MatchingKey) and isinstance(response, PairsResponse):
        if not response.pairs:
            return SKIPPED
        hits = sum(response.pairs.get(left) == right for left, right in parsed.pairs.items())
        earned = marks * hits / len(parsed.pairs)
        return Score("correct" if hits == len(parsed.pairs) else "wrong", earned)
    right = _right(parsed, response)
    if right is None:
        return SKIPPED
    return Score("correct", marks) if right else Score("wrong", -negative)
