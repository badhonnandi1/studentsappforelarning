"""Write search rows: upsert one row per (entity, language), or change rows' status.

``tsv`` is ``array_to_tsvector`` over lexemes built in Python (``text_fields.lexemes``), so the
stored lexemes are exactly the query's lexemes whatever the database locale.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import ARRAY, Text, cast, func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules.nfr.contracts.search import SearchDoc
from app.modules.nfr.internal.models import SearchDocument
from app.modules.nfr.internal.search import math_canonical, text_fields

STATUSES = ("active", "retired")


def _row(doc: SearchDoc, now: datetime) -> dict[str, object]:
    fields = text_fields.fields(doc.texts)
    maths = [t for text in doc.texts if text for t in math_canonical.text_tokens(text)]
    return {
        "id": uuid7(), "entity_type": doc.entity_type, "entity_id": doc.entity_id,
        "question_id": doc.question_id, "question_version_id": doc.question_version_id,
        "lang": doc.lang, "tenant_id": doc.tenant_id,
        "node_ids": list(dict.fromkeys(doc.node_ids)),
        "syllabus_version_ids": list(dict.fromkeys(doc.syllabus_version_ids)),
        "question_type": doc.question_type, "difficulty": doc.difficulty,
        "source_kind": doc.source_kind, "source_year": doc.source_year, "status": "active",
        "tsv": func.array_to_tsvector(cast(fields.lexemes, ARRAY(Text))),
        "folded_text": fields.folded, "banglish_text": fields.banglish,
        "math_tokens": list(dict.fromkeys(maths)), "metadata": doc.metadata, "updated_at": now,
    }  # fmt: skip


async def index_documents(
    session: AsyncSession, docs: Sequence[SearchDoc], *, now: datetime
) -> None:
    """Insert or replace the rows (active). Runs in the caller's transaction."""
    for doc in docs:
        row = _row(doc, now)
        stmt = insert(SearchDocument).values(row)
        keep = {k: stmt.excluded[k] for k in row if k not in ("id", "entity_type", "entity_id",
                                                              "lang")}  # fmt: skip
        await session.execute(stmt.on_conflict_do_update(
            constraint="uq_search_documents_entity_type_entity_id_lang", set_=keep))  # fmt: skip


async def set_document_status(
    session: AsyncSession,
    entity_ids: Sequence[uuid.UUID],
    status: str,
    *,
    now: datetime,
    entity_type: str = "question_version",
) -> int:
    """Mark the entities' rows ``active`` or ``retired``; returns the rows changed."""
    if status not in STATUSES:
        raise ValueError(f"unknown search status {status!r}")
    if not entity_ids:
        return 0
    result = await session.execute(
        update(SearchDocument)
        .where(SearchDocument.entity_type == entity_type,
               SearchDocument.entity_id.in_(entity_ids), SearchDocument.status != status)
        .values(status=status, updated_at=now)
        .execution_options(synchronize_session=False)
    )  # fmt: skip
    return int(getattr(result, "rowcount", 0) or 0)
