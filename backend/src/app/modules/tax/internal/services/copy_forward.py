"""Clone a syllabus version's tree into the next year's draft (06 §C.4 "Copy-forward").

The target must be an empty ``draft`` version of the same track. Every node gets a new id and
keeps its ``stable_key``, so "the same chapter" is still findable across years. Question
mappings are not copied (the content team re-maps by ``stable_key``).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ValidationAppError
from app.core.ids import uuid7
from app.modules.tax.internal.models import SyllabusVersion, TaxonomyNode
from app.modules.tax.internal.models.ltree_type import ids_of, path_of
from app.modules.tax.internal.repositories import nodes, tracks

COPIED = ("level_code", "depth", "stable_key", "name_bn", "name_en", "sort", "icon")
COPIED_FLAGS = ("is_free", "marks_weight", "is_active")


async def copy_into(
    session: AsyncSession, source: SyllabusVersion, target: SyllabusVersion, now: datetime
) -> int:
    """Clone ``source``'s nodes into ``target`` in the caller's transaction; return the count."""
    if source.track_id != target.track_id:
        raise ValidationAppError(
            "copy_from must be a version of the same track", code="other_track"
        )
    if target.status != "draft" or await tracks.version_has_nodes(session, target.id):
        raise ConflictError("Copy-forward needs an empty draft version", code="target_not_empty")
    rows = await nodes.in_version(session, source.id)
    new_id: dict[uuid.UUID, uuid.UUID] = {row.id: uuid7() for row in rows}
    clones = [
        TaxonomyNode(
            id=new_id[row.id],
            syllabus_version_id=target.id,
            parent_id=None if row.parent_id is None else new_id[row.parent_id],
            path=path_of(new_id[i] for i in ids_of(row.path)),
            created_at=now,
            updated_at=now,
            **{name: getattr(row, name) for name in (*COPIED, *COPIED_FLAGS)},
        )
        for row in rows
    ]
    nodes.add_all(session, clones)
    await session.flush()
    return len(clones)
