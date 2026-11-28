"""Previous-year papers and concept notes for learners (07 §D.1), read through QB.

- Papers are published platform papers. The detail has no questions; they arrive only
  through a ``past_paper`` session. A draft or tenant paper is 404.
- A concept note must be a published platform note; without access to its node it is 403
  ``forbidden`` with ``details.upgrade`` (the session-start rule), else 404.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError
from app.core.pagination import decode_cursor, encode_cursor
from app.core.security.actor import Actor
from app.modules import pay, qb, tax


def _title(lang: str, bn: str, en: str | None) -> str:
    return en if lang == "en" and en else bn


def _paper(p: qb.PaperListing, lang: str) -> dict[str, Any]:
    return {"paper_id": p.id, "title": _title(lang, p.title_bn, p.title_en),
            "board": p.board_code, "year": p.year, "unit": p.unit,
            "total_marks": str(p.total_marks), "duration_min": p.duration_min,
            "question_count": p.question_count}  # fmt: skip


async def browse(
    session: AsyncSession, *, lang: str, cursor: str | None, limit: int, **filters: Any
) -> dict[str, Any]:
    key = decode_cursor(cursor, 2)
    after = (int(key[0]), uuid.UUID(str(key[1]))) if key else None
    async with session.begin():
        rows = await qb.list_papers(session, after=after, limit=limit + 1, **filters)
    more, rows = len(rows) > limit, rows[:limit]
    return {"items": [_paper(p, lang) for p in rows],
            "next_cursor": encode_cursor([rows[-1].year, rows[-1].id]) if more else None}  # fmt: skip


async def detail(session: AsyncSession, paper_id: uuid.UUID, *, lang: str) -> dict[str, Any]:
    async with session.begin():
        paper = await qb.get_paper(session, paper_id)
    if paper is None or paper.status != "published" or paper.tenant_id is not None:
        raise NotFoundError("Paper not found", code="paper_not_found")
    listing = qb.PaperListing.model_validate({**paper.model_dump(exclude={"items", "track_ids"}),
                                              "question_count": len(paper.items)})  # fmt: skip
    return {
        **_paper(listing, lang),
        "kind": paper.kind,
        "exam_name": paper.exam_name,
        "track_ids": list(paper.track_ids),
    }


async def concept_note(
    session: AsyncSession, actor: Actor, note_id: uuid.UUID, now: datetime, *, lang: str
) -> dict[str, Any]:
    async with session.begin():
        note = await qb.get_concept_note(session, note_id)
        if note is None or note.status != "published" or note.tenant_id is not None:
            raise NotFoundError("Concept note not found", code="concept_note_not_found")
        if note.node_id not in await pay.allowed_nodes(session, actor.user_id, [note.node_id], now):
            node = await tax.get_node(session, note.node_id)
            version = (
                await tax.get_syllabus_version(session, node.syllabus_version_id) if node else None
            )
            offers = await pay.offers_for_track(session, version.track_id) if version else []
            raise ForbiddenError("This content needs an upgrade", code="forbidden",
                                 details={"upgrade": [str(p) for p in offers]})  # fmt: skip
    return {
        "id": note.id,
        "title": _title(lang, note.title_bn, note.title_en),
        "html": note.rendered_html,
        "node_id": note.node_id,
    }
