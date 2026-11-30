"""File → numbered rows for xlsx (openpyxl), csv, docx (python-docx) and json (06 §C.3, §C.8).

- **Row numbers** are what the author sees: the spreadsheet or table line (the header is line
  1) or the 1-based position in the JSON array.
- **Limits:** at most 20,000 rows and 50 MB. A larger file is rejected whole.
- **Office files** are zip archives. They are refused when they hold macros (``.docm`` and
  ``vbaProject.bin``) or expand past 200 MB, which protects against zip bombs.
- **XML:** openpyxl parses with defusedxml when it is installed, as it is here. python-docx
  parses with lxml and entity resolution off. Neither runs macros.
- **Word:** the template is a table whose first row holds the column names (06 §C.3, "template
  styles"). Maths is written as ``$…$`` LaTeX, because Word equations (OMML) carry no text.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from typing import Any

import docx
import openpyxl

from app.core.errors import ValidationAppError
from app.core.settings import get_settings

Rows = list[tuple[int, dict[str, Any]]]
MAX_EXPANDED = 200 * 1024 * 1024
MACRO_MARKERS = ("vbaproject.bin", "macroenabled")


def _fail(message: str, code: str, **details: Any) -> ValidationAppError:
    return ValidationAppError(message, code=code, details=details or None)


def _too_many(count: int) -> None:
    limit = get_settings().import_max_rows
    if count > limit:
        raise _fail("The file has too many rows", "too_many_rows", max_rows=limit)


def _zip_guard(data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.infolist()
            content_types = archive.read("[Content_Types].xml").decode("utf-8", "replace")
    except (zipfile.BadZipFile, KeyError) as exc:
        raise _fail("The file is not a valid Office document", "unreadable_file") from exc
    if sum(i.file_size for i in names) > MAX_EXPANDED:
        raise _fail("The file expands too far", "unreadable_file")
    lowered = content_types.lower() + " ".join(i.filename.lower() for i in names)
    if any(marker in lowered for marker in MACRO_MARKERS):
        raise _fail("Files with macros are not accepted", "macro_enabled")


def _table(header: list[Any], body: list[tuple[int, list[Any]]]) -> Rows:
    names = [None if h is None else str(h).strip() for h in header]
    out: Rows = []
    for line, cells in body:
        row = {n: c for n, c in zip(names, cells, strict=False) if n and c not in (None, "")}
        if row:
            out.append((line, row))
    return out


def read_xlsx(data: bytes, mapping: dict[str, Any]) -> Rows:
    _zip_guard(data)
    try:
        book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises many types for a damaged file
        raise _fail("The spreadsheet could not be read", "unreadable_file") from exc
    sheet = book[mapping["sheet"]] if mapping.get("sheet") in book.sheetnames else book.active
    if sheet is None:
        raise _fail("The spreadsheet has no sheet", "unreadable_file")
    lines = sheet.iter_rows(values_only=True)
    header = list(next(lines, ()))
    body: list[tuple[int, list[Any]]] = []
    for line, cells in enumerate(lines, start=2):
        body.append((line, list(cells)))
        _too_many(len(body))
    book.close()
    return _table(header, body)


def read_csv(data: bytes, mapping: dict[str, Any]) -> Rows:
    del mapping
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise _fail("CSV files must be UTF-8", "unreadable_file") from exc
    lines = list(csv.reader(io.StringIO(text)))
    _too_many(len(lines) - 1)
    header = list(lines[0]) if lines else []
    return _table(header, [(n, list(cells)) for n, cells in enumerate(lines[1:], start=2)])


def read_docx(data: bytes, mapping: dict[str, Any]) -> Rows:
    del mapping
    _zip_guard(data)
    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:  # python-docx raises several types for a damaged file
        raise _fail("The Word file could not be read", "unreadable_file") from exc
    if not document.tables:
        raise _fail("The Word file needs a question table", "unreadable_file")
    table = document.tables[0]
    _too_many(len(table.rows) - 1)
    cells = [[cell.text for cell in row.cells] for row in table.rows]
    header = cells[0] if cells else []
    return _table(list(header), [(n, row) for n, row in enumerate(cells[1:], start=2)])


def read_json(data: bytes, mapping: dict[str, Any]) -> Rows:
    del mapping
    try:
        loaded = json.loads(data)
    except (ValueError, UnicodeDecodeError) as exc:
        raise _fail("The JSON file could not be read", "unreadable_file") from exc
    if not isinstance(loaded, list) or not all(isinstance(r, dict) for r in loaded):
        raise _fail("A JSON import is an array of question objects", "unreadable_file")
    _too_many(len(loaded))
    return list(enumerate(loaded, start=1))


READERS = {"xlsx": read_xlsx, "csv": read_csv, "docx": read_docx, "json": read_json}


def read(kind: str, data: bytes, mapping: dict[str, Any]) -> Rows:
    limit = get_settings().import_max_bytes
    if len(data) > limit:
        raise _fail("The file is too large", "file_too_large", max_bytes=limit)
    return READERS[kind](data, mapping)
