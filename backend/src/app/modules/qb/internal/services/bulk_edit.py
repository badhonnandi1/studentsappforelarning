"""Edits bulk CMS actions make (06 §C.1 step 7): the question-level node map, and tags and
difficulty, which are version metadata.

- **Nodes:** ``question_node_map`` belongs to the question, not a version, so it changes in
  place (the caller audits it) and ``question.nodes_changed`` re-indexes search.
- **Tags and difficulty:** published versions never change, so they go on the open draft, or a
  new draft copied forward from the latest published or retired version. A version in review
  or verified is mid-workflow and is not touched (409 ``version_in_workflow``).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.modules import nfr
from app.modules.qb.contracts import events
from app.modules.qb.contracts.authoring import VersionIn
from app.modules.qb.internal.models import QuestionNodeMap
from app.modules.qb.internal.repositories import questions as repo
from app.modules.qb.internal.services import authoring, payload


async def set_node_map(
    session: AsyncSession, question_id: uuid.UUID, node_ids: Sequence[uuid.UUID],
    primary_node_id: uuid.UUID, *, now: datetime,
) -> tuple[list[uuid.UUID], uuid.UUID]:  # fmt: skip
    """Replace the mapping; return the previous ``(node_ids, primary_node_id)``."""
    question = await repo.lock(session, question_id)
    if question is None:
        raise NotFoundError("Question not found")
    wanted = list(dict.fromkeys(node_ids))
    if not 1 <= len(wanted) <= 20:
        raise ValidationAppError("A question maps to 1 to 20 nodes", details={"field": "node_ids"})
    await authoring.check_nodes(session, wanted, primary_node_id)
    before = await repo.node_map(session, question_id)
    old = ([m.node_id for m in before], next(m.node_id for m in before if m.is_primary))
    await session.execute(delete(QuestionNodeMap).where(QuestionNodeMap.question_id == question_id))
    session.add_all(QuestionNodeMap(question_id=question_id, node_id=n,
                                    is_primary=n == primary_node_id) for n in wanted)  # fmt: skip
    question.updated_at = now
    await session.flush()
    change = events.QuestionNodesChanged(question_id=question_id, node_ids=wanted,
                                         primary_node_id=primary_node_id)  # fmt: skip
    await nfr.publish(session, nfr.make_event(
        events.NODES_CHANGED, aggregate_type="question", aggregate_id=question_id,
        payload=change.model_dump(mode="json"), now=now, tenant_id=question.tenant_id,
    ))  # fmt: skip
    return old


def _edited(body: VersionIn, changes: dict[str, Any]) -> VersionIn:
    try:
        return VersionIn.model_validate({**body.model_dump(mode="json"), **changes})
    except ValidationError as exc:
        fields = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]
        raise ValidationAppError("The edit is not valid", details={"fields": fields}) from exc


async def edit_metadata(
    session: AsyncSession, question_id: uuid.UUID, author_id: uuid.UUID, *,
    add_tags: Sequence[str] = (), remove_tags: Sequence[str] = (),
    difficulty: int | None = None, set_difficulty: bool = False,
) -> dict[str, Any]:  # fmt: skip
    """Change tags, and difficulty when ``set_difficulty`` (``None`` clears it), on the draft.
    Returns ``{question_version_id, created}`` (``created``: a new draft was copied forward)."""
    question = await repo.lock(session, question_id)
    if question is None:
        raise NotFoundError("Question not found")
    open_version = await repo.version_in(session, question_id, repo.OPEN)
    if open_version is not None and open_version.status != "draft":
        raise ConflictError("The question has a version in review or verified",
                            code="version_in_workflow")  # fmt: skip
    source = open_version or await repo.version_in(session, question_id, ("published", "retired"))
    if source is None:  # pragma: no cover - a question always has a version
        raise NotFoundError("Question has no version")
    body = await payload.of_version(session, source)
    tags = [t for t in dict.fromkeys([*body.tags, *add_tags]) if t not in set(remove_tags)]
    changes: dict[str, Any] = {"tags": tags}
    if set_difficulty:
        changes["difficulty_author"] = difficulty
    edited = _edited(body, changes)
    if open_version is not None:
        open_version.tags, open_version.difficulty_author = edited.tags, edited.difficulty_author
        await session.flush()
        return {"question_version_id": open_version.id, "created": False}
    made = await authoring.new_version(session, question_id, author_id, edited)
    return {"question_version_id": made.question_version_id, "created": True}
