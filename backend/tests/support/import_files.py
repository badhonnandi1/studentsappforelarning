"""Build import fixture files (csv, xlsx, docx table, json) from the same header and rows."""

from __future__ import annotations

import csv
import io
import json
import zipfile
from typing import Any

import docx
from openpyxl import Workbook

HEADER = ["type", "body_bn", "option_1", "option_2", "option_3", "option_4", "answer", "tags",
          "difficulty"]  # fmt: skip
ROWS = [
    ["mcq_single", "নিউটনের গতির সূত্র কয়টি?", "১", "২", "৩", "৪", "গ", "physics, board", "3"],
    ["true_false", "পৃথিবী গোলাকার", "", "", "", "", "সত্য", "", ""],
    ["mcq_single", "উত্তর নেই", "ক", "খ", "", "", "", "", ""],
    ["numeric", "g এর মান কত?", "", "", "", "", "9.8±0.1", "", "9"],
]
VALID, INVALID = [2, 3], [4, 5]  # file line numbers (the header is line 1)


def csv_bytes(header: list[str] = HEADER, rows: list[list[str]] = ROWS) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode()


def xlsx_bytes(header: list[str] = HEADER, rows: list[list[str]] = ROWS) -> bytes:
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = "questions"
    sheet.append(header)
    for row in rows:
        sheet.append([None if cell == "" else cell for cell in row])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def docx_bytes(header: list[str] = HEADER, rows: list[list[str]] = ROWS) -> bytes:
    document = docx.Document()
    document.add_paragraph("প্রশ্ন আমদানি টেমপ্লেট")
    table = document.add_table(rows=1 + len(rows), cols=len(header))
    for r, cells in enumerate([header, *rows]):
        for c, value in enumerate(cells):
            table.cell(r, c).text = value
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def json_bytes(header: list[str] = HEADER, rows: list[list[str]] = ROWS) -> bytes:
    items: list[dict[str, Any]] = [{k: v for k, v in zip(header, row, strict=True) if v}
                                   for row in rows]  # fmt: skip
    return json.dumps(items, ensure_ascii=False).encode()


def with_macros(office: bytes) -> bytes:
    """The same document with a VBA project inside, as a renamed ``.docm`` would carry."""
    source, out = zipfile.ZipFile(io.BytesIO(office)), io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        for item in source.infolist():
            target.writestr(item, source.read(item.filename))
        target.writestr("word/vbaProject.bin", b"\x00" * 16)
    return out.getvalue()


BUILDERS = {"csv": csv_bytes, "xlsx": xlsx_bytes, "docx": docx_bytes, "json": json_bytes}
