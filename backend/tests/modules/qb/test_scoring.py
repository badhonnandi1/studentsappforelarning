"""``score_response`` for each auto-scored type (06 §E): negative marking 0.25 and 0.5,
unanswered = skipped, the wrong combination for multi-statement, written → manual."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from app.modules import qb

pytestmark = pytest.mark.unit
ONE, QUARTER, HALF = Decimal(1), Decimal("0.25"), Decimal("0.5")
KEYS: dict[str, dict[str, Any]] = {
    "mcq_single": {"correct": ["ka"]},
    "mcq_multi_statement": {"correct": ["gha"]},  # "i, ii and iii"
    "mcq_stimulus": {"correct": ["kha"]},
    "true_false": {"correct": True},
    "fill_in": {"blanks": [["নিউটন", "newton"], ["৯.৮", "9.81"]]},
    "matching": {"pairs": {"a": "2", "b": "3", "c": "1"}},
    "numeric": {"value": "9.8", "tolerance_abs": "0.1"},
}
CASES: list[tuple[str, dict[str, Any], str]] = [
    ("mcq_single", {"selected": ["ka"]}, "correct"),
    ("mcq_single", {"selected": ["kha"]}, "wrong"),
    ("mcq_single", {"selected": []}, "skipped"),
    ("mcq_multi_statement", {"selected": ["gha"]}, "correct"),
    ("mcq_multi_statement", {"selected": ["ga"]}, "wrong"),  # "i and iii" is the wrong set
    ("mcq_stimulus", {"selected": ["kha"]}, "correct"),
    ("true_false", {"bool": True}, "correct"),
    ("true_false", {"bool": False}, "wrong"),
    ("true_false", {}, "skipped"),
    ("fill_in", {"blanks": ["Newton", "9.8"]}, "correct"),
    ("fill_in", {"blanks": [" নিউটন ", "9.81"]}, "correct"),
    ("fill_in", {"blanks": ["Newton", "10"]}, "wrong"),
    ("fill_in", {"blanks": ["Newton"]}, "wrong"),  # a blank missing
    ("fill_in", {"blanks": ["", " "]}, "skipped"),
    ("matching", {"pairs": {"a": "2", "b": "3", "c": "1"}}, "correct"),
    ("matching", {"pairs": {"a": "2", "b": "1", "c": "3"}}, "wrong"),
    ("matching", {"pairs": {}}, "skipped"),
    ("numeric", {"value": "9.9"}, "correct"),
    ("numeric", {"value": 9.91}, "wrong"),
    ("numeric", {}, "skipped"),
]


@pytest.mark.parametrize(("qtype", "raw", "outcome"), CASES)
@pytest.mark.parametrize("negative", [Decimal(0), QUARTER, HALF])
def test_auto_scored(qtype: str, raw: dict[str, Any], outcome: str, negative: Decimal) -> None:
    score = qb.score_response(qtype, KEYS[qtype], qb.parse_response(qtype, raw), ONE, negative)
    assert score.outcome == outcome
    expected = {"correct": ONE, "wrong": -negative, "skipped": Decimal(0)}[outcome]
    assert score.marks_awarded == expected
    assert score.is_correct is {"correct": True, "wrong": False, "skipped": None}[outcome]


def test_marks_scale_and_partial_matching() -> None:
    response = qb.parse_response("matching", {"pairs": {"a": "2", "b": "1", "c": "3"}})
    key = KEYS["matching"]
    assert qb.score_response("matching", key, response, Decimal(3), HALF).marks_awarded == -HALF
    partial = qb.score_response("matching", key, response, Decimal(3), partial_matching=True)
    assert (partial.outcome, partial.marks_awarded) == ("wrong", Decimal(1))
    full = qb.parse_response("matching", {"pairs": key["pairs"]})
    best = qb.score_response("matching", key, full, Decimal(3), partial_matching=True)
    assert (best.outcome, best.marks_awarded) == ("correct", Decimal(3))
    empty = qb.parse_response("matching", {})
    assert (
        qb.score_response("matching", key, empty, ONE, partial_matching=True).outcome == "skipped"
    )


@pytest.mark.parametrize("qtype", ["cq", "short", "essay"])
def test_written_types_are_manual(qtype: str) -> None:
    answered = qb.score_response(qtype, {}, qb.parse_response(qtype, {"text": "F = ma"}), ONE)
    assert (answered.outcome, answered.marks_awarded, answered.is_correct) == ("manual", None, None)
    blank = qb.score_response(qtype, {}, qb.parse_response(qtype, {"text": "  "}), ONE)
    assert blank.outcome == "skipped"


def test_mismatched_response_and_bad_marks_raise() -> None:
    value = qb.parse_response("numeric", {"value": 1})
    with pytest.raises(ValueError, match="does not answer"):
        qb.score_response("mcq_single", KEYS["mcq_single"], value, ONE)
    selected = qb.parse_response("mcq_single", {"selected": ["ka"]})
    with pytest.raises(ValueError, match="marks"):
        qb.score_response("mcq_single", KEYS["mcq_single"], selected, Decimal(0))
    with pytest.raises(ValueError, match="marks"):
        qb.score_response("mcq_single", KEYS["mcq_single"], selected, ONE, Decimal("-0.5"))
