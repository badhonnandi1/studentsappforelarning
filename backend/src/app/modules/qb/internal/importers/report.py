"""The validation report as an xlsx file: one line per row with its status and errors."""

from __future__ import annotations

import io
from collections.abc import Iterable
from typing import Any

from openpyxl import Workbook

HEADER = ("row_no", "status", "errors")
CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _errors(errors: list[dict[str, Any]]) -> str:
    return "; ".join(f"{'.'.join(map(str, e.get('loc', [])))}: {e.get('msg', '')}"
                     for e in errors)  # fmt: skip


def build(rows: Iterable[tuple[int, str, list[dict[str, Any]]]]) -> bytes:
    book = Workbook(write_only=True)
    sheet = book.create_sheet("report")
    sheet.append(HEADER)
    for row_no, status, errors in rows:
        sheet.append((row_no, status, _errors(errors)))
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
