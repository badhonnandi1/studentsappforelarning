"""Ask the ``qb.render`` consumer to draw a version or a concept note (outbox, caller's tx)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import nfr
from app.modules.qb.contracts import events
from app.modules.qb.internal.models import ConceptNote


async def request_render(
    session: AsyncSession,
    question_id: uuid.UUID,
    version_id: uuid.UUID,
    *,
    now: datetime,
    tenant_id: uuid.UUID | None = None,
) -> None:
    """CMS calls this at submit and at publish (06 §C.5)."""
    payload = events.VersionReadyForRender(question_id=question_id).model_dump(mode="json")
    await nfr.publish(session, nfr.make_event(
        events.VERSION_READY_FOR_RENDER, aggregate_type="question_version",
        aggregate_id=version_id, payload=payload, now=now, tenant_id=tenant_id,
    ))  # fmt: skip


async def request_note_render(session: AsyncSession, note: ConceptNote, *, now: datetime) -> None:
    payload = events.NoteReadyForRender(node_id=note.node_id).model_dump(mode="json")
    await nfr.publish(session, nfr.make_event(
        events.NOTE_READY_FOR_RENDER, aggregate_type="concept_note", aggregate_id=note.id,
        payload=payload, now=now, tenant_id=note.tenant_id,
    ))  # fmt: skip
