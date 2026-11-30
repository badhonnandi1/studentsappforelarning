"""``keys_equal`` for blind verification (06 §E): order-insensitive where order means nothing,
fill-in normalisation (Bangla digits, NFC, zero-width), numeric mutual tolerance."""

from __future__ import annotations

from typing import Any

import pytest

from app.modules import qb

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("qtype", "a", "b", "equal"),
    [
        ("mcq_single", {"correct": ["ka"]}, {"correct": ["ka"]}, True),
        ("mcq_multi_statement", {"correct": ["ga"]}, {"correct": ["gha"]}, False),
        ("true_false", {"correct": True}, {"correct": False}, False),
        # accepted answers within a blank in any order; blanks themselves keep their order
        ("fill_in", {"blanks": [["নিউটন", "newton"]]}, {"blanks": [["Newton", "নিউটন"]]}, True),
        ("fill_in", {"blanks": [["a"], ["b"]]}, {"blanks": [["b"], ["a"]]}, False),
        ("fill_in", {"blanks": [["১০ মিটার"]]}, {"blanks": [["10  মিটার"]]}, True),
        ("fill_in", {"blanks": [["নিয়ম"]]}, {"blanks": [["নি​য়ম"]]}, True),  # zero-width
        ("fill_in", {"blanks": [["য়"]]}, {"blanks": [["য়"]]}, True),  # NFC
        ("fill_in", {"blanks": [["a"]]}, {"blanks": [["a"], ["b"]]}, False),
        ("matching", {"pairs": {"a": "1", "b": "2"}}, {"pairs": {"b": "2", "a": "1"}}, True),
        ("matching", {"pairs": {"a": "1", "b": "2"}}, {"pairs": {"a": "2", "b": "1"}}, False),
        (
            "numeric",
            {"value": "6.2832", "tolerance_abs": "0.01"},
            {"value": "6.28", "tolerance_abs": "0.01"},
            True,
        ),
        (
            "numeric",
            {"value": "6.2832", "tolerance_abs": "0.01"},
            {"value": "6.28", "tolerance_abs": "0.001"},
            False,
        ),  # outside the stricter key
        (
            "numeric",
            {"value": "100", "tolerance_rel": "0.01"},
            {"value": "100.5", "tolerance_abs": "1"},
            True,
        ),
        ("cq", {}, {"type": "cq"}, True),
        ("essay", {}, {}, True),
    ],
)
def test_keys_equal(qtype: str, a: dict[str, Any], b: dict[str, Any], equal: bool) -> None:
    assert qb.keys_equal(qtype, a, b) is equal
    assert qb.keys_equal(qtype, b, a) is equal  # symmetric


def test_parsed_keys_are_accepted_and_invalid_ones_raise() -> None:
    key = qb.parse_key("mcq_single", {"correct": ["ka"]})
    assert qb.keys_equal("mcq_single", key, {"correct": ["ka"]})
    with pytest.raises(ValueError, match=r".+"):
        qb.keys_equal("mcq_single", {"correct": ["ka"]}, {"correct": True})
