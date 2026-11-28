"""Editor autosave (06 §D.2 ``PUT /v1/admin/questions/{id}/draft``, CMS-01).

Optimistic: once a draft exists, a save must send the ``updated_at`` it last saw as
``base_updated_at``; anything else is 409 ``version_conflict`` (another tab or person saved in
between). The first save of a draft sends none. Drafts are private scratch space, so
autosaves are not audited; the version created from a draft is.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any, Final

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules import qb
from app.modules.cms.internal.models import EditorDraft
from app.modules.cms.internal.repositories import drafts as repo
from app.modules.cms.internal.schemas.workflow import DraftIn
from app.modules.cms.internal.services import scope

MAX_BYTES: Final = 256 * 1024


async def question(session: AsyncSession, question_id: uuid.UUID) -> qb.QuestionSummary:
    summary = await qb.question_summary(session, question_id)
    if summary is None:
        raise NotFoundError("Question not found")
    return summary


def working_version(summary: qb.QuestionSummary) -> uuid.UUID | None:
    """The open version if there is one, else the current one."""
    open_ = [v.id for v in summary.versions if v.status in ("draft", "in_review", "verified")]
    return open_[0] if open_ else summary.current_version_id


def _conflict(row: EditorDraft | None) -> ConflictError:
    seen = None if row is None else row.updated_at.isoformat()
    return ConflictError("The draft changed since you loaded it", code="version_conflict",
                         details={"updated_at": seen})  # fmt: skip


async def save(
    session: AsyncSession, actor: Actor, question_id: uuid.UUID, body: DraftIn, now: datetime
) -> dict[str, Any]:
    if len(json.dumps(body.payload)) > MAX_BYTES:
        raise ValidationAppError("The draft is too large", details={
            "fields": [{"loc": ["body", "payload"], "msg": f"at most {MAX_BYTES} bytes"}]})  # fmt: skip
    async with session.begin():
        summary = await question(session, question_id)
        await scope.require(session, actor, "content.author", summary.primary_node_id)
        base = working_version(summary)
        row = await repo.get(session, question_id, actor.user_id, lock=True)
        if row is None:
            if body.base_updated_at is not None:
                raise _conflict(None)
            stmt = insert(EditorDraft).values(
                id=uuid7(), question_id=question_id, editor_id=actor.user_id,
                base_version_id=base, payload=body.payload, updated_at=now,
            ).on_conflict_do_nothing(index_elements=["question_id", "editor_id"])  # fmt: skip
            if (await session.execute(stmt)).rowcount == 0:  # type: ignore[attr-defined]
                raise _conflict(None)  # another tab created it a moment ago
            return {"updated_at": now.isoformat()}
        if body.base_updated_at != row.updated_at:
            raise _conflict(row)
        row.payload, row.base_version_id, row.updated_at = body.payload, base, now
        return {"updated_at": now.isoformat()}
