"""Import parsing (06 §E ``test_importers``): every format gives the same rows, invalid rows
carry their line and field errors, and the file limits (rows, size, macros) reject a file."""

from __future__ import annotations

import json
import uuid

import pytest

from app.core.errors import ValidationAppError
from app.core.settings import get_settings
from app.modules import qb
from app.modules.qb.internal.importers import base, readers
from tests.support.import_files import BUILDERS, HEADER, INVALID, VALID, csv_bytes, with_macros

NODE = uuid.uuid4()
DEFAULTS = qb.ImportDefaults(source_rights="own", default_node_id=NODE)


@pytest.mark.parametrize("kind", sorted(BUILDERS))
def test_every_format_reads_the_same_rows(kind: str) -> None:
    rows = qb.parse_import(kind, BUILDERS[kind](), DEFAULTS)
    shift = 1 if kind == "json" else 0  # JSON numbers are array positions, not file lines
    assert [r.row_no + shift for r in rows if r.question] == VALID
    assert [r.row_no + shift for r in rows if not r.question] == INVALID
    mcq = rows[0].question
    assert mcq is not None
    assert (mcq.type, mcq.node_ids, mcq.primary_node_id) == ("mcq_single", [NODE], NODE)
    assert mcq.version.answer_key == {"type": "mcq_single", "correct": ["ga"]}
    assert mcq.version.tags == ["physics", "board"]
    assert mcq.version.content["bn"].options is not None
    assert [o.label for o in mcq.version.content["bn"].options] == ["ka", "kha", "ga", "gha"]
    assert rows[2].errors == [{"loc": ["answer"], "msg": "The answer is required"}]
    assert rows[3].errors[0]["loc"] == ["version", "difficulty_author"]


def test_mapping_profile_renames_headers_and_picks_the_sheet() -> None:
    header = ["Type", "Question", "A", "B", "C", "D", "Correct", "Tags", "Level"]
    renamed = dict(zip(header, HEADER, strict=True))
    mapping = {"columns": renamed, "sheet": "questions"}
    rows = qb.parse_import("xlsx", BUILDERS["xlsx"](header), qb.ImportDefaults(
        source_rights="own", default_node_id=NODE, mapping=mapping))  # fmt: skip
    assert [r.row_no for r in rows if r.question] == VALID


def test_every_flat_type_maps_to_its_key() -> None:
    rows = {
        "true_false": {"answer": "মিথ্যা"},
        "fill_in": {"answer": "ঢাকা|Dhaka||৫"},
        "numeric": {"answer": "50±2%"},
        "cq": {"part_1_bn": "ক", "part_2_bn": "খ", "part_3_bn": "গ", "part_4_bn": "ঘ"},
        "short": {"answer": "মডেল উত্তর"},
        "mcq_multi_statement": {"option_1": "i", "option_2": "ii", "answer": "2"},
    }
    keys = {}
    for qtype, extra in rows.items():
        parsed = base.check(2, {"type": qtype, "body_bn": "প্রশ্ন", **extra}, None, DEFAULTS)
        assert parsed.question is not None, (qtype, parsed.errors)
        keys[qtype] = parsed.question.version
    assert keys["true_false"].answer_key == {"type": "true_false", "correct": False}
    assert keys["fill_in"].answer_key["blanks"] == [["ঢাকা", "Dhaka"], ["৫"]]
    assert keys["numeric"].answer_key == {"type": "numeric", "value": "50", "tolerance_rel": "0.02"}
    assert [p.marks for p in keys["cq"].subparts] == [1, 2, 3, 4]
    assert keys["cq"].marks == 10
    assert keys["short"].subparts[0].model_answer_bn == "মডেল উত্তর"
    assert keys["mcq_multi_statement"].answer_key["correct"] == ["kha"]
    bad = base.check(7, {"type": "matching", "body_bn": "x"}, None, DEFAULTS)
    assert bad.errors == [{"loc": ["type"], "msg": "matching questions can be imported from "
                                                   "JSON only"}]  # fmt: skip
    for answer in ("৫", "x", "9.8±"):
        wrong = base.check(3, {"type": "mcq_single", "body_bn": "x", "option_1": "a", "option_2": "b",
                               "answer": answer}, None, DEFAULTS)  # fmt: skip
        assert wrong.errors[0]["loc"] == ["answer"]
    assert base.check(3, {"type": "numeric", "body_bn": "x", "answer": "abc"}, None,
                      DEFAULTS).errors[0]["loc"] == ["answer"]  # fmt: skip
    assert base.check(3, {"type": "true_false", "body_bn": "x", "answer": "maybe"}, None,
                      DEFAULTS).errors[0]["loc"] == ["answer"]  # fmt: skip


def test_json_takes_full_question_objects() -> None:
    full = {"type": "matching", "version": {
        "answer_key": {"type": "matching", "pairs": {"a": "1", "b": "2"}},
        "content": {"bn": {"body": "মিলাও", "options": [
            {"label": "a", "text": "x", "column": "left"}, {"label": "b", "text": "y",
                                                          "column": "left"},
            {"label": "1", "text": "p", "column": "right"},
            {"label": "2", "text": "q", "column": "right"}]}}}}  # fmt: skip
    (row,) = qb.parse_import("json", json.dumps([full]).encode(), DEFAULTS)
    assert row.question is not None, row.errors
    assert (row.question.source_rights, row.question.node_ids) == ("own", [NODE])


def test_file_limits_reject_the_whole_file(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = get_settings().import_max_rows
    many = csv_bytes(rows=[["true_false", f"q{n}", "", "", "", "", "true", "", ""]
                           for n in range(rows + 1)])  # fmt: skip
    for kind, data, code in (
        ("csv", many, "too_many_rows"),
        ("json", json.dumps([{}] * (rows + 1)).encode(), "too_many_rows"),
        ("docx", with_macros(BUILDERS["docx"]()), "macro_enabled"),
        ("xlsx", b"not a zip", "unreadable_file"),
        ("docx", BUILDERS["xlsx"](), "unreadable_file"),
        ("json", b"{}", "unreadable_file"),
        ("json", b"\xff", "unreadable_file"),
        ("csv", b"\xff\xfe", "unreadable_file"),
    ):
        with pytest.raises(ValidationAppError) as caught:
            qb.parse_import(kind, data, DEFAULTS)
        assert caught.value.code == code, kind
    monkeypatch.setattr(get_settings(), "import_max_bytes", 10)
    with pytest.raises(ValidationAppError, match="too large"):
        qb.parse_import("csv", csv_bytes(), DEFAULTS)
    monkeypatch.undo()
    monkeypatch.setattr(readers, "MAX_EXPANDED", 10)
    with pytest.raises(ValidationAppError, match="expands"):
        qb.parse_import("xlsx", BUILDERS["xlsx"](), DEFAULTS)
