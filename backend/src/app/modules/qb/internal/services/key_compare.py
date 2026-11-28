"""``keys_equal(type, a, b)``: does a verifier's independent key agree with the author's?

Used by blind verification (06 §B.4). Comparison ignores order wherever order carries no
meaning (selected labels, accepted answers within a blank), and normalises fill-in text the
same way scoring does (NFC, zero-width removed, Bangla digits to ASCII, case, whitespace).
Two numeric keys agree when each value falls inside the other key's tolerance. Written types
(CQ, short, essay) have no auto key, so their verification is a confirmation: always equal.
"""

from __future__ import annotations

from typing import Any

from app.modules.qb.contracts.question_types import (
    FillInKey,
    MatchingKey,
    McqKey,
    NumericKey,
    TrueFalseKey,
    WrittenKey,
    parse_key,
)
from app.shared.bangla_text import normalise


def _blank_sets(key: FillInKey) -> list[frozenset[str]]:
    return [frozenset(normalise(a) for a in accepted) for accepted in key.blanks]


def keys_equal(question_type: str, a: Any, b: Any) -> bool:
    """``a`` and ``b`` are key JSON or parsed keys; both must be valid for ``question_type``."""
    left, right = parse_key(question_type, a), parse_key(question_type, b)
    match left, right:
        case McqKey(), McqKey():
            return set(left.correct) == set(right.correct)
        case TrueFalseKey(), TrueFalseKey():
            return left.correct == right.correct
        case FillInKey(), FillInKey():
            return _blank_sets(left) == _blank_sets(right)
        case MatchingKey(), MatchingKey():
            return left.pairs == right.pairs
        case NumericKey(), NumericKey():
            return left.accepts(right.value) and right.accepts(left.value)
        case WrittenKey(), WrittenKey():
            return True
    raise AssertionError("parse_key returned keys of different types")  # pragma: no cover
