"""Cross-field rules of a version payload (06 §C.4) that the DB tests do not reach."""

from __future__ import annotations

from typing import Any

import pytest

from app.modules.qb.contracts.authoring import VersionIn
from app.modules.qb.internal.services import validation
from tests.modules.qb.conftest import MCQ, parts, version

pytestmark = pytest.mark.unit
OPTS = ["version", "content", "bn", "options"]


def _messages(qtype: str, **over: Any) -> list[tuple[list[Any], str]]:
    report = validation.check(qtype, VersionIn.model_validate(version(qtype, **over)))
    return [(e["loc"], e["msg"]) for e in report.errors]


def _with(options: list[dict[str, Any]], **key: Any) -> dict[str, Any]:
    return {"content": {"bn": {"body": "x", "options": options}}, **key}


def _locs(qtype: str, **over: Any) -> list[list[Any]]:
    return [loc for loc, _ in _messages(qtype, **over)]


def test_repeated_labels_and_stray_columns() -> None:
    twice = [*MCQ, {"label": "ka", "text": "again"}]
    assert "Option label 'ka' is repeated" in [
        m for _, m in _messages("mcq_single", **_with(twice))
    ]
    column = [{**MCQ[0], "column": "left"}, *MCQ[1:]]
    assert _locs("mcq_single", **_with(column)) == [OPTS]


def test_matching_shape() -> None:
    lone = [{"label": "a", "text": "x", "column": "left"}, {"label": "1", "text": "y"}]
    msgs = [m for _, m in _messages("matching", **_with(lone, answer_key={"pairs": {"a": "1"}}))]
    assert "Every matching option needs column left or right" in msgs
    assert "Give at least 2 left items and as many right items" in msgs


def test_duplicate_part_and_rubric_ordinals() -> None:
    twin = parts(5, 5)
    twin[1]["ordinal"] = 1
    twin[0]["rubric"] = [{"ordinal": 1, "description_bn": "ক", "marks": 2},
                         {"ordinal": 1, "description_bn": "খ", "marks": 3}]  # fmt: skip
    msgs = [m for _, m in _messages("cq", subparts=twin)]
    assert "Part ordinals must be unique" in msgs
    assert "Rubric ordinals must be unique" in msgs
    assert ["version", "subparts"] in _locs("short", subparts=parts(1, 1), marks=2)
