"""Attach uploaded media to a question (06 §C.1 step 10; the editor's image, SVG and audio).

The caller needs ``content.author`` over the question's node. The file is checked and copied
to the content bucket between two short transactions, so no database connection waits on
object storage. The row belongs to the question's working version (the open one, else the
current one): a published question being edited has no draft version yet, and the body
refers to media as ``media:{id}``, which later versions keep using. Audited as
``cms.media.confirm``.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.core.security.actor import Actor
from app.core.storage import Storage
from app.modules import nfr, ops, qb
from app.modules.cms.internal.schemas.media import MediaIn
from app.modules.cms.internal.services import scope
from app.modules.cms.internal.services.drafts import question, working_version

PERMISSION = "content.author"


async def _target(session: AsyncSession, actor: Actor, question_id: uuid.UUID) -> uuid.UUID:
    summary = await question(session, question_id)
    await scope.require(session, actor, PERMISSION, summary.primary_node_id)
    version_id = working_version(summary)
    if version_id is None:
        raise NotFoundError("Question version not found")
    return version_id


async def view(media: qb.MediaView, storage: Storage | None = None) -> dict[str, Any]:
    return {**media.model_dump(mode="json", exclude={"storage_key"}),
            "placeholder": media.placeholder,
            "url": await qb.media_url(media.storage_key, storage)}  # fmt: skip


async def listing(session: AsyncSession, question_id: uuid.UUID) -> list[dict[str, Any]]:
    """The question's media with fresh signed URLs (for the editor and the detail view)."""
    return [await view(m) for m in await qb.media_of(session, question_id)]


async def confirm(
    session: AsyncSession, actor: Actor, question_id: uuid.UUID, body: MediaIn,
    storage: Storage, now: datetime, idem: nfr.Idem,
) -> Any:  # fmt: skip
    async with session.begin():
        await _target(session, actor, question_id)
    prepared = await qb.prepare_media(storage, body.upload_key, actor.user_id)
    async with session.begin():
        version_id = await _target(session, actor, question_id)
        media = await qb.attach_media(session, version_id, prepared,
                                      alt_text_bn=body.alt_text_bn, alt_text_en=body.alt_text_en)  # fmt: skip
        out = await view(media, storage)
        target = ops.AuditTarget(type="question_media", id=str(media.id))
        async with ops.audited(session, actor, "cms.media.confirm", target, now=now) as audit:
            audit.after = {k: out[k] for k in ("question_version_id", "kind", "mime", "bytes")}
        return await idem.record(201, out, media.id)
