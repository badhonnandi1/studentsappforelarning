"""Answer keys and responses for all 10 types (06 §C.4, §E): valid and invalid keys, numeric
tolerance edges, the matching bijection, and the response shape picked by the type."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from app.modules import qb
from app.modules.qb.contracts.question_types import NumericKey

pytestmark = pytest.mark.unit

VALID: list[tuple[str, dict[str, Any]]] = [
    ("mcq_single", {"correct": ["ka"]}),
    ("mcq_multi_statement", {"correct": ["gha"]}),
    ("mcq_stimulus", {"correct": ["খ"]}),
    ("true_false", {"correct": False}),
    ("fill_in", {"blanks": [["নিউটন", "Newton"], ["৯.৮"]]}),
    ("matching", {"pairs": {"a": "3", "b": "1", "c": "2"}}),
    ("numeric", {"value": "9.8", "tolerance_abs": "0.05"}),
    ("numeric", {"value": -273.15, "tolerance_rel": "0.01"}),
    ("cq", {}),
    ("short", {}),
    ("essay", {"type": "essay"}),
]
INVALID: list[tuple[str, dict[str, Any]]] = [
    ("mcq_single", {"correct": []}),
    ("mcq_single", {"correct": ["ka", "kha"]}),
    ("mcq_single", {"correct": ["Ka"]}),  # labels are lower case
    ("mcq_single", {"correct": ["ka"], "explanation": "x"}),  # extra field
    ("mcq_stimulus", {"type": "mcq_single", "correct": ["ka"]}),  # another type's key
    ("true_false", {"correct": "yes"}),
    ("fill_in", {"blanks": []}),
    ("fill_in", {"blanks": [[]]}),
    ("fill_in", {"blanks": [["a", "b", "c", "d", "e", "f"]]}),
    ("fill_in", {"blanks": [["১০", "10"]]}),  # the same answer after normalisation
    ("fill_in", {"blanks": [["  "]]}),
    ("matching", {"pairs": {"a": "1"}}),
    ("matching", {"pairs": {"a": "1", "b": "1"}}),  # not one-to-one
    ("numeric", {"value": 1}),  # no tolerance
    ("numeric", {"value": 1, "tolerance_abs": 0.1, "tolerance_rel": 0.1}),
    ("numeric", {"value": 0, "tolerance_rel": 0.1}),
    ("numeric", {"value": 1, "tolerance_abs": -0.1}),
    ("numeric", {"value": 1, "tolerance_rel": 2}),
    ("numeric", {"value": "NaN", "tolerance_abs": 0}),
    ("cq", {"model_answer": "x"}),
]


@pytest.mark.parametrize(("qtype", "data"), VALID)
def test_valid_keys(qtype: str, data: dict[str, Any]) -> None:
    assert qb.parse_key(qtype, data).type == qtype


@pytest.mark.parametrize(("qtype", "data"), INVALID)
def test_invalid_keys(qtype: str, data: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match=r".+"):
        qb.parse_key(qtype, data)


def test_every_type_has_a_key_and_a_response_shape() -> None:
    assert {qtype for qtype, _ in VALID} == qb.QUESTION_TYPES
    assert qb.AUTO_SCORED | qb.WRITTEN_TYPES == qb.QUESTION_TYPES
    with pytest.raises(ValueError, match="unknown question type"):
        qb.parse_key("poll", {})
    with pytest.raises(ValueError, match="unknown question type"):
        qb.parse_response("poll", {})


@pytest.mark.parametrize(
    ("key", "given", "accepted"),
    [
        ({"value": "0.3", "tolerance_abs": "0.1"}, "0.4", True),  # exact boundary, no float error
        ({"value": "0.3", "tolerance_abs": "0.1"}, "0.2", True),
        ({"value": "0.3", "tolerance_abs": "0.1"}, "0.4000001", False),
        ({"value": "-5", "tolerance_abs": "0.5"}, "-5.5", True),
        ({"value": "-5", "tolerance_abs": "0.5"}, "-4.4", False),
        ({"value": "200", "tolerance_rel": "0.05"}, "210", True),  # 5% of 200 is 10
        ({"value": "200", "tolerance_rel": "0.05"}, "210.01", False),
        ({"value": "-200", "tolerance_rel": "0.05"}, "-190", True),  # relative to |value|
        ({"value": "-200", "tolerance_rel": "0.05"}, "-189.99", False),
        ({"value": "7", "tolerance_abs": "0"}, "7.000", True),
    ],
)
def test_numeric_tolerance_edges(key: dict[str, str], given: str, accepted: bool) -> None:
    parsed = qb.parse_key("numeric", key)
    assert isinstance(parsed, NumericKey)
    assert parsed.accepts(Decimal(given)) is accepted


@pytest.mark.parametrize(
    ("qtype", "data", "ok"),
    [
        ("mcq_single", {"selected": ["ka"]}, True),
        ("mcq_single", {"selected": ["ka", "kha"]}, False),
        ("mcq_multi_statement", {"selected": []}, True),
        ("numeric", {"value": 3.5}, True),
        ("numeric", {"value": "abc"}, False),
        ("true_false", {"bool": True}, True),
        ("true_false", {"answer": True}, True),
        ("true_false", {"bool": "yes"}, False),
        ("fill_in", {"blanks": ["x", ""]}, True),
        ("matching", {"pairs": {"a": "1"}}, True),
        ("essay", {"text": "x" * 5001}, False),
        ("cq", {"selected": ["ka"]}, False),
    ],
)
def test_response_shape_follows_the_type(qtype: str, data: dict[str, Any], ok: bool) -> None:
    if ok:
        qb.parse_response(qtype, data)
    else:
        with pytest.raises(ValidationError):
            qb.parse_response(qtype, data)
