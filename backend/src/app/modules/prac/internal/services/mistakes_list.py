"""``GET /v1/practice/mistakes`` (07 §D.2): the open Mistake Notebook, oldest first, with the
open count per subject. ``subject`` carries the node id and its name in the reader's language."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import time_id_after, time_id_cursor
from app.modules import tax
from app.modules.prac.internal.repositories import mistakes as repo


async def listing(
    session: AsyncSession, user_id: uuid.UUID, subject_node_id: uuid.UUID | None,
    cursor: str | None, limit: int, lang: str,
) -> dict[str, Any]:  # fmt: skip
    async with session.begin():
        rows = await repo.page_open(session, user_id, subject_node_id, time_id_after(cursor),
                                    limit + 1)  # fmt: skip
        more, rows = len(rows) > limit, rows[:limit]
        counts = await repo.open_counts(session, user_id)
        nodes = await tax.get_nodes(session, list({r.subject_node_id for r in rows} | set(counts)))
    names = {n.id: (n.name_en if lang == "en" and n.name_en else n.name_bn) for n in nodes}
    last = rows[-1] if more else None
    return {
        "items": [{"question_id": r.question_id,
                   "subject": {"id": r.subject_node_id, "name": names.get(r.subject_node_id)},
                   "first_wrong_at": r.first_wrong_at, "last_answer_at": r.last_answer_at,
                   "consecutive_correct": r.consecutive_correct} for r in rows],
        "next_cursor": time_id_cursor(last.last_answer_at, last.question_id) if last else None,
        "counts_by_subject": [{"subject": {"id": s, "name": names.get(s)}, "count": c}
                              for s, c in sorted(counts.items(), key=lambda kv: -kv[1])],
    }  # fmt: skip
