"""Bulk tree import from CSV or JSON rows (06 §C.3): idempotent and all-or-nothing.

Columns: ``stable_key, parent_key, level_code, name_bn, name_en, sort, is_free, icon,
marks_weight``. Rows may come in any order; parents are resolved by ``stable_key`` within the
file or the version. An existing ``stable_key`` with changed fields is updated; one with a
different parent is a row error (moves go through the editor). Any row error writes nothing.
"""

from __future__ import annotations

import csv
import io
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules import ops
from app.modules.tax.internal.models import SyllabusVersion, TaxonomyNode
from app.modules.tax.internal.models.ltree_type import label
from app.modules.tax.internal.repositories import nodes
from app.modules.tax.internal.schemas.admin import Icon, LevelCode, Name, StableKey
from app.modules.tax.internal.services.tree import bump, level_map, open_version

FIELDS = ("level_code", "name_bn", "name_en", "sort", "is_free", "icon", "marks_weight")


class ImportRow(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    stable_key: StableKey
    parent_key: StableKey | None = None
    level_code: LevelCode
    name_bn: Name
    name_en: Name
    sort: int = 0
    is_free: bool = False
    icon: Icon | None = None
    marks_weight: Decimal | None = None


@dataclass
class ImportResult:
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    errors: list[dict[str, Any]] = field(default_factory=list)


def parse(data: bytes, fmt: str) -> list[dict[str, Any]]:
    """CSV (header row) or a JSON array of objects; blank CSV cells become absent."""
    if fmt == "json":
        loaded = json.loads(data)
        if not isinstance(loaded, list):
            raise ValueError("JSON tree import must be an array of rows")
        return [dict(item) for item in loaded]
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
    return [{k: v for k, v in row.items() if k and v not in (None, "")} for row in reader]


def _validate(
    raw: list[dict[str, Any]], result: ImportResult
) -> tuple[dict[str, ImportRow], dict[str, int]]:
    """Valid rows by ``stable_key`` and each one's 1-based line in the file."""
    rows: dict[str, ImportRow] = {}
    lines: dict[str, int] = {}
    for index, item in enumerate(raw, start=1):
        try:
            row = ImportRow.model_validate(item)
        except ValidationError as exc:
            fields = sorted({str(e["loc"][0]) for e in exc.errors() if e["loc"]})
            result.errors.append({"row": index, "error": "invalid", "fields": fields})
            continue
        if row.stable_key in rows:
            result.errors.append({"row": index, "error": "duplicate_stable_key"})
            continue
        rows[row.stable_key], lines[row.stable_key] = row, index
    return rows, lines


def _depths(
    rows: dict[str, ImportRow],
    line: dict[str, int],
    existing: dict[str, TaxonomyNode],
    result: ImportResult,
) -> dict[str, int]:
    """Depth of every file row by walking parent keys; unknown parents and cycles are errors."""
    depth: dict[str, int] = {}
    for key in rows:
        chain, cursor = [], key
        while cursor in rows and cursor not in depth and cursor not in chain:
            chain.append(cursor)
            cursor = rows[cursor].parent_key or ""
        if cursor in chain:
            result.errors.append({"row": line[key], "error": "parent_cycle"})
            continue
        base = depth.get(cursor) or (existing[cursor].depth if cursor in existing else None)
        if cursor == "":
            base = 0
        if base is None:
            result.errors.append({"row": line[key], "error": "unknown_parent"})
            continue
        for offset, item in enumerate(reversed(chain), start=1):
            depth[item] = base + offset
    return depth


async def apply_rows(
    session: AsyncSession, version: SyllabusVersion, raw: list[dict[str, Any]], now: datetime
) -> ImportResult:
    """Validate and write in the caller's transaction (the version row is already locked)."""
    result = ImportResult()
    rows, line = _validate(raw, result)
    existing = {n.stable_key: n for n in await nodes.in_version(session, version.id)}
    depth = _depths(rows, line, existing, result)
    levels = await level_map(session, version.track_id)
    key_of = {n.id: n.stable_key for n in existing.values()}
    for key, row in rows.items():
        index = line[key]
        if key in depth and levels.get(depth[key]) != row.level_code:
            result.errors.append({"row": index, "error": "level_mismatch"})
        old = existing.get(key)
        old_parent = None if old is None or old.parent_id is None else key_of[old.parent_id]
        if old is not None and old_parent != row.parent_key:
            result.errors.append({"row": index, "error": "parent_changed"})
    if result.errors:
        return result
    for key in sorted(rows, key=lambda k: depth[k]):
        _write(session, version, rows[key], depth[key], existing, now, result)
    if result.created or result.updated:
        version.updated_at = bump(version.updated_at, now)
    await session.flush()
    return result


async def import_tree(session: AsyncSession, actor: ops.AuditActor | Actor, version_id: uuid.UUID,
                  raw: list[dict[str, Any]], now: datetime) -> ImportResult:  # fmt: skip
    """Own transaction; audited with the counts (nothing is written when a row fails)."""
    async with session.begin():
        return await import_tree_in(session, actor, version_id, raw, now)


async def import_tree_in(session: AsyncSession, actor: ops.AuditActor | Actor, version_id: uuid.UUID,
                  raw: list[dict[str, Any]], now: datetime) -> ImportResult:  # fmt: skip
    """``import_tree`` in the caller's transaction (the import job's)."""
    version = await open_version(session, version_id)
    result = await apply_rows(session, version, raw, now)
    if not result.errors:
        target = ops.AuditTarget(type="syllabus_version", id=str(version_id))
        async with ops.audited(session, actor, "tax.tree.import", target, now=now) as a:
            a.after = {k: getattr(result, k) for k in ("created", "updated", "unchanged")}
    return result


def _write(
    session: AsyncSession,
    version: SyllabusVersion,
    row: ImportRow,
    depth: int,
    existing: dict[str, TaxonomyNode],
    now: datetime,
    result: ImportResult,
) -> None:
    values = row.model_dump(include=set(FIELDS))
    old = existing.get(row.stable_key)
    if old is not None:
        if all(getattr(old, k) == v for k, v in values.items()):
            result.unchanged += 1
            return
        for name, value in values.items():
            setattr(old, name, value)
        old.updated_at, result.updated = bump(old.updated_at, now), result.updated + 1
        return
    parent = existing.get(row.parent_key) if row.parent_key else None
    node_id: uuid.UUID = uuid7()
    node = TaxonomyNode(
        id=node_id,
        syllabus_version_id=version.id,
        parent_id=None if parent is None else parent.id,
        depth=depth,
        path=label(node_id) if parent is None else f"{parent.path}.{label(node_id)}",
        stable_key=row.stable_key,
        is_active=True,
        created_at=now,
        updated_at=now,
        **values,
    )
    session.add(node)
    existing[row.stable_key] = node
    result.created += 1
